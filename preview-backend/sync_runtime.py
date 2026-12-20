"""Integrated Windows LAN Sync runtime hosted directly inside Zhiji FastAPI backend."""
import difflib
import json
import os
import socket
import sqlite3
from contextlib import closing
import sys
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

# Ensure sync_lab engine modules are importable both in dev checkouts and frozen desktop bundles.
_REPO_ROOT = Path(__file__).resolve().parents[1]
_SYNC_LAB_DIR = _REPO_ROOT / "sync_lab"
if _SYNC_LAB_DIR.is_dir() and str(_SYNC_LAB_DIR) not in sys.path:
    sys.path.insert(0, str(_SYNC_LAB_DIR))

import conflicts as sync_conflicts
import native_rows
import objects as sync_objects
from journal import enable as sync_enable, transaction as sync_transaction
from qr_local import render_svg
from service import Service, private_address


DEFAULT_PORT = 38463
ONLINE_WINDOW_SECONDS = 90


def list_lan_addresses() -> list[str]:
    addresses: list[str] = []
    try:
        candidates = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        candidates = []
    for addr in candidates:
        try:
            ip = private_address(addr)
            if not ip.is_loopback and str(ip) not in addresses:
                addresses.append(str(ip))
        except ValueError:
            continue
    addresses.sort(key=lambda s: (not s.startswith("192.168."), not s.startswith("10."), s))
    return addresses


def _line_diff(left_text: str, right_text: str) -> list[dict[str, str]]:
    a = (left_text or "").splitlines()
    b = (right_text or "").splitlines()
    items: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b).get_opcodes():
        if tag == "equal":
            for line in a[i1:i2]:
                items.append({"type": "same", "text": line})
        elif tag in ("replace", "delete"):
            for line in a[i1:i2]:
                items.append({"type": "pc_only", "text": line})
            if tag == "replace":
                for line in b[j1:j2]:
                    items.append({"type": "mobile_only", "text": line})
        elif tag == "insert":
            for line in b[j1:j2]:
                items.append({"type": "mobile_only", "text": line})
    return items


class SyncSettingsPatch(BaseModel):
    enabled: bool | None = None
    auto_sync: bool | None = None
    auto_reconnect: bool | None = None
    wifi_only_attachments: bool | None = None
    bind_address: str | None = None
    port: int | None = Field(default=None, ge=0, le=65535)


class ConflictResolution(BaseModel):
    choice: str
    version: int
    text: str | None = None
    intervals: list[dict[str, Any]] | None = None


class SyncRuntime:
    def __init__(self, data_dir: Path, db_path: Path):
        self.data_dir = Path(data_dir)
        self.db_path = Path(db_path)
        self.config_path = self.data_dir / "sync-config.json"
        self._lock = threading.RLock()
        self._service: Service | None = None
        self._last_error: str = ""
        self._active_invite_expires: int = 0
        self._data_version: int = 0
        self._started = False
        self._retry_at = 0.0
        self._retry_delay = 2

    def _default_config(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "auto_sync": True,
            "auto_reconnect": True,
            "wifi_only_attachments": True,
            "bind_address": "auto",
            "port": DEFAULT_PORT,
            "device_name": socket.gethostname() or "Windows 知己",
        }

    def load_config(self) -> dict[str, Any]:
        cfg = self._default_config()
        if self.config_path.is_file():
            try:
                raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    cfg.update({k: raw[k] for k in cfg if k in raw})
            except (OSError, ValueError):
                pass
        return cfg

    def save_config(self, cfg: dict[str, Any]):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.config_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.config_path)

    def _resolve_bind_address(self, requested: str, available: list[str]) -> str:
        if requested != "auto":
            if private_address(requested).is_loopback or requested in available:
                return requested
            raise ValueError("指定的私网地址已离线。请等待原网卡恢复或手动选择监听地址。")
        if self._service and self._service.address in available:
            return self._service.address
        if not available:
            raise ValueError("未检测到可用的局域网地址，请检查网络连接。")
        if len(available) != 1:
            raise ValueError("检测到多个私网地址，请在下方指定监听网卡。")
        return str(private_address(available[0]))

    def _close_service(self):
        self._active_invite_expires = 0
        if self._service is not None:
            self._service.close()
            self._service = None

    def _maintain_binding(self, cfg, available, *, explicit=False):
        """Under _lock. Recheck the same policy for polling, the tray and manual retries."""
        if not self._started or not cfg["enabled"]:
            self._close_service()
            return
        try:
            address = self._resolve_bind_address(cfg["bind_address"], available)
        except ValueError as exc:
            self._close_service()
            self._last_error = str(exc)
            return
        if self._service is not None:
            if self._service.address == address:
                return
            self._close_service()
        if not explicit:
            if not cfg["auto_reconnect"]:
                self._last_error = "自动重连已关闭，请点击重新连接。"
                return
            if time.monotonic() < self._retry_at:
                return
        try:
            self._validate_storage()
            port = int(cfg["port"])
            try:
                self._service = Service(self.data_dir, address, port, self.db_path, on_activity=self._on_activity)
            except OSError:
                if not port:
                    raise
                # Same interface only. Android rediscovers the ephemeral port.
                self._service = Service(self.data_dir, address, 0, self.db_path, on_activity=self._on_activity)
        except Exception as exc:
            self._last_error = f"局域网同步服务启动失败：{exc}"
            self._retry_at = time.monotonic() + self._retry_delay
            self._retry_delay = min(30, self._retry_delay * 2)
        else:
            self._last_error = ""
            self._retry_at = 0.0
            self._retry_delay = 2

    def refresh_binding(self):
        with self._lock:
            if self._started:
                self._maintain_binding(self.load_config(), list_lan_addresses())

    def _on_activity(self, event_name: str):
        with self._lock:
            if event_name == "data_changed":
                self._data_version += 1

    def _validate_storage(self):
        # Validate before writing configuration, enabling the journal or binding TLS.
        if not self.db_path.exists():
            return
        try:
            with closing(sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                native_rows.validate_storage(self.data_dir, db)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(503, "无法核对附件存储位置，已暂停同步。") from exc

    def ensure_schema(self):
        if not self.db_path.exists():
            return
        self._validate_storage()
        sync_enable(self.db_path)
        with sync_transaction(self.db_path) as db:
            sync_objects.install(db)
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='note_tasks'").fetchone():
                native_rows.install(db)
            db.execute("CREATE TABLE IF NOT EXISTS sync_events(id INTEGER PRIMARY KEY AUTOINCREMENT,at INTEGER NOT NULL,device TEXT,direction TEXT,ok INTEGER NOT NULL,summary TEXT)")
            cols = {r[1] for r in db.execute("PRAGMA table_info(sync_devices)")}
            if "name" not in cols:
                db.execute("ALTER TABLE sync_devices ADD COLUMN name TEXT NOT NULL DEFAULT ''")

    def start(self, force_enable: bool = False) -> dict[str, Any]:
        with self._lock:
            cfg = self.load_config()
            if force_enable and not cfg["enabled"]:
                self._validate_storage()
                cfg["enabled"] = True
                self.save_config(cfg)
            if not cfg["enabled"]:
                return self.status()
            self._started = True
            return self.status(explicit=True)

    def stop(self, persist: bool = False):
        with self._lock:
            self._started = False
            self._close_service()
            self._last_error = ""
            if persist:
                cfg = self.load_config()
                cfg["enabled"] = False
                self.save_config(cfg)

    def start_if_enabled(self):
        cfg = self.load_config()
        if cfg.get("enabled"):
            self.start(force_enable=False)

    def start_pairing(self) -> dict[str, Any]:
        with self._lock:
            self.start(force_enable=True)
            if self._service is None:
                raise HTTPException(500, self._last_error or "同步服务未启动，请检查局域网连接。")
            invite = self._service.invitation()
            expires_at = int((time.time() + 180) * 1000)
            self._active_invite_expires = expires_at
            qr_svg = render_svg(invite, module_size=5, border=4, dark="#252a28", light="#ffffff")
            return {
                "invite": invite,
                "qr_svg": qr_svg,
                "expires_at": expires_at,
                "address": self._service.address,
                "port": self._service.port,
                "protocol": 1,
            }

    def update_settings(self, patch: SyncSettingsPatch) -> dict[str, Any]:
        with self._lock:
            cfg = self.load_config()
            restart_needed = False
            if patch.bind_address is not None:
                val = patch.bind_address.strip() or "auto"
                if val != "auto":
                    try:
                        private_address(val)
                    except ValueError as exc:
                        raise HTTPException(400, str(exc)) from exc
                if cfg["bind_address"] != val:
                    cfg["bind_address"] = val
                    restart_needed = True
            if patch.port is not None and cfg["port"] != patch.port:
                cfg["port"] = patch.port
                restart_needed = True
            if patch.auto_sync is not None:
                cfg["auto_sync"] = patch.auto_sync
            if patch.auto_reconnect is not None:
                cfg["auto_reconnect"] = patch.auto_reconnect
            if patch.wifi_only_attachments is not None:
                cfg["wifi_only_attachments"] = patch.wifi_only_attachments
            if patch.enabled is not None:
                if patch.enabled:
                    self._validate_storage()
                cfg["enabled"] = patch.enabled
            self.save_config(cfg)
            if not cfg["enabled"]:
                self.stop(persist=False)
            elif restart_needed or patch.enabled is True:
                if restart_needed:
                    self._close_service()
                return self.start()
            return self.status()

    def trigger_check(self) -> dict[str, Any]:
        with self._lock:
            if self._started and self.db_path.exists():
                self.ensure_schema()
                with sync_transaction(self.db_path) as db:
                    native_rows.drain(self.data_dir, db)
            return self.status(explicit=True)

    def status(self, *, explicit=False) -> dict[str, Any]:
        with self._lock:
            cfg = self.load_config()
            available = list_lan_addresses()
            self._maintain_binding(cfg, available, explicit=explicit)
            running = self._service is not None
            devices: list[dict[str, Any]] = []
            history: list[dict[str, Any]] = []
            conflict_count = 0
            pending_count = None
            # A revoked peer's receipt may still be cached by the live service.
            # Use only durable /finish receipts for currently authorized peers.
            last_sync_at = 0
            if self.db_path.exists():
                try:
                    with sync_transaction(self.db_path) as db:
                        has_sync = db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_devices'").fetchone()
                        if has_sync:
                            now_sec = int(time.time())
                            cols = {r[1] for r in db.execute("PRAGMA table_info(sync_devices)")}
                            name = "name" if "name" in cols else "'' AS name"
                            success = "success_at" if "success_at" in cols else "0 AS success_at"
                            sel = (f"SELECT id, last_seen, {name}, {success} FROM sync_devices "
                                   "WHERE token_hash IS NOT NULL ORDER BY last_seen DESC")
                            for r in db.execute(sel):
                                last_seen = int(r["last_seen"] or 0)
                                success_at = int(r["success_at"] or 0)
                                last_sync_at = max(last_sync_at, success_at)
                                devices.append({
                                    "id": r["id"],
                                    "name": r["name"] or f"Android 设备 {r['id'][:6]}",
                                    "last_seen": last_seen * 1000 if last_seen else 0,
                                    "last_sync_at": success_at,
                                    "online": bool(running and last_seen and 0 <= (now_sec - last_seen) <= ONLINE_WINDOW_SECONDS),
                                })
                            c1 = db.execute("SELECT count(*) FROM sync_conflicts WHERE closed=0").fetchone()[0]
                            c2 = db.execute("SELECT count(*) FROM sync_obj_pending WHERE closed=0").fetchone()[0] if db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_obj_pending'").fetchone() else 0
                            conflict_count = int(c1 + c2)
                            if db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_native_queue'").fetchone():
                                pending_count = int(db.execute("SELECT count(*) FROM sync_native_queue").fetchone()[0])
                            if db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_events'").fetchone():
                                for ev in db.execute("SELECT id, at, device, direction, ok, summary FROM sync_events ORDER BY id DESC LIMIT 12"):
                                    history.append({
                                        "id": ev["id"],
                                        "at": ev["at"],
                                        "device": (ev["device"] or "")[:8],
                                        "direction": ev["direction"] or "sync",
                                        "ok": bool(ev["ok"]),
                                        "summary": ev["summary"] or "",
                                    })
                except Exception as exc:
                    self._last_error = str(exc)

            state = "stopped"
            if self._last_error and not running:
                state = "error"
            elif running:
                if conflict_count > 0:
                    state = "conflict"
                elif any(d["online"] for d in devices):
                    state = "connected"
                elif devices:
                    state = "listening"
                else:
                    state = "ready"

            return {
                "protocol": 1,
                "enabled": bool(cfg["enabled"]),
                "running": running,
                "state": state,
                "auto_sync": bool(cfg["auto_sync"]),
                "auto_reconnect": bool(cfg["auto_reconnect"]),
                "wifi_only_attachments": bool(cfg["wifi_only_attachments"]),
                "bind_address": cfg["bind_address"],
                "active_address": self._service.address if self._service else "",
                "active_port": self._service.port if self._service else 0,
                "available_addresses": available,
                "devices": devices,
                "pending_count": pending_count,
                "conflict_count": conflict_count,
                "last_sync_at": last_sync_at,
                "transfer": self._service.transfer_status if self._service else "",
                "history": history,
                "data_version": self._data_version,
                "last_error": self._last_error,
                "invite_expires_at": self._active_invite_expires if self._active_invite_expires > int(time.time() * 1000) else 0,
            }

    def revoke_device(self, device_id: str) -> dict[str, Any]:
        with self._lock:
            self.ensure_schema()
            with sync_transaction(self.db_path) as db:
                cur = db.execute("DELETE FROM sync_devices WHERE id=?", (device_id,))
                if not cur.rowcount:
                    raise HTTPException(404, "未找到对应设备授权。")
                db.execute("INSERT INTO sync_events(at,device,direction,ok,summary) VALUES(?,?,?,?,?)",
                           (int(time.time() * 1000), device_id, "revoke", 1, "电脑端已撤销设备授权"))
            return self.status()

    def list_conflicts(self) -> list[dict[str, Any]]:
        with self._lock:
            if not self.db_path.exists():
                return []
            self.ensure_schema()
            out: list[dict[str, Any]] = []
            with sync_transaction(self.db_path) as db:
                native_rows.drain(self.data_dir, db)
                ids = sync_conflicts.handle(db, "windows", {}, admin=True)["items"]
                for cid in ids:
                    detail = sync_conflicts.lookup(db, "windows", cid, admin=True)
                    out.append(self._format_conflict(detail))
            return out

    def get_conflict(self, conflict_id: str) -> dict[str, Any]:
        with self._lock:
            self.ensure_schema()
            with sync_transaction(self.db_path) as db:
                native_rows.drain(self.data_dir, db)
                try:
                    detail = sync_conflicts.lookup(db, "windows", conflict_id, admin=True)
                except ValueError as exc:
                    raise HTTPException(404, str(exc)) from exc
            return self._format_conflict(detail)

    def _format_conflict(self, detail: dict[str, Any]) -> dict[str, Any]:
        kind = detail["kind"]
        current = detail.get("current") or {}
        incoming = detail.get("incoming") or {}
        label_map = {
            "note": "笔记冲突",
            "task": "任务冲突",
            "review": "每日回顾冲突",
            "run": "计时区间冲突",
            "active": "活动计时冲突",
            "handoff": "计时交接冲突",
        }
        title = (
            current.get("title")
            or incoming.get("title")
            or current.get("day")
            or incoming.get("day")
            or (current.get("body") or incoming.get("body") or "")[:30]
            or f"{label_map.get(kind, kind)} {detail['id'][:8]}"
        )
        diff = []
        if kind in ("note", "review"):
            diff = _line_diff(current.get("body", ""), incoming.get("body", ""))
        return {
            "id": detail["id"],
            "kind": kind,
            "kind_label": label_map.get(kind, kind),
            "title": title,
            "version": detail["version"],
            "current": detail.get("current"),
            "incoming": detail.get("incoming"),
            "overlapping_runs": detail.get("overlappingRuns", []),
            "diff": diff,
        }

    def resolve_conflict(self, conflict_id: str, body: ConflictResolution) -> dict[str, Any]:
        with self._lock:
            self.ensure_schema()
            with sync_transaction(self.db_path) as db:
                native_rows.drain(self.data_dir, db)
                try:
                    res = sync_conflicts.handle(
                        db,
                        "windows",
                        {
                            "id": conflict_id,
                            "choice": body.choice,
                            "version": body.version,
                            "text": body.text,
                            "intervals": body.intervals,
                        },
                        admin=True,
                    )
                    db.execute("INSERT INTO sync_events(at,device,direction,ok,summary) VALUES(?,?,?,?,?)",
                               (int(time.time() * 1000), "windows", "conflict", 1, f"已处理冲突（{body.choice}）"))
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from exc
            self._data_version += 1
            return {"ok": True, "result": res, "status": self.status()}


def create_sync_router(runtime: SyncRuntime, require_session):
    router = APIRouter(prefix="/api/sync", dependencies=[Depends(require_session)])

    @router.get("/status")
    def get_sync_status():
        return runtime.status()

    @router.put("/settings")
    def put_sync_settings(patch: SyncSettingsPatch):
        return runtime.update_settings(patch)

    @router.post("/pair/start")
    def post_pair_start():
        return runtime.start_pairing()

    @router.post("/check")
    def post_sync_check():
        return runtime.trigger_check()

    @router.post("/devices/{device_id}/revoke")
    def post_revoke_device(device_id: str):
        return runtime.revoke_device(device_id)

    @router.get("/conflicts")
    def get_conflicts():
        return {"items": runtime.list_conflicts()}

    @router.get("/conflicts/{conflict_id}")
    def get_conflict_detail(conflict_id: str):
        return runtime.get_conflict(conflict_id)

    @router.post("/conflicts/{conflict_id}/resolve")
    def post_resolve_conflict(conflict_id: str, body: ConflictResolution):
        return runtime.resolve_conflict(conflict_id, body)

    return router

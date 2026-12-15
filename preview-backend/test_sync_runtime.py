"""Tests for integrated Windows sync runtime, CA-pinned TLS IP migration, /ping, and local QR SVG."""
import http.client
import json
import os
import ssl
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "preview-backend"))
sys.path.insert(0, str(ROOT / "sync_lab"))

from qr_local import encode_matrix, render_svg
from sync_runtime import SyncRuntime, SyncSettingsPatch, ConflictResolution


class IntegratedSyncRuntimeTest(unittest.TestCase):
    def test_local_qr_svg_renders_valid_matrix(self):
        invite = "ZH1|192.168.31.101|38463|" + ("a" * 64) + "|oneTimeToken1234567890"
        mat = encode_matrix(invite)
        self.assertGreaterEqual(len(mat), 45)
        self.assertEqual(len(mat), len(mat[0]))
        svg = render_svg(invite)
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn("<rect", svg)
        self.assertNotIn("href=", svg)
        self.assertNotIn("https://", svg)

    def test_runtime_lifecycle_pairing_ip_change_and_conflicts(self):
        import sqlite3
        from contextlib import closing
        from journal import apply, guid, transaction
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "zhiji.db"
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("CREATE TABLE records(id INTEGER PRIMARY KEY AUTOINCREMENT,content TEXT NOT NULL,category TEXT NOT NULL,title TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,tags TEXT NOT NULL DEFAULT '[]', deleted_at TEXT)")
                db.execute("CREATE TABLE categories(name TEXT PRIMARY KEY)")
                db.commit()
            rt = SyncRuntime(root, db_path)
            try:
                st0 = rt.status()
                self.assertFalse(st0["enabled"])
                self.assertFalse(st0["running"])
                self.assertEqual(st0["state"], "stopped")

                # Bind loopback for test, start pairing -> auto-enables service and generates local QR
                rt.update_settings(SyncSettingsPatch(bind_address="127.0.0.1", port=0, enabled=True))
                pair_info = rt.start_pairing()
                self.assertTrue(pair_info["invite"].startswith("ZH1|127.0.0.1|"))
                self.assertIn("<svg", pair_info["qr_svg"])
                _, host, port_s, pin1, code = pair_info["invite"].split("|")
                port1 = int(port_s)

                ctx = ssl.create_default_context(cafile=str(root / "tls-ca.pem"))
                def post(addr, port, route, body, token=None):
                    conn = http.client.HTTPSConnection(addr, port, timeout=5, context=ctx)
                    try:
                        headers = {"Content-Type": "application/json"}
                        if token:
                            headers["Authorization"] = "Bearer " + token
                        conn.request("POST", route, json.dumps(body), headers)
                        res = conn.getresponse()
                        raw = res.read()
                        return res.status, json.loads(raw) if res.status == 200 else {}
                    finally:
                        conn.close()

                s, p = post(host, port1, "/pair", {"protocol": 1, "code": code, "deviceName": "测试手机"})
                self.assertEqual(s, 200)
                token = p["token"]
                dev_id = p["device"]

                # /ping succeeds with protocol=1 and rejects protocol=2
                s_ping, r_ping = post(host, port1, "/ping", {"protocol": 1}, token)
                self.assertEqual(s_ping, 200)
                self.assertTrue(r_ping["ok"])
                self.assertEqual(post(host, port1, "/ping", {"protocol": 2}, token)[0], 400)

                # Restart service on a NEW loopback IP (simulating LAN IP + port change):
                # CA fingerprint MUST stay identical and existing token MUST continue working!
                rt.stop(persist=False)
                rt.update_settings(SyncSettingsPatch(bind_address="127.0.0.2", port=0, enabled=True))
                st_new = rt.status()
                self.assertTrue(st_new["running"])
                self.assertEqual(st_new["active_address"], "127.0.0.2")
                self.assertEqual(rt._service.pin, pin1)
                s_ping2, r_ping2 = post("127.0.0.2", st_new["active_port"], "/ping", {"protocol": 1}, token)
                self.assertEqual(s_ping2, 200)
                self.assertEqual(r_ping2["device"], dev_id)
                self.assertTrue(rt.status()["devices"][0]["online"])
                self.assertEqual(rt.status()["last_sync_at"],0)

                # Create conflict and verify human-readable diff + resolution via SyncRuntime
                uid = guid()
                with transaction(db_path) as db:
                    apply(db, uid, dict(id=uid, title="会议纪要", body="第一行\n电脑修改", category="工作", tags="", created=1000, updated=2000, deleted=0))
                s_c, r_c = post("127.0.0.2", st_new["active_port"], "/exchange", {
                    "protocol": 1, "checkpoint": 0,
                    "push": {"op": guid(), "base": 0, "doc": dict(id=uid, title="会议纪要", body="第一行\n手机修改", category="工作", tags="", created=1000, updated=2100, deleted=0)}
                }, token)
                self.assertEqual(s_c, 200)
                self.assertTrue(r_c["receipt"]["conflict"])
                c_list = rt.list_conflicts()
                self.assertEqual(len(c_list), 1)
                self.assertEqual(c_list[0]["kind_label"], "笔记冲突")
                self.assertTrue(any(d["type"] == "pc_only" for d in c_list[0]["diff"]))
                self.assertTrue(any(d["type"] == "mobile_only" for d in c_list[0]["diff"]))
                res = rt.resolve_conflict(c_list[0]["id"], ConflictResolution(choice="merge", version=c_list[0]["version"], text="第一行\n合并后正文"))
                self.assertTrue(res["ok"])
                self.assertEqual(rt.status()["conflict_count"], 0)

                # Revoke device
                rt.revoke_device(dev_id)
                self.assertEqual(post("127.0.0.2", st_new["active_port"], "/ping", {"protocol": 1}, token)[0], 403)
            finally:
                rt.stop(persist=False)


if __name__ == "__main__":
    unittest.main()

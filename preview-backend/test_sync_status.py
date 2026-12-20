"""Pairing and contact never substitute for a successful device sync."""
import http.client
import json
import sqlite3
import ssl
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sync_runtime import SyncRuntime, SyncSettingsPatch


class SyncStatusTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.runtime = SyncRuntime(root, root / "synthetic.db")
        with closing(sqlite3.connect(self.runtime.db_path)) as db:
            db.execute("CREATE TABLE records (id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT, "
                       "category TEXT, title TEXT, created_at TEXT, updated_at TEXT, tags TEXT, deleted_at TEXT)")
            db.execute("CREATE TABLE categories (name TEXT PRIMARY KEY)")
            db.commit()
        addresses = patch("sync_runtime.list_lan_addresses", return_value=["127.0.0.1"])
        addresses.start()
        self.addCleanup(addresses.stop)
        self.addCleanup(self.runtime.stop)
        self.runtime.update_settings(SyncSettingsPatch(enabled=True, port=0))
        self.context = ssl.create_default_context(cafile=str(root / "tls-ca.pem"))

    def post(self, path, token=None, **data):
        port = self.runtime.status()["active_port"]
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with closing(http.client.HTTPSConnection("127.0.0.1", port, timeout=5, context=self.context)) as conn:
            conn.request("POST", path, json.dumps({"protocol": 1, **data}), headers)
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            return json.loads(response.read())

    def pair(self):
        code = self.runtime.start_pairing()["invite"].split("|")[-1]
        phone = self.post("/pair", code=code, deviceName="合成测试机")
        self.post("/ping", phone["token"])
        return phone

    def test_contact_finish_restart_and_revocation(self):
        phone = self.pair()
        status = self.runtime.status()
        self.assertGreater(status["devices"][0]["last_seen"], 0)
        self.assertEqual(status["last_sync_at"], 0)
        self.assertEqual(status["devices"][0]["last_sync_at"], 0)

        self.post("/finish", phone["token"])
        synced = self.runtime.status()["last_sync_at"]
        self.assertGreater(synced, 0)
        second = self.pair()
        self.runtime.stop()
        status = self.runtime.start()
        self.assertEqual(status["last_sync_at"], synced)
        self.assertEqual({d["id"]: d["last_sync_at"] for d in status["devices"]},
                         {phone["device"]: synced, second["device"]: 0})

        self.post("/finish", phone["token"])
        after = self.runtime.revoke_device(phone["device"])
        self.assertEqual([d["id"] for d in after["devices"]], [second["device"]])
        self.assertEqual(after["last_sync_at"], 0)
        self.assertTrue(any(item["direction"] == "finish" for item in after["history"]))

    def test_revoke_last_peer_ignores_stale_service_success(self):
        phone = self.pair()
        self.post("/finish", phone["token"])
        self.assertGreater(self.runtime.status()["last_sync_at"], 0)
        state = self.runtime.revoke_device(phone["device"])
        self.assertEqual(state["devices"], [])
        self.assertEqual(state["last_sync_at"], 0)

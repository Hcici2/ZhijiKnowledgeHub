"""Exercise the real localhost upgrade gate on a private, synthetic profile."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing

ROOT = Path(__file__).resolve().parents[2]


class GateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name) / 'profile'
        data = self.profile / 'data'
        self.path = data / 'zhiji.db'
        self.env = dict(os.environ, ZHIJI_N1_SANDBOX=temp.name, ZHIJI_DATA_DIR=str(data),
                        ZHIJI_BACKUP_DIR=str(self.profile / 'backups'), ZH_TEST_FAIL='')
        self.env['PYTHONPATH'] = os.pathsep.join([str(ROOT / 'windows/app'), str(ROOT / 'preview-backend'),
                                                self.env.get('PYTHONPATH', '')])
        self.child('import main')
        with closing(sqlite3.connect(self.path)) as db:
            # An init_db() call in the probe is observable even if inserts would be ignored.
            db.execute("CREATE TABLE probe_writes(n)")
            db.execute("CREATE TRIGGER capture_init BEFORE INSERT ON schema_migrations "
                       "BEGIN INSERT INTO probe_writes VALUES(1); END")
            db.commit()
        (data / 'sync-config.json').write_text(json.dumps(
            {'enabled': True, 'bind_address': '127.0.0.1', 'port': 0}))
        self.initial = self.path.read_bytes()

    def child(self, code, success=True):
        result = subprocess.run([sys.executable, '-B', '-c', code], env=self.env,
                                capture_output=True, timeout=25, cwd=ROOT)
        self.assertEqual(result.returncode == 0, success, result.stderr.decode('utf8', 'replace')[-1000:])
        return result

    def test_probe_does_not_start_services_or_publish_writes(self):
        self.child("""
import asyncio, health_gate, main
from unittest.mock import patch
with patch.object(main.sync_runtime, 'start_if_enabled') as start, \
     patch.object(main, 'purge_expired_trash') as purge, \
     patch.object(main, 'reconcile') as timer:
    asyncio.run(health_gate.check())
    start.assert_not_called()
    purge.assert_not_called()
    timer.assert_not_called()
""")
        self.assertEqual(self.initial, self.path.read_bytes())

    def test_missing_integrated_sync_must_fail(self):
        self.child('import asyncio, health_gate, main; main.sync_runtime=None; asyncio.run(health_gate.check())',
                   success=False)
        self.assertEqual(self.initial, self.path.read_bytes())

    def test_schema_mismatch_and_missing_database_cannot_be_repaired_by_probe(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('pragma user_version=0')
            db.commit()
        before = self.path.read_bytes()
        self.child('import asyncio, health_gate; asyncio.run(health_gate.check())', success=False)
        self.assertEqual(before, self.path.read_bytes())
        self.path.rename(self.path.with_suffix('.old'))
        self.child('import asyncio, health_gate; asyncio.run(health_gate.check())', success=False)
        self.assertFalse(self.path.exists())

    def test_health_failure_preserves_database(self):
        self.env['ZH_TEST_FAIL'] = 'health'
        self.child('import asyncio, health_gate; asyncio.run(health_gate.check())', success=False)
        self.assertTrue(self.initial == self.path.read_bytes())
        self.assertFalse(list(self.path.parent.glob('*.before-sync-*')))


if __name__ == '__main__':
    unittest.main()

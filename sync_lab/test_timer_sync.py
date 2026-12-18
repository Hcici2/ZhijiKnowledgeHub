"""Regression tests for real Windows timer rows exchanging synthetic mobile objects."""
import datetime
import importlib.util
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import conflicts
import native_rows
import objects
from journal import apply, enable, guid, transaction
from timer import Action, Plan, active, apply as operate, stats, timer_router


class TimerSync(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        source = Path(__file__).resolve().parents[1] / "preview-backend" / "main.py"
        spec = importlib.util.spec_from_file_location("isolated_timer_api", source)
        api = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, ZHIJI_DATA_DIR=temp.name, ZHIJI_BACKUP_DIR=temp.name):
            spec.loader.exec_module(api)
        self.path = api.DB_PATH
        self.assertEqual(self.path.parent, self.root.resolve())
        routes = timer_router(api.get_db, api.require_session).routes
        self.plan = next(r.endpoint for r in routes if r.path.endswith("/plan"))
        self.T = int(datetime.datetime(2030, 1, 2, 10).timestamp())
        enable(self.path)
        with transaction(self.path) as db:
            objects.install(db)
            native_rows.install(db)
            note = guid()
            apply(db, note, dict(id=note, title="fixture", body="synthetic", category="test",
                                 tags="", created=1000, updated=1000, deleted=0))
            self.uid = guid()
            self.task = dict(id=self.uid, kind="task", title="任务", note=note, plan=0)
            self.seq = self.send(db, self.task, 0)["seq"]
            self.tid, self.note = db.execute("SELECT id,record_id FROM note_tasks").fetchone()
            native_rows.drain(self.root, db)

    def send(self, db, doc, base, op=None):
        return objects.commit(db, "phone", dict(doc=doc, base=base, op=op or guid()))

    def head(self, db):
        seq, doc = db.execute("SELECT seq,doc FROM sync_obj WHERE uid=? ORDER BY seq DESC LIMIT 1",
                              (self.uid,)).fetchone()
        return seq, json.loads(doc)

    def test_offline_plan_stale_title_replay_and_resolution(self):
        t = self.T
        self.plan(self.tid, Plan(start=t, end=t+300, remind=t-60))
        with transaction(self.path) as db:
            native_rows.drain(self.root, db)
            op = guid()
            incoming = dict(self.task, title="来自手机")
            receipt = self.send(db, incoming, self.seq, op)
            self.assertTrue(receipt["conflict"])
            self.assertEqual(self.send(db, incoming, self.seq, op), receipt)
            self.assertEqual(db.execute("SELECT count(*) FROM sync_obj_pending").fetchone()[0], 1)
            detail = conflicts.lookup(db, "phone", op)
            self.assertEqual(detail["incoming"]["title"], incoming["title"])
            self.assertEqual(detail["current"]["plan"], t*1000)
            # A second edit during comparison invalidates the first decision.
            db.execute("UPDATE timer_task SET end=end+5")
            native_rows.drain(self.root, db)
            decision = dict(id=op, version=detail["version"], choice="merge", text="合并标题")
            with self.assertRaises(ValueError):
                conflicts.handle(db, "phone", decision)
            decision["version"] = self.head(db)[0]
            self.assertTrue(conflicts.handle(db, "phone", decision)["ok"])
            self.assertEqual(tuple(db.execute("SELECT title,record_id,start,end,remind FROM note_tasks "
                                              "JOIN timer_task ON id=task_id").fetchone()),
                             ("合并标题", self.note, t, t+305, t-60))
            self.assertFalse(db.execute("SELECT 1 FROM sync_native_queue").fetchone())

    def test_plan_writes_do_not_enqueue_notification_or_rolled_back_changes(self):
        t = self.T
        for start, end, remind in [(t,t+300,t-5),(t+10,t+300,t-5),(t+10,t+500,t-5),
                                   (t+10,t+500,t-1),(None,None,None)]:
            self.plan(self.tid, Plan(start=start, end=end, remind=remind))
            with transaction(self.path) as db:
                before = self.head(db)[0]
                self.assertTrue(db.execute("SELECT 1 FROM sync_native_queue WHERE tab='note_tasks'").fetchone())
                native_rows.drain(self.root, db)
                seq, doc = self.head(db)
                self.assertGreater(seq, before)
                self.assertEqual([doc[k] for k in ("plan","planEnd","reminder")],
                                 [(v or 0)*1000 for v in (start,end,remind)])
                db.execute("UPDATE timer_task SET notified=123, remind=remind")
                self.assertFalse(db.execute("SELECT 1 FROM sync_native_queue").fetchone())
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            with transaction(self.path) as db:
                db.execute("UPDATE timer_task SET start=3,end=7")
                self.assertTrue(db.execute("SELECT 1 FROM sync_native_queue").fetchone())
                raise RuntimeError("rollback")
        with transaction(self.path) as db:
            self.assertIsNone(db.execute("SELECT start FROM timer_task").fetchone()[0])
            self.assertFalse(db.execute("SELECT 1 FROM sync_native_queue").fetchone())

    def test_removed_and_recreated_plan_preserves_task_identity(self):
        t = self.T
        with transaction(self.path) as db:
            db.execute("DELETE FROM timer_task")
            db.execute("INSERT INTO timer_task(task_id,start,end) VALUES(?,?,?)",(self.tid,t,t+30))
            native_rows.drain(self.root, db)
            seq, task = self.head(db)
            self.assertEqual(task["plan"], t*1000)
            db.execute("DELETE FROM timer_task")
            native_rows.drain(self.root, db)
            self.assertGreater(self.head(db)[0], seq)
            self.assertEqual(self.head(db)[1]["plan"], 0)
            self.assertFalse(self.head(db)[1]["deleted"])
        self.plan(self.tid, Plan(start=t, end=t+60))
        with transaction(self.path) as db:
            native_rows.drain(self.root, db)
            self.assertEqual(self.head(db)[1]["planEnd"], (t+60)*1000)
            self.assertEqual(db.execute("SELECT count(*) FROM note_tasks").fetchone()[0], 1)

    def test_existing_candidate_plan_reconciled_once(self):
        with transaction(self.path) as db:
            # Recreate the old installation, which changed plans without a queued mutation.
            for name, in db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='timer_task'").fetchall():
                db.execute(f'DROP TRIGGER "{name}"')
            db.execute("UPDATE timer_task SET start=5,end=15")
            self.assertFalse(db.execute("SELECT 1 FROM sync_native_queue").fetchone())
            native_rows.install(db)
            native_rows.drain(self.root,db)
            seq, doc = self.head(db)
            self.assertEqual(doc["plan"], 5000)
            native_rows.install(db)
            native_rows.drain(self.root,db)
            self.assertEqual(self.head(db)[0], seq)
            self.assertTrue(self.send(db, dict(self.task,title="stale"), self.seq)["conflict"])

    def test_partial_phone_payload_and_explicit_clear(self):
        with transaction(self.path) as db:
            original = dict(self.task, plan=10000,planEnd=25000,reminder=8000)
            seq = self.send(db, original, self.seq)["seq"]
            db.execute("UPDATE timer_task SET notified=9")
            partial = {k:v for k,v in self.task.items() if k!="plan"}
            seq = self.send(db, dict(partial,title="changed"),seq)["seq"]
            columns = "SELECT start,end,remind,notified FROM timer_task"
            self.assertEqual(tuple(db.execute(columns).fetchone()),(10,25,8,9))
            self.assertEqual(self.head(db)[1]["planEnd"],25000)
            self.send(db, dict(partial, plan=0, reminder=0), seq)
            self.assertEqual(tuple(db.execute(columns).fetchone()),(None,None,None,None))
            self.assertFalse(db.execute("SELECT 1 FROM sync_native_queue").fetchone())

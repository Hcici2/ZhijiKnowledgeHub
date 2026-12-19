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
        self.history = next(r.endpoint for r in routes if r.path.endswith("/tasks/{tid}"))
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

    def action(self, db, action, offset):
        rid = None if action == "start" else active(db)["id"]
        operate(db, self.tid, Action(action=action, op_id=guid(), run_id=rid), self.T+offset)

    def test_start_after_stop_offline_and_reinstall(self):
        from fastapi import HTTPException
        with transaction(self.path) as db:
            self.action(db, "start", 0)
            native_rows.drain(self.root, db)
            self.action(db, "pause", 20)
            with self.assertRaises(HTTPException):
                self.action(db, "start", 25)
            self.action(db, "stop", 35)
            self.assertIsNone(active(db))
        with transaction(self.path) as db:
            # Simulate a restart with an old trigger and no intervening LAN requests.
            db.execute("DROP TRIGGER sync_single_executor")
            db.execute("""CREATE TRIGGER sync_single_executor BEFORE INSERT ON timer_run
                WHEN new.end IS NULL AND EXISTS(SELECT 1 FROM sync_obj WHERE kind='active')
                BEGIN SELECT RAISE(ABORT,'已有设备正在计时，请先完成交接'); END""")
            native_rows.install(db)
            self.action(db, "start", 45)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO timer_run(id,task_id,start,state,policy) VALUES(?,?,?,'running','stop')",
                           (guid(), self.tid, self.T+46))
            native_rows.drain(self.root, db)
            heads = [r[0] for r in db.execute("SELECT kind FROM sync_obj WHERE kind IN ('active','run') "
                                              "AND seq IN (SELECT max(seq) FROM sync_obj GROUP BY uid)")]
            self.assertCountEqual(heads, ["run","active"])
            self.assertFalse(db.execute("SELECT 1 FROM sync_obj_pending").fetchone())

    def test_remote_executor_blocks_start_even_when_paused(self):
        from fastapi import HTTPException
        with transaction(self.path) as db:
            remote = dict(kind="active", id=guid(), task=self.uid, intervals=[
                dict(id=guid(), start=self.T*1000, work=False)])
            receipt = self.send(db,remote,0)
            with self.assertRaises(HTTPException) as e:
                self.action(db,"start",20)
            self.assertEqual(e.exception.status_code,409)
            self.assertIsNone(active(db))
            self.send(db,dict(remote,kind="run",intervals=[]),receipt["seq"])
            self.action(db,"start",35)
            self.assertIsNotNone(active(db))

    def test_remote_completion_releases_native_executor_in_journal(self):
        with transaction(self.path) as db:
            self.action(db,"start",0)
            native_rows.drain(self.root,db)
            self.send(db,dict(self.task,completed=(self.T+60)*1000),self.seq)
            self.assertIsNone(active(db))
            native_rows.drain(self.root,db)
            self.assertEqual(db.execute("SELECT kind FROM sync_obj WHERE kind IN ('active','run') "
                                        "ORDER BY seq DESC LIMIT 1").fetchone()[0],"run")

    def test_start_immediately_after_stop_without_restart(self):
        with transaction(self.path) as db:
            self.action(db, "start", 0)
            first = active(db)["id"]
            native_rows.drain(self.root, db)
            self.action(db,"stop",120)
            self.action(db,"start",140)
            self.assertNotEqual(active(db)["id"], first)
            self.action(db,"stop",150)
            native_rows.drain(self.root,db)
            self.assertEqual(db.execute("SELECT count(*) FROM sync_obj WHERE kind='run'").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT count(*) FROM sync_obj_pending").fetchone()[0],0)

    def tally(self, db, days=0):
        day = datetime.date.fromtimestamp(self.T) + datetime.timedelta(days=days)
        return stats(db, day, self.T+90000)

    def test_mixed_executors_share_contract_and_correct_accepted_head(self):
        fixture = Path(__file__).resolve().parents[1] / "mobile/tests/timer-contract.json"
        sample = json.loads(fixture.read_text(encoding="utf8"))
        self.assertEqual(datetime.datetime.fromisoformat(sample["startLocal"]).timestamp(), self.T)
        with transaction(self.path) as db:
            for start,end in sample["windowsSeconds"]:
                self.action(db,"start",start)
                self.action(db,"stop",end)
            self.assertEqual(self.tally(db)["day"],130)
            native_rows.drain(self.root,db)
            self.assertEqual(self.tally(db)["day"],130)
            run=sample["phone"]
            run.update(task=self.uid, worked=2000000)  # cached aggregate must not be trusted
            for span in run["intervals"]:
                span["start"] += self.T*1000
                span["end"] += self.T*1000
            op=guid()
            ack=self.send(db,run,0,op)
            self.assertFalse(ack["conflict"])
            self.assertEqual(ack,self.send(db,run,0,op))
            total=self.tally(db)
            for key in ("day","week","month"):
                self.assertEqual(total[key],sample["expectedSeconds"])
            self.assertEqual(total["items"],[dict(task_id=self.tid,title="任务",record_id=self.note,seconds=230)])
            self.assertEqual(db.execute("SELECT count(*) FROM timer_run").fetchone()[0],2)
            # Later revision replaces prior intervals; interval UUIDs survive replay.
            run["intervals"][-1].update(end=(self.T+410)*1000,duration=20000)
            ack=self.send(db,run,ack["seq"])
            self.assertFalse(ack["conflict"])
            self.assertEqual(self.tally(db)["day"],180)
            self.send(db,dict(run,id=guid()),0)
            self.assertEqual(self.tally(db)["day"],180)

    def test_aggregate_total_in_task_history_preserves_local_only_editability(self):
        with transaction(self.path) as db:
            self.action(db,"start",0)
            self.action(db,"stop",120)
            native_rows.drain(self.root,db)
            run=dict(id=guid(),kind="run",task=self.uid,intervals=[
                dict(id=guid(),start=(self.T+210)*1000,end=(self.T+310)*1000,duration=100000,work=True)])
            self.send(db,run,0)
        history=self.history(self.tid)
        self.assertEqual(history.get("total_seconds"),220)
        self.assertEqual(len(history["runs"]),1)
        self.assertEqual(history["runs"][0]["work"],120)

    def test_midnight_pause_and_local_handoff(self):
        anchor=int(datetime.datetime(2030,1,3).timestamp()*1000)
        run=dict(id=guid(),kind="run",task=self.uid,intervals=[
            dict(id=guid(),start=anchor-3500,end=anchor+4100,duration=7600,work=True),
            dict(id=guid(),start=anchor+4100,end=anchor+5100,duration=1000,work=False)])
        with transaction(self.path) as db:
            self.send(db,run,0)
            self.assertEqual(self.tally(db)["day"],3)
            self.assertEqual(self.tally(db,1)["day"],4)
            self.action(db,"start",14*3600+6)
            self.action(db,"stop",14*3600+16)
            self.assertEqual(self.tally(db,1)["day"],14)
            native_rows.drain(self.root,db)
            self.assertEqual(self.tally(db,1)["day"],14)

    def test_overlap_pending_not_counted_and_resolution_does_not_double_count(self):
        with transaction(self.path) as db:
            self.action(db,"start",0)
            self.action(db,"stop",120)
            native_rows.drain(self.root,db)
            window=lambda a,b:dict(id=guid(),start=(self.T+a)*1000,end=(self.T+b)*1000,work=True)
            for mode,expected in (("keep_current",120),("custom_intervals",150),("keep_both",180)):
                run=dict(id=guid(),kind="run",task=self.uid,intervals=[window(20,180)])
                before=self.tally(db)["day"]
                ack=self.send(db,run,0)
                self.assertTrue(ack["conflict"])
                self.assertEqual(self.tally(db)["day"],before)
                conflicts.handle(db,"phone",dict(id=ack["op"],choice=mode,version=0,intervals=[window(120,150)]))
                self.assertEqual(self.tally(db)["day"],expected)

    def test_server_rejects_local_run_pending_windows_decision(self):
        with transaction(self.path) as db:
            run=dict(id=guid(),kind="run",task=self.uid,intervals=[
                dict(id=guid(),start=self.T*1000,end=(self.T+30)*1000,duration=30000,work=True)])
            self.send(db,run,0)
            self.action(db,"start",20)
            self.action(db,"stop",60)
            native_rows.drain(self.root,db)
            key=db.execute("SELECT op FROM sync_obj_pending WHERE closed=0").fetchone()[0]
            self.assertEqual(self.tally(db)["day"],30)
            conflicts.handle(db,"windows",dict(id=key,choice="keep_current",version=0),admin=True)
            self.assertEqual(self.tally(db)["day"],30)

    def test_overlap_after_active_head_releases_only_the_finished_executor(self):
        with transaction(self.path) as db:
            peer=dict(id=guid(),kind="run",task=self.uid,intervals=[
                dict(id=guid(),start=self.T*1000,end=(self.T+30)*1000,duration=30000,work=True)])
            self.send(db,peer,0)
            self.action(db,"start",20)
            native_rows.drain(self.root,db)
            self.action(db,"stop",60)
            native_rows.drain(self.root,db)
            pending=list(db.execute("SELECT op FROM sync_obj_pending WHERE closed=0"))
            self.assertEqual(len(pending),1)
            op=pending[0][0]
            detail=conflicts.lookup(db,"windows",op,admin=True)
            self.assertEqual(detail["current"]["kind"],"run")
            self.assertEqual(detail["incoming"]["intervals"][0]["duration"],40000)
            self.assertEqual(self.tally(db)["day"],30)
            conflicts.handle(db,"windows",dict(id=op,version=detail["version"],choice="keep_current"),admin=True)
            self.action(db,"start",70)
            new_id=active(db)["id"]
            native_rows.drain(self.root,db)
            heads=list(db.execute("SELECT uid,owner FROM sync_obj WHERE kind='active' AND seq IN "
                                  "(SELECT max(seq) FROM sync_obj GROUP BY uid)"))
            self.assertEqual([tuple(h) for h in heads],[(new_id,"windows")])
            self.assertFalse(db.execute("SELECT 1 FROM sync_obj_pending WHERE closed=0").fetchone())
            self.action(db,"stop",80)
            native_rows.drain(self.root,db)
            self.assertEqual(self.tally(db)["day"],40)
            self.assertEqual(db.execute("SELECT count(*) FROM timer_run").fetchone()[0],2)

    def test_mobile_overlap_replay_and_owner_checks(self):
        from fastapi import HTTPException
        with transaction(self.path) as db:
            self.action(db,"start",0)
            self.action(db,"stop",30)
            native_rows.drain(self.root,db)
            run=dict(id=guid(),kind="active",task=self.uid,intervals=[dict(id=guid(),start=(self.T+20)*1000,work=True)])
            base=self.send(db,run,0)["seq"]
            closed=dict(run,kind="run",ended=(self.T+60)*1000,intervals=[
                dict(run["intervals"][0],end=(self.T+60)*1000,duration=40000)])
            # Another device cannot finish this clock even via manual approval.
            bad=objects.commit(db,"other",dict(doc=closed,base=base,op=guid()))
            self.assertTrue(bad["conflict"])
            with self.assertRaises(ValueError):
                conflicts.handle(db,"other",dict(id=bad["op"],version=base,choice="accept_incoming"))
            with self.assertRaises(HTTPException):
                self.action(db,"start",70)
            op=guid()
            ack=self.send(db,closed,base,op)
            self.assertTrue(ack["conflict"])
            self.assertEqual(self.send(db,closed,base,op),ack)
            self.assertEqual(self.tally(db)["day"],30)
            self.action(db,"start",70)
            self.action(db,"stop",80)
            native_rows.drain(self.root,db)
            self.assertEqual(self.tally(db)["day"],40)
            detail=conflicts.lookup(db,"phone",op)
            self.assertEqual(detail["incoming"],closed)
            conflicts.handle(db,"phone",dict(id=op,version=detail["version"],choice="accept_incoming"))
            self.assertEqual(self.tally(db)["day"],70)
            self.assertEqual(self.send(db,closed,base,op),ack)
            self.assertEqual(self.tally(db)["day"],70)

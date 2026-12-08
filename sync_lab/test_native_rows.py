"""API-side integration against a fresh Windows schema and synthetic notes only."""
import datetime,hashlib,tempfile,unittest,uuid
from pathlib import Path
import native_rows,objects,workbench
from journal import apply,enable,guid,transaction

class NativeBridge(unittest.TestCase):
    def test_native_and_remote_tasks_and_reviews(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            api=workbench.load(root)
            self.assertEqual(api.DB_PATH.parent,root)
            enable(api.DB_PATH)
            with transaction(api.DB_PATH) as db:
                objects.install(db)
                native_rows.install(db)
                note=guid()
                apply(db,note,dict(id=note,title="synthetic",body="body",category="test",tags="",created=1000,updated=1000,deleted=0))
                uid=guid()
                def send(d):return objects.commit(db,"phone",dict(op=guid(),doc=d,base=0))
                self.assertFalse(send(dict(id=uid,kind="task",note=note,title="phone task"))["conflict"])
                self.assertEqual(db.execute("SELECT title FROM note_tasks").fetchone()[0],"phone task")
                db.execute("UPDATE note_tasks SET title='updated on Windows'")
                native_rows.drain(root,db)
                self.assertIn("updated on Windows",db.execute("SELECT doc FROM sync_obj WHERE uid=? ORDER BY seq DESC LIMIT 1",(uid,)).fetchone()[0])
                hist=dict(id=guid(),kind="history",note=note,at=1000,document=dict(body="old",tags="a，b"))
                self.assertFalse(send(hist)["conflict"])
                self.assertEqual(db.execute("SELECT content FROM record_versions").fetchone()[0],"old")
                day="2026-01-02"
                rid=str(uuid.UUID(bytes=hashlib.md5(("review:"+day).encode()).digest(),version=3))
                self.assertFalse(send(dict(id=rid,kind="review",day=day,body="synthetic review"))["conflict"])
                self.assertEqual(db.execute("SELECT content FROM daily_reviews WHERE day=?",(day,)).fetchone()[0],"synthetic review")
                # Standalone mobile task (no linked note) shows up in normal Windows query_tasks
                standalone_uid=guid()
                self.assertFalse(send(dict(id=standalone_uid,kind="task",note="",title="手机独立任务测试"))["conflict"])
                visible=api.query_tasks(db)
                standalone_row=next(t for t in visible if t["title"]=="手机独立任务测试")
                self.assertIsNone(standalone_row["record_id"])
                self.assertEqual(standalone_row["record_title"],"手机独立任务")
                # Attach timer history to standalone task, then soft-delete from mobile
                import timer
                now_sec=int(datetime.datetime(2026,12,8,10,0).timestamp())
                timer.apply(db,standalone_row["id"],timer.Action(action="start",op_id=uuid.uuid4()),now_sec)
                run_id=timer.active(db)["id"]
                timer.apply(db,standalone_row["id"],timer.Action(action="stop",run_id=run_id,op_id=uuid.uuid4()),now_sec+120)
                head_seq=db.execute("SELECT max(seq) FROM sync_obj WHERE uid=?",(standalone_uid,)).fetchone()[0]
                del_ack=objects.commit(db,"phone",dict(op=guid(),base=head_seq,doc=dict(id=standalone_uid,kind="task",note="",title="手机独立任务测试",deleted=1700000000000)))
                self.assertFalse(del_ack["conflict"])
                # Hidden from normal Windows task list while timer history & daily stats are preserved
                self.assertFalse(any(t["id"]==standalone_row["id"] for t in api.query_tasks(db)))
                self.assertEqual(db.execute("SELECT count(*) FROM timer_run WHERE task_id=?",(standalone_row["id"],)).fetchone()[0],1)
                self.assertEqual(timer.stats(db,datetime.date(2026,12,8),now_sec+300)["day"],120)
                # Restoring from mobile makes it visible again
                restore_ack=objects.commit(db,"phone",dict(op=guid(),base=del_ack["seq"],doc=dict(id=standalone_uid,kind="task",note="",title="手机独立任务测试",deleted=0)))
                self.assertFalse(restore_ack["conflict"])
                self.assertTrue(any(t["id"]==standalone_row["id"] for t in api.query_tasks(db)))
                # Synced category projects to Windows categories table
                self.assertFalse(send(dict(id=guid(),kind="category",value=dict(name="同步分类")))["conflict"])
                self.assertIsNotNone(db.execute("SELECT 1 FROM categories WHERE name='同步分类'").fetchone())

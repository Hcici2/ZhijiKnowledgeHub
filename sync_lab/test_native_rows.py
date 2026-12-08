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

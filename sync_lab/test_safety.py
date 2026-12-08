import base64,hashlib,json,tempfile,unittest,os,sqlite3
from pathlib import Path
import blobs,objects
from journal import transaction,guid,enable
from migrate_copy import migrate

class SafetyTest(unittest.TestCase):
    def test_resume_and_verify_before_visibility(self):
        with tempfile.TemporaryDirectory() as root:
            content=os.urandom(90000);h=hashlib.sha256(content).hexdigest()
            def part(offset,data):
                return blobs.accept(root,h,dict(size=len(content),offset=offset,data=base64.b64encode(data).decode()))
            self.assertEqual(part(0,content[:65536])["offset"],65536)
            self.assertFalse(blobs.verified(root,h).exists())
            self.assertEqual(part(0,content[:65536])["offset"],65536)
            with self.assertRaises(ValueError):part(65536,b'x'*(len(content)-65536))
            self.assertFalse(blobs.verified(root,h).exists())
            part(0,content[:65536]);self.assertTrue(part(65536,content[65536:])["complete"])
            self.assertEqual(blobs.verified(root,h).read_bytes(),content)
    def test_timer_owner_and_offline_collision(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"lab.sqlite";enable(path)
            with transaction(path) as db:
                objects.install(db);a=dict(id=guid(),kind="active");b=dict(id=guid(),kind="active")
                op=lambda d,n:dict(op=guid(),doc=d,base=n)
                h=objects.commit(db,"phone",op(a,0));self.assertFalse(h["conflict"])
                self.assertTrue(objects.commit(db,"pc",op(dict(a,kind="run"),h["seq"]))["conflict"])
                self.assertTrue(objects.commit(db,"pc",op(b,0))["conflict"])
                self.assertTrue(objects.commit(db,"pc",op(dict(b,kind="run"),0))["conflict"])
                self.assertFalse(objects.commit(db,"phone",op(dict(a,kind="run"),h["seq"]))["conflict"])
                span=[dict(work=True,start=100,end=200)]
                self.assertFalse(objects.commit(db,"phone",op(dict(id=guid(),kind="run",intervals=span),0))["conflict"])
                self.assertTrue(objects.commit(db,"pc",op(dict(id=guid(),kind="run",intervals=span),0))["conflict"])
    def test_copy_preserves_business_rows_and_attachment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/"old.db";media=root/"attachments";media.mkdir();aid=guid()
            with transaction(src) as db:
                db.execute("CREATE TABLE records(id INTEGER PRIMARY KEY,content TEXT,category TEXT,title TEXT,created_at TEXT,updated_at TEXT,tags TEXT,deleted_at TEXT)")
                db.execute("INSERT INTO records VALUES(17,'合成笔记','学习','标题','2026-12-01','2026-12-02','[]',NULL)")
                db.execute("CREATE TABLE categories(name TEXT PRIMARY KEY)")
                db.execute("CREATE TABLE attachments(id TEXT PRIMARY KEY,record_id INTEGER REFERENCES records(id),name TEXT,size INTEGER)")
                db.execute("INSERT INTO attachments VALUES(?,17,'测试.bin',3)",(aid,))
            (media/aid).write_bytes(b'abc')
            m=migrate(root,src,media)
            self.assertTrue(root.joinpath(m["backup"]).exists());self.assertEqual(m["attachments"][aid],hashlib.sha256(b'abc').hexdigest())
            with transaction(root/"lab.sqlite") as db:
                self.assertEqual(db.execute("SELECT local FROM sync_ids").fetchone()[0],17)
                self.assertEqual(json.loads(db.execute("SELECT files FROM sync_changes").fetchone()[0])[0]["id"],aid)

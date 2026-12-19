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
                overlap_op=op(dict(id=guid(),kind="run",intervals=span),0)
                self.assertTrue(objects.commit(db,"pc",overlap_op)["conflict"])
                # Manual timer interval adjudication: inspect overlapping runs and adjudicate with custom intervals
                import conflicts
                detail=conflicts.handle(db,"pc",dict(id=overlap_op["op"]))
                self.assertEqual(detail["kind"],"run")
                self.assertTrue(len(detail["overlappingRuns"])>=1)
                # Reject overlapping custom intervals
                with self.assertRaises(ValueError):
                    conflicts.handle(db,"pc",dict(id=overlap_op["op"],version=detail["version"],choice="custom_intervals",
                                                   intervals=[dict(start=100,end=200,work=True),dict(start=150,end=250,work=True)]))
                # Accept non-overlapping manual adjudication & verify conflict closes and preserves audit metadata
                adj=conflicts.handle(db,"pc",dict(id=overlap_op["op"],version=detail["version"],choice="custom_intervals",
                                                  intervals=[dict(start=210,end=260,work=True)]))
                self.assertTrue(adj["ok"])
                self.assertNotIn(overlap_op["op"],conflicts.handle(db,"pc",{})["items"])
                saved=json.loads(db.execute("SELECT doc FROM sync_obj WHERE uid=? ORDER BY seq DESC LIMIT 1",(adj["runId"],)).fetchone()[0])
                self.assertEqual(saved["adjudicated"],"manual")
                self.assertEqual(saved["worked"],50)
                self.assertEqual(len(saved["originalIntervals"]),1)
                # Also verify keep_both mode closes conflict and creates separate run
                overlap2=op(dict(id=guid(),kind="run",intervals=[dict(work=True,start=120,end=180)]),0)
                self.assertTrue(objects.commit(db,"pc",overlap2)["conflict"])
                detail2=conflicts.handle(db,"pc",dict(id=overlap2["op"]))
                both=conflicts.handle(db,"pc",dict(id=overlap2["op"],version=detail2["version"],choice="keep_both"))
                self.assertTrue(both["ok"])
                self.assertEqual(both["mode"],"keep_both")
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


@unittest.skipUnless(os.name=="nt","Windows transport identity")
class TransportStorage(unittest.TestCase):
    def test_fresh_identity_restart_and_missing_protection_block(self):
        from service import Service
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            server=Service(root,"127.0.0.1")
            pin=server.pin
            server.close()
            for name in ("tls-ca-key.pem","tls-key.pem"):
                with (root/name).open("rb") as fp:
                    self.assertEqual(fp.readline().strip(),b"-----BEGIN ENCRYPTED PRIVATE KEY-----")
            server=Service(root,"127.0.0.2")
            self.assertEqual(server.pin,pin)
            server.close()
            protection=root/"tls-transport.dpapi"
            protection.write_bytes(b"broken")
            with self.assertRaises(ValueError):
                Service(root,"127.0.0.1")
            self.assertEqual(protection.read_bytes(),b"broken")
            protection.unlink()
            with self.assertRaises(ValueError):
                Service(root,"127.0.0.1")
            self.assertFalse(protection.exists())

    def test_legacy_tls_keys_migrate_without_rotating_ca(self):
        from unittest.mock import patch
        from service import Service
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with patch("service._transport_password",return_value=None):
                server=Service(root,"127.0.0.1")
                pin=server.pin
                server.close()
            server=Service(root,"127.0.0.1")
            self.assertEqual(server.pin,pin)
            server.close()
            for name in ("tls-ca-key.pem","tls-key.pem"):
                with (root/name).open("rb") as fp:
                    self.assertEqual(fp.readline().strip(),b"-----BEGIN ENCRYPTED PRIVATE KEY-----")

    def test_incomplete_ca_does_not_rotate_identity(self):
        from service import Service
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            server=Service(root,"127.0.0.1")
            server.close()
            (root/"tls-ca.pem").unlink()
            with self.assertRaises(ValueError):
                Service(root,"127.0.0.1")
            self.assertFalse((root/"tls-ca.pem").exists())

"""Synthetic attachment, cold restore and resumable transfer contracts."""
import asyncio
import base64
from contextlib import closing, contextmanager
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import sqlite3
import tempfile
import unittest
import zipfile

from fastapi import HTTPException
import attachments
import blobs
import journal
import native_rows
import objects


class Library(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name) / "profile" / "data"
        self.root.mkdir(parents=True)
        self.db = self.root / "zhiji.db"
        journal.enable(self.db)
        self.row = dict(id="ab"*16, name="demo.bin", size=4, record_id=1)
        with journal.transaction(self.db) as db:
            attachments.init_attachments(db)
            objects.install(db)
            db.execute("INSERT INTO records(id,title,content,category,created_at,updated_at) VALUES (1,'test','test','cat','2026-01-01','2026-01-01')")
            db.execute("INSERT INTO attachments(id,name,size,record_id) VALUES(:id,:name,:size,:record_id)", self.row)
            self.original = self.root / "attachments" / attachments.stored_name(self.row)
            self.original.parent.mkdir()
            self.original.write_bytes(b"DEMO")
            native_rows.install(db)
            native_rows.drain(self.root, db)
        self.digest = hashlib.sha256(b"DEMO").hexdigest()
        self.cache = self.root / "blobs" / self.digest
        self.routes = {r.path:r.endpoint for r in attachments.attachment_router(self.connection,lambda:True,self.root,self.db).routes}

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def test_external_move_disallowed_before_any_writes(self):
        target = self.root.parent / "outside"
        move = self.routes["/api/settings/attachment-storage"]
        with self.assertRaises(HTTPException) as error:
            move(attachments.StorageLocation(path=str(target)))
        self.assertEqual(error.exception.status_code,409)
        self.assertFalse(target.exists())
        self.assertEqual(self.original.read_bytes(),b"DEMO")
        with self.connection() as db:
            self.assertIsNone(db.execute("SELECT path FROM attachment_storage").fetchone())
        inside = self.root / "media"
        move(attachments.StorageLocation(path=str(inside)))
        self.assertEqual((inside/self.original.name).read_bytes(),b"DEMO")

    def test_existing_external_path_blocks_activation(self):
        with self.connection() as db:
            native_rows.validate_storage(self.root,db)
            db.execute("INSERT INTO attachment_storage VALUES (1,?)",(str(self.root.parent),))
            with self.assertRaises(ValueError):
                native_rows.validate_storage(self.root,db)

    def test_corrupt_complete_cache_cannot_be_acknowledged_or_sent(self):
        self.assertEqual(blobs.read(self.root,self.digest,0)["size"],4)
        self.cache.write_bytes(b"DXMO")
        with self.assertRaises(ValueError):
            blobs.accept(self.root,self.digest,{"size":4})
        with self.assertRaises(ValueError):
            blobs.read(self.root,self.digest,2)
        with self.assertRaises(ValueError):
            blobs.ingest(self.root,self.original)

    def test_transfer_uses_raw_bytes_and_resume_offset(self):
        data = bytes(range(256)) * 3872
        digest = hashlib.sha256(data).hexdigest()
        offset = 0
        while offset < len(data):
            chunk = base64.b64encode(data[offset:offset+blobs.CHUNK]).decode()
            result = blobs.accept(self.root,digest,dict(size=len(data),offset=offset,data=chunk))
            self.assertEqual(blobs.accept(self.root,digest,dict(size=len(data))),result)
            offset = result["offset"]
        penultimate = 14*blobs.CHUNK
        block = blobs.read(self.root,digest,penultimate)
        self.assertEqual(len(data)-blobs.sent_offset(penultimate,block),8192)
        last = 15*blobs.CHUNK
        self.assertEqual(blobs.sent_offset(last,blobs.read(self.root,digest,last)),len(data))
        self.assertEqual(blobs.sent_offset(0,dict(size=0,data="")),0)
        with self.assertRaises(ValueError):
            blobs.sent_offset(last,dict(size=last,data="YQ=="))

    def archive(self):
        result = self.routes["/api/settings/full-backup"]()
        self.addCleanup(lambda: asyncio.run(result.background()))
        return zipfile.ZipFile(result.path)

    def test_restore_after_cold_start_and_history_only_blob(self):
        old = self.root / "old"
        old.write_bytes(b"HISTORY")
        h = blobs.ingest(self.root,old)
        with self.connection() as db:
            ref = {"kind":"history","document":{"files":[{"id":"old","hash":h}]}}
            db.execute("INSERT INTO sync_obj(uid,kind,doc) VALUES('old','history',?)",(json.dumps(ref),))
            db.execute("INSERT INTO sync_devices(id,token_hash) VALUES('synthetic','not-a-token')")
        dest = self.root.parent / "restored"
        with self.archive() as z:
            self.assertIsNone(z.testzip())
            self.assertIn("blobs/"+h,z.namelist())
            self.assertNotIn("blobs/"+self.digest,z.namelist())
            self.assertEqual(json.loads(z.read("attachment-integrity.json"))["sha256"][self.row["id"]],self.digest)
            z.extractall(dest)
        with journal.transaction(dest/"zhiji.db") as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertFalse(db.execute("SELECT 1 FROM sync_devices WHERE token_hash IS NOT NULL").fetchone())
            native_rows.restore_blobs(dest,db)
            native_rows.restore_blobs(dest,db)
        self.assertEqual(blobs.read(dest,self.digest,0)["size"],4)
        self.assertEqual(blobs.read(dest,h,0)["size"],7)
        with self.connection() as db:
            self.assertTrue(db.execute("SELECT 1 FROM sync_devices WHERE token_hash IS NOT NULL").fetchone())

    def test_database_only_backup_does_not_carry_live_grants(self):
        with self.connection() as db:
            db.execute("INSERT INTO sync_devices(id,token_hash) VALUES('synthetic','synthetic-grant')")
        repo=Path(__file__).resolve().parents[1]
        # Do not bootstrap this deliberately minimal protocol fixture as a business DB.
        cmd = """
import main,sqlite3,sys
from pathlib import Path
main.DB_PATH=Path(sys.argv[1])
with sqlite3.connect(':memory:') as restored:
    restored.deserialize(main.download_backup().body)
    assert restored.execute('SELECT token_hash FROM sync_devices').fetchone()==(None,)
    assert restored.execute('SELECT count(*) FROM records').fetchone()==(1,)
"""
        subprocess.run([sys.executable,'-B','-c',cmd,str(self.db)],cwd=repo/'preview-backend',
            env=dict(os.environ,ZHIJI_DATA_DIR=str(self.root.parent/'scratch')),check=True)
        with self.connection() as db:
            self.assertEqual(db.execute("SELECT token_hash FROM sync_devices").fetchone()[0],"synthetic-grant")

    def test_new_peer_reads_cold_restore_over_real_tls(self):
        import http.client
        import ssl
        from service import Service
        dest=self.root.parent / 'cold'
        with self.archive() as z:
            z.extractall(dest)
        with self.assertRaises(FileNotFoundError):
            blobs.read(dest,self.digest,0)
        server=Service(dest,'127.0.0.1',dbpath=dest/'zhiji.db')
        self.addCleanup(server.close)
        ctx=ssl.create_default_context(cafile=str(server.ca_cert_file))

        def post(path, fields, token=""):
            with closing(http.client.HTTPSConnection('127.0.0.1',server.port,context=ctx,timeout=5)) as con:
                con.request('POST',path,json.dumps(dict(protocol=1,**fields)),{'Authorization':'Bearer '+token})
                response=con.getresponse()
                self.assertEqual(response.status,200)
                return json.loads(response.read())

        peer=post('/pair',{'code':server.invitation().split('|')[-1]})['token']
        latest=post('/exchange',{'checkpoint':0},peer)['changes'][-1]
        self.assertEqual(latest['doc']['files'][0]['hash'],self.digest)
        block=post('/blob/get',{'hash':self.digest,'offset':0},peer)
        raw=base64.b64decode(block['data'],validate=True)
        self.assertEqual((len(raw),hashlib.sha256(raw).hexdigest()),(4,self.digest))
        self.assertTrue(post('/finish',{},peer)['ok'])

    def test_old_archive_rebuild_without_manifest(self):
        self.cache.unlink()
        with self.connection() as db:
            native_rows.restore_blobs(self.root,db)
        self.assertEqual(self.cache.read_bytes(),b"DEMO")

    def test_missing_conflict_original_blocks_backup(self):
        with self.connection() as db:
            ref = {"files":[{"id":"old","hash":"7"*64}]}
            db.execute("INSERT INTO sync_conflicts(id,uid,doc) VALUES('a','b',?)",(json.dumps(ref),))
        with self.assertRaises(HTTPException):
            with self.archive(): pass

    def test_same_length_change_refused_on_backup_and_requeue(self):
        self.original.write_bytes(b"DXMO")
        with self.assertRaises(HTTPException):
            with self.archive(): pass
        with self.connection() as db, self.assertRaises(ValueError):
            native_rows.note_files(self.root,db,1)

    def test_manual_backup_checks_installer_baseline_for_unlinked_legacy_media(self):
        from unittest.mock import patch
        with self.connection() as db:
            db.execute("INSERT INTO attachments(id,name,size) VALUES('legacy','legacy.bin',3)")
        path = self.original.parent / "legacy"
        path.write_bytes(b"axc")
        config=self.root.parent/"config"
        config.mkdir()
        (config/"attachment-hashes.json").write_text(json.dumps({"legacy":hashlib.sha256(b"abc").hexdigest()}))
        # Never clear the real process environment when undoing a test fixture.
        # Windows can drop unrelated empty variables needed by later Git children.
        with patch.object(attachments, "os", wraps=os) as local_os:
            local_os.environ = dict(os.environ, ZHIJI_BACKUP_DIR=str(self.root.parent/'backups'))
            with self.assertRaises(HTTPException):
                with self.archive(): pass
            path.write_bytes(b"abc")
            with self.archive() as archive:
                self.assertIsNone(archive.testzip())

    def test_unsynced_original_establishes_first_baseline(self):
        with self.connection() as db:
            db.execute("INSERT INTO attachments(id,name,size) VALUES('legacy','legacy.bin',3)")
        path = self.original.parent / "legacy"
        path.write_bytes(b"abc")
        with self.archive() as z:
            self.assertEqual(json.loads(z.read("attachment-integrity.json"))["sha256"]["legacy"],hashlib.sha256(b"abc").hexdigest())
        path.write_bytes(b"axc")
        with self.assertRaises(HTTPException):
            with self.archive(): pass

    @unittest.skipUnless(sys.platform=='win32','Windows installer module')
    def test_upgrade_backup_baseline_and_failure_preserve_last_archive(self):
        repo=Path(__file__).resolve().parents[1]
        for path in ('config','backups'):
            (self.root.parent/path).mkdir()
        def snapshot(name):
            stage=self.root.parent / name
            stage.mkdir()
            cmd = "from provision import snapshot; from pathlib import Path;import sys;snapshot(Path(sys.argv[1]))"
            return subprocess.run([sys.executable,'-B','-c',cmd,str(stage)],cwd=repo/'windows/app',
                env=dict(os.environ,ZHIJI_N1_SANDBOX=str(self.root.parent.parent),
                         PYTHONPATH=str(repo/'preview-backend')+os.pathsep+os.environ.get('PYTHONPATH','')),
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        ok=snapshot("a")
        self.assertEqual(ok.returncode,0,ok.stdout[-500:])
        archive, = (self.root.parent/'backups').glob('*.zip')
        before=archive.read_bytes()
        self.original.write_bytes(b"EXMO")
        self.assertNotEqual(snapshot("b").returncode,0)
        self.assertEqual(before,archive.read_bytes())
        self.assertEqual([archive],list(archive.parent.iterdir()))
        self.assertEqual(self.original.read_bytes(),b"EXMO")

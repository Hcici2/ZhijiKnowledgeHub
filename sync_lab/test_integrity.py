"""Synthetic attachment, cold restore and resumable transfer contracts."""
import asyncio
import base64
from contextlib import closing, contextmanager
from pathlib import Path
import hashlib
import json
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
        self.root = Path(area.name) / "library"
        self.root.mkdir()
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

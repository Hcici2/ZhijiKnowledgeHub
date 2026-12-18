"""Schema gates and transaction rollback, entirely in synthetic copies."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import journal

ROOT=Path(__file__).resolve().parents[1]


class Schema(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data=Path(tmp.name)
        self.path=self.data/'zhiji.db'

    def launch(self, expect_success=True):
        result=subprocess.run([sys.executable,'-B','-c','import main'],cwd=ROOT/'preview-backend',
            env=dict(os.environ,ZHIJI_DATA_DIR=str(self.data),ZHIJI_BACKUP_DIR=str(self.data/'backups')),
            capture_output=True)
        self.assertEqual(result.returncode==0, expect_success, result.stderr[-400:])

    def legacy(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('PRAGMA user_version=2')
            db.execute('CREATE TABLE records(id INTEGER PRIMARY KEY,category TEXT,content TEXT,created_at TEXT)')
            db.execute("INSERT INTO records VALUES(1,'C','legacy','2025-03-01')")
            db.execute('CREATE TABLE note_tasks(id INTEGER PRIMARY KEY,record_id INTEGER NOT NULL,title TEXT,due_date TEXT,completed_at TEXT)')
            db.execute("INSERT INTO note_tasks VALUES(2,1,'original',NULL,NULL)")
            db.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO schema_migrations VALUES(2)")

    def test_old_business_copy_idempotent_upgrade_and_downgrade_guard(self):
        self.legacy()
        self.launch()
        self.launch()
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],3)
            self.assertEqual(db.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall(),[(2,),(3,)])
            self.assertEqual(db.execute("SELECT content,length(revision) FROM records").fetchone(),("legacy",32))
            self.assertEqual(db.execute("SELECT id,record_id,title FROM note_tasks").fetchone(),(2,1,"original"))
            self.assertIsNone(db.execute("PRAGMA foreign_key_check").fetchone())
            definition=db.execute("SELECT sql FROM sqlite_master WHERE name='records_visible_order'").fetchone()
            self.assertIsNotNone(definition)
            self.assertIn("WHERE deleted_at IS NULL",definition[0])
            db.execute("SAVEPOINT compare_index")
            db.executemany("INSERT INTO records(content,category,created_at,pinned,deleted_at) VALUES(?,?,?,?,?)",
                           [(f"entry{i}","C" if i%2 else "D","2026-01-01",int(i%4==0),"2026-02-01" if i%13==0 else None) for i in range(124)])
            def pages():
                return [db.execute(f"SELECT * FROM records WHERE deleted_at IS NULL {condition} ORDER BY pinned DESC,id {order} LIMIT 40 OFFSET ?",(offset,)).fetchall()
                        for condition in ("","AND category='D'","AND pinned=1","AND content LIKE '%entry1%'")
                        for order in ("ASC","DESC") for offset in (0,40,80)]
            indexed=pages()
            db.execute("DROP INDEX records_visible_order")
            self.assertEqual(indexed,pages())
            db.execute("ROLLBACK TO compare_index")
            db.execute("RELEASE compare_index")
            db.execute('PRAGMA user_version=4')
        before=self.path.read_bytes()
        self.launch(False)
        self.assertEqual(before,self.path.read_bytes())
        backup, = (self.data/'backups').glob('*.db')
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],2)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],"ok")

    def test_interrupted_business_migration_does_not_commit_partial_task_rebuild(self):
        self.legacy()
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("CREATE TRIGGER fail BEFORE INSERT ON schema_migrations BEGIN SELECT RAISE(ABORT,'interrupted'); END")
        old=self.path.read_bytes()
        self.launch(False)
        self.assertEqual(old,self.path.read_bytes())
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT * FROM note_tasks").fetchone(),(2,1,"original",None,None))

    def test_broken_legacy_extension_never_receives_valid_marker(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE sync_changes(seq INTEGER)")
        with self.assertRaises(ValueError):
            journal.enable(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_schema'").fetchone())

    def test_extension_upgrade_has_independent_snapshot_and_guard(self):
        journal.enable(self.path)
        with journal.transaction(self.path) as db:
            db.execute('PRAGMA user_version=3')
            db.execute('DROP TABLE IF EXISTS sync_schema')
            db.execute("INSERT INTO records(title,content,category,created_at,updated_at) VALUES('ok','body','C','2025-01-01','2025-01-02')")
        backup=journal.enable(self.path)
        self.assertIsNotNone(backup)
        with closing(sqlite3.connect(backup)) as old:
            self.assertEqual(old.execute("SELECT body FROM sync_changes").fetchone()[0],"body")
            self.assertFalse(old.execute("SELECT 1 FROM sqlite_master WHERE name='sync_schema'").fetchone())
        self.assertIsNone(journal.enable(self.path))
        with journal.transaction(self.path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],3)
            self.assertEqual(db.execute("SELECT version FROM sync_schema").fetchone()[0],journal.EXTENSION_VERSION)
            self.assertEqual(journal.PROTOCOL,1)
            db.execute("UPDATE sync_schema SET version=999")
        before=self.path.read_bytes()
        with self.assertRaises(ValueError):
            journal.enable(self.path)
        self.launch(False)
        self.assertEqual(before,self.path.read_bytes())

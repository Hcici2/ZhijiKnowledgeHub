import json,os,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path
from migrate_copy import migrate

class ReleaseMigration(unittest.TestCase):
    def test_release_tree_with_synthetic_data(self):
        repo=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);backend=root/"backend";data=root/"old";backend.mkdir()
            files=subprocess.check_output(["git","ls-tree","-r","--name-only","ec0f3af","preview-backend"],cwd=repo,text=True).splitlines()
            for name in files:
                path=Path(name)
                if path.suffix==".py" and not path.name.startswith("test") and len(path.parts)==2:
                    (backend/path.name).write_bytes(subprocess.check_output(["git","show","ec0f3af:"+name],cwd=repo))
            subprocess.run([sys.executable,"-c","import main"],cwd=backend,env=dict(os.environ,ZHIJI_DATA_DIR=str(data)),check=True)
            media=data/"attachments";media.mkdir(exist_ok=True)
            aid="ab"*16;(media/aid).write_bytes(b"release fixture")
            with sqlite3.connect(data/"zhiji.db") as db:
                db.execute("PRAGMA foreign_keys=ON")
                nid=db.execute("INSERT INTO records(content,category,created_at) VALUES('fixture','test','2026-01-01')").lastrowid
                db.execute("INSERT INTO attachments(id,name,size,record_id) VALUES(?,'fixture.bin',15,?)",(aid,nid))
                db.execute("INSERT INTO note_tasks(record_id,title) VALUES(?,'task')",(nid,))
                db.execute("UPDATE timer_task SET start=10,end=140,remind=9 WHERE task_id=1")
                db.execute("INSERT INTO timer_run(id,task_id,start,state,policy) VALUES('legacy',1,10,'running','stop')")
                db.execute("INSERT INTO timer_interval(run_id,kind,start) VALUES('legacy','work',10)")
                db.execute("INSERT INTO note_tasks(record_id,title) VALUES(?,'deleted')",(nid,))
                db.execute("DELETE FROM note_tasks WHERE title='deleted'")
                db.execute("INSERT INTO daily_reviews VALUES('2026-01-01','review','2026-01-01')")
            db.close()
            result=migrate(root,data/"zhiji.db",media)
            for table in ("records","attachments","note_tasks","daily_reviews"):
                self.assertEqual(result["tables"][table][0],1)
            self.assertTrue((root/result["backup"]).exists())
            # Exercise the actual candidate bootstrap on that same synthetic release
            # tree. The released reader must reject the new schema, unchanged.
            env=dict(os.environ,ZHIJI_DATA_DIR=str(data),ZHIJI_BACKUP_DIR=str(root/"archive"))
            subprocess.run([sys.executable,"-B","-c","import main"],cwd=repo/"preview-backend",env=env,check=True)
            with sqlite3.connect(data/"zhiji.db") as upgraded:
                self.assertEqual(upgraded.execute("PRAGMA user_version").fetchone()[0],3)
                self.assertEqual(upgraded.execute("SELECT content,length(revision) FROM records").fetchone(),("fixture",32))
                self.assertEqual(upgraded.execute("SELECT id,record_id FROM attachments").fetchone(),(aid,nid))
                self.assertEqual(upgraded.execute("SELECT record_id,title FROM note_tasks").fetchone(),(nid,"task"))
                self.assertEqual(upgraded.execute("SELECT content FROM daily_reviews").fetchone()[0],"review")
                self.assertIsNone(upgraded.execute("PRAGMA foreign_key_check").fetchone())
                self.assertEqual(upgraded.execute("SELECT task_id,start,end,remind FROM timer_task").fetchone(),(1,10,140,9))
                self.assertEqual(upgraded.execute("SELECT state,end FROM timer_run").fetchone(),("running",None))
                self.assertEqual(upgraded.execute("INSERT INTO note_tasks(title) VALUES('independent')").lastrowid,3)
                upgraded.execute("UPDATE records SET deleted_at='2026-01-02' WHERE id=?",(nid,))
                self.assertIsNotNone(upgraded.execute("SELECT end FROM timer_run").fetchone()[0])
                self.assertEqual(upgraded.execute("SELECT count(*) FROM timer_event WHERE kind='stop'").fetchone()[0],1)
                upgraded.rollback()
            upgraded.close()
            self.assertEqual((media/aid).read_bytes(),b"release fixture")
            prior=(data/"zhiji.db").read_bytes()
            downgrade=subprocess.run([sys.executable,"-B","-X","utf8","-c","import main"],cwd=backend,env=env,capture_output=True)
            self.assertNotEqual(downgrade.returncode,0)
            self.assertIn("资料库版本较新",downgrade.stderr.decode("utf8",errors="replace"))
            self.assertEqual(prior,(data/"zhiji.db").read_bytes())
            saved,=(root/"archive").glob('before-schema-3-*.db')
            with sqlite3.connect(saved) as before:
                self.assertEqual(before.execute("PRAGMA user_version").fetchone()[0],2)
                self.assertEqual(before.execute("SELECT content FROM records").fetchone()[0],"fixture")
            before.close()

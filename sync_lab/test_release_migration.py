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
                nid=db.execute("INSERT INTO records(content,category,created_at) VALUES('fixture','test','2026-01-01')").lastrowid
                db.execute("INSERT INTO attachments(id,name,size,record_id) VALUES(?,'fixture.bin',15,?)",(aid,nid))
                db.execute("INSERT INTO note_tasks(record_id,title) VALUES(?,'task')",(nid,))
                db.execute("INSERT INTO daily_reviews VALUES('2026-01-01','review','2026-01-01')")
            db.close()
            result=migrate(root,data/"zhiji.db",media)
            for table in ("records","attachments","note_tasks","daily_reviews"):
                self.assertEqual(result["tables"][table][0],1)
            self.assertTrue((root/result["backup"]).exists())

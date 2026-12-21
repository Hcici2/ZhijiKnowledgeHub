import os,sys,tempfile,unittest,sqlite3
from pathlib import Path
from hub import Hub,journal
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'preview-backend'))
from workspaces import Workspaces
from account_replica import Replica,prepare

class ReplicaTests(unittest.TestCase):
    def test_roundtrip(self):
        import secrets
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            config=root/'cfg'
            config.write_text('{}')
            service=Hub(root)
            pw=secrets.token_urlsafe()
            service.add('a',pw)
            clients=[]
            for i in range(2):
                local=root/str(i)
                local.mkdir()
                host=Workspaces(local,Path(__file__).resolve().parents[1]/'preview-backend/main.py',config)
                host.activate(service.handle('/login','',dict(protocol=1,name='a',platform='Windows',password=pw)))
                s,mod,replica=host.current
                def sync(s=s,replica=replica):
                    return replica.exchange(s['device'],lambda route,data:service.handle('/'+route,s['token'],dict(data,protocol=1)))
                clients.append((mod,sync))
            (a,left),(b,right)=clients
            a.create_record(a.RecordCreate(title='A',content='test'))
            left();right()
            with b.get_db() as db:
                self.assertEqual(db.execute('select title from records').fetchone()[0],'A')
                db.execute("update records set title='B',pinned=1")
            right();left()
            with a.get_db() as db:
                self.assertEqual(tuple(db.execute('select title,pinned from records').fetchone()),('B',1))
                db.execute("update records set content='edited'")
            with b.get_db() as db:db.execute("update records set content='second'")
            left()
            self.assertTrue(right()['conflicts'])
            with b.get_db() as db:self.assertEqual(db.execute('select content from records').fetchone()[0],'edited')
            self.assertEqual(right()['pending'],0)

if __name__=='__main__':unittest.main()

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
            import hashlib
            original=secrets.token_bytes(350001)
            key='a'*32
            with a.get_db() as db:
                folder=a.DATA_DIR/'attachments'
                folder.mkdir(exist_ok=True)
                (folder/key).write_bytes(original)
                db.execute("INSERT INTO attachments(id,name,size) VALUES(?,?,?)",(key,'阅读.pdf',len(original)))
            left();right()
            self.assertEqual((b.DATA_DIR/'attachments'/key).read_bytes(),original)
            with a.get_db() as db:db.execute('UPDATE attachments SET trashed_at=CURRENT_TIMESTAMP')
            left();right()
            with b.get_db() as db:
                self.assertTrue(db.execute('SELECT trashed_at FROM attachments').fetchone()[0])
                db.execute('UPDATE attachments SET trashed_at=NULL')
            right();left()
            with a.get_db() as db:self.assertIsNone(db.execute('SELECT trashed_at FROM attachments').fetchone()[0])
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
            with b.get_db() as db:
                db.execute('CREATE TEMP TABLE seed AS SELECT * FROM records LIMIT 1')
                names=','.join(row[1] for row in db.execute('pragma table_info(records)') if row[1]!='id')
                db.executemany('INSERT INTO records('+names+') SELECT '+names+' FROM seed WHERE ? >=0',((i,) for i in range(1500)))
                count=lambda:db.execute("SELECT count(*) FROM account_out WHERE stream='exchange'").fetchone()[0]
                self.assertEqual(count(),1500)
                db.execute("UPDATE records SET title='one change' WHERE id=500")
                self.assertEqual(count(),1501)
                self.assertEqual(prepare(db,'exchange'),prepare(db,'exchange'))

    def test_launcher_status_without_workspace_ticket(self):
        from workspaces import Route
        from types import SimpleNamespace
        import asyncio
        async def launch(scope,receive,send):
            await send({'status':200})
        route=Route(launch,SimpleNamespace(current=True,ticket='test'))
        async def check(path):
            codes=[]
            async def send(msg):
                if 'status' in msg:codes.append(msg['status'])
            await route(dict(type='http',headers=[],path=path,method='GET'),None,send)
            return codes
        self.assertEqual(asyncio.run(check('/api/desktop/status')),[200])
        self.assertEqual(asyncio.run(check('/api/records')),[401])

    def test_archive(self):
        from archive import copy
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            source=root/'source'
            source.mkdir()
            with sqlite3.connect(source/'zhiji.db') as db:
                db.execute('create table records(title text)')
                db.execute("insert into records values('offline')")
            db.close()
            backup=root/'snapshot'
            self.assertEqual(copy(source,backup),{'records':1})
            self.assertEqual(copy(backup,root/'restored',True),{'records':1})
            with self.assertRaises(FileExistsError):copy(backup,source,True)
            with sqlite3.connect(backup/'zhiji.db') as db:db.execute("update records set title='changed'")
            db.close()
            with self.assertRaises(ValueError):copy(backup,root/'bad',True)
            self.assertFalse((root/'bad').exists())

if __name__=='__main__':unittest.main()

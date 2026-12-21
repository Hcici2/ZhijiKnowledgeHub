import secrets, tempfile, unittest, uuid
from pathlib import Path
from hub import Hub, journal, blobs
import base64, hashlib

class HubTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.h=Hub(self.root)
        self.pw=secrets.token_urlsafe()
        for n in ['a','b']: self.h.add(n,self.pw)
        self.w=self.login('a','Windows')
        self.m=self.login('a','Android')
        self.b=self.login('b','Android')
    def login(self,name,platform):
        return self.h.handle('/login','',dict(protocol=1,name=name,platform=platform,password=self.pw))
    def rpc(self,u,route,**kw):
        return self.h.handle('/'+route,u['token'],dict(protocol=1,**kw))
    def test_device_isolation(self):
        self.assertEqual(len(self.rpc(self.w,'devices')['items']),2)
        self.rpc(self.b,'revoke',device=self.w['device'])
        self.rpc(self.w,'revoke',device=self.m['device'])
        with self.assertRaises(PermissionError):self.rpc(self.m,'devices')
    def test_relogin_renew_expiry_and_replay(self):
        import time
        proof=secrets.token_hex(32)
        def login(n='a'):
            return self.h.handle('/login','',dict(protocol=1,name=n,password=self.pw,platform='Android',installation=proof))
        a=login()
        op=dict(op=journal.guid(),base=0,doc=dict(kind='task',id=journal.guid(),title='retry'))
        initial=self.rpc(a,'objects',checkpoint=0,push=op)
        b=login('b')
        self.assertNotEqual(a['device'],b['device'])
        renewed=login()
        self.assertEqual(a['device'],renewed['device'])
        with self.assertRaises(PermissionError):self.rpc(a,'devices')
        self.assertEqual(initial,self.rpc(renewed,'objects',checkpoint=0,push=op))
        with journal.transaction(self.h.db) as db:
            db.execute('UPDATE sessions SET expires=?',(time.time()+60,))
        self.rpc(renewed,'devices')
        with journal.transaction(self.h.db) as db:
            self.assertGreater(db.execute('SELECT max(expires) FROM sessions').fetchone()[0],time.time()+86400)
            db.execute('UPDATE clients SET created=0')
        with self.assertRaises(PermissionError):self.rpc(renewed,'devices')
        self.assertEqual(login()['device'],a['device'])

    def test_catalog_recovery(self):
        from deploy import backup,restore,lease
        import sqlite3
        with tempfile.TemporaryDirectory() as other:
            outer=Path(other)
            with lease(self.root),self.assertRaises(sqlite3.OperationalError):
                backup(self.root,outer/'busy')
            self.assertEqual(backup(self.root,outer/'snapshot'),2)
            self.assertEqual(restore(outer/'snapshot',outer/'fresh','127.0.0.1',38470),2)
            self.h=Hub(outer/'fresh')
            with self.assertRaises(PermissionError):self.rpc(self.w,'devices')
            self.assertEqual(self.login('a','Windows')['uid'],self.w['uid'])
            with self.assertRaises(FileExistsError):restore(outer/'snapshot',outer/'fresh','127.0.0.1',38470)
            with (outer/'snapshot'/'accounts.sqlite').open('ab') as f:f.write(b'bad')
            with self.assertRaises(ValueError):restore(outer/'snapshot',outer/'bad','127.0.0.1',38470)
            self.assertFalse((outer/'bad').exists())
            self.assertEqual(self.login('a','Android')['uid'],self.w['uid'])

    def test_merge_preserves_metadata(self):
        d=dict(id=journal.guid(),body='v1',category='c',title='t',tags='tag',files=[],created=10000,updated=10000,deleted=0,pinned=1,sourceType='网站')
        def push(s,doc):
            return self.rpc(s,'exchange',checkpoint=0,push=dict(op=journal.guid(),base=0,doc=doc))['receipt']
        v=push(self.w,d)['seq']
        conflict=push(self.m,dict(d,body='phone'))
        self.assertTrue(conflict['conflict'])
        with self.assertRaises(ValueError):
            self.rpc(self.m,'conflicts',id=conflict['op'],version=v-1,choice='merge',text='wrong')
        self.rpc(self.w,'conflicts',id=conflict['op'],version=v,choice='merge',text='both')
        doc=self.rpc(self.m,'exchange',checkpoint=v)['changes'][0]['doc']
        self.assertEqual((doc['body'],doc['pinned'],doc['sourceType']),('both',1,'网站'))

    def test_executor_and_duplicate_intervals(self):
        def send(c,d,base=0):
            return self.rpc(c,'objects',checkpoint=0,push=dict(doc=d,base=base,op=journal.guid()))['receipt']
        timer=dict(id=journal.guid(),kind='active',intervals=[])
        v=send(self.w,timer)['seq']
        self.assertTrue(send(self.m,timer,v)['conflict'])
        self.assertTrue(send(self.m,dict(timer,id=journal.guid()))['conflict'])
        span=dict(id=journal.guid(),start=100,end=200,work=True)
        with self.assertRaises(ValueError):send(self.w,dict(timer,kind='run',intervals=[span,span]),v)
        self.assertFalse(send(self.w,dict(timer,kind='run',intervals=[span]),v)['conflict'])
        self.assertTrue(send(self.m,dict(id=journal.guid(),kind='run',intervals=[span]))['conflict'])

    def test_objects_and_resume(self):
        raw=b'x'*90000
        h=hashlib.sha256(raw).hexdigest()
        part=lambda i:dict(hash=h,size=len(raw),offset=i,data=base64.b64encode(raw[i:i+blobs.CHUNK]).decode())
        self.rpc(self.w,'blob/put',**part(0))
        self.h=Hub(self.root)
        offset=self.rpc(self.w,'blob/put',size=len(raw),hash=h)['offset']
        self.assertTrue(self.rpc(self.w,'blob/put',**part(offset))['complete'])
        with self.assertRaises(FileNotFoundError):self.rpc(self.b,'blob/get',hash=h,offset=0)
        push=dict(op=journal.guid(),base=0,doc=dict(kind='task',id=journal.guid(),title='任务'))
        for _ in range(2):self.rpc(self.w,'objects',checkpoint=0,push=push)
        self.assertEqual(len(self.rpc(self.m,'objects',checkpoint=0)['changes']),1)
        self.assertFalse(self.rpc(self.b,'objects',checkpoint=0,uid=self.w['uid'])['changes'])

if __name__=='__main__':unittest.main()

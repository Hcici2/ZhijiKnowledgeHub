import secrets, tempfile, unittest, uuid
from pathlib import Path
from server import Accounts

class TestSync(unittest.TestCase):
    def test_accounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            service=Accounts(root)
            def account(name):
                password=secrets.token_urlsafe()
                service.add(name,password)
                return service.login(name,password)
            a,b=account("a"),account("b")
            def exchange(user,push=None):
                return service.handle('/exchange',user['token'],dict(protocol=1,checkpoint=0,uid=a['uid'],push=push))
            doc=dict(id=str(uuid.uuid4()),title="标题",category="",body="第一版",tags="",created=1700000000000,updated=1700000000000,deleted=0,files=[])
            push=dict(op=str(uuid.uuid4()),base=0,doc=doc)
            self.assertFalse(exchange(a,push)['receipt']['conflict'])
            service=Accounts(root)
            self.assertEqual(len(exchange(a,push)['changes']),1)
            self.assertEqual(exchange(b)['changes'],[])
            stale=dict(push,op=str(uuid.uuid4()),doc=dict(doc,body="不同内容"))
            self.assertTrue(exchange(a,stale)['receipt']['conflict'])
            self.assertEqual(exchange(a)['changes'][0]['doc']['body'],doc['body'])
            service.handle('/logout',a['token'],dict(protocol=1))
            with self.assertRaises(PermissionError):exchange(a)
            with self.assertRaises(ValueError):service.handle('/exchange',b['token'],dict(checkpoint=0))

if __name__=='__main__':unittest.main()

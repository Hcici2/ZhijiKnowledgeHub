import http.client
import ipaddress
import json
import os
import socket
import ssl
import tempfile
import time
import unittest
from pathlib import Path
from journal import apply,exchange,guid,transaction,wire
from service import Service

class TransportTest(unittest.TestCase):
    def test_pair_exchange_conflict_replay_revoke(self):
        address=os.environ.get("ZH_LAB_TEST_IP","127.0.0.1")
        with tempfile.TemporaryDirectory() as tmp:
            service=Service(tmp,address)

            ctx=ssl.create_default_context(cafile=str(Path(tmp)/("tls-"+address+".pem")))
            def post(route,body,token=None):
                conn=http.client.HTTPSConnection(address,service.port,timeout=5,context=ctx)
                try:
                    conn.request("POST",route,json.dumps(body),{"Authorization":"Bearer "+(token or "")})
                    res=conn.getresponse();raw=res.read()
                    return res.status,json.loads(raw) if res.status==200 else {}
                finally:conn.close()
            code=service.invitation().split("|")[-1]
            self.assertEqual(post("/pair",{"code":"invalid"})[0],403)
            status,pair=post("/pair",{"code":code});self.assertEqual(status,200)
            self.assertEqual(post("/pair",{"code":code})[0],403)
            token=pair["token"]
            def sync(checkpoint,push=None):
                status,r=post("/exchange",dict(protocol=1,checkpoint=checkpoint,push=push),token)
                self.assertEqual(status,200);return r
            uid=guid();now=int(time.time()*1000)
            doc=dict(id=uid,title="测试",body="来自电脑",category="学习",tags="工具",created=now,updated=now,deleted=0)
            with transaction(service.db) as db:apply(db,uid,doc)
            received=sync(0)["changes"][0];self.assertEqual(received["doc"]["body"],"来自电脑")
            push=dict(op=guid(),base=received["seq"],doc=dict(doc,body="手机离线修改"))
            one=sync(received["seq"],push);two=sync(received["seq"],push)
            self.assertEqual(one,two)
            latest=one["receipt"]["seq"]
            with transaction(service.db) as db:
                apply(db,uid,dict(doc,body="电脑并发修改"))
                self.assertEqual(db.execute("SELECT count(*) FROM records").fetchone()[0],1)
            conflict=dict(op=guid(),base=latest,doc=dict(doc,body="手机并发修改",deleted=now))
            self.assertTrue(sync(latest,conflict)["receipt"]["conflict"])
            sync(latest,conflict)
            with transaction(service.db) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM sync_conflicts").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT content FROM records").fetchone()[0],"电脑并发修改")
                self.assertEqual(json.loads(db.execute("SELECT doc FROM sync_conflicts").fetchone()[0])["body"],"手机并发修改")
            key=conflict["op"]
            self.assertIn(key,post("/conflicts",{},token)[1]["items"])
            detail=post("/conflicts",{"id":key},token)[1]
            self.assertEqual(post("/conflicts",dict(id=key,version=-1,choice="merge",text="combined"),token)[0],400)
            self.assertTrue(post("/conflicts",dict(id=key,version=detail["version"],choice="merge",text="combined"),token)[1]["ok"])
            self.assertEqual(post("/conflicts",{},token)[1]["items"],[])
            self.assertEqual(post("/unpair",{},token)[0],200)
            self.assertEqual(post("/exchange",dict(protocol=1,checkpoint=0),token)[0],403)
            service.close()
            # Close listener before the temporary key and database directory goes away.

if __name__=="__main__":unittest.main()

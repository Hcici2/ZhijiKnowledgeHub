import http.client
import ipaddress
import json
import os
import socket
import ssl
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path
from journal import apply,exchange,guid,transaction,wire
from service import Service

class TransportTest(unittest.TestCase):
    def test_checked_pair_mismatch_and_legacy_activation(self):
        """A phone refusing a different library must not rotate the previous grant."""
        with tempfile.TemporaryDirectory() as tmp:
            service=Service(tmp,"127.0.0.1")
            try:
                ctx=ssl.create_default_context(cafile=str(service.ca_cert_file))
                def post(path, data, token=""):
                    conn=http.client.HTTPSConnection(service.address,service.port,context=ctx,timeout=5)
                    try:
                        conn.request("POST",path,json.dumps({"protocol":1,**data}),{"Authorization":"Bearer "+token})
                        res=conn.getresponse()
                        return res.status,json.loads(res.read()) if res.status==200 else {}
                    finally:conn.close()
                def grant():
                    return {"code": service.invitation().split("|")[-1],"identity":"a"*64,"deviceName":"synthetic"}
                def rows():
                    with transaction(service.db) as db:
                        return tuple(tuple(r) for r in db.execute("SELECT id,success_at FROM sync_devices")),db.execute(
                            "SELECT count(*) FROM sync_events WHERE direction='pair'").fetchone()[0]
                _,stale=post("/pair",grant())
                self.assertEqual(rows(),((),0), "unconfirmed phone was recorded as paired")
                self.assertEqual(post("/unpair",{},stale["token"])[0],200)
                self.assertEqual(post("/ping",{},stale["token"])[0],403)
                req=grant()
                self.assertEqual(post("/pair/checked",dict(req,library=guid()))[0],409)
                self.assertEqual(post("/pair/checked",dict(req,library=guid(),protocol=True))[0],400)
                self.assertEqual(post("/pair/checked",dict(req,library=guid(),code="expired"))[0],403)
                self.assertEqual(post("/pair/checked",req)[0],400)
                self.assertEqual(rows(),((),0))
                code,p=post("/pair/checked",dict(req,library=service.library))
                self.assertEqual(code,200)
                self.assertEqual(rows(),((),0))
                self.assertEqual(post("/pair",req)[0],403)
                self.assertEqual(post("/ping",{},p["token"])[0],200)
                self.assertEqual(post("/finish",{},p["token"])[0],200)
                old=rows()
                self.assertEqual(old[1],1)
                self.assertGreater(old[0][0][1],0)
                # Old clients checked the library *after* receiving a token, then abandoned it.
                _,abandoned=post("/pair",grant())
                self.assertEqual(rows(),old)
                self.assertEqual(post("/ping",{},p["token"])[0],200)
                _,replacement=post("/pair",grant())
                self.assertEqual(post("/ping",{},abandoned["token"])[0],403)
                self.assertEqual(post("/ping",{},replacement["token"])[0],200)
                self.assertEqual(post("/ping",{},p["token"])[0],403)
                self.assertEqual(rows(),(old[0],2))
                _,expired=post("/pair",grant())
                with unittest.mock.patch("service.time.monotonic",return_value=time.monotonic()+181):
                    self.assertEqual(post("/ping",{},expired["token"])[0],403)
                self.assertEqual(rows(),(old[0],2))
                _,pending=post("/pair",grant())
                self.assertEqual(post("/unpair",{},replacement["token"])[0],200)
                self.assertEqual(post("/ping",{},pending["token"])[0],403)
                self.assertEqual(rows(),((),2))
            finally:service.close()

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
            self.assertEqual(post("/pair",{"protocol":1,"code":"invalid"})[0],403)
            status,pair=post("/pair",{"protocol":1,"code":code});self.assertEqual(status,200)
            self.assertEqual(post("/pair",{"protocol":1,"code":code})[0],403)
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
            self.assertIn(key,post("/conflicts",{"protocol":1},token)[1]["items"])
            detail=post("/conflicts",{"protocol":1,"id":key},token)[1]
            self.assertEqual(post("/conflicts",dict(protocol=1,id=key,version=-1,choice="merge",text="combined"),token)[0],400)
            self.assertTrue(post("/conflicts",dict(protocol=1,id=key,version=detail["version"],choice="merge",text="combined"),token)[1]["ok"])
            self.assertEqual(post("/conflicts",{"protocol":1},token)[1]["items"],[])
            for route in ("/pair","/ping","/finish","/conflicts","/exchange","/objects","/blob/get","/blob/put","/unpair"):
                for invalid in ({},{"protocol":True},{"protocol":"1"}):
                    self.assertEqual(post(route,invalid,token)[0],400)
            self.assertEqual(service.last_sync_at,0)
            self.assertEqual(post("/finish",{"protocol":1},token)[0],200)
            self.assertGreater(service.last_sync_at,0)
            self.assertEqual(post("/unpair",{"protocol":1},token)[0],200)
            self.assertEqual(post("/exchange",dict(protocol=1,checkpoint=0),token)[0],403)
            service.close()
            # Close listener before the temporary key and database directory goes away.

    def test_protocol_mismatch_and_security_negative_cases(self):
        address=os.environ.get("ZH_LAB_TEST_IP","127.0.0.1")
        from service import private_address
        with self.assertRaises(ValueError):private_address("8.8.8.8")
        with self.assertRaises(ValueError):private_address("1.1.1.1")
        with tempfile.TemporaryDirectory() as tmp:
            service=Service(tmp,address)
            try:
                ctx=ssl.create_default_context(cafile=str(Path(tmp)/("tls-"+address+".pem")))
                def post(route,body,token=None,ssl_ctx=ctx):
                    conn=http.client.HTTPSConnection(address,service.port,timeout=5,context=ssl_ctx)
                    try:
                        headers={"Content-Type":"application/json"}
                        if token is not None:headers["Authorization"]="Bearer "+token
                        conn.request("POST",route,json.dumps(body),headers)
                        res=conn.getresponse();raw=res.read()
                        return res.status,json.loads(raw) if res.status==200 else {}
                    finally:conn.close()
                # Default system trust context must reject self-signed cert without explicit pinning
                with self.assertRaises((ssl.SSLError,OSError)):
                    post("/pair",{"protocol":1,"code":"x"},ssl_ctx=ssl.create_default_context())
                # Empty / wrong / expired pairing codes rejected
                code=service.invitation().split("|")[-1]
                self.assertEqual(post("/pair",{"protocol":2,"code":code})[0],400)
                self.assertEqual(post("/pair",{"protocol":1,"code":""})[0],403)
                with service.lock:service.invite=(service.invite[0],time.monotonic()-1)
                self.assertEqual(post("/pair",{"protocol":1,"code":code})[0],403)
                # Fresh valid pair
                code=service.invitation().split("|")[-1]
                status,pair=post("/pair",{"protocol":1,"code":code})
                self.assertEqual(status,200)
                self.assertEqual(pair["protocol"],1)
                token=pair["token"]
                # Unauthenticated and wrong-token calls rejected across all protected routes
                for route in ("/exchange","/objects","/blob/put","/blob/get","/conflicts","/unpair"):
                    self.assertEqual(post(route,{"protocol":1,"checkpoint":0},None)[0],403)
                    self.assertEqual(post(route,{"protocol":1,"checkpoint":0},"wrong-token")[0],403)
                # Protocol mismatch rejected on /exchange, /objects, /conflicts with zero DB writes
                uid=guid();now=int(time.time()*1000)
                doc=dict(id=uid,title="不兼容",body="不应写入",category="学习",tags="",created=now,updated=now,deleted=0)
                self.assertEqual(post("/exchange",dict(protocol=2,checkpoint=0,push=dict(op=guid(),base=0,doc=doc)),token)[0],400)
                self.assertEqual(post("/objects",dict(protocol=99,checkpoint=0,push=dict(op=guid(),base=0,doc=dict(id=guid(),kind="task",title="x"))),token)[0],400)
                self.assertEqual(post("/conflicts",dict(protocol=2),token)[0],400)
                with transaction(service.db) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM records").fetchone()[0],0)
                    self.assertEqual(db.execute("SELECT count(*) FROM sync_obj").fetchone()[0],0)
                # Reusing same op ID with tampered payload must be rejected without modifying records
                op_id=guid()
                ok_status,ok_reply=post("/exchange",dict(protocol=1,checkpoint=0,push=dict(op=op_id,base=0,doc=doc)),token)
                self.assertEqual(ok_status,200)
                tampered=dict(doc,body="篡改内容")
                self.assertEqual(post("/exchange",dict(protocol=1,checkpoint=0,push=dict(op=op_id,base=0,doc=tampered)),token)[0],400)
                with transaction(service.db) as db:
                    self.assertEqual(db.execute("SELECT content FROM records").fetchone()[0],"不应写入")
                # Soft-deleting note preserves history objects and task timer runs
                hist_id=guid();task_id=guid();run_id=guid()
                self.assertEqual(post("/objects",dict(protocol=1,checkpoint=0,push=dict(op=guid(),base=0,doc=dict(id=hist_id,kind="history",note=uid,at=now,document=doc))),token)[0],200)
                self.assertEqual(post("/objects",dict(protocol=1,checkpoint=0,push=dict(op=guid(),base=0,doc=dict(id=task_id,kind="task",note=uid,title="任务"))),token)[0],200)
                self.assertEqual(post("/objects",dict(protocol=1,checkpoint=0,push=dict(op=guid(),base=0,doc=dict(id=run_id,kind="run",task=task_id,intervals=[dict(id=guid(),work=True,start=1000,end=2000,duration=1000)]))),token)[0],200)
                del_status,_=post("/exchange",dict(protocol=1,checkpoint=ok_reply["receipt"]["seq"],push=dict(op=guid(),base=ok_reply["receipt"]["seq"],doc=dict(doc,deleted=now+10))),token)
                self.assertEqual(del_status,200)
                with transaction(service.db) as db:
                    self.assertIsNotNone(db.execute("SELECT deleted_at FROM records").fetchone()[0])
                    self.assertEqual(db.execute("SELECT count(*) FROM sync_obj WHERE kind='history'").fetchone()[0],1)
                    self.assertEqual(db.execute("SELECT count(*) FROM sync_obj WHERE kind='run'").fetchone()[0],1)
            finally:service.close()

    def test_disconnect_reconnect_and_blob_resume_over_tls(self):
        import base64,hashlib
        address=os.environ.get("ZH_LAB_TEST_IP","127.0.0.1")
        with tempfile.TemporaryDirectory() as tmp:
            service=Service(tmp,address)
            try:
                ctx=ssl.create_default_context(cafile=str(Path(tmp)/("tls-"+address+".pem")))
                def post(route,body,token=None):
                    conn=http.client.HTTPSConnection(address,service.port,timeout=5,context=ctx)
                    try:
                        conn.request("POST",route,json.dumps(body),{"Authorization":"Bearer "+(token or "")})
                        res=conn.getresponse();raw=res.read()
                        return res.status,json.loads(raw) if res.status==200 else {}
                    finally:conn.close()
                code=service.invitation().split("|")[-1]
                _,pair=post("/pair",{"protocol":1,"code":code})
                token=pair["token"]
                payload=os.urandom(140000);digest_hex=hashlib.sha256(payload).hexdigest()
                # Upload first 64 KiB chunk, then simulate disconnect (close & restart service on same root)
                s1,r1=post("/blob/put",dict(protocol=1,hash=digest_hex,size=len(payload),offset=0,data=base64.b64encode(payload[:65536]).decode()),token)
                self.assertEqual(s1,200);self.assertEqual(r1,{"protocol":1,"offset":65536,"complete":False})
                # Referencing incomplete blob must fail
                uid=guid();now=int(time.time()*1000)
                doc=dict(id=uid,title="断点续传",body="含附件",category="学习",tags="",created=now,updated=now,deleted=0,files=[dict(id=guid(),name="sample.bin",hash=digest_hex)])
                self.assertEqual(post("/exchange",dict(protocol=1,checkpoint=0,push=dict(op=guid(),base=0,doc=doc)),token)[0],400)
                service.close()
                # Reconnect to restarted service using same root & existing token
                service=Service(tmp,address)
                s_probe,r_probe=post("/blob/put",dict(protocol=1,hash=digest_hex,size=len(payload)),token)
                self.assertEqual(s_probe,200);self.assertEqual(r_probe,{"protocol":1,"offset":65536,"complete":False})
                # Resume remaining chunks
                offset=r_probe["offset"]
                while offset<len(payload):
                    chunk=payload[offset:offset+65536]
                    st,ack=post("/blob/put",dict(protocol=1,hash=digest_hex,size=len(payload),offset=offset,data=base64.b64encode(chunk).decode()),token)
                    self.assertEqual(st,200);offset=ack["offset"]
                self.assertTrue(ack["complete"])
                # Duplicate exchange after simulated dropped response is idempotent
                op_id=guid()
                req=dict(protocol=1,checkpoint=0,push=dict(op=op_id,base=0,doc=doc))
                s_a,rep_a=post("/exchange",req,token)
                s_b,rep_b=post("/exchange",req,token)
                self.assertEqual((s_a,s_b),(200,200))
                self.assertEqual(rep_a["receipt"],rep_b["receipt"])
                with transaction(service.db) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM records").fetchone()[0],1)
            finally:service.close()

if __name__=="__main__":unittest.main()

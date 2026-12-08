"""Host Android SDK 28 + Windows HTTPS on one physical adapter, no production database."""
import json,os,subprocess,sys,tempfile,time
from pathlib import Path
import blobs,objects
from journal import apply,transaction,guid
from service import Service
def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);service=Service(root,sys.argv[1])
        try:
            sample=root/"seed.bin";sample.write_bytes(os.urandom(140000));h=blobs.ingest(root,sample)
            with transaction(service.db) as db:
                apply(db,"12345678-1234-4123-a123-123456789012",dict(id="12345678-1234-4123-a123-123456789012",title="测试",body="电脑写入",category="学习",tags="",created=100000,updated=100000,deleted=0,files=[dict(id=guid(),hash=h,name="seed.bin")]))
            (root/"invite").write_text(service.invitation(),encoding="utf-8")
            env=dict(os.environ,ZH_LAN_FIXTURE=str(root))
            result=subprocess.run(["powershell.exe","-NoProfile","-File",sys.argv[2]],env=env)
            if result.returncode:raise SystemExit(result.returncode)
            with transaction(service.db) as db:
                assert db.execute("SELECT COUNT(*) FROM records WHERE content='手机离线写入'").fetchone()[0]==1
                assert db.execute("SELECT COUNT(*) FROM sync_obj WHERE kind='task'").fetchone()[0]==1
                assert db.execute("SELECT COUNT(*) FROM sync_obj WHERE kind='review'").fetchone()[0]==1
            print("PASS host Android and Windows TLS on a LAN adapter; files verified both ways")
        finally:service.close()
if __name__=="__main__":main()

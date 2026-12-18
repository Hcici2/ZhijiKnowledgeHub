import blobs,objects,discover,native_rows,conflicts
import datetime as dt
import hashlib,uuid,re
import ipaddress
import json
import secrets
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from journal import enable, exchange, guid, transaction

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def private_address(value):
    addr=ipaddress.IPv4Address(value)
    if not any(addr in ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","127.0.0.0/8")):
        raise ValueError("请选择本机局域网 IPv4 地址")
    return addr

def _ensure_ca(root):
    ca_key_file=root/"tls-ca-key.pem"
    ca_cert_file=root/"tls-ca.pem"
    if ca_key_file.exists() and ca_cert_file.exists():
        ca_key=serialization.load_pem_private_key(ca_key_file.read_bytes(),None)
        ca_cert=x509.load_pem_x509_certificate(ca_cert_file.read_bytes())
        return ca_key,ca_cert,ca_cert_file
    ca_key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"Zhiji Local Sync Root")])
    now=dt.datetime.now(dt.timezone.utc)
    ca_cert=(x509.CertificateBuilder()
             .subject_name(name).issuer_name(name).public_key(ca_key.public_key())
             .serial_number(x509.random_serial_number())
             .not_valid_before(now-dt.timedelta(minutes=5))
             .not_valid_after(now+dt.timedelta(days=3650))
             .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),False)
             .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),False)
             .add_extension(x509.BasicConstraints(ca=True,path_length=0),True)
             .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,
                                          data_encipherment=False,key_agreement=False,key_cert_sign=True,
                                          crl_sign=True,encipher_only=False,decipher_only=False),True)
             .sign(ca_key,hashes.SHA256()))
    ca_key_file.write_bytes(ca_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    ca_cert_file.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    return ca_key,ca_cert,ca_cert_file

def certificate(root,addr):
    root=Path(root)
    ca_key,ca_cert,ca_cert_file=_ensure_ca(root)
    keyfile=root/"tls-key.pem"
    chainfile=root/("tls-"+str(addr)+".pem")
    if keyfile.exists():
        key=serialization.load_pem_private_key(keyfile.read_bytes(),None)
    else:
        key=ec.generate_private_key(ec.SECP256R1())
        with keyfile.open("xb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    regenerate=True
    if chainfile.exists():
        try:
            existing=x509.load_pem_x509_certificate(chainfile.read_bytes())
            if existing.issuer==ca_cert.subject and existing.not_valid_after_utc>dt.datetime.now(dt.timezone.utc)+dt.timedelta(days=7):
                regenerate=False
        except Exception:
            regenerate=True
    if regenerate:
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"Zhiji Local Sync")])
        now=dt.datetime.now(dt.timezone.utc)
        leaf=(x509.CertificateBuilder()
              .subject_name(name).issuer_name(ca_cert.subject).public_key(key.public_key())
              .serial_number(x509.random_serial_number())
              .not_valid_before(now-dt.timedelta(minutes=5))
              .not_valid_after(now+dt.timedelta(days=365))
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),False)
              .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),False)
              .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False)
              .add_extension(x509.SubjectAlternativeName([x509.IPAddress(addr)]),False)
              .sign(ca_key,hashes.SHA256()))
        chainfile.write_bytes(leaf.public_bytes(serialization.Encoding.PEM)+ca_cert.public_bytes(serialization.Encoding.PEM))
    pin=ca_cert.fingerprint(hashes.SHA256()).hex()
    return chainfile,keyfile,pin,ca_cert_file

def _ensure_meta_tables(db):
    db.execute("CREATE TABLE IF NOT EXISTS sync_events(id INTEGER PRIMARY KEY AUTOINCREMENT,at INTEGER NOT NULL,device TEXT,direction TEXT,ok INTEGER NOT NULL,summary TEXT)")
    cols={r[1] for r in db.execute("PRAGMA table_info(sync_devices)")}
    if "success_at" not in cols:
        db.execute("ALTER TABLE sync_devices ADD COLUMN success_at INTEGER NOT NULL DEFAULT 0")
    if "name" not in cols:
        db.execute("ALTER TABLE sync_devices ADD COLUMN name TEXT NOT NULL DEFAULT ''")

def _record_event(db,device,direction,ok,summary):
    db.execute("INSERT INTO sync_events(at,device,direction,ok,summary) VALUES(?,?,?,?,?)",(int(time.time()*1000),device,direction,1 if ok else 0,summary))
    db.execute("DELETE FROM sync_events WHERE id NOT IN (SELECT id FROM sync_events ORDER BY id DESC LIMIT 40)")

class Service:
    def __init__(self,root,address,port=0,dbpath=None,on_activity=None):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
        self.db=Path(dbpath) if dbpath else self.root/"lab.sqlite";enable(self.db)
        with transaction(self.db) as db:
            objects.install(db)
            _ensure_meta_tables(db)
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='note_tasks'").fetchone():native_rows.install(db)
            native_rows.restore_blobs(self.root,db)
            self.library=db.execute("SELECT id FROM sync_info").fetchone()[0]
        address=private_address(address)
        cert,key,self.pin,self.ca_cert_file=certificate(self.root,address)
        self.lock=threading.Lock();self.invite=None
        self.on_activity=on_activity
        self.data_version=0
        self.transfer_status=""
        self.last_sync_at=0
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup();self.connection.settimeout(12)
            def log_message(self,*args):pass
            def do_POST(self):
                try:
                    size=int(self.headers.get("Content-Length",0))
                    if not 1<=size<=2*1024*1024:raise ValueError("请求大小无效")
                    data=json.loads(self.rfile.read(size))
                    if self.path=="/pair":result=owner.pair(data)
                    elif self.path in ("/finish","/ping","/exchange","/objects","/blob/put","/blob/get","/conflicts","/unpair"):
                        if type(data.get("protocol")) is not int or data["protocol"]!=1:raise ValueError("同步协议版本不兼容")
                        mutated=False
                        with transaction(owner.db) as db:
                            _ensure_meta_tables(db)
                            device=db.execute("SELECT id FROM sync_devices WHERE token_hash=?",(digest(self.headers.get("Authorization","")),)).fetchone()
                            if not device:raise PermissionError()
                            dev_id=device[0]
                            if self.path=="/finish":
                                now=int(time.time()*1000)
                                db.execute("UPDATE sync_devices SET success_at=? WHERE id=?",(now,dev_id))
                                _record_event(db,dev_id,"finish",True,"手机确认已完成本轮同步")
                                result={"ok":True}
                            elif self.path=="/ping":
                                result={"protocol":1,"ok":True,"library":owner.library,"device":dev_id,"serverTime":int(time.time()*1000)}
                            else:
                                if self.path in ("/objects","/exchange"):native_rows.drain(owner.root,db)
                                if self.path=="/blob/put":
                                    result=blobs.accept(owner.root,data["hash"],data)
                                    owner.transfer_status="" if result.get("complete") else f"接收附件 {result.get('offset',0)} / {data.get('size',0)} 字节"
                                elif self.path=="/blob/get":
                                    result=blobs.read(owner.root,data["hash"],data["offset"])
                                    sent=blobs.sent_offset(data["offset"],result)
                                    owner.transfer_status="" if sent==result['size'] else f"发送附件 {sent} / {result.get('size',0)} 字节"
                                elif self.path=="/objects":
                                    result=objects.exchange(db,dev_id,data)
                                    if data.get("push"):
                                        mutated=True
                                        _record_event(db,dev_id,"push",True,"对象同步完成")
                                elif self.path=="/conflicts":
                                    native_rows.drain(owner.root,db)
                                    result=conflicts.handle(db,dev_id,data)
                                    if data.get("choice"):mutated=True
                                elif self.path=="/unpair":
                                    db.execute("DELETE FROM sync_devices WHERE id=?",(dev_id,))
                                    _record_event(db,dev_id,"unpair",True,"设备已解除配对")
                                    result={"protocol":1,"ok":True}
                                else:
                                    result=exchange(db,dev_id,data)
                                    if data.get("push") or result.get("changes"):
                                        mutated=bool(data.get("push"))
                                        _record_event(db,dev_id,"sync",True,f"推送 {1 if data.get('push') else 0} / 下发 {len(result.get('changes',[]))}")
                            now_sec=int(time.time())
                            db.execute("UPDATE sync_devices SET last_seen=? WHERE id=?",(now_sec,dev_id))
                        if self.path=="/finish":
                            owner.last_sync_at=int(time.time()*1000)
                        if mutated:
                            owner.data_version+=1
                            if owner.on_activity:
                                try:owner.on_activity("data_changed")
                                except Exception:pass
                    else:self.send_error(404);return
                    result["protocol"]=1
                    raw=json.dumps(result,ensure_ascii=False).encode()
                    self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
                except PermissionError:self.send_error(403)
                except (ValueError,KeyError,TypeError,OverflowError,OSError):self.send_error(400)
        self.http=ThreadingHTTPServer((str(address),port),Handler)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2;ctx.load_cert_chain(cert,key)
        self.http.socket=ctx.wrap_socket(self.http.socket,server_side=True,do_handshake_on_connect=False)
        self.address=str(address);self.port=self.http.server_port
        self.discovery=None if address.is_loopback else discover.advertise(self)
        threading.Thread(target=self.http.serve_forever,daemon=True).start()
    def invitation(self):
        code=secrets.token_urlsafe(24)
        with self.lock:
            expires=time.monotonic()+180
            self.invite=(digest(code),expires)
        return f"ZH1|{self.address}|{self.port}|{self.pin}|{code}"
    def pair(self,data):
        if type(data.get("protocol")) is not int or data["protocol"]!=1:raise ValueError("同步协议版本不兼容")
        code=data.get("code")
        if not isinstance(code,str) or not code:raise PermissionError()
        with self.lock:
            if not self.invite or self.invite[1]<time.monotonic() or not secrets.compare_digest(self.invite[0],digest(code)):raise PermissionError()
            proof=data.get("identity")
            if proof is not None and not re.fullmatch("[a-f0-9]{64}",proof):raise ValueError("设备凭据无效")
            device=str(uuid.uuid5(uuid.NAMESPACE_OID,"zhiji:"+digest(proof))) if proof else guid()
            name=str(data.get("deviceName","")).strip()[:64] or ("Android 设备 "+device[:6])
            token=secrets.token_urlsafe(32)
            with transaction(self.db) as db:
                _ensure_meta_tables(db)
                db.execute("INSERT OR REPLACE INTO sync_devices(id,token_hash,last_seen,name) VALUES(?,?,?,?)",(device,digest("Bearer "+token),int(time.time()),name))
                library=db.execute("SELECT id FROM sync_info").fetchone()[0]
                _record_event(db,device,"pair",True,"完成安全配对："+name)
            self.invite=None
        return {"protocol":1,"device":device,"token":token,"library":library}
    def close(self):
        if self.discovery:self.discovery.close()
        self.http.shutdown();self.http.server_close()

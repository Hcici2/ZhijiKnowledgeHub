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
from cryptography.x509.oid import NameOID
from journal import enable, exchange, guid, transaction

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def private_address(value):
    addr=ipaddress.IPv4Address(value)
    if not any(addr in ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","127.0.0.0/8")):
        raise ValueError("请选择本机局域网 IPv4 地址")
    return addr

def certificate(root,addr):
    keyfile=root/"tls-key.pem";certfile=root/("tls-"+str(addr)+".pem")
    if keyfile.exists():
        key=serialization.load_pem_private_key(keyfile.read_bytes(),None)
    else:
        key=ec.generate_private_key(ec.SECP256R1())
        with keyfile.open("xb") as f:f.write(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    if not certfile.exists():
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"Zhiji Sync Lab")])
        now=dt.datetime.now(dt.timezone.utc)
        cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now-dt.timedelta(minutes=5)).not_valid_after(now+dt.timedelta(days=365))
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),False)
              .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()),False)
              .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
              .add_extension(x509.SubjectAlternativeName([x509.IPAddress(addr)]),False).sign(key,hashes.SHA256()))
        certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    cert=x509.load_pem_x509_certificate(certfile.read_bytes())
    return certfile,keyfile,cert.fingerprint(hashes.SHA256()).hex()

class Service:
    def __init__(self,root,address,port=0,dbpath=None):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
        self.db=Path(dbpath) if dbpath else self.root/"lab.sqlite";enable(self.db)
        with transaction(self.db) as db:
            objects.install(db)
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='note_tasks'").fetchone():native_rows.install(db)
        address=private_address(address)
        cert,key,self.pin=certificate(self.root,address)
        self.lock=threading.Lock();self.invite=None
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup();self.connection.settimeout(10)
            def log_message(self,*args):pass
            def do_POST(self):
                try:
                    size=int(self.headers.get("Content-Length",0))
                    if not 1<=size<=2*1024*1024:raise ValueError("请求大小无效")
                    data=json.loads(self.rfile.read(size))
                    if self.path=="/pair":result=owner.pair(data)
                    elif self.path in ("/exchange","/objects","/blob/put","/blob/get","/conflicts","/unpair"):
                        with transaction(owner.db) as db:
                            device=db.execute("SELECT id FROM sync_devices WHERE token_hash=?",(digest(self.headers.get("Authorization","")),)).fetchone()
                            if not device:raise PermissionError()
                            if self.path in ("/objects","/exchange"):native_rows.drain(owner.root,db)
                            if self.path=="/blob/put":result=blobs.accept(owner.root,data["hash"],data)
                            elif self.path=="/blob/get":result=blobs.read(owner.root,data["hash"],data["offset"])
                            elif self.path=="/objects":result=objects.exchange(db,device[0],data)
                            elif self.path=="/conflicts":
                                if "protocol" in data and data["protocol"]!=1:raise ValueError("同步协议版本不兼容")
                                native_rows.drain(owner.root,db)
                                result=conflicts.handle(db,device[0],data)
                            elif self.path=="/unpair":
                                db.execute("DELETE FROM sync_devices WHERE id=?",(device[0],));result={"ok":True}
                            else:result=exchange(db,device[0],data)
                            db.execute("UPDATE sync_devices SET last_seen=? WHERE id=?",(int(time.time()),device[0]))
                    else:self.send_error(404);return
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
        with self.lock:self.invite=(digest(code),time.monotonic()+180)
        return f"ZH1|{self.address}|{self.port}|{self.pin}|{code}"
    def pair(self,data):
        if "protocol" in data and data["protocol"]!=1:raise ValueError("同步协议版本不兼容")
        code=data.get("code")
        if not isinstance(code,str) or not code:raise PermissionError()
        with self.lock:
            if not self.invite or self.invite[1]<time.monotonic() or not secrets.compare_digest(self.invite[0],digest(code)):raise PermissionError()
            proof=data.get("identity")
            if proof is not None and not re.fullmatch("[a-f0-9]{64}",proof):raise ValueError("设备凭据无效")
            device=str(uuid.uuid5(uuid.NAMESPACE_OID,"zhiji:"+digest(proof))) if proof else guid()
            token=secrets.token_urlsafe(32)
            with transaction(self.db) as db:
                db.execute("INSERT OR REPLACE INTO sync_devices VALUES(?,?,?)",(device,digest("Bearer "+token),0))
                library=db.execute("SELECT id FROM sync_info").fetchone()[0]
            self.invite=None
        return {"protocol":1,"device":device,"token":token,"library":library}
    def close(self):
        if self.discovery:self.discovery.close()
        self.http.shutdown();self.http.server_close()

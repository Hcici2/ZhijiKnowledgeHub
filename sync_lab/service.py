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
from contextlib import contextmanager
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

def _dpapi(data, *, protect):
    """Wrap a TLS-only password using the current Windows account, never machine scope."""
    import ctypes as c
    from ctypes import wintypes
    class Blob(c.Structure):
        _fields_=[("size",wintypes.DWORD),("data",c.c_void_p)]
    crypt=c.WinDLL("crypt32",use_last_error=True)
    call=crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    call.argtypes=[c.POINTER(Blob),c.c_void_p,c.c_void_p,c.c_void_p,c.c_void_p,wintypes.DWORD,c.POINTER(Blob)]
    call.restype=wintypes.BOOL
    buffer=c.create_string_buffer(data)
    src=Blob(len(data),c.addressof(buffer))
    dst=Blob()
    if not call(c.byref(src),None,None,None,None,1,c.byref(dst)):
        raise ValueError("当前 Windows 账户无法使用同步身份，请保留资料并在原账户重试")
    try:
        return c.string_at(dst.data,dst.size)
    finally:
        c.memset(dst.data,0,dst.size)
        c.windll.kernel32.LocalFree(c.c_void_p(dst.data))


def _transport_password(root):
    import os
    if os.name!="nt":return None
    path=root/"tls-transport.dpapi"
    if path.exists():
        pw=_dpapi(path.read_bytes(),protect=False)
        if len(pw)!=64:raise ValueError("同步身份保护信息不完整")
        return pw
    for name in ("tls-key.pem","tls-ca-key.pem"):
        pem=root/name
        if pem.exists():
            with pem.open("rb") as f:
                if f.readline().strip()!=b"-----BEGIN PRIVATE KEY-----":
                    raise ValueError("同步身份缺少保护信息，禁止重新生成")
    pw=secrets.token_hex(32).encode("ascii")
    wrapped=_dpapi(pw,protect=True)
    if _dpapi(wrapped,protect=False)!=pw:raise ValueError("无法验证同步身份保护")
    with path.open("xb") as out:
        out.write(wrapped)
    return pw


def _transport_key(path,password,expected=None):
    # Existing PKCS8 files are converted only after a round-trip and identity check.
    if path.exists():
        pem=path.read_bytes()
        encrypted=pem.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----")
        key=serialization.load_pem_private_key(pem,password if encrypted else None)
        if expected is not None and key.public_key()!=expected:
            raise ValueError("同步证书与本机身份不匹配")
        if encrypted or not password:return key
    else:
        key=ec.generate_private_key(ec.SECP256R1())
    protection=serialization.BestAvailableEncryption(password) if password else serialization.NoEncryption()
    encoded=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,protection)
    tmp=path.with_suffix("."+guid()+".tmp")
    try:
        with tmp.open("xb") as out:
            out.write(encoded)
        checked=serialization.load_pem_private_key(tmp.read_bytes(),password)
        if checked.public_key()!=key.public_key():raise ValueError("同步身份保存校验失败")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return key


def _ensure_ca(root,password):
    ca_key_file=root/"tls-ca-key.pem"
    ca_cert_file=root/"tls-ca.pem"
    if ca_key_file.exists()!=ca_cert_file.exists():
        raise ValueError("同步身份文件不完整，已停止以避免替换原配对")
    if ca_cert_file.exists():
        ca_cert=x509.load_pem_x509_certificate(ca_cert_file.read_bytes())
        if ca_cert.not_valid_after_utc<=dt.datetime.now(dt.timezone.utc):
            raise ValueError("同步证书已过期，需确认更换身份后重新配对")
        ca_key=_transport_key(ca_key_file,password,ca_cert.public_key())
        return ca_key,ca_cert,ca_cert_file
    ca_key=_transport_key(ca_key_file,password)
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
    ca_cert_file.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    return ca_key,ca_cert,ca_cert_file

def certificate(root,addr):
    root=Path(root)
    password=_transport_password(root)
    ca_key,ca_cert,ca_cert_file=_ensure_ca(root,password)
    keyfile=root/"tls-key.pem"
    chainfile=root/("tls-"+str(addr)+".pem")
    key=_transport_key(keyfile,password)
    regenerate=True
    if chainfile.exists():
        try:
            existing=x509.load_pem_x509_certificate(chainfile.read_bytes())
            existing.verify_directly_issued_by(ca_cert)
            names=existing.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            if existing.public_key()==key.public_key() and addr in names.get_values_for_type(x509.IPAddress) and existing.not_valid_after_utc>dt.datetime.now(dt.timezone.utc)+dt.timedelta(days=7):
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
    return chainfile,keyfile,pin,ca_cert_file,password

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

class LibraryMismatch(Exception):
    """A valid invitation was presented for a different library."""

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
        cert,key,self.pin,self.ca_cert_file,password=certificate(self.root,address)
        self.lock=threading.Lock();self.invite=None
        self._pending = {}  # Bound to this listener, digest only, no access until confirmation.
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
                    if self.path in ("/pair", "/pair/checked"):
                        result=owner.pair(data, checked=self.path=="/pair/checked")
                    elif self.path in ("/finish","/ping","/exchange","/objects","/blob/put","/blob/get","/conflicts","/unpair"):
                        if type(data.get("protocol")) is not int or data["protocol"]!=1:raise ValueError("同步协议版本不兼容")
                        mutated=False
                        with owner.authorized(self.headers.get("Authorization",""), self.path) as (db,dev_id):
                            if dev_id is None:  # Cancel an unconfirmed offer, not an older active grant.
                                result={"ok":True}
                            elif self.path=="/finish":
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
                except LibraryMismatch:self.send_error(409)
                except PermissionError:self.send_error(403)
                except (ValueError,KeyError,TypeError,OverflowError,OSError):self.send_error(400)
        self.http=ThreadingHTTPServer((str(address),port),Handler)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2;ctx.load_cert_chain(cert,key,password=password)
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
    def _expire_pending(self):
        now = time.monotonic()
        self._pending = {key: grant for key, grant in self._pending.items() if grant[0] > now}

    @contextmanager
    def authorized(self, authorization, route):
        # Older phones validate the library only after /pair. A one-use offer is
        # confirmed by their first successful authenticated request, never by /pair.
        key = digest(authorization)
        with self.lock:
            self._expire_pending()
            offer = self._pending.get(key)
            with transaction(self.db) as db:
                if offer is None:
                    row = db.execute("SELECT id FROM sync_devices WHERE token_hash=?", (key,)).fetchone()
                    if not row:
                        raise PermissionError()
                    device = row[0]
                elif route == "/unpair":
                    device = None
                else:
                    _, device, name, prior = offer
                    current = db.execute("SELECT token_hash FROM sync_devices WHERE id=?", (device,)).fetchone()
                    # Revocation or replacement since issuing the offer takes precedence.
                    if (tuple(current) if current else None) != prior:
                        raise PermissionError()
                    db.execute("""INSERT INTO sync_devices(id,token_hash,last_seen,name) VALUES(?,?,?,?)
                               ON CONFLICT(id) DO UPDATE SET token_hash=excluded.token_hash,
                               last_seen=excluded.last_seen, name=excluded.name""",
                               (device, key, int(time.time()), name))
                    _record_event(db, device, "pair", True, "完成安全配对："+name)
                yield db,device
            # A malformed request rolls back both activation and business writes.
            self._pending.pop(key,None)

    def pair(self,data,*,checked=False):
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
                library=db.execute("SELECT id FROM sync_info").fetchone()[0]
                if checked:
                    if not isinstance(data.get("library"),str) or not data["library"]:
                        raise ValueError("缺少已绑定资料库")
                    if data["library"] != library:
                        raise LibraryMismatch()
                prior=db.execute("SELECT token_hash FROM sync_devices WHERE id=?", (device,)).fetchone()
            self._expire_pending()
            self._pending = {k:v for k,v in self._pending.items() if v[1]!=device}
            if len(self._pending) >= 32:
                raise ValueError("等待确认的配对过多，请稍后重试")
            self._pending[digest("Bearer "+token)] = (
                time.monotonic()+180, device, name, tuple(prior) if prior else None)
            self.invite=None
        return {"protocol":1,"device":device,"token":token,"library":library}
    def close(self):
        if self.discovery:self.discovery.close()
        self.http.shutdown();self.http.server_close()

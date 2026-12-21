"""Controlled local account server. No registration, no access to desktop libraries."""
import hashlib, hmac, json, os, secrets, sqlite3, ssl, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'sync_lab'))
import journal
from service import certificate, private_address, _dpapi

def derive(password,salt):
    return hashlib.scrypt(password.encode(),salt=salt,n=32768,r=8,p=1,maxmem=67108864)
def digest(token):
    return hashlib.sha256(token.encode()).digest()

class Accounts:
    def __init__(self,root):
        self.root=root
        self.db=root/'accounts.sqlite'
        self.signal=threading.Condition()
        self.limit=threading.BoundedSemaphore(2)
        with journal.transaction(self.db) as db:
            db.execute('CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, uid TEXT UNIQUE, salt BLOB, hash BLOB)')
            db.execute('CREATE TABLE IF NOT EXISTS sessions(key BLOB PRIMARY KEY, uid TEXT, expires INTEGER)')
    def add(self,name,password):
        if len(password)<12:raise ValueError()
        uid=str(uuid.uuid4())
        salt=os.urandom(16)
        with journal.transaction(self.db) as db:
            db.execute('INSERT INTO users VALUES(?,?,?,?)',(name,uid,salt,derive(password,salt)))
            journal.enable(self.root/(uid+'.sqlite'))
    def login(self,name,password):
        with journal.transaction(self.db) as db:
            row=db.execute('SELECT * FROM users WHERE name=?',(name,)).fetchone()
        with self.limit:
            test=derive(password,row['salt'] if row else bytes(16))
        if not row or not hmac.compare_digest(test,row['hash']):raise PermissionError()
        token=secrets.token_urlsafe(32)
        with journal.transaction(self.db) as db:
            db.execute('DELETE FROM sessions WHERE expires<=?',(time.time(),))
            db.execute('INSERT INTO sessions VALUES(?,?,?)',(digest(token),row['uid'],time.time()+30*86400))
        return dict(uid=row['uid'],token=token,name=name)
    def owner(self,token):
        with journal.transaction(self.db) as db:
            row=db.execute('SELECT uid FROM sessions WHERE key=? AND expires>?',(digest(token),time.time())).fetchone()
        if not row:raise PermissionError()
        return row[0]
    def handle(self,path,token,r):
        if type(r.get('protocol')) is not int or r['protocol']!=1:raise ValueError()
        if path=='/login':return self.login(r['name'],r['password'])
        uid=self.owner(token)
        if path=='/logout':
            with journal.transaction(self.db) as db:db.execute('DELETE FROM sessions WHERE key=?',(digest(token),))
            return {}
        dbpath=self.root/(uid+'.sqlite')
        if not dbpath.is_file():raise ValueError()
        cp=r['checkpoint']
        if type(cp)!=int or cp<0:raise ValueError()
        if path=='/wait':
            end=time.monotonic()+8
            with self.signal:
                while True:
                    with journal.transaction(dbpath) as db:
                        high=db.execute('SELECT coalesce(max(seq),0) FROM sync_changes').fetchone()[0]
                    left=end-time.monotonic()
                    if high!=cp or left<=0:break
                    self.signal.wait(left)
            self.owner(token)
            return {'changed':high!=cp}
        if path!='/exchange':raise ValueError()
        push=r.get('push')
        if push:
            d=push['doc']
            if type(push['base'])!=int or push['base']<0 or d.get('files') or len(d['body'])>10000 or len(d['title'])>200:raise ValueError()
            if not d['body'].strip():raise ValueError()
        with journal.transaction(dbpath) as db:
            # Same account can retry an immutable operation after renewing its session.
            result=journal.exchange(db,uid,r)
        if push:
            with self.signal:self.signal.notify_all()
        return result

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if self.path!='/healthz':
            self.send_error(404)
            return
        try:
            with sqlite3.connect(self.server.accounts.db.as_uri()+'?mode=ro',uri=True,timeout=2) as db:
                db.execute('SELECT uid FROM users LIMIT 1').fetchone()
            self.send_response(204)
        except Exception:self.send_response(503)
        self.send_header('Cache-Control','no-store')
        self.end_headers()

    def do_POST(self):
        try:
            if hasattr(self.server.accounts,'allow') and not self.server.accounts.allow(self.client_address[0],self.path=='/login'):
                raise ValueError()
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=1048576:raise ValueError()
            req=json.loads(self.rfile.read(n))
            token=self.headers.get('Authorization','').removeprefix('Bearer ')
            result=self.server.accounts.handle(self.path,token,req)
            result.update(protocol=1)
        except PermissionError:result={'protocol':1,'error':'auth'}
        except Exception:result={'protocol':1,'error':'invalid'}
        data=json.dumps(result,ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

class Server(ThreadingHTTPServer):
    def handle_error(self,request,client_address):
        print('TLS request interrupted',file=sys.stderr)
    def get_request(self):
        conn,peer=super().get_request()
        conn.settimeout(14)
        return self.context.wrap_socket(conn,server_side=True,do_handshake_on_connect=False),peer

if __name__=='__main__':
    root=Path(sys.argv[1]).resolve()
    root.mkdir(exist_ok=True)
    if sys.argv[2]=='init':
        host=private_address(sys.argv[3])
        if (root/'accounts.sqlite').exists():raise SystemExit('Already initialized')
        accounts=Accounts(root)
        credentials={name:secrets.token_urlsafe(14) for name in ['demo-a','demo-b']}
        for name,pw in credentials.items():accounts.add(name,pw)
        (root/'qa.dpapi').write_bytes(_dpapi(json.dumps(credentials).encode(),protect=True))
        _,_,pin,ca,_=certificate(root,host)
        (root/'endpoint.json').write_text(json.dumps(dict(host=str(host),port=38468,pin=pin,ca=ca.read_text())))
    elif sys.argv[2]=='show':
        import tkinter as tk
        ui=tk.Tk();ui.title('知己 · 本机合成测试专用')
        for i,(name,secret) in enumerate(json.loads(_dpapi((root/'qa.dpapi').read_bytes(),protect=False)).items()):
            tk.Label(ui,text=name).grid(row=i,column=0,padx=14)
            field=tk.Entry(ui,width=32);field.insert(0,secret);field.configure(state='readonly')
            field.grid(row=i,column=1,pady=16,padx=14)
        ui.after(120000,ui.destroy);ui.mainloop()
    else:
        cfg=json.loads((root/'endpoint.json').read_text())
        chain,key,pin,ca,password=certificate(root,private_address(cfg['host']))
        if pin!=cfg['pin'] or not (root/'accounts.sqlite').exists():raise SystemExit('Profile mismatch')
        srv=Server((cfg['host'],cfg['port']),Handler)
        srv.accounts=Accounts(root)
        srv.context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv.context.load_cert_chain(chain,key,password=password)
        print('Zhiji account lab ready',flush=True)
        srv.serve_forever()

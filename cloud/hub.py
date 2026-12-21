"""Independent private-LAN account service. Uses new empty libraries, never a desktop DB."""
import collections, json, secrets, ssl, sys, threading, time, uuid
from pathlib import Path
from server import Accounts, Server, Handler, digest, certificate, private_address, _dpapi
import blobs, conflicts, journal, objects

class Hub(Accounts):
    def __init__(self,root):
        super().__init__(root)
        self.rates={}
        with journal.transaction(self.db) as db:
            db.execute("CREATE TABLE IF NOT EXISTS clients(key BLOB PRIMARY KEY REFERENCES sessions(key) ON DELETE CASCADE,device TEXT,label TEXT,created INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS installs(uid TEXT, proof BLOB, device TEXT UNIQUE, PRIMARY KEY(uid,proof))")

    def allow(self,peer,login):
        with self.signal:
            now=time.monotonic()
            k=(peer,login)
            q=self.rates.setdefault(k,collections.deque())
            while q and q[0]<now-60:q.popleft()
            if len(self.rates)>2048:
                self.rates={k:v for k,v in self.rates.items() if v and v[-1]>=now-60}
                if len(self.rates)>2048:return False
                self.rates[k]=q
            if len(q)>=(12 if login else 6000):return False
            q.append(now)
            return True

    def add(self,name,password):
        super().add(name,password)
        with journal.transaction(self.db) as db:
            uid=db.execute('SELECT uid FROM users WHERE name=?',(name,)).fetchone()[0]
        root=self.root/uid
        root.mkdir()
        (self.root/(uid+'.sqlite')).rename(root/'library.sqlite')
        with journal.transaction(root/'library.sqlite') as db:
            objects.install(db)
            db.execute("ALTER TABLE sync_changes ADD extra TEXT DEFAULT '{}'")
            db.execute("CREATE TABLE hub_version(v INTEGER)")
            db.execute("INSERT INTO hub_version VALUES(1)")

    def identity(self,token):
        now=int(time.time())
        with journal.transaction(self.db) as db:
            row=db.execute('SELECT uid,device,expires,created FROM sessions JOIN clients USING(key) WHERE key=? AND expires>?',(digest(token),now)).fetchone()
            if not row or row['created']+90*86400<=now:raise PermissionError()
            if row['expires']<now+7*86400:
                db.execute('UPDATE sessions SET expires=? WHERE key=?',(min(now+30*86400,row['created']+90*86400),digest(token)))
            return row['uid'],row['device']

    def handle(self,path,token,r):
        reply=self.dispatch(path,token,r)
        if path not in ('/login','/logout','/revoke','/wait'):
            self.identity(token)
        return reply

    def dispatch(self,path,token,r):
        if type(r.get('protocol'))!=int or r['protocol']!=1:raise ValueError()
        if path=='/login':
            label=r['platform']
            if label not in ('Windows','Android'):raise ValueError()
            proof=r.get('installation')
            if proof is not None and (not isinstance(proof,str) or len(proof)!=64 or any(c not in '0123456789abcdef' for c in proof)):
                raise ValueError()
            result=self.login(r['name'],r['password'])
            device=journal.guid()
            with journal.transaction(self.db) as db:
                if proof:
                    pair=(result['uid'],digest(proof))
                    db.execute('INSERT OR IGNORE INTO installs VALUES(?,?,?)',(*pair,device))
                    device=db.execute('SELECT device FROM installs WHERE uid=? AND proof=?',pair).fetchone()[0]
                    db.execute('DELETE FROM sessions WHERE uid=? AND key IN (SELECT key FROM clients WHERE device=?)',(result['uid'],device))
                db.execute('INSERT INTO clients VALUES(?,?,?,?)',(digest(result['token']),device,label,int(time.time())))
            return dict(result,device=device)
        uid,device=self.identity(token)
        if path in ('/devices','/revoke','/logout'):
            with journal.transaction(self.db) as db:
                if path!='/devices':
                    target=device if path=='/logout' else r['device']
                    db.execute('DELETE FROM sessions WHERE uid=? AND key IN (SELECT key FROM clients WHERE device=?)',(uid,target))
                return dict(items=[dict(row) for row in db.execute('SELECT label,device,created FROM clients JOIN sessions USING(key) WHERE uid=? AND expires>? ORDER BY created DESC',(uid,time.time()))])
        root=self.root/uid
        file=root/'library.sqlite'
        if not file.is_file():raise ValueError()
        if path=='/wait':
            until=time.monotonic()+(4 if r.get("desktopWait") else 12)
            with self.signal:
                while True:
                    with journal.transaction(file) as db:
                        high=db.execute("SELECT coalesce(max(seq),0) FROM sync_changes").fetchone()[0]
                        obj=db.execute("SELECT coalesce(max(seq),0) FROM sync_obj").fetchone()[0]
                    left=until-time.monotonic()
                    changed=(high,obj)!=(r['checkpoint'],r['objects'])
                    if changed or left<=0:break
                    self.signal.wait(left)
            self.identity(token)
            return dict(changed=changed)
        if path=='/blob/put':return blobs.accept(root,r['hash'],r)
        if path=='/blob/get':return blobs.read(root,r['hash'],r['offset'])
        with journal.transaction(file) as db:
            if db.execute('SELECT v FROM hub_version').fetchone()[0]!=1:raise ValueError()
            if path=='/exchange':
                push=r.get('push')
                if push:
                    if type(push['base'])!=int or push['base']<0:raise ValueError()
                    d=push['doc']
                    if len(d['body'])>10000 or len(d['title'])>200:raise ValueError()
                result=journal.exchange(db,device,r)
                if push and not result['receipt']['conflict']:
                    extra=json.dumps({k:d[k] for k in ('pinned','noteDate','sourceType','summary') if k in d},ensure_ascii=False)
                    db.execute('UPDATE sync_changes SET extra=? WHERE seq=?',(extra,result['receipt']['seq']))
                for item in result['changes']:
                    item['doc'].update(json.loads(db.execute('SELECT extra FROM sync_changes WHERE seq=?',(item['seq'],)).fetchone()[0]))
            elif path=='/objects':
                push=r.get('push')
                if push and (type(push['base'])!=int or push['base']<0):raise ValueError()
                if push and push['doc']['kind'] in ('active','run'):
                    ids=set()
                    for interval in push['doc'].get('intervals',[]):
                        key=interval.get('id')
                        if not key or key in ids:raise ValueError()
                        ids.add(key)
                if (r.get('push') or {}).get('doc',{}).get('kind')=='file':
                    files=r['push']['doc']['document']['files']
                    if len(files)!=1 or str(uuid.UUID(files[0]['id']))!=r['push']['doc']['id']:raise ValueError()
                    if not files[0]['name'] or len(files[0]['name'])>255 or any(c in files[0]['name'] for c in ('/','\\',':','\x00')):raise ValueError()
                for f in ((r.get('push') or {}).get('doc',{}).get('document') or {}).get('files',[]):
                    if not blobs.complete(root,f['hash']):raise ValueError()
                result=objects.exchange(db,device,r)
            elif path=='/conflicts':
                item=conflicts.lookup(db,device,r['id'],admin=True) if r.get('id') else None
                extra=None
                if item and item['kind']=='note':
                    current=db.execute('SELECT extra FROM sync_changes WHERE seq=?',(item['version'],)).fetchone()
                    extra=json.loads(current[0]) if current else {}
                    if r.get('choice')=='incoming':
                        extra.update({k:item['incoming'][k] for k in ('pinned','noteDate','sourceType','summary') if k in item['incoming']})
                    if r.get('choice')=='merge' and len(r.get('text',''))>10000:raise ValueError()
                result=conflicts.handle(db,device,r,admin=True)
                if extra is not None:
                    if r.get('choice'):
                        db.execute('UPDATE sync_changes SET extra=? WHERE seq=(SELECT max(seq) FROM sync_changes WHERE uid=?)',
                                   (json.dumps(extra),item['incoming']['id']))
                    elif result['current']:result['current'].update(extra)
            else:raise ValueError()
        if r.get('push') or r.get('choice'):
            with self.signal:self.signal.notify_all()
        return result

def start(root,action,address=None):
    if action=='init':
        host=private_address(address)
        root.mkdir(exist_ok=False)
        hub=Hub(root)
        credentials={n:secrets.token_urlsafe(15) for n in ('demo-a','demo-b')}
        for n,p in credentials.items():hub.add(n,p)
        (root/'qa.dpapi').write_bytes(_dpapi(json.dumps(credentials).encode(),protect=True))
        _,_,pin,ca,_=certificate(root,host)
        (root/'endpoint.json').write_text(json.dumps(dict(host=str(host),port=38469,pin=pin,ca=ca.read_text())))
        return
    if action!='serve':raise ValueError()
    cfg=json.loads((root/'endpoint.json').read_text())
    chain,key,pin,_,password=certificate(root,private_address(cfg['host']))
    if pin!=cfg['pin'] or not (root/'accounts.sqlite').is_file():raise ValueError()
    srv=Server((cfg['host'],cfg['port']),Handler)
    srv.accounts=Hub(root)
    srv.context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv.context.load_cert_chain(chain,key,password=password)
    print('CORE-003 private service ready',flush=True)
    srv.serve_forever()

if __name__=='__main__':start(Path(sys.argv[1]).resolve(),*sys.argv[2:])

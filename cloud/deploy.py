"""Private staging lifecycle. Snapshots contain password verifiers; protect as private data."""
import argparse, hashlib, json, os, sqlite3, uuid, sys
from contextlib import closing, contextmanager
from pathlib import Path
from archive import copy, checksum
from hub import Hub, start, certificate, private_address, journal

@contextmanager
def lease(root):
    with closing(sqlite3.connect(root/'deployment.lock',timeout=0)) as lock:
        lock.execute('BEGIN EXCLUSIVE')
        yield

def users(db):
    if db.execute('pragma integrity_check').fetchone()[0]!='ok':raise ValueError('catalog integrity')
    rows=db.execute('SELECT name,uid,salt,hash FROM users ORDER BY uid').fetchall()
    if any(str(uuid.UUID(u))!=u or len(s)!=16 or len(h)!=64 for _,u,s,h in rows):raise ValueError('catalog malformed')
    return rows

def checked(source,dest):
    source=Path(source).resolve(strict=True)
    dest=Path(dest).resolve()
    if dest.exists() or dest.is_relative_to(source):raise FileExistsError('new independent destination required')
    stage=dest.with_name(dest.name+'.partial')
    stage.mkdir(mode=0o700)
    return source,stage,dest

def backup(source,dest):
    source,tmp,dest=checked(source,dest)
    manifest={'schema':1,'profiles':{}}
    with lease(source),closing(sqlite3.connect((source/'accounts.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
        # Recreate the catalog rather than copying deleted sessions or SQLite free pages.
        rows=users(db)
        catalog=Hub(tmp)
        with journal.transaction(catalog.db) as target:
            target.executemany('INSERT INTO users VALUES(?,?,?,?)',rows)
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='installs'").fetchone():
                target.executemany('INSERT INTO installs VALUES(?,?,?)',db.execute('SELECT uid,proof,device FROM installs'))
        for _,uid,_,_ in rows:
            if (source/uid).resolve()!=source/uid:raise ValueError('redirect')
            copy(source/uid,tmp/uid)
            manifest['profiles'][uid]=checksum(tmp/uid/'manifest.json')
    manifest['catalog']=checksum(tmp/'accounts.sqlite')
    (tmp/'snapshot.json').write_text(json.dumps(manifest))
    tmp.rename(dest)
    return len(rows)

def configure(root,host,port):
    host=private_address(host)
    if not 1024<=port<=65535:raise ValueError('port')
    _,_,pin,ca,_=certificate(root,host)
    temp=root/'endpoint.new'
    temp.write_text(json.dumps(dict(host=str(host),port=port,pin=pin,ca=ca.read_text())))
    os.replace(temp,root/'endpoint.json')

def restore(source,dest,host,port):
    source,tmp,dest=checked(source,dest)
    manifest=json.loads((source/'snapshot.json').read_text())
    dbfile=source/'accounts.sqlite'
    if manifest['schema']!=1 or manifest['catalog']!=checksum(dbfile):raise ValueError('catalog checksum')
    with closing(sqlite3.connect(dbfile.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        rows=users(db)
        if set(manifest['profiles'])!={r[1] for r in rows}:raise ValueError('profiles')
        hub=Hub(tmp)
        with journal.transaction(hub.db) as target:
            target.executemany('INSERT INTO users VALUES(?,?,?,?)',rows)
            target.executemany('INSERT INTO installs VALUES(?,?,?)',db.execute('SELECT uid,proof,device FROM installs'))
        for _,uid,_,_ in rows:
            if (source/uid).resolve()!=source/uid or checksum(source/uid/'manifest.json')!=manifest['profiles'][uid]:raise ValueError('manifest')
            copy(source/uid,tmp/uid,True)
            with journal.transaction(tmp/uid/'library.sqlite') as tenant:
                if tenant.execute('SELECT v FROM hub_version').fetchone()[0]!=1:raise ValueError('schema')
    configure(tmp,host,port)
    tmp.rename(dest)
    return len(rows)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['backup','restore','serve','configure','supervise'])
    parser.add_argument('root',type=Path)
    parser.add_argument('dest',type=Path,nargs='?')
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=38469)
    a=parser.parse_args()
    root=a.root.resolve(strict=True)
    if a.action=='supervise':
        import subprocess,time
        with closing(sqlite3.connect(root/'supervisor.lock',timeout=0)) as guard:
            guard.execute('BEGIN EXCLUSIVE')
            delay=1
            while True:
                before=time.monotonic()
                proc=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'serve',str(root)])
                try:
                    if proc.wait()==0:return
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait(timeout=10)
                if time.monotonic()-before>60:delay=1
                print('Service unavailable, retry in',delay,flush=True)
                time.sleep(delay)
                delay=min(60,delay*2)
    if a.action=='backup':print('profiles:',backup(root,a.dest))
    elif a.action=='restore':print('profiles:',restore(root,a.dest,a.host,a.port))
    else:
        with lease(root):
            if not (root/'accounts.sqlite').is_file():raise ValueError('missing catalog')
            if a.action=='configure':configure(root,a.host,a.port)
            else:start(root,'serve')

if __name__=='__main__':main()

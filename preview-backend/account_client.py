"""Local authenticated desktop bridge. Credentials never enter the Vue state store."""
import http.client, json, ssl, sqlite3, os
from pathlib import Path
from contextlib import closing
from service import _dpapi

def remote(cfg,op,payload,token=''):
    context=ssl.create_default_context(cadata=cfg['ca'])
    with closing(http.client.HTTPSConnection(cfg['host'],cfg['port'],context=context,timeout=14)) as conn:
        conn.request('POST','/'+op,json.dumps(dict(payload,protocol=1)).encode(),
                     {'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        res=conn.getresponse()
        reply=json.loads(res.read(4194305))
        if res.status!=200 or reply.get('protocol')!=1:raise ValueError()
        return reply

def run(root,data):
    path=Path(os.environ.get('ZHIJI_ACCOUNT_CONFIG') or Path(__file__).with_name('account-endpoint.json'))
    if not path.is_file():return {'error':'disabled'}
    cfg=json.loads(path.read_text())
    op=data['op']
    with closing(sqlite3.connect(root/'account-lab.sqlite')) as db:
        db.execute('CREATE TABLE IF NOT EXISTS session(id INTEGER PRIMARY KEY, uid TEXT,name TEXT,secret BLOB)')
        db.execute('CREATE TABLE IF NOT EXISTS books(uid TEXT PRIMARY KEY, rev INTEGER, content TEXT)')
        if op=='login':
            result=remote(cfg,op,data['payload'])
            if 'error' in result:return result
            with db:
                db.execute('INSERT INTO session VALUES(1,?,?,?)',(result['uid'],result['name'],_dpapi(result['token'].encode(),protect=True)))
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT uid,name,secret FROM session WHERE id=1').fetchone()
        if not row:return {} if op=='load' else {'error':'auth'}
        uid,name,secret=row
        if op in ('load','login'):
            rev,content=db.execute('SELECT rev,content FROM books WHERE uid=?',(uid,)).fetchone() or (0,'{}')
            return dict(uid=uid,name=name,rev=rev,book=json.loads(content))
        if uid!=data['uid']:return {'error':'auth'}
        if op=='store':
            rev=data['rev']
            old=db.execute('SELECT rev FROM books WHERE uid=?',(uid,)).fetchone()
            if (old or (0,))[0]!=rev:return {'error':'stale'}
            db.execute('INSERT OR REPLACE INTO books VALUES(?,?,?)',(uid,rev+1,json.dumps(data['book'],ensure_ascii=False)))
            db.commit()
            return dict(rev=rev+1)
        if op=='logout':db.execute('DELETE FROM session WHERE id=1')
        db.commit()
    if op not in ('logout','wait','exchange'):raise ValueError()
    try:return remote(cfg,op,data.get('payload',{}),_dpapi(secret,protect=False).decode())
    except Exception:
        if op=='logout':return {}
        raise

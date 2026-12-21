"""Record-level Windows outbox. Journal rows are immutable; never hold a DB lock across HTTPS."""
import json, threading, shutil, uuid, os
import blobs, journal, native_rows, objects

def setup(path):
    journal.enable(path)
    with journal.transaction(path) as db:
        objects.install(db)
        native_rows.install(db)
        db.execute("CREATE TABLE IF NOT EXISTS account_cursor(stream TEXT PRIMARY KEY, pos INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS account_incoming(flag INTEGER PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS account_head(stream TEXT,uid TEXT,rev INTEGER,latest TEXT,PRIMARY KEY(stream,uid))")
        db.execute("""CREATE TABLE IF NOT EXISTS account_out(n INTEGER PRIMARY KEY AUTOINCREMENT,
            stream TEXT,local INTEGER,uid TEXT,op TEXT UNIQUE,base INTEGER,extra TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS account_by_uid ON account_out(stream,uid,n)")
        for stream,table in [('exchange','sync_changes'),('objects','sync_obj')]:
            db.execute("INSERT OR IGNORE INTO account_cursor VALUES(?,0)",(stream,))
            extra="""(SELECT json_object('pinned',pinned,'sourceType',source_type,'noteDate',note_date,'summary',summary)
                FROM records JOIN sync_ids ON local=records.id WHERE uid=new.uid)""" if stream=='exchange' else "NULL"
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS out_{stream} AFTER INSERT ON {table}
              WHEN NOT EXISTS(SELECT 1 FROM account_incoming)
              BEGIN INSERT INTO account_out(stream,local,uid,op,base,extra)
              VALUES('{stream}',new.seq,new.uid,lower(hex(randomblob(16))),
              CASE WHEN EXISTS(SELECT 1 FROM account_out WHERE stream='{stream}' AND uid=new.uid)
              THEN -1 ELSE coalesce((SELECT rev FROM account_head WHERE stream='{stream}' AND uid=new.uid),0) END,{extra}); END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS account_properties AFTER UPDATE OF pinned,note_date,source_type,summary
            ON records WHEN old.pinned IS NOT new.pinned OR old.note_date IS NOT new.note_date
            OR old.source_type IS NOT new.source_type OR old.summary IS NOT new.summary
            BEGIN UPDATE records SET content=content WHERE id=new.id; END""")
        # Do not broadcast installer defaults as user edits.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='account_schema'").fetchone():
            db.execute("DELETE FROM sync_native_queue WHERE tab IN ('categories','note_templates')")
            db.execute("CREATE TABLE account_schema(version INTEGER)")
            db.execute("INSERT INTO account_schema VALUES(1)")
        if db.execute("SELECT version FROM account_schema").fetchone()[0]!=1:raise ValueError()

        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='account_media'").fetchone():
            db.execute("CREATE TABLE account_media(version INTEGER)")
            db.execute("INSERT INTO account_media VALUES(1)")
            db.execute("INSERT INTO sync_native_queue(tab,local,removed) SELECT 'attachments',id,0 FROM attachments WHERE record_id IS NULL")

def drain(root,db):
    from attachments import stored_file
    for key, in db.execute("SELECT DISTINCT local FROM sync_native_queue WHERE tab='attachments'").fetchall():
        row=db.execute("SELECT * FROM attachments WHERE id=?",(key,)).fetchone()
        uid=str(uuid.UUID(key))
        head=db.execute("SELECT seq,doc FROM sync_obj WHERE kind='file' AND uid=? ORDER BY seq DESC LIMIT 1",(uid,)).fetchone()
        old=json.loads(head['doc']) if head else None
        if not row or row['record_id'] is not None:
            if not old:continue
            doc=dict(old,linked=bool(row),deleted=not row)
        else:
            directory=native_rows.originals(root,db)
            path=stored_file(directory,row).resolve(strict=True)
            if path.parent!=directory or path.stat().st_size!=row['size']:raise ValueError('attachment size')
            h=blobs.ingest(root,path)
            db.execute("INSERT OR IGNORE INTO attachment_checks VALUES(?,?)",(key,h))
            if db.execute("SELECT sha256 FROM attachment_checks WHERE id=?",(key,)).fetchone()[0]!=h:raise ValueError('attachment digest')
            file=dict(id=uid,hash=h,name=row['name'])
            doc=dict(id=uid,kind='file',document=dict(files=[file]),deleted=bool(row['trashed_at']),linked=False)
        if old!=doc:
            objects.commit(db,'windows',dict(op=journal.guid(),base=head['seq'] if head else 0,doc=doc),native=False)
    native_rows.drain(root,db)

def project_media(db,d):
    if d.get('linked'):return
    from pathlib import Path
    root=Path(db.execute('PRAGMA database_list').fetchone()[2]).parent
    f=d['document']['files'][0]
    key=uuid.UUID(d['id']).hex
    if uuid.UUID(f['id']).hex!=key:raise ValueError()
    src=blobs.verified(root,f['hash'])
    blobs.verify_contents(src,f['hash'])
    directory=native_rows.originals(root,db)
    directory.mkdir(exist_ok=True,parents=True)
    row=db.execute('SELECT * FROM attachments WHERE id=?',(key,)).fetchone()
    from attachments import stored_file
    dest=stored_file(directory,row) if row else directory/key
    if dest.resolve().parent!=directory or dest.is_symlink():raise ValueError()
    if dest.exists():blobs.verify_contents(dest,f['hash'])
    else:
        tmp=directory/('incoming-'+journal.guid())
        try:
            shutil.copyfile(src,tmp)
            blobs.verify_contents(tmp,f['hash'])
            os.replace(tmp,dest)
        finally:tmp.unlink(missing_ok=True)
    if row and row['record_id'] is not None:return
    db.execute('INSERT INTO sync_guard VALUES(1)')
    try:
        db.execute('INSERT OR IGNORE INTO attachments(id,name,size) VALUES(?,?,?)',(key,f['name'],src.stat().st_size))
        db.execute("UPDATE attachments SET trashed_at=CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE NULL END WHERE id=?",(bool(d.get('deleted')),key))
        db.execute('INSERT OR IGNORE INTO attachment_checks VALUES(?,?)',(key,f['hash']))
    finally:db.execute('DELETE FROM sync_guard')

def positions(db):
    p=dict(db.execute("SELECT stream,pos FROM account_cursor"))
    return dict(checkpoint=p['exchange'],objects=p['objects'])

def prepare(db,stream):
    r=dict(checkpoint=positions(db)['checkpoint' if stream=='exchange' else 'objects'])
    row=db.execute("SELECT * FROM account_out WHERE stream=? ORDER BY n LIMIT 1",(stream,)).fetchone()
    if row:
        if row['base']<0:raise ValueError('missing predecessor')
        if stream=='exchange':
            doc=journal.wire(db.execute('SELECT * FROM sync_changes WHERE seq=?',(row['local'],)).fetchone())
            doc.update(json.loads(row['extra'] or '{}'))
        else:doc=json.loads(db.execute('SELECT doc FROM sync_obj WHERE seq=?',(row['local'],)).fetchone()[0])
        r['push']=dict(op=str(journal.uuid.UUID(row['op'])),base=row['base'],doc=doc)
    return r

def project(db,stream,item,device):
    d=item['doc']
    if stream=='exchange':
        journal.apply(db,d['id'],d)
        db.execute("""UPDATE records SET pinned=?,note_date=?,source_type=?,summary=?
            WHERE id=(SELECT local FROM sync_ids WHERE uid=?)""",
            (int(bool(d.get('pinned'))),d.get('noteDate'),d.get('sourceType') or '文本',d.get('summary') or '',d['id']))
    else:
        owner='windows' if item['owner']==device else item['owner']
        db.execute('INSERT INTO sync_obj(uid,kind,doc,owner) VALUES(?,?,?,?)',
                   (d['id'],d['kind'],json.dumps(d,ensure_ascii=False),owner))
        if d['kind']=='file':project_media(db,d)
        else:native_rows.project_object(db,d)

def receive(db,stream,req,result,device):
    sent=req.get('push')
    changed={}
    if sent:
        ack=result['receipt']
        if ack['op']!=sent['op']:raise ValueError('receipt')
        uid=sent['doc']['id']
        if db.execute('DELETE FROM account_out WHERE op=?',(journal.uuid.UUID(sent['op']).hex,)).rowcount!=1:raise ValueError()
        db.execute("""UPDATE account_out SET base=? WHERE n=(SELECT min(n) FROM account_out
              WHERE stream=? AND uid=? AND base=-1)""",(sent['base'] if ack['conflict'] else ack['seq'],stream,uid))
        if ack['conflict']:
            cached=db.execute("SELECT latest FROM account_head WHERE stream=? AND uid=?",(stream,uid)).fetchone()
            if cached:changed[uid]=json.loads(cached[0])
    pos=req['checkpoint']
    for item in result['changes']:
        if item['seq']<=pos:raise ValueError()
        uid=item['doc']['id']
        pos=item['seq']
        db.execute("INSERT OR REPLACE INTO account_head VALUES(?,?,?,?)",(stream,uid,pos,json.dumps(item,ensure_ascii=False)))
        changed[uid]=item
    db.execute("INSERT INTO account_incoming VALUES(1)")
    applied=0
    for uid,item in changed.items():
        if db.execute("SELECT 1 FROM account_out WHERE stream=? AND uid=?",(stream,uid)).fetchone():continue
        if sent and not ack['conflict'] and uid==sent['doc']['id'] and item['seq']==ack['seq']:continue
        project(db,stream,item,device)
        applied+=1
    db.execute('DELETE FROM account_incoming')
    db.execute('UPDATE account_cursor SET pos=? WHERE stream=?',(pos,stream))
    return applied

def transfer(root,doc,rpc,upload):
    for f in (doc.get('document') or doc).get('files',[]):
        h=f['hash']
        if upload:
            size=blobs.verified(root,h).stat().st_size
            reply=rpc('blob/put',dict(hash=h,size=size))
            while not reply['complete']:
                offset=reply['offset']
                block=blobs.read(root,h,offset)
                reply=rpc('blob/put',dict(hash=h,offset=offset,**block))
                if reply['offset']!=blobs.sent_offset(offset,block):raise ValueError()
            if reply['offset']!=size:raise ValueError()
        elif not blobs.complete(root,h):
            offset=0
            while True:
                block=rpc('blob/get',dict(hash=h,offset=offset))
                reply=blobs.accept(root,h,dict(block,offset=offset))
                if reply['complete']:break
                if reply['offset']==offset:raise ValueError()
                offset=reply['offset']

class Replica:
    def __init__(self,path):
        self.path=path
        self.lock=threading.Lock()
        setup(path)
    def exchange(self,device,rpc):
        root=self.path.parent
        count=0
        with self.lock:
            for stream in ['exchange','objects']:
                for _ in range(200):
                    with journal.transaction(self.path) as db:
                        drain(root,db)
                        req=prepare(db,stream)
                    if 'push' in req:transfer(root,req['push']['doc'],rpc,True)
                    answer=rpc(stream,req)
                    for item in answer['changes']:transfer(root,item['doc'],rpc,False)
                    with journal.transaction(self.path) as db:
                        drain(root,db)
                        count+=receive(db,stream,req,answer,device)
                    if not answer['more'] and 'push' not in req:break
            conflicts=rpc('conflicts',{})['items']
            with journal.transaction(self.path) as db:
                pending=db.execute("SELECT count(*) FROM account_out").fetchone()[0]+db.execute("SELECT count(*) FROM sync_native_queue").fetchone()[0]
                return dict(positions(db),pending=pending,conflicts=conflicts,applied=count)

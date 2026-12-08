"""Read-only source inspection and verified migration of an explicitly isolated 0.3.1 copy."""
import hashlib,json,sqlite3,uuid
from contextlib import closing
from pathlib import Path
from journal import enable,transaction
import blobs,objects
from journal import milliseconds

TABLES={"records":"id","categories":"name","attachments":"id","record_links":"source_id,target_id",
        "record_versions":"id","note_tasks":"id","timer_run":"id","timer_interval":"id","timer_event":"id",
        "daily_reviews":"day","note_templates":"id","saved_searches":"id","trash_policy":"id"}

def quote(name):
    return '"'+name.replace('"','""')+'"'

def inspect(db):
    result={}
    for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        if table.startswith("sync_"):continue
        h=hashlib.sha256();count=0
        for row in db.execute("SELECT * FROM "+quote(table)+" ORDER BY rowid"):
            for v in row:
                data=v if isinstance(v,bytes) else json.dumps(v,ensure_ascii=False).encode()
                h.update(len(data).to_bytes(8,"big"));h.update(data)
            count+=1
        result[table]=(count,h.hexdigest())
    return result

def migrate(labroot,source,originals):
    root=Path(labroot).resolve();source=Path(source).resolve();originals=Path(originals).resolve()
    if not source.is_relative_to(root) or not originals.is_relative_to(root):raise ValueError("仅接受隔离根目录内的安全副本")
    target=root/"lab.sqlite"
    if target.exists() or source==target:raise ValueError("目标必须是新的隔离资料库")
    staging=root/("migration-"+uuid.uuid4().hex+".sqlite")
    with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as old,closing(sqlite3.connect(staging)) as fresh:
        old.backup(fresh);baseline=inspect(fresh)
        if fresh.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or fresh.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("源副本完整性检查失败")
    backup=enable(staging)
    with transaction(staging) as db:
        lib=uuid.UUID(db.execute("SELECT id FROM sync_info").fetchone()[0])
        db.execute("CREATE TABLE sync_entity_ids(kind TEXT,local_key TEXT,uid TEXT UNIQUE,PRIMARY KEY(kind,local_key))")
        for table,keys in TABLES.items():
            if table not in baseline:continue
            for values in db.execute("SELECT "+",".join(map(quote,keys.split(",")))+" FROM "+quote(table)):
                key=json.dumps(list(values),ensure_ascii=False)
                uid=str(uuid.uuid5(lib,table+"/"+key))
                if table=="records":uid=db.execute("SELECT uid FROM sync_ids WHERE local=?",(values[0],)).fetchone()[0]
                db.execute("INSERT INTO sync_entity_ids VALUES(?,?,?)",(table,key,uid))
        manifest={}
        if "attachments" in baseline:
            lookup={p.name:p for p in originals.iterdir() if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(originals)}
            for row in db.execute("SELECT id,record_id,name,size FROM attachments"):
                aid=row["id"];candidates=[p for name,p in lookup.items() if name==aid or name.rsplit(".",1)[0].endswith("-"+aid) or name.endswith("-"+aid)]
                if len(candidates)!=1 or candidates[0].stat().st_size!=row["size"]:raise ValueError("附件原件缺失或候选不唯一，迁移已停止")
                h=blobs.ingest(root,candidates[0]);manifest[aid]=h
                if row["record_id"] is not None:
                    uid=db.execute("SELECT uid FROM sync_ids WHERE local=?",(row["record_id"],)).fetchone()[0]
                    last=db.execute("SELECT files FROM sync_files WHERE uid=?",(uid,)).fetchone()
                    fs=json.loads(last[0]) if last else []
                    fs.append({"id":str(uuid.UUID(aid)),"name":row["name"],"hash":h})
                    encoded=json.dumps(fs,ensure_ascii=False)
                    db.execute("INSERT OR REPLACE INTO sync_files VALUES(?,?)",(uid,encoded))
                    db.execute("UPDATE sync_changes SET files=? WHERE uid=?",(encoded,uid))
        objects.install(db)
        def uid(table,*local):
            r=db.execute("SELECT uid FROM sync_entity_ids WHERE kind=? AND local_key=?",(table,json.dumps(list(local),ensure_ascii=False))).fetchone()
            return r[0] if r else ""
        def obj(kind,id,fields):
            d=dict(id=id,kind=kind,created=0,updated=0,deleted=0,revision=1);d.update(fields)
            db.execute("INSERT INTO sync_obj(uid,kind,doc,owner) VALUES(?,?,?,?)",(id,kind,json.dumps(d,ensure_ascii=False),"windows"))
        if "daily_reviews" in baseline:
            for r in db.execute("SELECT * FROM daily_reviews"):
                day=r["day"];id=str(uuid.UUID(bytes=hashlib.md5(("review:"+day).encode()).digest(),version=3))
                key=json.dumps([day],ensure_ascii=False)
                db.execute("UPDATE sync_entity_ids SET uid=? WHERE kind='daily_reviews' AND local_key=?",(id,key))
                obj("review",id,dict(day=day,body=r["content"],updated=milliseconds(r["updated_at"])))
        if "note_tasks" in baseline:
            for r in db.execute("SELECT * FROM note_tasks"):
                timer=db.execute("SELECT * FROM timer_task WHERE task_id=?",(r["id"],)).fetchone() if "timer_task" in baseline else None
                id=str(uuid.UUID(timer["uid"])) if timer else uid("note_tasks",r["id"])
                db.execute("UPDATE sync_entity_ids SET uid=? WHERE kind='note_tasks' AND local_key=?",(id,json.dumps([r["id"]])))
                due=(r["due_date"]+"T"+(r["due_time"] or "00:00")) if r["due_date"] else ""
                obj("task",id,dict(note=uid("records",r["record_id"]),title=r["title"],due=milliseconds(due),
                    priority=r["priority"],completed=milliseconds(r["completed_at"]),plan=(timer["start"] or 0)*1000 if timer else 0,
                    planEnd=(timer["end"] or 0)*1000 if timer else 0,reminder=(timer["remind"] or 0)*1000 if timer else 0))
        if "record_versions" in baseline:
            for r in db.execute("SELECT * FROM record_versions"):
                note=uid("records",r["record_id"]);at=milliseconds(r["captured_at"])
                doc=dict(id=note,title=r["title"],body=r["content"],category=r["category"],tags="，".join(json.loads(r["tags"])),created=at,updated=at,deleted=0)
                obj("history",uid("record_versions",r["id"]),dict(note=note,at=at,document=doc))
        for table,kind in (("note_templates","template"),("categories","category"),("saved_searches","setting")):
            if table in baseline:
                for r in db.execute("SELECT * FROM "+table):
                    obj(kind,uid(table,r[TABLES[table]]),dict(value=dict(r)))
        if "timer_run" in baseline:
            for r in db.execute("SELECT * FROM timer_run"):
                spans=[]
                for v in db.execute("SELECT * FROM timer_interval WHERE run_id=? ORDER BY id",(r["id"],)):
                    span=dict(id=uid("timer_interval",v["id"]),start=v["start"]*1000,elapsed=0,boot=-1,work=v["kind"]=="work",device="windows")
                    if v["end"] is not None:span.update(end=v["end"]*1000,duration=max(0,v["end"]-v["start"])*1000)
                    spans.append(span)
                obj("active" if r["end"] is None else "run",uid("timer_run",r["id"]),dict(task=uid("note_tasks",r["task_id"]),
                    target=(r["seconds"] or 0)*1000,policy=r["policy"],created=r["start"]*1000,ended=(r["end"] or 0)*1000,
                    expired=bool(r["fired"]),intervals=spans))
        if inspect(db)!=baseline or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("迁移前后业务数据不一致")
    staging.rename(target)
    return {"tables":baseline,"attachments":manifest,"backup":backup.name}

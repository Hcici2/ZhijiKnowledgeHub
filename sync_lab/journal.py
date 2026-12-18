"""SQLite note journal shared by the isolated Windows candidate and migration tests."""
import datetime as dt
import hashlib
import json
import secrets
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

PROTOCOL = 1
EXTENSION_VERSION = 1


def _validate_journal(db):
    required = {
        "sync_ids": {"local","uid"},
        "sync_changes": {"seq","uid","body","files","deleted","title","category","tags","created","updated"},
        "sync_files": {"uid","files"},
        "sync_ack": {"op","device","request_hash","result"},
        "sync_conflicts": {"id","uid","base","doc","closed"},
        "sync_devices": {"id","token_hash","last_seen"},
        "sync_info": {"id"},
    }
    for table, fields in required.items():
        if not fields.issubset(row[1] for row in db.execute(f"PRAGMA table_info({table})")):
            raise ValueError("同步日志结构不完整，已停止初始化")
    if (db.execute("SELECT count(*) FROM sync_info").fetchone()[0]!=1 or
            db.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger' AND name IN ('sync_insert','sync_update','sync_delete')").fetchone()[0]!=3):
        raise ValueError("同步标识或日志触发器不完整")


def check_extension(db):
    rows = [tuple(row) for row in db.execute("SELECT id,version FROM sync_schema")]
    if rows != [(1,EXTENSION_VERSION)]:
        raise ValueError("同步资料版本不兼容，未执行修改")
    _validate_journal(db)


def _mark_journal(db):
    _validate_journal(db)
    db.execute("CREATE TABLE sync_schema(id INTEGER PRIMARY KEY CHECK(id=1),version INTEGER NOT NULL)")
    db.execute("INSERT INTO sync_schema VALUES(1,?)",(EXTENSION_VERSION,))

@contextmanager
def transaction(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    finally:
        db.close()

def guid():
    return str(uuid.uuid4())

def iso(ms):
    return dt.datetime.fromtimestamp(ms/1000,dt.timezone.utc).isoformat(timespec="milliseconds")

def milliseconds(value):
    return round(dt.datetime.fromisoformat(value).timestamp()*1000) if value else 0

def enable(path):
    """The caller supplies a quiescent synthetic/copy library, never a live installation."""
    path=Path(path)
    with closing(sqlite3.connect(path)) as source:
        tables={r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "sync_schema" in tables:
            check_extension(source)
            return
        backup=path.with_name(path.name+".before-sync-"+guid())
        with closing(sqlite3.connect(backup)) as target:
            source.backup(target)
            if target.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
                raise ValueError("迁移前备份校验失败")
    with transaction(path) as db:
        if "sync_changes" in tables:
            _mark_journal(db)
            return backup
        db.execute("""CREATE TABLE IF NOT EXISTS records(id INTEGER PRIMARY KEY AUTOINCREMENT,content TEXT NOT NULL,
            category TEXT NOT NULL,title TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
            tags TEXT NOT NULL DEFAULT '[]', deleted_at TEXT)""")
        db.execute("CREATE TABLE IF NOT EXISTS categories(name TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE sync_ids(local INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE)")
        db.execute("""CREATE TABLE sync_changes(seq INTEGER PRIMARY KEY AUTOINCREMENT,uid TEXT NOT NULL,
            title TEXT, body TEXT, category TEXT,tags TEXT,created TEXT,updated TEXT,deleted TEXT)""")
        db.execute("CREATE INDEX sync_heads ON sync_changes(uid,seq)")
        db.execute("ALTER TABLE sync_changes ADD files TEXT NOT NULL DEFAULT '[]'")
        db.execute("CREATE TABLE sync_files(uid TEXT PRIMARY KEY,files TEXT NOT NULL)")
        db.execute("CREATE TABLE sync_ack(op TEXT PRIMARY KEY, device TEXT, request_hash TEXT, result TEXT)")
        db.execute("CREATE TABLE sync_conflicts(id TEXT PRIMARY KEY, uid TEXT, base INTEGER,doc TEXT,closed INTEGER DEFAULT 0)")
        db.execute("CREATE TABLE sync_devices(id TEXT PRIMARY KEY, token_hash TEXT UNIQUE, last_seen INTEGER)")
        db.execute("CREATE TABLE sync_info(id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO sync_info VALUES(?)",(guid(),))
        # SQL-only triggers also cover writes made by the existing Vue/FastAPI application.
        uid="lower(hex(randomblob(4))||'-'||hex(randomblob(2))||'-4'||substr(hex(randomblob(2)),2)||'-a'||substr(hex(randomblob(2)),2)||'-'||hex(randomblob(6)))"
        cols="title,content,category,tags,created_at,updated_at,deleted_at".split(",")
        def journal(prefix):
            return "INSERT INTO sync_changes(uid,title,body,category,tags,created,updated,deleted,files) SELECT uid,"+",".join(prefix+"."+x for x in cols)+",coalesce((SELECT files FROM sync_files WHERE sync_files.uid=sync_ids.uid),'[]') FROM sync_ids WHERE local="+prefix+".id;"
        db.execute("CREATE TRIGGER sync_insert AFTER INSERT ON records BEGIN INSERT OR IGNORE INTO sync_ids VALUES(new.id,"+uid+");"+journal("new")+" END")
        db.execute("CREATE TRIGGER sync_update AFTER UPDATE OF "+",".join(cols)+" ON records BEGIN "+journal("new")+" END")
        db.execute("""CREATE TRIGGER sync_delete AFTER DELETE ON records BEGIN INSERT INTO sync_changes(uid,title,body,category,tags,created,updated,deleted,files)
            SELECT uid,old.title,old.content,old.category,old.tags,old.created_at,old.updated_at,strftime('%Y-%m-%dT%H:%M:%fZ','now'),coalesce((SELECT files FROM sync_files WHERE sync_files.uid=sync_ids.uid),'[]')
            FROM sync_ids WHERE local=old.id; END""")
        db.execute("INSERT INTO sync_ids SELECT id,"+uid+" FROM records")
        db.execute("""INSERT INTO sync_changes(uid,title,body,category,tags,created,updated,deleted)
            SELECT uid,title,content,category,tags,created_at,updated_at,deleted_at FROM records JOIN sync_ids ON local=id ORDER BY id""")
        _mark_journal(db)
    return backup

def wire(row):
    return dict(id=row["uid"],title=row["title"],body=row["body"],category=row["category"],tags="，".join(json.loads(row["tags"])),
                files=json.loads(row["files"]),created=milliseconds(row["created"]),updated=milliseconds(row["updated"] or row["created"]),deleted=milliseconds(row["deleted"]))

def apply(db,uid,doc):
    if str(uuid.UUID(uid))!=uid or uid!=doc["id"]: raise ValueError("笔记标识不一致")
    if any(not isinstance(doc[k],str) for k in ("title","body","category","tags")): raise ValueError("文本无效")
    if any(type(doc[k]) is not int or not 0<=doc[k]<=253402214400000 for k in ("created","updated","deleted")):raise ValueError("日期无效")
    files=doc.get("files",[])
    if not isinstance(files,list) or len(files)>2000:raise ValueError("附件关联无效")
    import blobs
    root=Path(db.execute("PRAGMA database_list").fetchone()[2]).parent
    ids=set()
    for f in files:
        key=str(uuid.UUID(f["id"]))
        if key in ids or not isinstance(f["name"],str) or not blobs.complete(root,f["hash"]):raise ValueError("附件尚未完整或关联无效")
        ids.add(key)
    db.execute("INSERT OR REPLACE INTO sync_files VALUES(?,?)",(uid,json.dumps(files,ensure_ascii=False)))
    import re
    tags=json.dumps(list(dict.fromkeys(filter(None,re.split(r"[,，、;；\s]+",doc["tags"])))),ensure_ascii=False)
    mapping=db.execute("SELECT local FROM sync_ids WHERE uid=?",(uid,)).fetchone()
    local=mapping[0] if mapping else db.execute("SELECT max(n)+1 FROM (SELECT coalesce(max(id),0) n FROM records UNION ALL SELECT coalesce(max(local),0) FROM sync_ids)").fetchone()[0]
    if not mapping:db.execute("INSERT INTO sync_ids VALUES(?,?)",(local,uid))
    values=(doc["title"],doc["body"],doc["category"],tags,iso(doc["created"]),iso(doc["updated"]),iso(doc["deleted"]) if doc["deleted"] else None,local)
    old=db.execute("SELECT tags FROM records WHERE id=?",(local,)).fetchone()
    if old:
        if "，".join(json.loads(old[0]))==doc["tags"]:values=(*values[:3],old[0],*values[4:])
        db.execute("UPDATE records SET title=?,content=?,category=?,tags=?,created_at=?,updated_at=?,deleted_at=? WHERE id=?",values)
    else:db.execute("INSERT INTO records(title,content,category,tags,created_at,updated_at,deleted_at,id) VALUES(?,?,?,?,?,?,?,?)",values)
    from native_rows import project_files
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_guard'").fetchone():project_files(root,db,uid,files)
    if doc["category"]:db.execute("INSERT OR IGNORE INTO categories VALUES(?)",(doc["category"],))

def exchange(db,device,req):
    if req.get("protocol")!=PROTOCOL:raise ValueError("同步协议版本不兼容")
    checkpoint=req["checkpoint"]
    if type(checkpoint) is not int or checkpoint<0:raise ValueError("检查点无效")
    high=db.execute("SELECT coalesce(max(seq),0) FROM sync_changes").fetchone()[0]
    if checkpoint>high:raise ValueError("服务端历史已变化，请重新核对资料库")
    receipt=None
    if req.get("push"):
        p=req["push"];op=str(uuid.UUID(p["op"]));uid=str(uuid.UUID(p["doc"]["id"]))
        fingerprint=hashlib.sha256(json.dumps(p,sort_keys=True).encode()).hexdigest()
        old=db.execute("SELECT * FROM sync_ack WHERE op=?",(op,)).fetchone()
        if old:
            if old["device"]!=device or old["request_hash"]!=fingerprint:raise ValueError("操作标识冲突")
            receipt=json.loads(old["result"])
        else:
            head=db.execute("SELECT coalesce(max(seq),0) FROM sync_changes WHERE uid=?",(uid,)).fetchone()[0]
            if p["base"]!=head:
                db.execute("INSERT INTO sync_conflicts(id,uid,base,doc) VALUES(?,?,?,?)",(op,uid,p["base"],json.dumps(p["doc"],ensure_ascii=False)))
                receipt={"op":op,"conflict":True,"seq":head}
            else:
                apply(db,uid,p["doc"])
                receipt={"op":op,"conflict":False,"seq":db.execute("SELECT max(seq) FROM sync_changes").fetchone()[0]}
            db.execute("INSERT INTO sync_ack VALUES(?,?,?,?)",(op,device,fingerprint,json.dumps(receipt)))
    changes=[]
    for row in db.execute("SELECT * FROM sync_changes WHERE seq>? ORDER BY seq LIMIT 21",(checkpoint,)):
        changes.append({"seq":row["seq"],"doc":wire(row)})
        if len(json.dumps(changes,ensure_ascii=False).encode())>512000:break
    return {"protocol":1,"receipt":receipt,"changes":changes,"more":bool(changes and db.execute("SELECT 1 FROM sync_changes WHERE seq>?",(changes[-1]["seq"],)).fetchone())}

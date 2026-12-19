"""Project supported native Windows rows into protocol entities. All writes use the caller's SQLite transaction."""
import datetime,hashlib,json,os,shutil,uuid
from pathlib import Path
import blobs,objects
from journal import guid,iso,milliseconds

TABLES={"note_tasks":"id","daily_reviews":"day","record_versions":"id","categories":"name","note_templates":"id","saved_searches":"id","timer_run":"id","timer_interval":"run_id","attachments":"id"}
def _install_plan_queue(db):
    """Plan fields share the task revision. Notification delivery stays local."""
    missing = False
    for op, row, changed in [
        ("INSERT", "new", "new.start IS NOT NULL OR new.end IS NOT NULL OR new.remind IS NOT NULL"),
        ("DELETE", "old", "old.start IS NOT NULL OR old.end IS NOT NULL OR old.remind IS NOT NULL"),
        ("UPDATE", "new", "old.start IS NOT new.start OR old.end IS NOT new.end OR old.remind IS NOT new.remind"),
    ]:
        name = "native_task_plan_" + op
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name=?", (name,)).fetchone():
            continue
        missing = True
        db.execute(f"""CREATE TRIGGER {name} AFTER {op} ON timer_task
            WHEN ({changed}) AND NOT EXISTS(SELECT 1 FROM sync_guard)
            BEGIN
                INSERT INTO sync_native_queue(tab,local,removed,link)
                VALUES('note_tasks',{row}.task_id,0,NULL);
            END""")
    if not missing:
        return
    # Older candidates could have committed plan-only edits without an outbox entry.
    # Compare just the shared fields so an upgrade doesn't manufacture unrelated edits.
    for task_id, start, end, remind, raw in db.execute("""
        SELECT t.id,p.start,p.end,p.remind,h.doc FROM note_tasks t
        JOIN sync_native_ids i ON i.kind='note_tasks' AND i.local=CAST(t.id AS TEXT)
        JOIN sync_obj h ON h.seq=(SELECT max(seq) FROM sync_obj WHERE uid=i.uid)
        LEFT JOIN timer_task p ON p.task_id=t.id
        WHERE t.deleted_at IS NULL AND h.kind='task'"""):
        doc = json.loads(raw)
        if [int((doc.get(k) or 0)//1000) for k in ("plan","planEnd","reminder")] != [start or 0,end or 0,remind or 0]:
            db.execute("""INSERT INTO sync_native_queue(tab,local,removed,link)
                SELECT 'note_tasks',?,0,NULL WHERE NOT EXISTS(
                    SELECT 1 FROM sync_native_queue WHERE tab='note_tasks' AND local=?)""",
                (task_id,str(task_id)))


def _install_executor_guard(db):
    # The partial unique index single_focus protects native executions. Only a
    # conclusively ended, locally owned execution may be stale before queue drain.
    trigger = """CREATE TRIGGER sync_single_executor BEFORE INSERT ON timer_run
        WHEN new.end IS NULL AND EXISTS(
            SELECT 1 FROM sync_obj h
            WHERE h.kind='active' AND h.seq=(SELECT max(seq) FROM sync_obj WHERE uid=h.uid)
            AND NOT EXISTS (
                SELECT 1 FROM sync_native_ids m JOIN timer_run r ON m.local=r.id
                WHERE h.owner='windows' AND m.kind='timer_run' AND m.uid=h.uid AND r.end IS NOT NULL
            )
        ) BEGIN SELECT RAISE(ABORT,'已有设备正在计时，请先完成交接'); END"""
    old = db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='sync_single_executor'").fetchone()
    if not old or old[0] != trigger:
        db.execute("DROP TRIGGER IF EXISTS sync_single_executor")
        db.execute(trigger)
        # An older peer edit could end a native execution under sync_guard.
        db.execute("""INSERT INTO sync_native_queue(tab,local,removed,link)
            SELECT 'timer_run',r.id,0,NULL FROM sync_native_ids m
            JOIN timer_run r ON m.local=r.id JOIN sync_obj h ON h.uid=m.uid
            WHERE m.kind='timer_run' AND r.end IS NOT NULL AND h.owner='windows'
            AND h.kind='active' AND h.seq=(SELECT max(seq) FROM sync_obj WHERE uid=m.uid)""")
    # A received task completion/deletion is not echoed. Its side effect on a
    # Windows-owned timer, however, is a new local change and must get a receipt.
    db.execute("""CREATE TRIGGER IF NOT EXISTS native_projected_timer_stop
        AFTER UPDATE OF end ON timer_run WHEN old.end IS NULL AND new.end IS NOT NULL
        AND EXISTS(SELECT 1 FROM sync_guard) BEGIN
            INSERT INTO sync_native_queue(tab,local,removed,link) VALUES('timer_run',new.id,0,NULL);
        END""")


def install(db):
    db.execute("CREATE TABLE IF NOT EXISTS sync_native_ids(kind TEXT,local TEXT,uid TEXT UNIQUE,PRIMARY KEY(kind,local))")
    db.execute("CREATE TABLE IF NOT EXISTS sync_native_queue(n INTEGER PRIMARY KEY,tab TEXT,local TEXT,removed INTEGER,link INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS sync_guard(flag INTEGER PRIMARY KEY)")
    existing={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if {"timer_task","note_tasks","sync_obj"} <= existing:
        _install_plan_queue(db)
    if "timer_run" in existing:
        _install_executor_guard(db)
    for t,k in TABLES.items():
        if t not in existing:continue
        if db.execute("SELECT 1 FROM sqlite_master WHERE name=?",("native_"+t+"INSERT",)).fetchone():continue
        for op,alias in (("INSERT","new"),("UPDATE","new"),("DELETE","old")):
            linked=alias+".record_id" if t=="attachments" else "NULL"
            db.execute(f"""CREATE TRIGGER native_{t}{op} AFTER {op} ON {t} WHEN NOT EXISTS(SELECT 1 FROM sync_guard)
                BEGIN INSERT INTO sync_native_queue(tab,local,removed,link) VALUES('{t}',{alias}.{k},{int(op=="DELETE")},{linked}); END""")
            if t=="attachments" and op=="UPDATE":
                db.execute("""CREATE TRIGGER native_attachment_move AFTER UPDATE OF record_id ON attachments WHEN old.record_id IS NOT new.record_id AND NOT EXISTS(SELECT 1 FROM sync_guard)
                    BEGIN INSERT INTO sync_native_queue(tab,local,removed,link) VALUES('attachments',old.id,0,old.record_id); END""")
        db.execute(f"INSERT INTO sync_native_queue(tab,local,removed,link) SELECT '{t}',{k},0,"+("record_id" if t=="attachments" else "NULL")+f" FROM {t}")

def mapped(db,t,key):
    row=db.execute("SELECT uid FROM sync_native_ids WHERE kind=? AND local=?",(t,str(key))).fetchone()
    if row:return row[0]
    archived=None
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_entity_ids'").fetchone():
        archived=db.execute("SELECT uid FROM sync_entity_ids WHERE kind=? AND local_key IN (?,?)",(t,json.dumps([key]),json.dumps([int(key)]) if str(key).isdecimal() else json.dumps([str(key)]))).fetchone()
    if archived:uid=archived[0]
    elif t=="note_tasks":
        timer=db.execute("SELECT uid FROM timer_task WHERE task_id=?",(key,)).fetchone()
        uid=str(uuid.UUID(timer[0])) if timer else guid()
    elif t=="daily_reviews":uid=str(uuid.UUID(bytes=hashlib.md5(("review:"+str(key)).encode()).digest(),version=3))
    elif t=="timer_run":uid=str(uuid.UUID(key))
    else:uid=guid()
    db.execute("INSERT INTO sync_native_ids VALUES(?,?,?)",(t,str(key),uid));return uid

def note_uid(db,key):
    r=db.execute("SELECT uid FROM sync_ids WHERE local=?",(key,)).fetchone()
    return r[0] if r else ""

def validate_storage(root, db):
    """Reject unsupported existing storage before enabling a sync library."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='attachment_storage'").fetchone():
        originals(Path(root), db)
    elif not (Path(root) / "attachments").resolve().is_relative_to(Path(root).resolve()):
        raise ValueError("附件目录超出资料库范围，请先移回资料库内再开启同步")


def originals(root,db):
    r=db.execute("SELECT path FROM attachment_storage WHERE id=1").fetchone()
    path=(Path(r[0]) if r else root/"attachments").resolve()
    if not path.is_relative_to(root.resolve()):raise ValueError("附件存储不在隔离目录中，同步已停止")
    return path

def restore_blobs(root, db):
    """Repair old portable backups from originals. Keep damaged data for recovery."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='attachments'").fetchone():
        return
    from attachments import stored_file, sync_references
    directory=originals(root,db)
    missing={h for _,h in sync_references(db) if not blobs.verified(root,h).is_file()}
    if not missing:return
    for row in db.execute("SELECT * FROM attachments"):
        path=stored_file(directory,row).resolve()
        if path.parent!=directory or not path.is_file() or path.stat().st_size!=row["size"]:continue
        with path.open("rb") as source:
            h=hashlib.file_digest(source,"sha256").hexdigest()
        if h in missing:
            if blobs.ingest(root,path)!=h:raise ValueError("重建时附件已变化")
            missing.remove(h)
            if not missing:return
    raise ValueError("缺少历史同步附件，请从完整备份恢复原件后重试")


def note_files(root,db,local):
    from attachments import stored_file
    uid=note_uid(db,local)
    if not uid:return
    fs=[]
    prev=db.execute("SELECT files FROM sync_files WHERE uid=?",(uid,)).fetchone()
    previous=json.loads(prev[0]) if prev else []
    known={uuid.UUID(f["id"]).hex:f["hash"] for f in previous}
    checks=db.execute("SELECT 1 FROM sqlite_master WHERE name='attachment_checks'").fetchone()
    directory=originals(root,db)
    for row in db.execute("SELECT * FROM attachments WHERE record_id=? AND trashed_at IS NULL ORDER BY id",(local,)):
        p=stored_file(directory,row).resolve()
        if not p.is_relative_to(directory) or p.stat().st_size!=row["size"]:raise ValueError("原件不完整")
        h=blobs.ingest(root,p)
        key=uuid.UUID(row["id"])
        if known.get(key.hex,h)!=h:raise ValueError("原件与上次同步的摘要不一致")
        if checks:
            db.execute("INSERT OR IGNORE INTO attachment_checks VALUES(?,?)",(row["id"],h))
            if db.execute("SELECT sha256 FROM attachment_checks WHERE id=?",(row["id"],)).fetchone()[0]!=h:
                raise ValueError("原件与备份摘要不一致")
        fs.append(dict(id=str(key),name=row["name"],hash=h))
    if fs==previous:return
    db.execute("INSERT OR REPLACE INTO sync_files VALUES(?,?)",(uid,json.dumps(fs,ensure_ascii=False)))
    db.execute("UPDATE records SET content=content WHERE id=?",(local,))

def archive_row(db,t,key,removed,stamp):
    uid=mapped(db,t,key);head=db.execute("SELECT * FROM sync_obj WHERE uid=? ORDER BY seq DESC LIMIT 1",(uid,)).fetchone()
    kind={"note_tasks":"task","daily_reviews":"review","record_versions":"history","categories":"category","note_templates":"template","saved_searches":"setting","timer_run":"run"}[t]
    d=json.loads(head["doc"]) if head else dict(id=uid,kind=kind,created=stamp,revision=0)
    r=db.execute("SELECT * FROM "+t+" WHERE "+TABLES[t]+"=?",(key,)).fetchone()
    if r is None:
        if not head:return
        d["deleted"]=stamp
    else:
        d["deleted"]=0
        if t=="note_tasks":
            timer=db.execute("SELECT * FROM timer_task WHERE task_id=?",(key,)).fetchone()
            deleted_val=milliseconds(r["deleted_at"]) if "deleted_at" in r.keys() and r["deleted_at"] else 0
            d.update(title=r["title"],note=note_uid(db,r["record_id"]) if r["record_id"] is not None else "",due=milliseconds(r["due_date"]+"T"+(r["due_time"] or "00:00")) if r["due_date"] else 0,priority=r["priority"],
                     completed=milliseconds(r["completed_at"]),deleted=deleted_val,plan=(timer["start"] or 0)*1000 if timer else 0,planEnd=(timer["end"] or 0)*1000 if timer else 0,reminder=(timer["remind"] or 0)*1000 if timer else 0)
        elif t=="daily_reviews":d.update(day=r["day"],body=r["content"])
        elif t=="record_versions":
            note=note_uid(db,r["record_id"]);at=milliseconds(r["captured_at"])
            d.update(note=note,at=at,document=dict(id=note,title=r["title"],body=r["content"],category=r["category"],tags="，".join(json.loads(r["tags"])),created=at,updated=at,deleted=0))
        elif t=="timer_run":
            spans=[]
            for s in db.execute("SELECT * FROM timer_interval WHERE run_id=? ORDER BY id",(key,)):
                span=dict(id=mapped(db,"interval",s["id"]),start=s["start"]*1000,boot=-1,elapsed=0,device="windows",work=s["kind"]=="work")
                if s["end"] is not None:span.update(end=s["end"]*1000,duration=max(0,s["end"]-s["start"])*1000)
                spans.append(span)
            d.update(kind="active" if r["end"] is None else "run",task=mapped(db,"note_tasks",r["task_id"]),created=r["start"]*1000,
                     ended=(r["end"] or 0)*1000,target=(r["seconds"] or 0)*1000,policy=r["policy"],intervals=spans,expired=bool(r["fired"]))
        else:d["value"]=dict(r)
    if head and d==json.loads(head["doc"]):return
    if t=="timer_run":d.pop("heldOverlap",None)
    d["revision"]=d.get("revision",0)+1;d["updated"]=stamp
    objects.commit(db,"windows",dict(op=guid(),base=head["seq"] if head else 0,doc=d),native=False)

def drain(root,db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_native_queue'").fetchone():return
    batch=list(db.execute("SELECT * FROM sync_native_queue ORDER BY n"))
    now=int(datetime.datetime.now().timestamp()*1000)
    executions=set()
    for row in batch:
        t=row["tab"];key=row["local"]
        if t=="attachments":
            if row["link"] is not None:note_files(root,db,row["link"])
        elif t in ("timer_interval","timer_run"):
            # All trigger rows read the same final snapshot in this transaction.
            if key not in executions:
                archive_row(db,"timer_run",key,row["removed"],now)
                executions.add(key)
        else:archive_row(db,t,key,row["removed"],now)
        db.execute("DELETE FROM sync_native_queue WHERE n=?",(row["n"],))

def project_files(root,db,uid,files):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='attachments'").fetchone():return
    local=db.execute("SELECT local FROM sync_ids WHERE uid=?",(uid,)).fetchone()[0]
    directory=originals(root,db);directory.mkdir(exist_ok=True,parents=True)
    db.execute("INSERT OR IGNORE INTO sync_guard VALUES(1)")
    try:
        wanted=set()
        for f in files:
            aid=uuid.UUID(f["id"]).hex;wanted.add(aid)
            dest=directory/aid;src=blobs.verified(root,f["hash"])
            row=db.execute("SELECT * FROM attachments WHERE id IN (?,?)",(aid,f["id"])).fetchone()
            if row:
                from attachments import stored_file
                dest=stored_file(directory,row).resolve();aid=row["id"];wanted.add(aid)
                if not dest.is_relative_to(directory):raise ValueError("原件位置无效")
                if row["record_id"] not in (None,local):raise ValueError("附件已关联其他笔记")
            if not dest.exists():
                tmp=directory/("incoming-"+guid())
                try:
                    shutil.copyfile(src,tmp)
                    blobs.verify_contents(tmp,f["hash"])
                    os.replace(tmp,dest)
                finally:tmp.unlink(missing_ok=True)
            else:
                with dest.open("rb") as stream:
                    if hashlib.file_digest(stream,"sha256").hexdigest()!=f["hash"]:raise ValueError("附件身份与现有原件冲突")
            if row:db.execute("UPDATE attachments SET record_id=?,trashed_at=NULL WHERE id=?",(local,aid))
            else:db.execute("INSERT INTO attachments(id,record_id,name,size) VALUES(?,?,?,?)",(aid,local,f["name"],src.stat().st_size))
        for r in list(db.execute("SELECT id FROM attachments WHERE record_id=? AND trashed_at IS NULL",(local,))):
            if r[0] not in wanted:db.execute("UPDATE attachments SET record_id=NULL WHERE id=?",(r[0],))
    finally:db.execute("DELETE FROM sync_guard")

def project_object(db,d):
    """Publish accepted review/task/history/category changes to the existing Vue queries within the receipt transaction."""
    kind=d["kind"]
    if kind not in ("review","task","history","category"):return
    db.execute("INSERT INTO sync_guard VALUES(1)")
    try:
        if kind=="category":
            name=(d.get("value") or {}).get("name","")
            if name and not d.get("deleted") and db.execute("SELECT 1 FROM sqlite_master WHERE name='categories'").fetchone():
                db.execute("INSERT OR IGNORE INTO categories VALUES(?)",(name,))
            return
        if kind=="history":
            if db.execute("SELECT 1 FROM sync_native_ids WHERE kind='record_versions' AND uid=?",(d["id"],)).fetchone():return
            local=db.execute("SELECT local FROM sync_ids WHERE uid=?",(d.get("note"),)).fetchone()
            if not local:return
            n=d["document"];tags=n.get("tags","")
            if isinstance(tags,str):
                import re
                tags=list(filter(None,re.split(r"[,，、;；\s]+",tags)))
            vid=db.execute("INSERT INTO record_versions(record_id,captured_at,title,content,summary,category,tags) VALUES(?,?,?,?,?,?,?)",(local[0],iso(d["at"]),n.get("title",""),n["body"],n.get("summary",""),n.get("category",""),json.dumps(tags,ensure_ascii=False))).lastrowid
            db.execute("INSERT INTO sync_native_ids VALUES('record_versions',?,?)",(str(vid),d["id"]))
            return
        if kind=="review":
            day=datetime.date.fromisoformat(d["day"]).isoformat()
            expected=str(uuid.UUID(bytes=hashlib.md5(("review:"+day).encode()).digest(),version=3))
            if d["id"]!=expected:raise ValueError("回顾日期与标识不符")
            if d.get("deleted"):db.execute("DELETE FROM daily_reviews WHERE day=?",(day,))
            else:db.execute("INSERT INTO daily_reviews VALUES(?,?,?) ON CONFLICT(day) DO UPDATE SET content=excluded.content,updated_at=excluded.updated_at",(day,d.get("body",""),iso(d.get("updated",0))))
            return
        mapped_row=db.execute("SELECT local FROM sync_native_ids WHERE kind='note_tasks' AND uid=?",(d["id"],)).fetchone()
        note_id=d.get("note","")
        note=db.execute("SELECT local FROM sync_ids WHERE uid=?",(note_id,)).fetchone() if note_id else None
        if d.get("deleted"):
            if mapped_row:
                # Soft-delete hides the task from normal Windows todo views while preserving timer_run / timer_interval history.
                db.execute("UPDATE note_tasks SET deleted_at=? WHERE id=?",(iso(d["deleted"]),mapped_row[0]))
            return
        if note_id and not note:
            return
        record_id=note[0] if note else None
        due=datetime.datetime.fromtimestamp(d["due"]/1000) if d.get("due") else None
        vals=(record_id,d["title"],due.date().isoformat() if due else None,due.strftime("%H:%M") if due else None,iso(d["completed"]) if d.get("completed") else None,d.get("priority",0))
        if mapped_row:
            local=mapped_row[0]
            db.execute("UPDATE note_tasks SET record_id=?,title=?,due_date=?,due_time=?,completed_at=?,priority=?,deleted_at=NULL WHERE id=?",(*vals,local))
        else:
            local=db.execute("INSERT INTO note_tasks(record_id,title,due_date,due_time,completed_at,priority,deleted_at) VALUES(?,?,?,?,?,?,NULL)",vals).lastrowid
            db.execute("INSERT INTO sync_native_ids VALUES('note_tasks',?,?)",(str(local),d["id"]))
        seconds=lambda field: int(d[field]/1000) if d.get(field) else None
        db.execute("""INSERT INTO timer_task(uid,start,end,remind,task_id) VALUES(?,?,?,?,?)
            ON CONFLICT(task_id) DO UPDATE SET uid=excluded.uid,start=excluded.start,end=excluded.end,
            notified=CASE WHEN timer_task.remind IS excluded.remind THEN timer_task.notified ELSE NULL END,
            remind=excluded.remind""",
            (uuid.UUID(d["id"]).hex,seconds("plan"),seconds("planEnd"),seconds("reminder"),local))
    finally:db.execute("DELETE FROM sync_guard")

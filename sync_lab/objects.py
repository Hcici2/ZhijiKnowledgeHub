"""Versioned task, review and history messages. Follows the note journal's compare-and-swap rule."""
import hashlib,json,time,uuid

KINDS={"task","review","history","active","run","template","setting","category","tag","handoff"}
def install(db):
    db.execute("CREATE TABLE IF NOT EXISTS sync_obj(seq INTEGER PRIMARY KEY AUTOINCREMENT,uid TEXT,kind TEXT,doc TEXT,owner TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS sync_obj_heads ON sync_obj(uid,seq)")
    db.execute("CREATE TABLE IF NOT EXISTS sync_obj_pending(op TEXT PRIMARY KEY,uid TEXT,body TEXT,closed INTEGER DEFAULT 0)")
    db.execute("CREATE TABLE IF NOT EXISTS sync_obj_receipts(op TEXT PRIMARY KEY,device TEXT,digest TEXT,answer TEXT)")

def commit(db,device,p,*,native=True,adjudicated=False):
    uid=str(uuid.UUID(p["doc"]["id"]));op=str(uuid.UUID(p["op"]));d=p["doc"];kind=d["kind"]
    if kind not in KINDS and not (kind=="file" and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name IN ('hub_version','account_schema')").fetchone()):raise ValueError("实体类型无效")
    fingerprint=hashlib.sha256(json.dumps(p,sort_keys=True).encode()).hexdigest()
    old=db.execute("SELECT device,digest,answer FROM sync_obj_receipts WHERE op=?",(op,)).fetchone()
    if old:
        if old[0]!=device or old[1]!=fingerprint:raise ValueError("重复操作不一致")
        return json.loads(old[2])
    head=db.execute("SELECT * FROM sync_obj WHERE uid=? ORDER BY seq DESC LIMIT 1",(uid,)).fetchone()
    rev=head["seq"] if head else 0
    owner=head["owner"] if head else device
    conflict=rev!=p["base"] or (head and head["kind"] in ("active","run") and owner!=device and not adjudicated)
    if head and not (kind==head["kind"] or (head["kind"]=="active" and kind=="run")):
        conflict=True
    if head and head["kind"]=="handoff":
        previous=json.loads(head["doc"])
        conflict=conflict or previous["state"]!="offered" or previous["targetDevice"]!=device or d.get("state")!="accepted"
    if not adjudicated and not head and kind in ("active","run") and db.execute("SELECT 1 FROM sync_obj_pending WHERE uid=? AND closed=0",(uid,)).fetchone():conflict=True
    if kind=="active":
        other=db.execute("""SELECT owner FROM sync_obj WHERE kind='active' AND uid!=? AND seq IN
            (SELECT max(seq) FROM sync_obj GROUP BY uid) LIMIT 1""",(uid,)).fetchone()
        conflict=conflict or bool(other)
    if kind=="run" and not conflict and not adjudicated:
        periods=[(i["start"],i["end"]) for i in d.get("intervals",[]) if i.get("work") and i.get("end") is not None]
        for r in db.execute("SELECT doc FROM sync_obj WHERE kind='run' AND owner!=? AND seq IN (SELECT max(seq) FROM sync_obj GROUP BY uid)",(owner,)):
            other=json.loads(r[0])
            if other.get("heldOverlap") or other.get("deleted"):continue
            others=other.get("intervals",[])
            if any(a<i["end"] and i["start"]<b for i in others if i.get("work") and i.get("end") is not None for a,b in periods):
                conflict=True
                # Only this owner's exact active revision can reach here. Its stop
                # is authoritative even though the work credit needs arbitration.
                # Keep the submitted intervals in the conflict record, and release
                # live control across peers without counting the contested work.
                if head and head["kind"]=="active":
                    held=json.dumps(dict(d,heldOverlap=True),ensure_ascii=False)
                    rev=db.execute("INSERT INTO sync_obj(uid,kind,doc,owner) VALUES(?,'run',?,?)",
                                   (uid,held,owner)).lastrowid
                break
    if conflict:db.execute("INSERT INTO sync_obj_pending VALUES(?,?,?,0)",(op,uid,json.dumps(d,ensure_ascii=False)))
    else:
        if kind=="task" and head:
            # Older senders may omit fields that they cannot edit. Preserve them on
            # the wire and in the native rows. An explicit zero still clears them.
            previous=json.loads(head["doc"])
            d=dict(d)
            for field in ("plan","planEnd","reminder"):
                if field in previous:d.setdefault(field,previous[field])
            if "plan" in p["doc"] and not d["plan"]:d["planEnd"]=0
        rev=db.execute("INSERT INTO sync_obj(uid,kind,doc,owner) VALUES(?,?,?,?)",(uid,kind,json.dumps(d,ensure_ascii=False),owner)).lastrowid
        if native and db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_native_ids'").fetchone():
            from native_rows import project_object
            project_object(db,d)
    answer={"seq":rev,"op":op,"conflict":bool(conflict)}
    db.execute("INSERT INTO sync_obj_receipts VALUES(?,?,?,?)",(op,device,fingerprint,json.dumps(answer)))
    return answer

def exchange(db,device,req):
    if req.get("protocol")!=1:raise ValueError("协议不兼容")
    pos=req["checkpoint"]
    if type(pos)!=int or not 0<=pos<=db.execute("SELECT coalesce(max(seq),0) FROM sync_obj").fetchone()[0]:raise ValueError("实体检查点无效")
    ack=commit(db,device,req["push"]) if req.get("push") else None
    changes=[]
    for r in db.execute("SELECT * FROM sync_obj WHERE seq>? ORDER BY seq LIMIT 20",(pos,)):
        changes.append({"seq":r["seq"],"doc":json.loads(r["doc"]),"owner":r["owner"]})
        if len(json.dumps(changes,ensure_ascii=False).encode())>512000:break
    return {"protocol":1,"receipt":ack,"changes":changes,"more":bool(changes and db.execute("SELECT 1 FROM sync_obj WHERE seq>?",(changes[-1]["seq"],)).fetchone())}

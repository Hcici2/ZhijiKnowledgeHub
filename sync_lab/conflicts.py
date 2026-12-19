"""Compare-and-swap resolution and manual timer interval adjudication for conflicts."""
import json,time
import objects
from journal import apply,guid,wire

def _overlapping_runs(db,incoming):
    periods=[(i["start"],i["end"]) for i in incoming.get("intervals",[]) if i.get("work") and i.get("end") is not None]
    out=[]
    for r in db.execute("SELECT seq,owner,doc FROM sync_obj WHERE kind IN ('active','run') AND seq IN (SELECT max(seq) FROM sync_obj GROUP BY uid) ORDER BY seq DESC"):
        doc=json.loads(r["doc"])
        if doc.get("id")==incoming.get("id") or doc.get("heldOverlap") or doc.get("deleted"):continue
        others=doc.get("intervals",[])
        overlaps=not periods or r["doc"] and doc.get("kind")=="active" or any(
            a<i["end"] and i["start"]<b for i in others if i.get("work") and i.get("end") is not None for a,b in periods
        )
        if overlaps:
            out.append(dict(seq=r["seq"],owner=r["owner"],doc=doc))
    return out

def _freeze_run(incoming,mode,custom_intervals=None):
    now=int(time.time()*1000)
    raw_spans=incoming.get("intervals",[])
    if custom_intervals is not None:
        if not isinstance(custom_intervals,list) or not custom_intervals or len(custom_intervals)>200:
            raise ValueError("人工裁决区间列表无效")
        validated=[]
        for span in custom_intervals:
            start=span.get("start");end=span.get("end");work=bool(span.get("work",True))
            if type(start) is not int or type(end) is not int or start<0 or end<start or end>253402214400000:
                raise ValueError("裁决区间起止时间无效")
            validated.append(dict(id=span.get("id") or guid(),start=start,end=end,duration=end-start,work=work,device=span.get("device","manual"),boot=-1,elapsed=0))
        validated.sort(key=lambda s:(s["start"],s["end"]))
        for a,b in zip(validated,validated[1:]):
            if b["start"]<a["end"]:raise ValueError("裁决区间存在重叠，请调整后重试")
        spans=validated
    else:
        spans=[]
        for s in raw_spans:
            item=dict(s)
            if item.get("end") is None:
                fallback_end=max(item.get("start",now),incoming.get("ended") or incoming.get("updated") or now)
                item["end"]=fallback_end
                item["duration"]=max(0,fallback_end-item.get("start",fallback_end))
            elif "duration" not in item:
                item["duration"]=max(0,item["end"]-item.get("start",item["end"]))
            spans.append(item)
    worked=sum(s.get("duration",0) for s in spans if s.get("work"))
    ended=max((s.get("end",0) for s in spans),default=incoming.get("ended") or now)
    doc=dict(incoming)
    doc.update(kind="run",intervals=spans,worked=worked,ended=ended,recorded=now,updated=now,
               revision=doc.get("revision",0)+1,adjudicated=mode,adjudicatedAt=now,
               originalIntervals=raw_spans)
    return doc

def lookup(db,device,key,*,admin=False):
    if admin:
        note=db.execute("SELECT * FROM sync_conflicts WHERE id=? AND closed=0",(key,)).fetchone()
    else:
        note=db.execute("SELECT c.* FROM sync_conflicts c JOIN sync_ack a ON c.id=a.op WHERE c.id=? AND a.device=? AND c.closed=0",(key,device)).fetchone()
    if note:
        head=db.execute("SELECT * FROM sync_changes WHERE uid=? ORDER BY seq DESC LIMIT 1",(note["uid"],)).fetchone()
        return dict(id=key,kind="note",version=head["seq"] if head else 0,current=wire(head) if head else None,incoming=json.loads(note["doc"]))
    if admin:
        item=db.execute("SELECT * FROM sync_obj_pending WHERE op=? AND closed=0",(key,)).fetchone()
    else:
        item=db.execute("SELECT c.* FROM sync_obj_pending c JOIN sync_obj_receipts a ON a.op=c.op WHERE c.op=? AND a.device=? AND c.closed=0",(key,device)).fetchone()
    if not item:raise ValueError("冲突已处理或不可访问")
    head=db.execute("SELECT * FROM sync_obj WHERE uid=? ORDER BY seq DESC LIMIT 1",(item["uid"],)).fetchone()
    incoming=json.loads(item["body"])
    detail=dict(id=key,kind=incoming["kind"],version=head["seq"] if head else 0,current=json.loads(head["doc"]) if head else None,incoming=incoming)
    if incoming["kind"] in ("active","run"):
        detail["overlappingRuns"]=_overlapping_runs(db,incoming)
    return detail

def adjudicate_timer(db,device,key,item,choice,custom_intervals=None):
    if choice=="keep_current":
        db.execute("UPDATE sync_obj_pending SET closed=1 WHERE op=?",(key,))
        return {"ok":True,"mode":"keep_current"}
    if choice=="accept_incoming":
        if (item["current"] or {}).get("kind")=="active":
            raise ValueError("当前仍有执行设备，请先在原设备结束计时再裁决")
        doc=_freeze_run(item["incoming"],"incoming")
        ack=objects.commit(db,device,dict(op=guid(),doc=doc,base=item["version"]),adjudicated=True)
        if ack["conflict"]:raise ValueError("执行状态已变化，请重新比较")
        db.execute("UPDATE sync_obj_pending SET closed=1 WHERE op=?",(key,))
        return {"ok":True,"mode":"accept_incoming","runId":doc["id"]}
    if choice=="keep_both":
        doc=_freeze_run(item["incoming"],"both")
        doc["id"]=guid()
        ack=objects.commit(db,device,dict(op=guid(),doc=doc,base=0),adjudicated=True)
        if ack["conflict"]:raise ValueError("执行状态已变化，请重新比较")
        db.execute("UPDATE sync_obj_pending SET closed=1 WHERE op=?",(key,))
        return {"ok":True,"mode":"keep_both","runId":doc["id"]}
    if choice=="custom_intervals":
        doc=_freeze_run(item["incoming"],"manual",custom_intervals=custom_intervals)
        if item["current"] is not None:
            doc["id"]=guid()
            base=0
        else:
            base=item["version"]
        ack=objects.commit(db,device,dict(op=guid(),doc=doc,base=base),adjudicated=True)
        if ack["conflict"]:raise ValueError("执行状态已变化，请重新比较")
        db.execute("UPDATE sync_obj_pending SET closed=1 WHERE op=?",(key,))
        return {"ok":True,"mode":"custom_intervals","runId":doc["id"]}
    raise ValueError("计时裁决选项无效")

def handle(db,device,data,*,admin=False):
    key=data.get("id")
    if not key:
        if admin:
            sql="SELECT id FROM sync_conflicts WHERE closed=0 UNION ALL SELECT op FROM sync_obj_pending WHERE closed=0"
            return {"items":[r[0] for r in db.execute(sql)]}
        sql="""SELECT c.id FROM sync_conflicts c JOIN sync_ack a ON a.op=c.id WHERE a.device=? AND c.closed=0
            UNION ALL SELECT c.op FROM sync_obj_pending c JOIN sync_obj_receipts a ON a.op=c.op WHERE a.device=? AND c.closed=0"""
        return {"items":[r[0] for r in db.execute(sql,(device,device))]}
    item=lookup(db,device,key,admin=admin);choice=data.get("choice")
    if choice is None:return item
    if data.get("version")!=item["version"]:raise ValueError("资料已变化，请重新比较")
    if item["kind"] in ("active","run"):
        return adjudicate_timer(db,device,key,item,choice,data.get("intervals"))
    if item["kind"]=="handoff":
        if choice=="keep_current":
            db.execute("UPDATE sync_obj_pending SET closed=1 WHERE op=?",(key,))
            return {"ok":True,"mode":"keep_current"}
        raise ValueError("交接冲突请先在原设备确认状态，或选择保留当前状态")
    if choice not in ("current","incoming","merge"):raise ValueError("选择无效")
    d=item["incoming"] if choice=="incoming" else item["current"]
    if d is None:raise ValueError("当前版本不存在")
    if choice=="merge":
        field="body" if item["kind"] in ("note","review") else "title" if item["kind"]=="task" else ""
        if not field or not isinstance(data.get("text"),str):raise ValueError("此类型不支持文本合并")
        d[field]=data["text"];d["deleted"]=0
    if item["kind"]=="note":
        apply(db,d["id"],d)
        db.execute("UPDATE sync_conflicts SET closed=1 WHERE id=?",(key,))
    else:
        ack=objects.commit(db,device,dict(op=guid(),doc=d,base=item["version"]))
        if ack["conflict"]:raise ValueError("请重新比较")
        db.execute("UPDATE sync_obj_pending SET closed=1 WHERE op=?",(key,))
    return {"ok":True}

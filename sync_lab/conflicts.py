"""Compare-and-swap resolution for the paired device's own conflicts."""
import json
import objects
from journal import apply,guid,wire

def lookup(db,device,key):
    note=db.execute("SELECT c.* FROM sync_conflicts c JOIN sync_ack a ON c.id=a.op WHERE c.id=? AND a.device=? AND c.closed=0",(key,device)).fetchone()
    if note:
        head=db.execute("SELECT * FROM sync_changes WHERE uid=? ORDER BY seq DESC LIMIT 1",(note["uid"],)).fetchone()
        return dict(id=key,kind="note",version=head["seq"] if head else 0,current=wire(head) if head else None,incoming=json.loads(note["doc"]))
    item=db.execute("SELECT c.* FROM sync_obj_pending c JOIN sync_obj_receipts a ON a.op=c.op WHERE c.op=? AND a.device=? AND c.closed=0",(key,device)).fetchone()
    if not item:raise ValueError("冲突已处理或不可访问")
    head=db.execute("SELECT * FROM sync_obj WHERE uid=? ORDER BY seq DESC LIMIT 1",(item["uid"],)).fetchone()
    incoming=json.loads(item["body"])
    return dict(id=key,kind=incoming["kind"],version=head["seq"] if head else 0,current=json.loads(head["doc"]) if head else None,incoming=incoming)

def handle(db,device,data):
    key=data.get("id")
    if not key:
        sql="""SELECT c.id FROM sync_conflicts c JOIN sync_ack a ON a.op=c.id WHERE a.device=? AND c.closed=0
            UNION ALL SELECT c.op FROM sync_obj_pending c JOIN sync_obj_receipts a ON a.op=c.op WHERE a.device=? AND c.closed=0"""
        return {"items":[r[0] for r in db.execute(sql,(device,device))]}
    item=lookup(db,device,key);choice=data.get("choice")
    if choice is None:return item
    if data.get("version")!=item["version"]:raise ValueError("资料已变化，请重新比较")
    if item["kind"] in ("active","run","handoff"):raise ValueError("执行权冲突需核对两台设备的记录")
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

import copy,ctypes,hashlib,time,uuid
from journal import guid
from objects import commit

def stamp():
    # Same boot GUID source as the Windows desktop timer.
    ticks=ctypes.windll.kernel32.GetTickCount64;ticks.restype=ctypes.c_ulonglong
    info=ctypes.create_string_buffer(128)
    status=ctypes.windll.ntdll.NtQuerySystemInformation(90,info,len(info),None)
    return round(time.time()*1000),ticks(),info.raw[:16].hex() if status==0 else ""

def length(s,t):
    if "duration" in s:return s["duration"]
    return max(0,t[1]-s["elapsed"] if t[2] and s.get("windowsBoot")==t[2] else t[0]-s["start"])

def save(db,d,base):
    d["updated"]=round(time.time()*1000);d["revision"]=d.get("revision",0)+1
    ack=commit(db,"windows",dict(op=guid(),base=base,doc=d))
    if ack["conflict"]:raise ValueError("执行或版本已变化，请刷新")
    return ack

def span(work,t):return dict(id=guid(),work=work,start=t[0],elapsed=t[1],boot=-1,windowsBoot=t[2],device="windows")
def active(db):
    return db.execute("SELECT * FROM sync_obj WHERE kind='active' AND seq IN(SELECT max(seq) FROM sync_obj GROUP BY uid)").fetchone()

def start(db,task,target=0,policy="stop",previous=None):
    if active(db):raise ValueError("请先结束当前执行")
    t=stamp()
    d=dict(id=guid(),kind="active",task=task,target=target,policy=policy,created=t[0],deleted=0,intervals=[span(True,t)])
    if previous:d["predecessor"]=previous
    save(db,d,0)

def transition(db,op,target_device=None):
    import json
    r=active(db)
    if not r or r["owner"]!="windows":raise ValueError("此设备没有执行控制权")
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='timer_run'").fetchone() and db.execute("SELECT 1 FROM timer_run WHERE replace(id,'-','')=? AND end IS NULL",(r["uid"].replace("-",""),)).fetchone():
        if op=="tick":return
        raise ValueError("此执行由电脑待办页管理，请在那里操作")
    d=json.loads(r["doc"]);t=stamp();s=d["intervals"][-1];n=length(s,t)
    worked=sum(length(v,t) for v in d["intervals"] if v["work"])
    due=d["target"] and worked>=d["target"] and not d.get("expired")
    if op=="tick" and not due:return
    if due:
        d["expired"]=True
        if d["policy"]!="continue":
            n=max(0,n-(worked-d["target"]));worked=d["target"];op="complete" if d["policy"]=="complete" else "end"
        elif op=="tick":save(db,d,r["seq"]);return
    if op=="pause" and not s["work"] or op=="resume" and s["work"]:return
    s.update(duration=n,end=s["start"]+n)
    if op in ("pause","resume"):d["intervals"].append(span(op=="resume",t))
    else:
        d.update(kind="run",ended=s["end"],recorded=t[0],worked=worked)
        if op=="complete":
            task=db.execute("SELECT * FROM sync_obj WHERE uid=? ORDER BY seq DESC LIMIT 1",(d["task"],)).fetchone()
            td=json.loads(task["doc"]);td["completed"]=s["end"];save(db,td,task["seq"])
    save(db,d,r["seq"])
    if op=="offer":
        save(db,dict(id=guid(),kind="handoff",created=t[0],deleted=0,task=d["task"],predecessor=d["id"],targetDevice=target_device,
                remaining=max(0,d["target"]-worked),policy=d["policy"],state="offered"),0)

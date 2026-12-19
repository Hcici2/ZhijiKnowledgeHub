"""Local focus clock. All persisted timestamps are Unix seconds; boundaries are half-open."""
import calendar
import json
import os
import sqlite3
import time
import sys
from datetime import date, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator


class Action(BaseModel):
    action: Literal['start', 'pause', 'resume', 'stop', 'complete']
    op_id: UUID
    run_id: str | None = None
    seconds: int | None = Field(default=None, ge=1, le=31536000)
    policy: Literal['stop', 'complete', 'continue'] = 'stop'


class Plan(BaseModel):
    start: int | None = Field(default=None, ge=0, le=253402214400)
    end: int | None = Field(default=None, ge=0, le=253402214400)
    remind: int | None = Field(default=None, ge=0, le=253402214400)

    @model_validator(mode='after')
    def valid(self):
        if (self.start is None) != (self.end is None) or (self.start is not None and self.end <= self.start):
            raise ValueError('计划结束须晚于开始')
        return self


class Correction(BaseModel):
    interval_id: int
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=500)
    op_id: UUID


def migrate(conn):
    # Executed within the caller's schema transaction. Never call executescript here.
    definitions = [
        """CREATE TABLE IF NOT EXISTS timer_task(task_id INTEGER PRIMARY KEY REFERENCES note_tasks(id) ON DELETE CASCADE,
           uid TEXT UNIQUE NOT NULL DEFAULT (lower(hex(randomblob(16)))), start INTEGER, end INTEGER, remind INTEGER, notified INTEGER)""",
        """CREATE TABLE IF NOT EXISTS timer_run(id TEXT PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES note_tasks(id) ON DELETE CASCADE,
           start INTEGER NOT NULL, end INTEGER, state TEXT NOT NULL, seconds INTEGER, policy TEXT NOT NULL, fired INTEGER NOT NULL DEFAULT 0)""",
        "CREATE UNIQUE INDEX IF NOT EXISTS single_focus ON timer_run((1)) WHERE end IS NULL",
        "CREATE INDEX IF NOT EXISTS task_runs ON timer_run(task_id,start)",
        """CREATE TABLE IF NOT EXISTS timer_clock(run_id TEXT PRIMARY KEY REFERENCES timer_run(id) ON DELETE CASCADE,
           boot TEXT NOT NULL, epoch_offset REAL NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS timer_interval(id INTEGER PRIMARY KEY,run_id TEXT NOT NULL REFERENCES timer_run(id) ON DELETE CASCADE,
           kind TEXT NOT NULL,start INTEGER NOT NULL,end INTEGER)""",
        "CREATE INDEX IF NOT EXISTS run_intervals ON timer_interval(run_id,id)",
        """CREATE TABLE IF NOT EXISTS timer_event(id INTEGER PRIMARY KEY,op_id TEXT UNIQUE NOT NULL, run_id TEXT,task_id INTEGER,
           kind TEXT NOT NULL, effective INTEGER NOT NULL, written INTEGER NOT NULL, detail TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS timer_task_events ON timer_event(task_id,id)",
        "INSERT OR IGNORE INTO timer_task(task_id) SELECT id FROM note_tasks",
        """CREATE TRIGGER IF NOT EXISTS focus_task_id AFTER INSERT ON note_tasks BEGIN
           INSERT INTO timer_task(task_id) VALUES(NEW.id); END""",
    ]
    for sql in definitions:
        conn.execute(sql)
    task_cols = {row[1] for row in conn.execute("PRAGMA table_info(note_tasks)")}
    if "deleted_at" not in task_cols:
        conn.execute("ALTER TABLE note_tasks ADD COLUMN deleted_at TEXT")
    for name, condition, predicate in [
        ('task_complete','AFTER UPDATE OF completed_at ON note_tasks WHEN NEW.completed_at IS NOT NULL AND OLD.completed_at IS NULL','task_id=NEW.id'),
        ('task_soft_delete','AFTER UPDATE OF deleted_at ON note_tasks WHEN NEW.deleted_at IS NOT NULL AND OLD.deleted_at IS NULL','task_id=NEW.id'),
        ('note_trash','AFTER UPDATE OF deleted_at ON records WHEN NEW.deleted_at IS NOT NULL AND OLD.deleted_at IS NULL','task_id IN(SELECT id FROM note_tasks WHERE record_id=NEW.id)'),
        ('task_remove','BEFORE DELETE ON note_tasks','task_id=OLD.id'),
    ]:
        conn.execute(f"""CREATE TRIGGER IF NOT EXISTS focus_{name} {condition} BEGIN
          INSERT INTO timer_event(op_id,run_id,task_id,kind,effective,written,detail)
            SELECT lower(hex(randomblob(16))),id,task_id,'stop',unixepoch(),unixepoch(),'{{}}' FROM timer_run WHERE {predicate} AND end IS NULL;
          UPDATE timer_interval SET end=max(start,unixepoch()) WHERE end IS NULL AND run_id IN
            (SELECT id FROM timer_run WHERE {predicate} AND end IS NULL);
          UPDATE timer_run SET end=(SELECT max(end) FROM timer_interval WHERE run_id=timer_run.id),state='ended'
            WHERE {predicate} AND end IS NULL; END""")


# Keep elapsed time stable across manual wall-clock adjustments in this process.
# Windows uses GetTickCount64 here because its count includes suspended time.
if sys.platform == 'win32':
    from ctypes import windll, c_ulonglong, create_string_buffer, byref, c_ulong
    windll.kernel32.GetTickCount64.restype = c_ulonglong
    def elapsed():
        return windll.kernel32.GetTickCount64() / 1000
    # SYSTEM_BOOT_ENVIRONMENT_INFORMATION begins with a GUID that survives
    # process restarts but changes when Windows boots.
    _boot_info = create_string_buffer(32)
    _size = c_ulong()
    _boot_status = windll.ntdll.NtQuerySystemInformation(90, _boot_info, len(_boot_info), byref(_size))
    BOOT = _boot_info.raw[:16].hex() if _boot_status == 0 else ''
else:
    elapsed = time.monotonic
    BOOT = ''
_clock_offset = time.time() - elapsed()

def stamp(db=None):
    if db is not None and BOOT:
        anchor = db.execute("""SELECT c.epoch_offset FROM timer_clock c JOIN timer_run r ON r.id=c.run_id
            WHERE r.end IS NULL AND c.boot=?""",(BOOT,)).fetchone()
        if anchor is not None:
            return int(anchor[0]+elapsed())
        return int(time.time())
    return int(_clock_offset + elapsed())


def event(db, key, rid, tid, kind, effective, now, detail=None):
    db.execute('INSERT INTO timer_event(op_id,run_id,task_id,kind,effective,written,detail) VALUES(?,?,?,?,?,?,?)',
               (key,rid,tid,kind,effective,now,json.dumps(detail or {},ensure_ascii=False)))


def active(db):
    return db.execute('SELECT r.*,t.title FROM timer_run r JOIN note_tasks t ON t.id=r.task_id WHERE r.end IS NULL').fetchone()


def task(db, tid):
    row = db.execute('SELECT t.* FROM note_tasks t LEFT JOIN records r ON r.id=t.record_id WHERE t.id=? AND t.deleted_at IS NULL AND (t.record_id IS NULL OR r.deleted_at IS NULL)',(tid,)).fetchone()
    if not row:
        raise HTTPException(404,'待办不存在')
    return row


def describe(db, row, now):
    if not row:
        return None
    result = dict(row)
    intervals = [dict(i) for i in db.execute('SELECT id,kind,start,end FROM timer_interval WHERE run_id=? ORDER BY id',(row['id'],))]
    result.update(intervals=intervals,work=0,pause=0)
    for i in intervals:
        result[i['kind']] += max(0,(now if i['end'] is None else i['end'])-i['start'])
    result['span'] = max(0,(result['end'] if result['end'] is not None else now)-result['start'])
    return result


def finish(db,r,at,complete):
    db.execute('UPDATE timer_interval SET end=max(start,?) WHERE run_id=? AND end IS NULL',(at,r['id']))
    db.execute("UPDATE timer_run SET end=?,state='ended' WHERE id=?",(at,r['id']))
    if complete:
        completed = datetime.fromtimestamp(at).astimezone().isoformat(timespec='seconds')
        db.execute("UPDATE note_tasks SET completed_at=COALESCE(completed_at,?) WHERE id=?",(completed,r['task_id']))


def reconcile(db,now,wall=None):
    written=now if wall is None else wall
    r=active(db)
    if r and r['state']=='running' and r['seconds'] and not r['fired']:
        i=db.execute('SELECT start FROM timer_interval WHERE run_id=? AND end IS NULL',(r['id'],)).fetchone()
        used=db.execute("SELECT coalesce(sum(end-start),0) FROM timer_interval WHERE run_id=? AND kind='work' AND end IS NOT NULL",(r['id'],)).fetchone()[0]
        due=i['start']+max(0,r['seconds']-used)
        if now>=due:
            db.execute('UPDATE timer_run SET fired=1 WHERE id=?',(r['id'],))
            if r['policy']!='continue':
                finish(db,r,due,r['policy']=='complete')
            event(db,'due:'+r['id'],r['id'],r['task_id'],'due',due,written,{'message':r['title']+' · 倒计时结束'})
    for p in db.execute("""SELECT p.*,t.title FROM timer_task p JOIN note_tasks t ON t.id=p.task_id LEFT JOIN records r ON r.id=t.record_id
        WHERE p.remind<=? AND p.notified IS NULL AND t.completed_at IS NULL AND t.deleted_at IS NULL AND (t.record_id IS NULL OR r.deleted_at IS NULL)""",(written,)).fetchall():
        db.execute('UPDATE timer_task SET notified=? WHERE task_id=?',(written,p['task_id']))
        event(db,str(uuid4()),None,p['task_id'],'reminder',p['remind'],written,{'message':p['title']+' · 计划提醒'})


def apply(db,tid,cmd,now):
    fingerprint=cmd.model_dump(mode='json')
    previous=db.execute('SELECT task_id,detail FROM timer_event WHERE op_id=?',(str(cmd.op_id),)).fetchone()
    if previous:
        if previous['task_id']!=tid or json.loads(previous['detail'])!=fingerprint:
            raise HTTPException(409,'操作编号已用于其他请求')
        return
    t=task(db,tid)
    r=active(db)
    if cmd.action=='start':
        if r: raise HTTPException(409,'当前计时任务：'+r['title'])
        if t['completed_at']: raise HTTPException(409,'任务已经完成')
        rid=str(uuid4())
        try:
            db.execute("INSERT INTO timer_run(id,task_id,start,state,seconds,policy) VALUES(?,?,?,'running',?,?)",(rid,tid,now,cmd.seconds,cmd.policy))
        except sqlite3.IntegrityError as exc:
            if str(exc) == '已有设备正在计时，请先完成交接':
                raise HTTPException(409, str(exc)) from exc
            raise
        db.execute("INSERT INTO timer_clock VALUES(?,?,?)",(rid,BOOT,now-elapsed()))
        db.execute("INSERT INTO timer_interval(run_id,kind,start) VALUES(?,'work',?)",(rid,now))
    else:
        if not r or r['task_id']!=tid or r['id']!=cmd.run_id: raise HTTPException(409,'此执行已变更，请刷新')
        rid=r['id']
        start=db.execute('SELECT start FROM timer_interval WHERE run_id=? AND end IS NULL',(rid,)).fetchone()[0]
        if now<start: raise HTTPException(409,'系统时钟已回拨，请校准时间后重试')
        if cmd.action in ('stop','complete'):
            finish(db,r,now,cmd.action=='complete')
        else:
            pause=cmd.action=='pause'
            if pause!=(r['state']=='running'): raise HTTPException(409,'计时状态已经改变')
            db.execute('UPDATE timer_interval SET end=? WHERE run_id=? AND end IS NULL',(now,rid))
            db.execute('INSERT INTO timer_interval(run_id,kind,start) VALUES(?,?,?)',(rid,'pause' if pause else 'work',now))
            db.execute('UPDATE timer_run SET state=? WHERE id=?',('paused' if pause else 'running',rid))
    event(db,str(cmd.op_id),rid,tid,cmd.action,now,now,fingerprint)


def correct(db,rid,c,now):
    previous=db.execute('SELECT run_id,detail FROM timer_event WHERE op_id=?',(str(c.op_id),)).fetchone()
    if previous:
        if previous['run_id']==rid and json.loads(previous['detail']).get('after')==c.model_dump(mode='json'): return
        raise HTTPException(409,'更正编号已使用')
    i=db.execute('SELECT i.*,r.task_id,r.end finished FROM timer_interval i JOIN timer_run r ON r.id=i.run_id WHERE i.id=? AND r.id=?',(c.interval_id,rid)).fetchone()
    if not i or i['finished'] is None: raise HTTPException(409,'请先结束计时')
    if not c.reason.strip() or not 0<=c.start<=c.end<=now: raise HTTPException(422,'更正时段或理由无效')
    overlap=db.execute('SELECT 1 FROM timer_interval WHERE id!=? AND start<? AND coalesce(end,?)>? LIMIT 1',(i['id'],c.end,now,c.start)).fetchone()
    if overlap: raise HTTPException(409,'与现有计时时段重叠')
    db.execute('UPDATE timer_interval SET start=?,end=? WHERE id=?',(c.start,c.end,i['id']))
    db.execute('UPDATE timer_run SET start=(SELECT min(start) FROM timer_interval WHERE run_id=?),end=(SELECT max(end) FROM timer_interval WHERE run_id=?) WHERE id=?',(rid,rid,rid))
    event(db,str(c.op_id),rid,i['task_id'],'correct',now,now,{'before':dict(i),'after':c.model_dump(mode='json')})


def _work_spans(db,low,high,now):
    """Read-only union. Never project an imported execution into the native timer."""
    rows=db.execute("""SELECT i.start,coalesce(i.end,?) stop,i.run_id,i.id interval_id,
        t.id task_id,t.title,t.record_id FROM timer_interval i
        JOIN timer_run r ON r.id=i.run_id JOIN note_tasks t ON t.id=r.task_id
        WHERE i.kind='work' AND i.start<? AND coalesce(i.end,?)>?""",(now,high,now,low))
    excluded=set()
    spans=[]
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_native_ids'").fetchone():
        tasks={r['uid']:r for r in db.execute("""SELECT m.uid,t.id task_id,t.title,t.record_id
            FROM sync_native_ids m JOIN note_tasks t ON t.id=m.local WHERE m.kind='note_tasks'""")}
        # Even a closed rejection has a preserved local history. It may count
        # only via an accepted journal revision (including a manual ruling).
        excluded={r[0] for r in db.execute("""SELECT m.local FROM sync_obj_pending p
            JOIN sync_obj_receipts r ON r.op=p.op JOIN sync_native_ids m ON m.uid=p.uid
            WHERE m.kind='timer_run' AND r.device='windows'""")}
        fresh={r[0] for r in db.execute("""SELECT local FROM sync_native_queue
            WHERE tab IN ('timer_run','timer_interval')""")}
        for uid,local,raw in db.execute("""SELECT h.uid,m.local,h.doc FROM sync_obj h
                LEFT JOIN sync_native_ids m ON m.kind='timer_run' AND m.uid=h.uid
                WHERE h.kind='run' AND h.seq=(SELECT max(seq) FROM sync_obj WHERE uid=h.uid)"""):
            if local in fresh and local not in excluded:
                continue  # locally corrected, still awaiting journal capture
            if local is not None:
                excluded.add(local)
            run=json.loads(raw)
            task=tasks.get(run.get("task"))
            if task is None or run.get("deleted") or run.get("heldOverlap"):
                continue
            for s in run.get("intervals",[]):
                a,b=s.get("start"),s.get("end")
                if s.get("work") is not True or type(a) is not int or type(b) is not int or not 0<=a<b:
                    continue
                if a<high*1000 and b>low*1000:
                    spans.append((a,b,uid,str(s.get("id") or ""),task))
    for row in rows:
        if row["run_id"] not in excluded:
            spans.append((row["start"]*1000,row["stop"]*1000,row["run_id"],"local:"+str(row["interval_id"]),row))

    # Both clients use the same deterministic ordering and half-open union.
    # Keeping two overlapping histories must not double-count working time.
    seen=set()
    cursor=low*1000
    for a,b,run,interval,task in sorted(spans,key=lambda s:s[:4]):
        if interval and interval in seen:
            continue
        seen.add(interval)
        if b>cursor and a<b:
            yield max(a,cursor),b,task
            cursor=b


def stats(db,day,now):
    monday=day-timedelta(days=day.weekday())
    month=day.replace(day=1)
    last=day.replace(day=calendar.monthrange(day.year,day.month)[1])
    low=min(monday,month)
    high=max(last,monday+timedelta(days=6))
    def midnight(d): return int(datetime.combine(d,datetime.min.time()).timestamp())
    spans=list(_work_spans(db,midnight(low),midnight(high+timedelta(days=1)),now))
    days={}
    items={}
    cursor=low
    while cursor<=high:
        a,b=midnight(cursor)*1000,midnight(cursor+timedelta(days=1))*1000
        total=0
        for start,stop,row in spans:
            elapsed=max(0,min(stop,b)-max(start,a))
            total+=elapsed
            if cursor==day and elapsed:
                item=items.setdefault(row['task_id'],{k:row[k] for k in ('task_id','title','record_id')})
                item['seconds']=item.get('seconds',0)+elapsed
        days[cursor.isoformat()]=total//1000
        cursor+=timedelta(days=1)
    for item in items.values():
        item['seconds']//=1000
    return dict(days=days,items=list(items.values()),day=days[day.isoformat()],
        week=sum(days[(monday+timedelta(days=i)).isoformat()] for i in range(7)),
        month=sum(v for k,v in days.items() if month.isoformat()<=k<=last.isoformat()))


def timer_router(get_db,auth):
    router=APIRouter(prefix='/api/timer',dependencies=[Depends(auth)])
    def transact(fn):
        with get_db() as db:
            db.execute('BEGIN IMMEDIATE')
            now=stamp(db)
            reconcile(db,now,int(time.time()))
            return fn(db,now)
    @router.get('')
    def status():
        def snapshot(db,now):
            notices=[{'id':r['id'],'task_id':r['task_id'],'message':json.loads(r['detail'])['message'],'at':r['effective'],'written':r['written']} for r in db.execute(
                "SELECT * FROM timer_event WHERE kind IN ('due','reminder') ORDER BY id DESC LIMIT 20")]
            return dict(active=describe(db,active(db),now),now=now,notices=notices,native_sound=os.getenv('ZHIJI_NATIVE_SOUND')=='1')
        return transact(snapshot)
    @router.post('/tasks/{tid}/action')
    def action(tid:int,cmd:Action):
        return transact(lambda db,now:apply(db,tid,cmd,now))
    @router.get('/tasks/{tid}')
    def history(tid:int):
        def read(db,now):
            current_task=task(db,tid)
            runs=[describe(db,r,now) for r in db.execute('SELECT r.*,t.title FROM timer_run r JOIN note_tasks t ON t.id=r.task_id WHERE task_id=? ORDER BY start DESC,r.rowid DESC',(tid,))]
            plan=db.execute('SELECT start,end,remind FROM timer_task WHERE task_id=?',(tid,)).fetchone()
            events=[dict(r) for r in db.execute('SELECT run_id,kind,effective,written,detail FROM timer_event WHERE task_id=? ORDER BY id DESC',(tid,))]
            # Remote runs affect totals only. They are neither editable intervals
            # nor active executions on this device.
            total=sum(r["work"] for r in runs)
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='sync_native_ids'").fetchone():
                total=sum(b-a for a,b,t in _work_spans(db,0,253402300800,now) if t["task_id"]==tid)//1000
            return dict(completed_at=current_task['completed_at'],runs=runs,total_seconds=total,
                        plan=dict(plan) if plan else None,events=events,now=now)
        return transact(read)
    @router.put('/tasks/{tid}/plan')
    def plan(tid:int,p:Plan):
        def write(db,now):
            task(db,tid)
            db.execute("""INSERT INTO timer_task(task_id,start,end,remind) VALUES(?,?,?,?)
                ON CONFLICT(task_id) DO UPDATE SET start=excluded.start,end=excluded.end,
                notified=CASE WHEN timer_task.remind IS excluded.remind THEN timer_task.notified ELSE NULL END,
                remind=excluded.remind""",(tid,p.start,p.end,p.remind))
        return transact(write)
    @router.post('/runs/{rid}/correct')
    def correction(rid:str,c:Correction):
        return transact(lambda db,now:correct(db,rid,c,now))
    @router.get('/stats')
    def statistics(day:date):
        return transact(lambda db,now:stats(db,day,now))
    return router

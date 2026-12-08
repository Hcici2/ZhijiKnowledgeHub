"""Standalone Windows sync candidate. All data stays under a separate per-user lab folder."""
import os
import socket
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
from pathlib import Path
import time,json,hashlib,uuid,datetime
import objects,focus,workbench,queue,webbrowser,native_rows
import blobs
from tkinter import filedialog
from journal import transaction,apply,wire,guid
from service import Service,private_address,enable

def main():
    root=tk.Tk();root.title("知己 · 局域网同步测试");root.geometry("810x680")
    folder=Path(os.environ["LOCALAPPDATA"])/"ZhijiSyncLab001"
    folder.mkdir(exist_ok=True);api=workbench.load(folder);dbpath=api.DB_PATH;enable(dbpath)
    events=queue.Queue();origin,backend=workbench.serve(api,events)
    with transaction(dbpath) as db:objects.install(db);native_rows.install(db)
    service=None
    def guarded(fn):
        def call():
            try:fn()
            except Exception as exc:messagebox.showerror("操作未完成",str(exc))
        return call
    addresses=[]
    for addr in socket.gethostbyname_ex(socket.gethostname())[2]:
        try:private_address(addr);addresses.append(addr)
        except ValueError:pass
    addresses.sort(key=lambda s: (not s.startswith("192.168."),s))
    address=tk.StringVar(value=next((s for s in addresses if not s.startswith("127.")),"127.0.0.1"))
    tk.Label(root,text="设备与同步",font=("Microsoft YaHei UI",18)).pack(anchor="w",padx=16,pady=10)
    tk.Label(root,text="隔离测试资料库 · 仅使用合成笔记").pack(anchor="w",padx=16)
    line=ttk.Frame(root);line.pack(fill="x",padx=16,pady=6)
    ttk.Button(line,text="打开测试知识库",command=lambda:webbrowser.open(origin)).pack(side="right")
    ttk.Combobox(line,textvariable=address,values=addresses,width=18).pack(side="left")
    invite=tk.StringVar()
    def start():
        nonlocal service
        if not service:service=Service(folder,address.get(),38463,dbpath)
        invite.set(service.invitation())
    ttk.Button(line,text="允许一台手机配对（3 分钟）",command=guarded(start)).pack(side="left")
    ttk.Entry(root,textvariable=invite).pack(fill="x",padx=16)
    tabs=ttk.Notebook(root);tabs.pack(fill="both",expand=True,padx=16,pady=10)
    page=ttk.Frame(tabs);tabs.add(page,text="测试笔记")
    listing=tk.Listbox(page,height=6,exportselection=False);listing.pack(fill="x");ids=[];selected=[None,0]
    title=ttk.Entry(page);title.pack(fill="x");body=tk.Text(page,height=9,wrap="word");body.pack(fill="both",expand=True)
    def display(event=None):
        if not listing.curselection():return
        uid=ids[listing.curselection()[0]]
        with transaction(dbpath) as db:r=db.execute("SELECT * FROM sync_changes WHERE uid=? ORDER BY seq DESC LIMIT 1",(uid,)).fetchone()
        selected[:]=[uid,r["seq"]];title.delete(0,"end");title.insert(0,r["title"]);body.delete("1.0","end");body.insert("1.0",r["body"])
    listing.bind("<<ListboxSelect>>",display)
    def fresh():
        selected[:]=[None,0];title.delete(0,"end");body.delete("1.0","end");title.focus()
    def save(trash=False):
        now=int(time.time()*1000)
        with transaction(dbpath) as db:
            uid,base=selected
            r=db.execute("SELECT * FROM sync_changes WHERE uid=? ORDER BY seq DESC LIMIT 1",(uid,)).fetchone()
            if r and r["seq"]!=base:raise ValueError("手机已修改这篇笔记。请保留当前输入并重新读取。")
            doc=wire(r) if r else dict(id=guid(),category="待整理",tags="",created=now,deleted=0)
            doc.update(title=title.get(),body=body.get("1.0","end-1c"),updated=now,deleted=now if trash else 0)
            if not doc["body"].strip():raise ValueError("请填写正文")
            apply(db,doc["id"],doc)
        fresh();refresh()
    def attach():
        uid,base=selected
        if not uid:raise ValueError("请先选择一条已保存笔记")
        path=filedialog.askopenfilename(title="选择合成测试附件")
        if not path:return
        original=Path(path);h=blobs.ingest(folder,original)
        with transaction(dbpath) as db:
            r=db.execute("SELECT * FROM sync_changes WHERE uid=? ORDER BY seq DESC LIMIT 1",(uid,)).fetchone()
            if r["seq"]!=base:raise ValueError("笔记已变化，请刷新后重试")
            d=wire(r);d["files"].append(dict(id=guid(),name=original.name,hash=h));apply(db,uid,d)
        refresh();fresh()
    def export_file():
        if not selected[0]:return
        with transaction(dbpath) as db:
            r=db.execute("SELECT * FROM sync_changes WHERE uid=? ORDER BY seq DESC LIMIT 1",(selected[0],)).fetchone()
            files=wire(r)["files"]
        if not files:raise ValueError("此笔记暂无附件")
        index=simpledialog.askinteger("保存附件","选择序号："+chr(10)+chr(10).join(str(i+1)+" · "+f["name"] for i,f in enumerate(files)),minvalue=1,maxvalue=len(files))
        if index is None:return
        f=files[index-1];dest=filedialog.asksaveasfilename(initialfile=Path(f["name"]).name)
        if dest:
            import shutil
            shutil.copyfile(blobs.verified(folder,f["hash"]),dest)
    bar=ttk.Frame(page);bar.pack(fill="x")
    for text,fn in [("新建",fresh),("保存",save),("移入回收站",lambda:messagebox.askyesno("确认","移入回收站？") and save(True)),("添加附件",attach),("导出附件",export_file),("刷新列表",lambda:refresh())]:
        ttk.Button(bar,text=text,command=guarded(fn)).pack(side="left")
    manage=ttk.Frame(tabs);tabs.add(manage,text="设备与冲突");items=tk.Listbox(manage,height=8,exportselection=False);items.pack(fill="x");keys=[]
    compare=tk.Text(manage,height=12,wrap="word");compare.pack(fill="both",expand=True)
    chosen=[None,0]
    def compare_selected(e=None):
        chosen[:]=[None,0];compare.delete("1.0","end")
        if not items.curselection():return
        kind,key=keys[items.curselection()[0]]
        if kind=="peer":return
        if kind=="objConflict":
            with transaction(dbpath) as db:
                c=db.execute("SELECT * FROM sync_obj_pending WHERE op=?",(key,)).fetchone()
                r=db.execute("SELECT doc FROM sync_obj WHERE uid=? ORDER BY seq DESC LIMIT 1",(c["uid"],)).fetchone()
            compare.insert("end","当前版本"+chr(10)+(r[0] if r else "无")+chr(10)+"传入版本"+chr(10)+c["body"]);return
        with transaction(dbpath) as db:
            c=db.execute("SELECT * FROM sync_conflicts WHERE id=?",(key,)).fetchone()
            r=db.execute("SELECT * FROM sync_changes WHERE uid=? ORDER BY seq DESC LIMIT 1",(c["uid"],)).fetchone()
        chosen[:]=[key,r["seq"]];compare.insert("end","电脑版本\n"+json.dumps(wire(r),ensure_ascii=False,indent=2)+"\n手机版本\n"+json.dumps(json.loads(c["doc"]),ensure_ascii=False,indent=2))
    items.bind("<<ListboxSelect>>",compare_selected)
    def resolve(mode):
        if items.curselection() and keys[items.curselection()[0]][0]=="objConflict":return decide_obj(mode)
        key,version=chosen
        if not key:return
        with transaction(dbpath) as db:
            c=db.execute("SELECT * FROM sync_conflicts WHERE id=? AND closed=0",(key,)).fetchone()
            if not c:return
            r=db.execute("SELECT * FROM sync_changes WHERE uid=? ORDER BY seq DESC LIMIT 1",(c["uid"],)).fetchone()
            if r["seq"]!=version:raise ValueError("内容已变化，请重新比较")
            d=json.loads(c["doc"]) if mode=="手机" else wire(r)
            if mode=="合并":
                merged=simpledialog.askstring("合并正文","输入合并后的正文",initialvalue=d["body"])
                if merged is None:return
                d.update(body=merged,deleted=0)
            if not messagebox.askyesno("确认处理","使用此版本作为同步结果？"):return
            apply(db,c["uid"],d);db.execute("UPDATE sync_conflicts SET closed=1 WHERE id=?",(key,))
        refresh()
    def revoke():
        if items.curselection():
            kind,key=keys[items.curselection()[0]]
            if kind=="peer" and messagebox.askyesno("确认","撤销此设备的同步授权？"):
                with transaction(dbpath) as db:db.execute("DELETE FROM sync_devices WHERE id=?",(key,))
                refresh()
    controls=ttk.Frame(manage);controls.pack()
    for mode in ("电脑","手机","合并"):ttk.Button(controls,text="采用"+mode,command=guarded(lambda m=mode:resolve(m))).pack(side="left")
    ttk.Button(controls,text="解除配对",command=guarded(revoke)).pack(side="left")
    ttk.Button(controls,text="刷新",command=guarded(lambda:refresh())).pack(side="left")
    objpage=ttk.Frame(tabs);tabs.add(objpage,text="任务、回顾与历史")
    objs=tk.Listbox(objpage,height=8,exportselection=False);objs.pack(fill="x");objkeys=[]
    description=tk.Text(objpage,height=10,wrap="word");description.pack(fill="both",expand=True)
    def show_obj(event=None):
        description.delete("1.0","end")
        if objs.curselection():
            d=objkeys[objs.curselection()[0]]["doc"]
            description.insert("end",json.dumps(d,indent=2,ensure_ascii=False))
    objs.bind("<<ListboxSelect>>",show_obj)
    def store_obj(db,d,base):
        now=int(time.time()*1000);d["revision"]=d.get("revision",0)+1;d["updated"]=now
        return objects.commit(db,"windows",dict(op=guid(),base=base,doc=d))
    def edit_obj(kind):
        sel=objkeys[objs.curselection()[0]] if objs.curselection() else None
        with transaction(dbpath) as db:
            now=int(time.time()*1000)
            if kind=="edit":
                if not sel:return
                d=dict(sel["doc"]);base=sel["seq"]
                if d["kind"] not in ("task","review"):raise ValueError("本页只编辑任务与回顾")
            elif kind=="task":d=dict(kind=kind,id=guid(),created=now,deleted=0,note=selected[0] or "");base=0
            else:
                day=simpledialog.askstring("回顾日期","本地日期 YYYY-MM-DD",initialvalue=datetime.date.today().isoformat())
                if not day:return
                day=datetime.date.fromisoformat(day).isoformat()
                uid=str(uuid.UUID(bytes=hashlib.md5(("review:"+day).encode()).digest(),version=3))
                r=db.execute("SELECT * FROM sync_obj WHERE uid=? ORDER BY seq DESC LIMIT 1",(uid,)).fetchone()
                d=json.loads(r["doc"]) if r else dict(kind=kind,id=uid,day=day,created=now,deleted=0);base=r["seq"] if r else 0
            key="title" if d["kind"]=="task" else "body"
            value=simpledialog.askstring("编辑内容","任务名称" if key=="title" else "回顾正文",initialvalue=d.get(key,""))
            if value is None:return
            d[key]=value;store_obj(db,d,base)
        refresh()
    def decide_obj(which):
        import conflicts as conflict_api
        if not items.curselection():return
        kind,key=keys[items.curselection()[0]]
        if kind!="objConflict":return
        with transaction(dbpath) as db:
            item=conflict_api.lookup(db,"windows",key,admin=True)
            if item["kind"] in ("run","active"):
                mode_map={"电脑":"keep_current","手机":"accept_incoming","合并":"keep_both"}
                mode=mode_map.get(which,"keep_current")
                prompt={"keep_current":"保留电脑当前执行记录，归档冲突？","accept_incoming":"采用传入执行区间作为已结束历史记录？","keep_both":"保留双方各自执行区间为独立历史记录？"}[mode]
                if not messagebox.askyesno("计时区间裁决",prompt):return
                conflict_api.handle(db,"windows",dict(id=key,version=item["version"],choice=mode),admin=True)
            else:
                if not messagebox.askyesno("确认","确认处理此实体冲突？"):return
                choice={"电脑":"current","手机":"incoming","合并":"merge"}[which]
                text=None
                if choice=="merge":
                    base_doc=item["current"] or item["incoming"]
                    k="body" if "body" in base_doc else "title"
                    text=simpledialog.askstring("合并","输入合并内容",initialvalue=base_doc.get(k,""))
                    if text is None:return
                conflict_api.handle(db,"windows",dict(id=key,version=item["version"],choice=choice,text=text),admin=True)
        refresh()
    obar=ttk.Frame(objpage);obar.pack()
    for label,kind in (("新建任务","task"),("按日期写回顾","review"),("编辑选中项","edit")):
        ttk.Button(obar,text=label,command=guarded(lambda k=kind:edit_obj(k))).pack(side="left")
    ttk.Button(obar,text="刷新",command=guarded(lambda:refresh())).pack(side="left")
    def timer_action(op):
        if not objs.curselection():raise ValueError("请先选择任务、执行记录或交接请求")
        sel=objkeys[objs.curselection()[0]];d=sel["doc"]
        with transaction(dbpath) as db:
            if op=="start":
                if d["kind"]!="task" or d.get("completed") or d.get("deleted"):raise ValueError("请选择未完成的任务")
                minutes=simpledialog.askinteger("开始计时","倒计时分钟数（0 为正计时）",initialvalue=0,minvalue=0,maxvalue=525600)
                if minutes is None:return
                focus.start(db,d["id"],minutes*60000)
            elif op=="take":
                if d["kind"]!="handoff" or d.get("state")!="offered" or d.get("targetDevice")!="windows":raise ValueError("请选择发送到本机的交接")
                if not messagebox.askyesno("接管执行","从当前时间起由电脑继续执行？"):return
                d=dict(d,state="accepted");focus.save(db,d,sel["seq"]);focus.start(db,d["task"],d["remaining"],d["policy"],d["predecessor"])
            elif op=="offer":
                peers=db.execute("SELECT id FROM sync_devices ORDER BY last_seen DESC").fetchall()
                if not peers:raise ValueError("请先配对手机")
                index=simpledialog.askinteger("交给手机","选择设备序号："+chr(10)+chr(10).join(str(i+1)+" · "+r[0][:8] for i,r in enumerate(peers)),minvalue=1,maxvalue=len(peers))
                if index is None:return
                focus.transition(db,op,peers[index-1][0])
            else:
                live=focus.active(db)
                if not live or live["uid"]!=d["id"]:raise ValueError("请选择当前执行")
                focus.transition(db,op)
        refresh()
    timerbar=ttk.Frame(objpage);timerbar.pack()
    for text,op in (("开始","start"),("暂停","pause"),("继续","resume"),("结束","end"),("完成任务","complete"),("交给手机","offer"),("接管","take")):
        ttk.Button(timerbar,text=text,command=guarded(lambda o=op:timer_action(o))).pack(side="left")
    def tick():
        try:
            with transaction(dbpath) as db:
                live=focus.active(db)
                if live and live["owner"]=="windows":focus.transition(db,"tick")
        finally:root.after(1000,tick)
    def refresh():
        ids.clear();listing.delete(0,"end");items.delete(0,"end");keys.clear();chosen[:]=[None,0];compare.delete("1.0","end")
        with transaction(dbpath) as db:
            native_rows.drain(folder,db)
            for r in db.execute("SELECT * FROM sync_changes WHERE seq IN (SELECT max(seq) FROM sync_changes GROUP BY uid) ORDER BY seq DESC"):
                listing.insert("end",("［回收站］" if r["deleted"] else "")+(r["title"] or r["body"][:32]));ids.append(r["uid"])
            objs.delete(0,"end");objkeys.clear()
            for r in db.execute("SELECT * FROM sync_obj WHERE seq IN (SELECT max(seq) FROM sync_obj GROUP BY uid) ORDER BY seq DESC"):
                d=json.loads(r["doc"]);objkeys.append({"seq":r["seq"],"doc":d})
                label={"active":"执行中","run":"已结束","task":"任务","review":"每日回顾","history":"笔记历史"}.get(d["kind"],d["kind"])
                objs.insert("end",label+" · "+(d.get("title") or d.get("day") or d.get("document",{}).get("title") or d["id"][:8]))
            for r in db.execute("SELECT * FROM sync_obj_pending WHERE closed=0"):
                items.insert("end","实体冲突 · "+json.loads(r["body"])["kind"]);keys.append(("objConflict",r["op"]))
            for r in db.execute("SELECT * FROM sync_devices"):
                items.insert("end","设备 "+r["id"][:8]+" · "+(time.strftime("%H:%M:%S",time.localtime(r["last_seen"])) if r["last_seen"] else "已配对"));keys.append(("peer",r["id"]))
            for r in db.execute("SELECT * FROM sync_conflicts WHERE closed=0"):
                items.insert("end","待比较 · "+json.loads(r["doc"])["title"]);keys.append(("conflict",r["id"]))
    def poll_panel():
        while not events.empty():events.get_nowait();root.deiconify();root.lift();tabs.select(manage)
        root.after(350,poll_panel)
    refresh();root.after(350,poll_panel);root.after(1000,tick);root.mainloop()
    backend.should_exit=True
    if service:service.close()

if __name__=="__main__":main()

"""Bounded, hash-addressed resumable transfer for the isolated sync channel."""
import base64
import hashlib
import os
import re
import shutil
import threading
from pathlib import Path

CHUNK=65536
MAX=256*1024*1024
LOCK=threading.Lock()

def verified(root,h):
    if not isinstance(h,str) or not re.fullmatch("[0-9a-f]{64}",h):raise ValueError("附件摘要无效")
    return Path(root)/"blobs"/h

def accept(root,h,body):
    dest=verified(root,h)
    dest.parent.mkdir(exist_ok=True)
    size=body["size"];offset=body.get("offset",0)
    if type(size)!=int or not 0<=size<=MAX or type(offset)!=int or not 0<=offset<=size:raise ValueError("附件大小或位置无效")
    with LOCK:
        if dest.exists():
            if dest.stat().st_size!=size:raise ValueError("原件大小不匹配")
            return {"offset":size,"complete":True}
        part=dest.with_suffix(".part");current=part.stat().st_size if part.exists() else 0
        if "data" not in body or offset!=current:return {"offset":current,"complete":False}
        piece=base64.b64decode(body["data"],validate=True)
        if len(piece)>CHUNK or current+len(piece)>size or (not piece and current!=size):raise ValueError("分块无效")
        if shutil.disk_usage(dest.parent).free<16*1024*1024+len(piece):raise ValueError("空间不足")
        with part.open("ab") as f:f.write(piece);f.flush();os.fsync(f.fileno())
        current+=len(piece)
        if current==size:
            with part.open("rb") as f:actual=hashlib.file_digest(f,"sha256").hexdigest()
            if actual!=h:
                part.unlink();raise ValueError("附件摘要校验失败")
            part.replace(dest)
        return {"offset":current,"complete":current==size}

def read(root,h,offset):
    dest=verified(root,h);size=dest.stat().st_size
    if type(offset)!=int or not 0<=offset<=size:raise ValueError("位置无效")
    with dest.open("rb") as f:
        f.seek(offset);piece=f.read(CHUNK)
    return {"size":size,"data":base64.b64encode(piece).decode("ascii")}

def ingest(root,path):
    size=path.stat().st_size
    if size>MAX:raise ValueError("附件超过上限")
    with path.open("rb") as f:h=hashlib.file_digest(f,"sha256").hexdigest()
    ack=accept(root,h,{"size":size})
    with path.open("rb") as f:
        while not ack["complete"]:
            offset=ack["offset"];f.seek(offset)
            ack=accept(root,h,dict(size=size,offset=offset,data=base64.b64encode(f.read(CHUNK)).decode()))
    return h

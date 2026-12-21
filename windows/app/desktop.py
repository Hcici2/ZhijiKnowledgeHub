"""Per-user offline launcher; only the lock holder creates a server or writes its PID."""
import argparse
import ctypes
import json
import msvcrt
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import webbrowser
from contextlib import contextmanager
from urllib.request import build_opener, ProxyHandler

version_file = Path(__file__).with_name('version.txt')
VERSION = version_file.read_text().strip() if version_file.exists() else '0.3.0'
SCHEMA = 3
BUNDLE = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BUNDLE/'preview-backend'))
LOCAL = Path(os.environ['LOCALAPPDATA'])
sandbox = os.environ.get('ZHIJI_N1_SANDBOX')
ROOT = Path(sandbox)/'program' if sandbox else LOCAL/'Programs'/'Zhiji-N1'
PROFILE = Path(sandbox)/'profile' if sandbox else LOCAL/'ZhijiKnowledgeHub'/'N1'
PORT = int(os.environ.get('ZH_TEST_PORT', '18766')) if sandbox else 18766
URL = 'http://127.0.0.1:'+str(PORT)
RUNTIME = PROFILE/'runtime'
STATE = RUNTIME/'instance.json'
os.environ['ZHIJI_DATA_DIR'] = str(PROFILE/'data')
os.environ['ZHIJI_BACKUP_DIR'] = str(PROFILE/'backups')
http = build_opener(ProxyHandler({}))

def atomic(path,value):
    temp=path.with_name(path.name+'.'+secrets.token_hex(5)+'.tmp')
    temp.write_text(value,encoding='utf-8')
    os.replace(temp,path)

@contextmanager
def lock(name):
    RUNTIME.mkdir(parents=True,exist_ok=True)
    with (RUNTIME/name).open('a+b') as handle:
        handle.seek(0)
        try: msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as e: raise RuntimeError('知己正在运行或执行维护，请先停止服务再重试。') from e
        try: yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)

def ready(token):
    try:
        with http.open(URL+'/api/desktop/status',timeout=.5) as response:
            return json.load(response)['instance']==token
    except (OSError,ValueError,KeyError): return False

def current():
    if STATE.exists():
        token=json.loads(STATE.read_text(encoding='utf-8'))['token']
        if ready(token): return token
    return None

def serve():
    import asyncio
    import uvicorn
    import winsound
    with lock('service.lock'):
        os.environ['ZHIJI_NATIVE_SOUND']='1'
        from main import app,get_db,workspaces
        from timer import stamp
        token=secrets.token_hex(24)
        stop=RUNTIME/('stop-'+token)
        @app.get('/api/desktop/status')
        def status(): return dict(instance=token,version=VERSION,schema=SCHEMA)
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=PORT,access_log=False))
        async def run():
            async def watch():
                with get_db() as db:
                    last=db.execute('SELECT coalesce(max(id),0) FROM timer_event').fetchone()[0]
                cursors={None:last}
                while not server.should_exit:
                    if stop.exists():
                        server.should_exit=True
                        return
                    active=workspaces.current if workspaces else None
                    source=active[1].get_db if active else get_db
                    key=active[1].DATA_DIR if active else None
                    with source() as db:
                        last=cursors.get(key,0)
                        notices=db.execute("SELECT id,effective,written FROM timer_event WHERE id>? AND kind IN ('due','reminder') ORDER BY id",(last,)).fetchall()
                    for notice in notices:
                        cursors[key]=notice['id']
                        # Old deadlines remain visible in history; avoid a burst of stale sounds on wake.
                        if 0<=stamp()-notice['effective']<=5:
                            try:
                                winsound.MessageBeep(winsound.MB_ICONASTERISK)
                                print('Windows reminder dispatched',last,flush=True)
                            except RuntimeError:
                                print('Windows reminder unavailable',last,flush=True)
                    await asyncio.sleep(.5)
            watcher=asyncio.create_task(watch())
            try: await server.serve()
            finally:
                watcher.cancel()
        atomic(STATE,json.dumps({'token':token}))
        try: asyncio.run(run())
        finally:
            STATE.unlink(missing_ok=True)
            stop.unlink(missing_ok=True)

def launch(command,headless):
    with lock('launch.lock'):
        if command!='stop' and (RUNTIME/'upgrade-pending/before.json').exists():
            raise RuntimeError('上次更新中断。请重新运行可信安装包恢复后启动。')
        token=current()
        if command=='stop':
            if token:
                (RUNTIME/('stop-'+token)).touch()
                for _ in range(250 if sandbox else 80):
                    if not STATE.exists(): return
                    time.sleep(.1)
                raise RuntimeError('服务尚未正常退出，请检查日志。')
            return
        if not token:
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
                try: probe.bind(('127.0.0.1',PORT))
                except OSError as e: raise RuntimeError(f'本机 {PORT} 端口已被占用。请关闭占用程序后再启动。') from e
            logs=PROFILE/'logs'
            logs.mkdir(exist_ok=True)
            with (logs/'server.log').open('ab') as output:
                child=subprocess.Popen([str(BUNDLE/'runtime/python.exe'),'-B',__file__,'serve'],stdout=output,
                    stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW,cwd=BUNDLE)
            for _ in range(120):
                if current(): break
                if child.poll() is not None: break
                time.sleep(.1)
            if not current(): raise RuntimeError('服务启动失败。日志位于 '+str(logs/'server.log'))
    if not headless: webbrowser.open(URL)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('command',choices=['start','serve','stop','probe'])
    parser.add_argument('--headless',action='store_true')
    args=parser.parse_args()
    try:
        if args.command=='probe':
            import sqlite3
            from contextlib import closing
            target=PROFILE/'data/zhiji.db'
            session=PROFILE/'data/account-v3/session.sqlite'
            if sandbox and (BUNDLE/'preview-backend/account-endpoint.json').exists() and session.exists():
                import uuid
                sys.path.insert(0,str(BUNDLE/'sync_lab'))
                from service import _dpapi
                with closing(sqlite3.connect(session.as_uri()+'?mode=ro',uri=True)) as identity:
                    row=identity.execute('SELECT data FROM identity').fetchone()
                    if row:
                        account=uuid.UUID(json.loads(_dpapi(row[0],protect=False))['uid'])
                        target=session.parent/str(account)/'zhiji.db'
            with closing(sqlite3.connect(target.as_uri()+'?mode=ro',uri=True)) as db:
                sys.exit(3 if db.execute('SELECT 1 FROM timer_run WHERE end IS NULL LIMIT 1').fetchone() else 0)
        if args.command=='serve': serve()
        else: launch(args.command,args.headless)
    except Exception as e:
        if args.headless or args.command=='serve': raise
        ctypes.windll.user32.MessageBoxW(None,str(e),'知己',16)
        sys.exit(1)

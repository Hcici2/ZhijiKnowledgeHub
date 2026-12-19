"""Exercise the compiled installer with a disposable profile; no desktop shortcuts."""
from hashlib import sha256
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.request import Request,build_opener,HTTPCookieProcessor,ProxyHandler
from zipfile import ZipFile

exe=Path(sys.argv[1]).resolve()
# Never probe the ordinary desktop port or reuse a caller's test port.
with socket.socket() as listener:
    listener.bind(('127.0.0.1',0))
    port=listener.getsockname()[1]
url=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory(prefix='zh-n1-package-') as temp:
    root=Path(temp)
    env={**os.environ,'ZHIJI_N1_SANDBOX':temp,'ZH_TEST_PORT':str(port),'PATH':str(Path(os.environ['WINDIR'])/'System32'),'PYTHONDONTWRITEBYTECODE':'1'}
    env.pop('PYTHONHOME',None)
    env.pop('PYTHONPATH',None)
    def setup(*args,fail=False,inject=False):
        result=subprocess.run([str(exe),'--isolated',temp,*args],env={**env,'ZH_TEST_FAIL':'before-publish' if inject else ''},capture_output=True)
        if bool(result.returncode)!=fail: raise AssertionError((result.returncode,result.stderr.decode(errors='replace')))
    program=root/'program'
    profile=root/'profile'
    def generation(): return (program/'current.txt').read_text()
    def launch(action,fail=False):
        bundle=program/'versions'/generation()
        result=subprocess.run([str(bundle/'runtime/python.exe'),'-B',str(bundle/'app/desktop.py'),action,'--headless'],env=env,capture_output=True,timeout=30)
        if bool(result.returncode)!=fail: raise AssertionError((result.returncode,result.stderr.decode(errors='replace')))
        if not fail and action=='start':
            state=json.loads((profile/'runtime/instance.json').read_text())
            with client().open(url+'/api/desktop/status', timeout=4) as reply:
                if json.load(reply)['instance'] != state['token']:
                    raise RuntimeError('未能验证独立测试实例，停止测试')
        # The PID marker is removed before Windows releases file and DLL handles.
        if action=='stop': time.sleep(1)
    def client():
        return build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
    http=client()
    def api(path,method='GET',data=None):
        binary=isinstance(data,bytes)
        body=data if binary or data is None else json.dumps(data).encode()
        request=Request(url+path,data=body,method=method,headers={'Origin':url,'Content-Type':'application/octet-stream' if binary else 'application/json'})
        with http.open(request,timeout=8) as response:
            data=response.read()
            return json.loads(data) if response.headers.get_content_type()=='application/json' else data
    # Reproduce the accepted pre-N1 schema with a synthetic legacy task.
    if '--legacy' in sys.argv:
        old=root/'old-source'
        old.mkdir()
        repo=Path(__file__).resolve().parents[1]
        for module in ('main','attachments','local_auth','excel_export','record_export'):
            source=subprocess.check_output(['git','show',f'8a547b7:preview-backend/{module}.py'],cwd=repo)
            (old/(module+'.py')).write_bytes(source)
        subprocess.run([sys.executable,'-B','-c',"import main, pathlib; assert main.DB_PATH.resolve()==pathlib.Path('data/zhiji.db').resolve(); r=main.create_record(main.RecordCreate(content='旧版测试笔记'))['record']; main.create_task(main.NoteTaskCreate(record_id=r['id'],title='旧版测试待办'))"],cwd=old,check=True)
        profile.mkdir()
        shutil.copytree(old/'data',profile/'data')
    setup()
    g1=generation()
    with socket.socket() as foreign:
        foreign.bind(('127.0.0.1',port))
        foreign.listen()
        launch('start',fail=True)
    password={'password':secrets.token_urlsafe(20)}
    launch('start')
    try:
        token=api('/api/desktop/status')['instance']
        launch('start')
        assert api('/api/desktop/status')['instance']==token
        assert b'<script' in api('/')
        assert api('/api/auth/setup','POST',password)['authenticated']
        if '--legacy' in sys.argv:
            legacy=api('/api/tasks')['tasks'][0]
            assert legacy['title']=='旧版测试待办'
            with sqlite3.connect(profile/'data/zhiji.db') as c:
                assert len(c.execute('SELECT uid FROM timer_task WHERE task_id=?',(legacy['id'],)).fetchone()[0])==32
                assert c.execute('pragma user_version').fetchone()[0]==3
            c.close()
        external=root/'custom-originals'
        api('/api/settings/attachment-storage','PUT',{'path':str(external)})
        file=api('/api/attachments?name=drill.txt','POST',b'offline example')
        note=api('/api/records','POST',{'content':'升级与恢复样例','attachment_ids':[file['id']]})['record']
        tid=api('/api/tasks','POST',{'record_id':note['id'],'title':'一分钟练习'})['id']
        import uuid
        if '--wall-clock' in sys.argv:
            timed=api('/api/tasks','POST',{'record_id':note['id'],'title':'五分钟后台到期验证'})['id']
            api(f'/api/timer/tasks/{timed}/action','POST',{'action':'start','seconds':300,'policy':'complete','op_id':str(uuid.uuid4())})
            # No browser, polling client or timer requests during this interval.
            time.sleep(302)
            tasks=api('/api/tasks')['tasks']
            assert next(t for t in tasks if t['id']==timed)['completed_at']
            run=api(f'/api/timer/tasks/{timed}')['runs'][0]
            assert run['work']==300 and run['end']-run['start']==300
            assert 'Windows reminder dispatched' in (profile/'logs/server.log').read_text()
            print('PASS 300 real seconds, closed browser, task completed, Windows sound API dispatched',flush=True)
        api(f'/api/timer/tasks/{tid}/action','POST',{'action':'start','op_id':str(uuid.uuid4())})
        setup(fail=True)
    finally: launch('stop')
    db=profile/'data/zhiji.db'
    orig=sha256(db.read_bytes()).digest()
    setup(fail=True,inject=True)
    assert generation()==g1 and sha256(db.read_bytes()).digest()==orig
    setup()
    assert generation()!=g1
    archive=max((profile/'backups').glob('*.zip'),key=lambda p:p.stat().st_mtime_ns)
    with ZipFile(archive) as z:
        assert z.testzip() is None and 'account.sqlite3' in z.namelist()
        assert z.read(next(p for p in z.namelist() if p.startswith('attachments/')))==b'offline example'
    launch('start')
    try:
        http=client()
        assert api('/api/auth/login','POST',password)['authenticated']
        assert api('/api/timer')['active']['task_id']==tid
        assert api('/api/records')['records'][0]['content']==note['content']
        assert api('/api/attachments/'+file['id']+'/file')==b'offline example'
    finally: launch('stop')
    orig=sha256(db.read_bytes()).digest()
    setup('--uninstall')
    assert not (program/'current.txt').exists() and sha256(db.read_bytes()).digest()==orig
    setup()
    launch('start')
    try:
        assert api('/api/auth/login','POST',password)['authenticated']
        assert api('/api/records')['records'][0]['id']==note['id']
    finally: launch('stop')
    with sqlite3.connect(db) as c: c.execute('pragma user_version=999')
    c.close()
    old=generation()
    setup(fail=True)
    assert generation()==old
    # A fresh application can also be bootstrapped exclusively from the upgrade ZIP.
    temp=str(root/'separate-restore')
    env['ZHIJI_N1_SANDBOX']=temp
    program=Path(temp)/'program'
    profile=Path(temp)/'profile'
    restored=profile/'data'
    restored.mkdir(parents=True)
    with ZipFile(archive) as z:
        for member in z.namelist():
            if member in ('zhiji.db','account.sqlite3') or (member.startswith('attachments/') and len(Path(member).parts)==2):
                z.extract(member,restored)
    setup()
    launch('start')
    try:
        http=client()
        assert api('/api/auth/login','POST',password)['authenticated']
        assert Path(api('/api/settings/attachment-storage')['path'])==restored/'attachments'
        assert api('/api/attachments/'+file['id']+'/file')==b'offline example'
        assert api('/api/timer')['active']['task_id']==tid
    finally: launch('stop')
    print('PASS independent restore from upgrade ZIP including account, attachment and active run')
    print('PASS install, local assets, duplicate launch, foreign port, locked upgrade, active timer restart, rollback, upgrade, backup, uninstall, reinstall, forward-schema refusal')

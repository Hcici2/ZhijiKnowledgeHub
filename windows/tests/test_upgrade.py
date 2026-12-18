"""End-to-end upgrade drill using compiled Windows installers and generated data."""
from pathlib import Path
from hashlib import sha256
from contextlib import closing
from collections import Counter
import argparse, os, tempfile, subprocess, json, sqlite3, time, shutil, secrets, uuid
from zipfile import ZipFile
from io import BytesIO
from http.cookiejar import CookieJar
from urllib.request import Request,build_opener,HTTPCookieProcessor,ProxyHandler
from urllib.error import URLError

def run(out):
    here=Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='zhiji-cross-version-') as tmp:
        root=Path(tmp); data=root/'profile/data'; prog=root/'program'
        env=dict(os.environ,ZHIJI_N1_SANDBOX=tmp,ZH_TEST_PORT='19766')
        versions=[out/'v1/Zhiji-Setup-x64.exe',out/'v2/Zhiji-Setup-x64.exe']
        def install(index,*args,failure=False,injection=''):
            p=subprocess.run([str(versions[index]),'--isolated',tmp,*args],env=dict(env,ZH_TEST_FAIL=injection),capture_output=True,timeout=120)
            assert bool(p.returncode)==failure,(p.returncode,p.stderr)
        def generation():return (prog/'current.txt').read_text().strip()
        def launch(action):
            bundle=prog/'versions'/generation()
            subprocess.run([str(bundle/'runtime/python.exe'),'-B',str(bundle/'app/desktop.py'),action,'--headless'],env=env,check=True,timeout=30)
            if action=='stop': time.sleep(.6)
        url='http://127.0.0.1:19766'
        client=build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
        def api(route,method='GET',value=None):
            binary=isinstance(value,bytes)
            body=value if binary or value is None else json.dumps(value).encode()
            with client.open(Request(url+'/api/'+route,method=method,data=body,headers={'Origin':'http://127.0.0.1:18766','Content-Type':'application/octet-stream' if binary else 'application/json'}),timeout=6) as r:
                return json.load(r) if r.headers.get_content_type()=='application/json' else r.read()
        install(0);v1=generation()
        assert [f.name for f in (root/'Desktop').glob('*.lnk')]==['知己.lnk']
        assert (root/'StartMenu/知己.lnk').exists()
        pw={'password':secrets.token_urlsafe(20)}
        launch('start')
        try:
            api('auth/setup','POST',pw)
            media=[('image.png',(here.parent/'frontend/dist/zhiji-book.png').read_bytes()),('clip.mp4',(here/'tests/sample.mp4').read_bytes()),('notes.txt','学习记录'.encode())]
            files=[]
            for name,b in media:
                f=api('attachments?name='+name,'POST',b);files.append((f['id'],sha256(b).hexdigest()))
            rec=api('records','POST',{'content':'第一版','attachment_ids':[i for i,_ in files]})['record']['id']
            api('records/'+str(rec),'PUT',{'content':'第二版'})
            api('records','POST',{'content':'今日整理'})
            api('daily-reviews/2026-12-04','PUT',{'content':'独立验收回顾'})
            t=api('tasks','POST',{'record_id':rec,'title':'两次执行'})['id']
            def action(verb,**opts):return api('timer/tasks/'+str(t)+'/action','POST',dict(action=verb,op_id=str(uuid.uuid4()),**opts))
            action('start');action('stop',run_id=api('timer')['active']['id'])
            action('start');active=api('timer')['active']['id']
        finally: launch('stop')
        settings=root/'profile/config/updates.json';settings.write_text('{"check":true,"download":false}')
        def snapshot():
            with closing(sqlite3.connect((data/'zhiji.db').as_uri()+'?mode=ro',uri=True)) as c:
                assert c.execute('pragma integrity_check').fetchone()[0]=='ok' and not c.execute('pragma foreign_key_check').fetchall()
                return {t:Counter(c.execute('select * from "'+t+'"')) for t, in c.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")}
        before=snapshot();account=(data/'account.sqlite3').read_bytes()
        with closing(sqlite3.connect(data/'zhiji.db')) as c:
            c.execute("CREATE TRIGGER block_migration BEFORE INSERT ON schema_migrations BEGIN SELECT RAISE(ABORT,'QA migration failure'); END");c.commit()
        install(1,failure=True)
        assert generation()==v1 and before==snapshot()
        with closing(sqlite3.connect(data/'zhiji.db')) as c:c.execute('DROP TRIGGER block_migration');c.commit()
        install(1,failure=True,injection='before-publish')
        assert generation()==v1 and before==snapshot()
        for injection in ('startup','health','crash-after-data','crash-after-pointer'):
            install(1,failure=True,injection=injection)
            if injection.startswith('crash'):
                assert (root/'profile/runtime/upgrade-pending/before.json').exists()
                subprocess.run(['cscript','//nologo',str(prog/'launch.vbs'),'/repair-only'],env=env,check=True,timeout=30)
            assert generation()==v1 and not (root/'profile/runtime/upgrade-pending/before.json').exists()
            assert before==snapshot()
            print('PASS original program and data after',injection,flush=True)
        pin=sha256((out/'test.cer').read_bytes()).hexdigest()
        # Feed simulation only. No installer is built from these test constants.
        product=root/'Product.cs';product.write_text('internal class Product{internal const bool IsolatedOnly=false;internal const string Version="0.3.0", Pin="'+pin+'";}')
        test=root/'verify.exe'
        subprocess.run([str(Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'),'/nologo','/r:System.Security.dll','/r:System.Net.Http.dll','/r:System.Web.Extensions.dll','/out:'+str(test),str(product),str(here/'shell/Updater.cs'),str(here/'tests/VerifyTest.cs')],check=True)
        from https_fixture import release_server
        with release_server(root,out/'v2') as endpoint:
            subprocess.run([str(test),str(root/'profile'),str(out/'v2/zhiji-release.p7m'),str(out/'v1/zhiji-release.p7m'),*endpoint],check=True)
        versions[1]=root/'profile/updates/Zhiji-Setup-x64.exe'
        original=next((data/'attachments').glob('*'+files[0][0]+'*'))
        good=original.read_bytes()
        original.write_bytes(bytes([good[0]^1])+good[1:])
        install(1,failure=True)
        original.unlink()
        install(1,failure=True)
        with closing(sqlite3.connect(data/'zhiji.db')) as c:
            c.row_factory=sqlite3.Row
            identity=dict(c.execute('select id,record_id,name,size from attachments where id=?',(files[0][0],)).fetchone())
        approvals=root/'profile/config/missing-originals.json'
        approvals.write_text(json.dumps([dict(attachment=identity,reason='isolated QA',confirmed_at='2026-12-05')]))
        install(1,failure=True,injection='health')
        backup=max((root/'profile/backups').glob('*.zip'),key=lambda p:p.stat().st_mtime_ns)
        with ZipFile(backup) as z: assert json.loads(z.read('attachment-integrity.json'))['missing'][0]['attachment']==identity
        original.write_bytes(good)
        install(1,'--apply-update')
        assert json.loads(approvals.read_text())==[]
        print('PASS changed original refused, new loss refused, acknowledged loss recorded and restored exception retired')
        assert generation().startswith('0.3.1-') and before==snapshot() and account==(data/'account.sqlite3').read_bytes()
        assert json.loads(settings.read_text())['check']
        install(0,failure=True)
        launch('start')
        try:
            assert api('auth/login','POST',pw)['authenticated']
            assert api('timer')['active']['id']==active
            for i,digest in files:assert sha256(api('attachments/'+i+'/file')).hexdigest()==digest
            assert api('desktop/status')['version']=='0.3.1'
        finally:launch('stop')
        backup=max((root/'profile/backups').glob('*.zip'),key=lambda p:p.stat().st_mtime_ns)
        with ZipFile(backup) as z:
            assert z.testzip() is None and 'config/updates.json' in z.namelist()
        install(1,'--uninstall');assert settings.exists() and (data/'zhiji.db').exists()
        install(1);assert generation().startswith('0.3.1-')
        print('PASS 0.3.0 -> 0.3.1; database tables:',{k:sum(v.values()) for k,v in before.items()})
        print('PASS three file digests, password, active run, prior history, interrupted upgrade, downgrade refusal and reinstall')
if __name__=='__main__':
    import sys
    run(Path(sys.argv[1]).resolve())

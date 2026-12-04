"""Install into a versioned user directory; preserve data on ordinary removal."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import uuid
from zipfile import ZipFile,ZIP_DEFLATED
from desktop import PROFILE,ROOT,BUNDLE,SCHEMA,VERSION,RUNTIME,atomic,lock,sandbox


def inside(path,parent):
    result=path.resolve()
    if not result.is_relative_to(parent.resolve()) or result==parent.resolve(): raise ValueError('路径超出应用目录')
    return result

def sqlcopy(source,dest):
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)
        if dst.execute('pragma integrity_check').fetchone()[0]!='ok': raise RuntimeError('数据库完整性检查失败')

def snapshot(stage):
    data=PROFILE/'data'
    database=data/'zhiji.db'
    if not database.exists(): return
    snap=stage/'zhiji.db'
    sqlcopy(database,snap)
    with closing(sqlite3.connect(snap)) as db:
        db.row_factory=sqlite3.Row
        if db.execute('pragma user_version').fetchone()[0]>SCHEMA: raise RuntimeError('此安装包不支持更高的数据版本')
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        source=data/'attachments'
        if 'attachment_storage' in tables:
            row=db.execute('SELECT path FROM attachment_storage WHERE id=1').fetchone()
            if row: source=Path(row[0])
        files=db.execute('SELECT * FROM attachments').fetchall() if 'attachments' in tables else []
    account=data/'account.sqlite3'
    if account.exists(): sqlcopy(account,stage/account.name)
    backup=PROFILE/'backups'
    backup.mkdir(exist_ok=True)
    from attachments import stored_file,stored_name
    path=backup/('upgrade-'+uuid.uuid4().hex+'.zip')
    temp=path.with_suffix('.partial')
    try:
        with ZipFile(temp,'w',ZIP_DEFLATED) as z:
            # Portable archive restores into the default attachment folder.
            portable=stage/'portable.db'
            sqlcopy(snap,portable)
            with closing(sqlite3.connect(portable)) as db:
                if 'attachment_storage' in tables: db.execute('delete from attachment_storage')
                db.commit()
            z.write(portable,'zhiji.db')
            for cfg in (PROFILE/'config').glob('*.json'):
                z.write(cfg,'config/'+cfg.name)
            if account.exists(): z.write(stage/account.name,account.name)
            approvals_path=PROFILE/'config/missing-originals.json'
            approvals=json.loads(approvals_path.read_text(encoding='utf-8')) if approvals_path.exists() else []
            missing=[]
            hashes={}
            baseline_path=PROFILE/'config/attachment-hashes.json'
            baseline=json.loads(baseline_path.read_text(encoding='utf-8')) if baseline_path.exists() else {}
            for f in files:
                original=inside(stored_file(source,f),source)
                if not original.exists():
                    identity={key:f[key] for key in ('id','record_id','name','size')}
                    approved=next((item for item in approvals if item.get('attachment')==identity and item.get('reason') and item.get('confirmed_at')),None)
                    if approved is None: raise RuntimeError('缺少未确认的附件原件：'+f['name'])
                    missing.append(approved)
                    continue
                if original.stat().st_size!=f['size']: raise RuntimeError('原件大小不符，更新已取消')
                with original.open('rb') as src,z.open('attachments/'+stored_name(f),'w',force_zip64=True) as dst:
                    digest=hashlib.sha256()
                    size=0
                    for block in iter(lambda:src.read(1024*1024),b''):
                        dst.write(block)
                        digest.update(block)
                        size+=len(block)
                hashes[f['id']]=digest.hexdigest()
                if size!=f['size'] or baseline.get(f['id'],hashes[f['id']])!=hashes[f['id']]:
                    raise RuntimeError('原件校验失败：'+f['name'])
            z.writestr('attachment-integrity.json',json.dumps({'sha256':hashes,'missing':missing},ensure_ascii=False))
        with ZipFile(temp) as z:
            if z.testzip(): raise RuntimeError('升级备份损坏')
        temp.replace(path)
        atomic(baseline_path,json.dumps({**baseline,**hashes}))
        if approvals and approvals!=missing:
            atomic(approvals_path,json.dumps(missing,ensure_ascii=False))
    finally: temp.unlink(missing_ok=True)

def shortcuts(check=False):
    code = r"""
$w=New-Object -ComObject WScript.Shell
$folders=if ($env:ZHIJI_N1_SANDBOX) { @((Join-Path $env:ZHIJI_N1_SANDBOX Desktop),(Join-Path $env:ZHIJI_N1_SANDBOX StartMenu)) } else { @([Environment]::GetFolderPath('DesktopDirectory'),[Environment]::GetFolderPath('Programs')) }
foreach($dir in $folders){
  if(!(Test-Path -LiteralPath $dir) -and $env:ZH_CHECK -eq '1'){continue}
  if(!(Test-Path -LiteralPath $dir)){New-Item -ItemType Directory -Path $dir | Out-Null}
  $p=Join-Path $dir '知己.lnk'
  $s=$w.CreateShortcut($p)
  $target=Join-Path $env:SystemRoot 'System32\wscript.exe'
  $args='"'+$env:ZH_LAUNCH+'"'
  if((Test-Path -LiteralPath $p) -and ($s.Arguments -ne $args -or $s.TargetPath -ne $target)){throw '已有同名入口，请在确认切换后归档旧入口'}
  if($env:ZH_CHECK -eq '1'){continue}
  if($env:ZH_REMOVE -eq '1'){if(Test-Path -LiteralPath $p){Remove-Item -LiteralPath $p};continue}
  $s.TargetPath=$target;$s.Arguments=$args;$s.IconLocation=$env:ZH_ICON+',0';$s.Description='知己知识工作台';$s.Save()
}
"""
    powershell=Path(os.environ['WINDIR'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    subprocess.run([str(powershell),'-NoProfile','-NonInteractive','-Command',"$ErrorActionPreference='Stop'\n"+code],
                   env={**os.environ,'ZH_CHECK':'1' if check else '0','ZH_LAUNCH':str(ROOT/'launch.vbs'),'ZH_ICON':str(ROOT/'Zhiji.ico')},check=True)


def remove_owned(folder):
    folder=inside(folder,ROOT/'versions')
    index=folder/'installed-files.json'
    if not index.exists(): return
    files=json.loads(index.read_text())
    for rel,digest in files.items():
        p=inside(folder/rel,folder)
        if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==digest: p.unlink()
    index.unlink()
    for d,_,_ in os.walk(folder,topdown=False):
        try: Path(d).rmdir()
        except OSError: pass

def recover_upgrade(marker):
    pending=PROFILE/'runtime/upgrade-pending'
    journal=pending/'before.json'
    if not journal.exists(): return
    entry=json.loads(journal.read_text())
    prev=entry['previous']
    abandoned=inside(ROOT/'versions'/entry['candidate'],ROOT/'versions')
    backup=pending/'rollback.db'
    restored=pending/'restored.db'
    sqlcopy(backup,restored)
    os.replace(restored,PROFILE/'data/zhiji.db')
    atomic(ROOT/'current.txt',prev['versions'][-1])
    atomic(marker,json.dumps(prev))
    journal.unlink()
    (ROOT/'repair.txt').unlink(missing_ok=True)
    if abandoned.exists(): remove_owned(abandoned)
    backup.unlink()

def install(remove=False):
    ROOT.mkdir(parents=True,exist_ok=True)
    marker=ROOT/'zhiji-install.json'
    if not marker.exists() and any(ROOT.iterdir()): raise RuntimeError('程序目录非空且不属于知己')
    with lock('launch.lock'),lock('service.lock'):
        recover_upgrade(marker)
        previous=json.loads(marker.read_text()) if marker.exists() else None
        if previous and not remove:
            def version_key(v):
                import re
                match=re.fullmatch(r'(\d+)\.(\d+)\.(\d+)(?:-n1\.(\d+))?',v)
                if not match: raise RuntimeError('无法识别已安装版本')
                return tuple(int(i or 0) for i in match.groups()[:3])+(0 if match[4] else 1,int(match[4] or 0))
            if version_key(previous['version'])>version_key(VERSION): raise RuntimeError('安装包版本较低，请保留当前版本')
        if remove:
            if not previous: return
            os.environ['ZH_REMOVE']='1'
            shortcuts()
            for name in previous['versions']: remove_owned(ROOT/'versions'/name)
            for p in (ROOT/'current.txt',ROOT/'launch.vbs',ROOT/'Zhiji.ico',marker): p.unlink(missing_ok=True)
            for p in (ROOT/'versions',ROOT):
                try: p.rmdir()
                except OSError: pass
            return
        shortcuts(check=True)
        generation=VERSION+'-'+uuid.uuid4().hex[:12]
        dest=ROOT/'versions'/generation
        dest.parent.mkdir(exist_ok=True)
        config=PROFILE/'config'
        config.mkdir(exist_ok=True)
        actual=PROFILE/'data'
        actual.mkdir(exist_ok=True)
        import tempfile
        with tempfile.TemporaryDirectory(dir=PROFILE) as tmp:
            stage=Path(tmp)
            atomic(RUNTIME/'update-status.txt','正在创建数据、账号、配置与附件备份')
            snapshot(stage)
            atomic(RUNTIME/'update-status.txt','备份完成，正在验证迁移副本')
            candidate=stage/'candidate'
            candidate.mkdir()
            old=actual/'zhiji.db'
            if old.exists(): sqlcopy(old,candidate/'zhiji.db')
            if any((actual/('zhiji.db'+ext)).exists() for ext in ('-wal','-shm','-journal')):
                raise RuntimeError('发现活动数据库日志，请安全停机并检查后重试')
            # Validate and migrate a separate database before publishing either pointer.
            subprocess.run([str(BUNDLE/'runtime/python.exe'),'-B','-c','import main'],cwd=BUNDLE,
                env={**os.environ,'ZHIJI_DATA_DIR':str(candidate),'ZHIJI_BACKUP_DIR':str(stage/'schema-backup')},check=True)
            with closing(sqlite3.connect(candidate/'zhiji.db')) as test:
                if test.execute('pragma integrity_check').fetchone()[0]!='ok' or test.execute('pragma foreign_key_check').fetchone(): raise RuntimeError('迁移后数据校验失败')
            atomic(RUNTIME/'update-status.txt','迁移验证完成，正在安装程序文件')
            promoted=False
            try:
                shutil.copytree(BUNDLE,dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
                files={p.relative_to(dest).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in dest.rglob('*') if p.is_file()}
                atomic(dest/'installed-files.json',json.dumps(files))
                shutil.copy2(BUNDLE/'app/launch.vbs',ROOT/'launch.vbs')
                shutil.copy2(BUNDLE/'app/Zhiji.ico',ROOT/'Zhiji.ico')
                shortcuts()
                if sandbox and os.getenv('ZH_TEST_FAIL')=='before-publish': raise RuntimeError('测试：模拟升级失败')
                if previous:
                    pending=PROFILE/'runtime/upgrade-pending'
                    pending.mkdir(exist_ok=True)
                    sqlcopy(old,pending/'rollback.db')
                    atomic(ROOT/'repair.txt',previous['versions'][-1]+'\n'+generation)
                    atomic(pending/'before.json',json.dumps({'previous':previous,'candidate':generation}))
                os.replace(candidate/'zhiji.db',old)
                if sandbox and os.getenv('ZH_TEST_FAIL')=='crash-after-data': os._exit(52)
                promoted=True
                atomic(ROOT/'current.txt',generation)
                atomic(marker,json.dumps({'version':VERSION,'schema':SCHEMA,'versions':(previous['versions'] if previous else [])+[generation]}))
                if sandbox and os.getenv('ZH_TEST_FAIL')=='crash-after-pointer': os._exit(53)
                subprocess.run([str(dest/'runtime/python.exe'),'-B',str(dest/'app/health_gate.py')],
                               cwd=dest,check=True,timeout=25)
                atomic(RUNTIME/'update-status.txt','安装成功，已保留升级备份')
                if previous: (pending/'before.json').unlink()
                if previous: (pending/'rollback.db').unlink(missing_ok=True)
                (ROOT/'repair.txt').unlink(missing_ok=True)
            except BaseException:
                if promoted:
                    if (stage/'zhiji.db').exists(): os.replace(stage/'zhiji.db',old)
                    else: old.unlink(missing_ok=True)
                if previous:
                    atomic(ROOT/'current.txt',previous['versions'][-1])
                    atomic(marker,json.dumps(previous))
                else:
                    (ROOT/'current.txt').unlink(missing_ok=True)
                    (ROOT/'launch.vbs').unlink(missing_ok=True)
                    (ROOT/'Zhiji.ico').unlink(missing_ok=True)
                    os.environ['ZH_REMOVE']='1'
                    shortcuts()
                if previous and (RUNTIME/'upgrade-pending/before.json').exists():
                    recover_upgrade(marker)
                (ROOT/'repair.txt').unlink(missing_ok=True)
                if dest.exists(): remove_owned(dest)
                if not previous:
                    try: (ROOT/'versions').rmdir()
                    except OSError: pass
                raise

if __name__=='__main__':
    if '--repair' in sys.argv:
        with lock('launch.lock'),lock('service.lock'):
            recover_upgrade(ROOT/'zhiji-install.json')
            (ROOT/'repair.txt').unlink(missing_ok=True)
    else: install('--remove' in sys.argv)

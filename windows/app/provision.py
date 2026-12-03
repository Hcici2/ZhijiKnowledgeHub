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
            if account.exists(): z.write(stage/account.name,account.name)
            for f in files:
                original=inside(stored_file(source,f),source)
                if original.stat().st_size!=f['size']: raise RuntimeError('原件大小不符，更新已取消')
                z.write(original,'attachments/'+stored_name(f))
        with ZipFile(temp) as z:
            if z.testzip(): raise RuntimeError('升级备份损坏')
        temp.replace(path)
    finally: temp.unlink(missing_ok=True)

def shortcuts():
    if sandbox: return
    # Fixed per-user names, distinct from previous desktop shortcuts.
    code="""$w=New-Object -ComObject WScript.Shell
foreach($pair in @(@('知己 N1','start'),@('停止知己 N1','stop'))) {
  $p=Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) ($pair[0]+'.lnk')
  $s=$w.CreateShortcut($p)
  $target=Join-Path $env:SystemRoot 'System32\\wscript.exe'
  $args='"'+$env:ZH_LAUNCH+'" '+$pair[1]
  if((Test-Path -LiteralPath $p) -and ($s.Arguments -ne $args -or $s.TargetPath -ne $target)){ throw '快捷方式名称已占用' }
  if($env:ZH_REMOVE -eq '1'){if(Test-Path -LiteralPath $p){Remove-Item -LiteralPath $p};continue}
  $s.TargetPath=$target;$s.Arguments=$args;$s.Description='知己本地工作台';$s.Save()
}"""
    subprocess.run(['powershell','-NoProfile','-NonInteractive','-Command',"$ErrorActionPreference='Stop'\n"+code],
                   env={**os.environ,'ZH_LAUNCH':str(ROOT/'launch.vbs')},check=True)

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

def install(remove=False):
    ROOT.mkdir(parents=True,exist_ok=True)
    marker=ROOT/'zhiji-install.json'
    if not marker.exists() and any(ROOT.iterdir()): raise RuntimeError('程序目录非空且不属于知己')
    with lock('launch.lock'),lock('service.lock'):
        previous=json.loads(marker.read_text()) if marker.exists() else None
        if remove:
            if not previous: return
            os.environ['ZH_REMOVE']='1'
            shortcuts()
            for name in previous['versions']: remove_owned(ROOT/'versions'/name)
            for p in (ROOT/'current.txt',ROOT/'launch.vbs',marker): p.unlink(missing_ok=True)
            for p in (ROOT/'versions',ROOT):
                try: p.rmdir()
                except OSError: pass
            return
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
            snapshot(stage)
            candidate=stage/'candidate'
            candidate.mkdir()
            old=actual/'zhiji.db'
            if old.exists(): sqlcopy(old,candidate/'zhiji.db')
            if any((actual/('zhiji.db'+ext)).exists() for ext in ('-wal','-shm','-journal')):
                raise RuntimeError('发现活动数据库日志，请安全停机并检查后重试')
            # Validate and migrate a separate database before publishing either pointer.
            subprocess.run([str(BUNDLE/'runtime/python.exe'),'-B','-c','import main'],cwd=BUNDLE,
                env={**os.environ,'ZHIJI_DATA_DIR':str(candidate),'ZHIJI_BACKUP_DIR':str(stage/'schema-backup')},check=True)
            promoted=False
            try:
                shutil.copytree(BUNDLE,dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
                files={p.relative_to(dest).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in dest.rglob('*') if p.is_file()}
                atomic(dest/'installed-files.json',json.dumps(files))
                shutil.copy2(BUNDLE/'app/launch.vbs',ROOT/'launch.vbs')
                shortcuts()
                if sandbox and os.getenv('ZH_TEST_FAIL')=='before-publish': raise RuntimeError('测试：模拟升级失败')
                os.replace(candidate/'zhiji.db',old)
                promoted=True
                atomic(ROOT/'current.txt',generation)
                atomic(marker,json.dumps({'version':VERSION,'schema':SCHEMA,'versions':(previous['versions'] if previous else [])+[generation]}))
            except BaseException:
                if promoted:
                    if (stage/'zhiji.db').exists(): os.replace(stage/'zhiji.db',old)
                    else: old.unlink(missing_ok=True)
                if previous: atomic(ROOT/'current.txt',previous['versions'][-1])
                else:
                    (ROOT/'current.txt').unlink(missing_ok=True)
                    (ROOT/'launch.vbs').unlink(missing_ok=True)
                    os.environ['ZH_REMOVE']='1'
                    shortcuts()
                if dest.exists(): remove_owned(dest)
                if not previous:
                    try: (ROOT/'versions').rmdir()
                    except OSError: pass
                raise

if __name__=='__main__': install('--remove' in sys.argv)

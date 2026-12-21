"""Local-only verified snapshot and non-overwriting restore for a single test workspace.
Call under quiescence. Never include login credentials, endpoint keys or device sessions.
"""
import hashlib, json, os, shutil, sqlite3, sys
from contextlib import closing
from pathlib import Path

def checksum(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def verified_files(root):
    result={}
    if root.is_symlink() or root.is_junction():raise ValueError('redirected directory')
    for p in root.rglob('*'):
        if p.is_symlink() or p.is_junction():raise ValueError('redirected entry')
        if p.is_file() and p!=root/'manifest.json':
            key=p.relative_to(root).as_posix()
            if p.parent==root and p.name not in ('zhiji.db','library.sqlite','mobile.sqlite'):raise ValueError('unexpected file')
            if p.parent!=root and p.parent not in (root/'attachments',root/'blobs'):raise ValueError('unexpected folder')
            result[key]=checksum(p)
            if p.parent.name=='blobs' and p.name!=result[key]:raise ValueError('damaged blob')
    return result

def check(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or db.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('database integrity failed')
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if {'users','identity','session','sessions'} & tables:raise ValueError('credential database not supported')
        if 'media' in tables:
            for h, in db.execute("SELECT DISTINCT hash FROM media"):
                sha=hashlib.sha256()
                for row in db.execute("SELECT body FROM media WHERE hash=? ORDER BY part",(h,)):sha.update(row[0])
                if sha.hexdigest()!=h:raise ValueError('media integrity failed')
        if 'attachments' in tables:
            for key,h in db.execute("SELECT a.id,c.sha256 FROM attachments a LEFT JOIN attachment_checks c ON c.id=a.id"):
                originals=[x for x in (path.parent/'attachments').iterdir() if x.name==key or '-'+key in x.name]
                if len(originals)!=1 or h and checksum(originals[0])!=h:raise ValueError('missing attachment')
        if 'sync_obj' in tables:
            for raw, in db.execute("SELECT doc FROM sync_obj WHERE kind IN ('history','file')"):
                for f in (json.loads(raw).get('document') or {}).get('files',[]):
                    h=f['hash']
                    if len(h)!=64 or any(c not in '0123456789abcdef' for c in h) or not (path.parent/'blobs'/h).is_file():
                        raise ValueError('missing history blob')
        if 'sync_changes' in tables:
            for raw, in db.execute('SELECT DISTINCT files FROM sync_changes'):
                for f in json.loads(raw):
                    h=f['hash']
                    if len(h)!=64 or any(c not in '0123456789abcdef' for c in h) or not (path.parent/'blobs'/h).is_file():
                        raise ValueError('missing journal blob')
        return {k:db.execute('SELECT count(*) FROM '+k).fetchone()[0] for k in sorted(tables & {
          'records','notes','note_tasks','daily_reviews','timer_run','desk','history','sync_changes','sync_obj','attachments','record_versions'})}

def copy(source,dest,restore=False):
    source=Path(source).resolve(strict=True)
    dest=Path(dest).resolve()
    if dest.exists() or dest.is_relative_to(source):raise FileExistsError('use a fresh destination')
    names=[n for n in ('library.sqlite','zhiji.db','mobile.sqlite') if (source/n).is_file()]
    if len(names)!=1:raise ValueError('one workspace only')
    name=names[0]
    if restore:
        manifest=json.loads((source/'manifest.json').read_text())
        if manifest.get('format')!=1 or manifest['files']!=verified_files(source):raise ValueError('snapshot changed')
    if not restore:
        for entry in [source/name,source/'attachments',source/'blobs']:
            if entry.is_symlink() or entry.is_junction():raise ValueError('unexpected link')
    staging=dest.with_name(dest.name+'.partial')
    staging.mkdir()
    if restore:shutil.copyfile(source/name,staging/name)
    else:
        with closing(sqlite3.connect((source/name).as_uri()+'?mode=ro',uri=True)) as old, closing(sqlite3.connect(staging/name)) as new:
            old.backup(new)
    for folder in ('blobs','attachments'):
        base=source/folder
        if not base.exists():continue
        if base.is_junction() or base.is_symlink():raise ValueError('unsafe folder')
        (staging/folder).mkdir()
        for f in base.iterdir():
            if not f.is_file() or f.is_symlink():raise ValueError('unsafe entry')
            if folder=='blobs' and f.suffix=='.part':continue
            shutil.copyfile(f,staging/folder/f.name)
            if checksum(f)!=checksum(staging/folder/f.name):raise ValueError('unstable file')
    counts=check(staging/name)
    hashes=verified_files(staging)
    if restore:
        if manifest['files']!=hashes or manifest['counts']!=counts:raise ValueError('restore mismatch')
    else:(staging/'manifest.json').write_text(json.dumps(dict(format=1,files=hashes,counts=counts)))
    staging.rename(dest)
    return counts

if __name__=='__main__':
    if len(sys.argv)!=4 or sys.argv[1] not in ('backup','restore'):raise SystemExit('backup|restore SOURCE NEW_DIRECTORY')
    print(copy(sys.argv[2],sys.argv[3],sys.argv[1]=='restore'))

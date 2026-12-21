"""Create a Windows staging kit from a verified isolated build, never from a profile."""
from pathlib import Path
import hashlib, json, shutil, sys

def pack(bundle, dest):
    repo=Path(__file__).resolve().parents[1]
    if dest.exists():raise FileExistsError(dest)
    manifest=json.loads((bundle/'installed-files.json').read_text())
    dest.mkdir()
    for name in ('runtime','licenses'):
        for source in (bundle/name).rglob('*'):
            if source.is_symlink() or source.is_junction():raise ValueError('links not supported')
            if not source.is_file():continue
            rel=source.relative_to(bundle).as_posix()
            if rel not in manifest:continue
            if hashlib.file_digest(source.open('rb'),'sha256').hexdigest().lower()!=manifest[rel].lower():
                raise ValueError('build mismatch')
            target=dest/rel
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,target)
    for group,modules in [('sync_lab','objects blobs conflicts discover service native_rows journal'),
                          ('cloud','hub deploy archive server')]:
        (dest/group).mkdir()
        for name in modules.split():
            shutil.copyfile(repo/group/(name+'.py'),dest/group/(name+'.py'))
    shutil.copyfile(repo/'LICENSE',dest/'LICENSE')
    pth,=(dest/'runtime').glob('python*._pth')
    pth.write_text('Lib\nDLLs\n.\nLib/site-packages\n../cloud\n../sync_lab\n')
    (dest/'service.cmd').write_text('@echo off\n"%~dp0runtime\\python.exe" -B "%~dp0cloud\\deploy.py" %*\n',encoding='ascii')

if __name__=='__main__':pack(Path(sys.argv[1]),Path(sys.argv[2]))

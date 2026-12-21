"""Build the x64 user installer from the tested CPython environment and Vite dist."""
import argparse
import ast
from hashlib import sha256
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile,ZIP_DEFLATED
from pip._vendor.packaging.requirements import Requirement

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent

BACKEND = ('main', 'timer', 'local_auth', 'attachments', 'record_export', 'excel_export', 'sync_runtime', 'qr_local', 'account_client', 'account_replica', 'workspaces')
SYNC = ('blobs', 'conflicts', 'discover', 'journal', 'native_rows', 'objects', 'service')


def sync_modules(root, declared=SYNC):
    """Require explicit review when the desktop dependency closure changes."""
    lab = root / 'sync_lab'
    local = {p.stem for p in lab.glob('*.py')}
    pending = [root/'preview-backend'/(name+'.py') for name in BACKEND]
    used = set()
    while pending:
        path = pending.pop()
        tree = ast.parse(path.read_text(encoding='utf-8-sig'), filename=path.name)
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.partition('.')[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.partition('.')[0])
        for name in (imports & local) - used:
            used.add(name)
            pending.append(lab/(name+'.py'))
    if used != set(declared):
        raise ValueError('同步模块与桌面依赖不一致，请核对 '+', '.join(sorted(used ^ set(declared))))
    return sorted(used)


def runtime_packages():
    found={}
    pending=['fastapi','pydantic','uvicorn','cryptography']
    while pending:
        d=metadata.distribution(pending.pop())
        name=d.metadata['Name'].lower()
        if name in found: continue
        found[name]=d
        for spec in d.requires or []:
            req=Requirement(spec)
            if req.marker is None or req.marker.evaluate({'extra':''}): pending.append(req.name)
    return found

def build(output, version, certificate, isolated_only):
    from shell_build import SDK_SHA, build_shell, update_channel
    import re
    if not re.fullmatch(r"(0|[1-9][0-9]*)[.](0|[1-9][0-9]*)[.](0|[1-9][0-9]*)",version): raise ValueError("Invalid release version")
    if platform.machine().upper() not in ('AMD64','X86_64') or sys.version_info[:2]!=(3,13):
        raise RuntimeError('Requires x64 Windows CPython 3.13')
    # Rebuild into an empty temporary directory. Never trust an old preview dist.
    npm = shutil.which('npm.cmd')
    if not npm:
        raise RuntimeError('需要现有 Node.js 和 npm 构建前端')
    modules = sync_modules(ROOT)
    pin = sha256(certificate.read_bytes()).hexdigest()
    channel = update_channel(pin, isolated_only)
    output.mkdir(exist_ok=True,parents=True)
    if any((output / name).exists() for name in ('build-info.json','Zhiji-Setup-x64.exe','SHA256.txt','dependencies.json')):
        raise FileExistsError('输出目录已经有构建产物，请使用独立空目录')
    base=Path(sys.base_prefix)
    packages=runtime_packages()
    sbom=[dict(name='CPython',version=platform.python_version(),license='PSF-2.0; bundled notices in runtime/LICENSE.txt',source='python.org',purpose='offline interpreter')]
    with tempfile.TemporaryDirectory() as folder:
        temp=Path(folder)
        dist=temp/'frontend-dist'
        subprocess.run([npm,'run','build','--','--outDir',str(dist)],cwd=ROOT/'frontend',
                       env={**os.environ,'npm_config_offline':'true'},check=True)
        if not (dist/'index.html').is_file(): raise RuntimeError('未生成桌面前端')
        shell=build_shell(temp,version,certificate,isolated_only)
        payload=temp/'payload.zip'
        with ZipFile(payload,'w',ZIP_DEFLATED,compresslevel=5) as z:
            for p in [base/'python.exe',base/'pythonw.exe',base/'LICENSE.txt',*base.glob('*.dll')]:
                z.write(p,'runtime/'+p.name)
            for p in (base/'DLLs').iterdir():
                if p.suffix.lower() in ('.pyd','.dll') and not p.name.startswith(('_test','_tkinter','tk','tcl')):
                    z.write(p,'runtime/DLLs/'+p.name)
            skipped={'site-packages','__pycache__','test','tests','idlelib','tkinter','ensurepip','venv','turtledemo'}
            for p in (base/'Lib').rglob('*'):
                rel=p.relative_to(base/'Lib')
                if p.is_file() and not skipped.intersection(rel.parts) and p.suffix not in ('.pyc','.pyo'):
                    z.write(p,'runtime/Lib/'+rel.as_posix())
            z.writestr('runtime/python313._pth','Lib\nDLLs\n.\nLib/site-packages\n../app\n../preview-backend\n')
            written=set()
            for name,d in packages.items():
                license=d.metadata.get('License-Expression') or d.metadata.get('License') or ', '.join(v for v in d.metadata.get_all('Classifier',[]) if v.startswith('License ::')) or 'see bundled distribution notices'
                sbom.append(dict(name=name,version=d.version,license=license,source='PyPI/'+name,purpose='declared runtime dependency'))
                for rel in d.files or []:
                    if '..' in rel.parts or '__pycache__' in rel.parts or rel.suffix=='.pyc': continue
                    src=Path(d.locate_file(rel))
                    dst='runtime/Lib/site-packages/'+rel.as_posix()
                    if src.is_file() and dst not in written:
                        z.write(src,dst)
                        written.add(dst)
            if isolated_only and os.environ.get('ZHIJI_ACCOUNT_CONFIG'):
                config=json.loads(Path(os.environ['ZHIJI_ACCOUNT_CONFIG']).read_text())
                z.writestr('preview-backend/account-endpoint.json',json.dumps({k:config[k] for k in ('host','port','ca','pin')}))
            for name in BACKEND:
                z.write(ROOT/'preview-backend'/(name+'.py'),'preview-backend/'+name+'.py')
            for name in modules:
                z.write(ROOT/'sync_lab'/(name+'.py'),'sync_lab/'+name+'.py')
            z.writestr('app/version.txt',version)
            for p in shell.iterdir(): z.write(p,'app/'+p.name)
            for name in ('desktop.py', 'health_gate.py', 'launch.vbs', 'provision.py'):
                z.write(HERE/'app'/name,'app/'+name)
            for p in dist.rglob('*'):
                if p.is_file(): z.write(p,'frontend/dist/'+p.relative_to(dist).as_posix())
            z.write(ROOT/'LICENSE','LICENSE')
            for p in [ROOT/'frontend/node_modules/vue/LICENSE',ROOT/'frontend/node_modules/@vue/shared/LICENSE']:
                if p.exists(): z.write(p,'licenses/'+p.parent.name+'.txt')
            vue=json.loads((ROOT/'frontend/node_modules/vue/package.json').read_text())
            sbom.append(dict(name='Vue',version=vue['version'],license='MIT',source='npm/vue',purpose='compiled UI runtime'))
            manifest=json.dumps(sbom,ensure_ascii=False,indent=2)
            z.writestr('licenses/dependencies.json',manifest)
        with ZipFile(payload, 'a', ZIP_DEFLATED) as z:
            # Checksums describe the actual inputs in payload, without host paths.
            tracked = ('app/', 'preview-backend/', 'sync_lab/', 'frontend/dist/', 'licenses/')
            resources = {name: sha256(z.read(name)).hexdigest()
                         for name in sorted(z.namelist()) if name.startswith(tracked)}
            info = dict(version=version, channel=channel, update_source='offline' if isolated_only else 'github-releases',
                        publisher_sha256=pin, sdk_sha256=SDK_SHA, python=platform.python_version(),
                        frontend_lock_sha256=sha256((ROOT/'frontend/package-lock.json').read_bytes()).hexdigest(),
                        sync_modules=modules, resources=resources)
            descriptor=json.dumps(info,sort_keys=True,indent=2).encode('utf-8')
            z.writestr('app/build-info.json',descriptor)
        (output/'build-info.json').write_bytes(descriptor)
        (output/'dependencies.json').write_text(manifest,encoding='utf-8')
        constants=temp/'Payload.cs'
        constants.write_text('class Payload {public const string Version="'+version+'";public const bool IsolatedOnly=' + ('true' if isolated_only else 'false') + ';public const string Hash="'+sha256(payload.read_bytes()).hexdigest().upper()+'";}')
        exe=output/'Zhiji-Setup-x64.exe'
        compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        subprocess.run([str(compiler),'/nologo','/target:winexe','/platform:x64','/utf8output','/codepage:65001','/r:System.Windows.Forms.dll',
            '/r:System.IO.Compression.FileSystem.dll','/resource:'+str(payload)+',payload','/out:'+str(exe),str(constants),str(HERE/'Setup.cs')],check=True)
        (output/'SHA256.txt').write_text(sha256(exe.read_bytes()).hexdigest()+'  '+exe.name+'\n')
        print(exe,exe.stat().st_size)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    parser.add_argument('--version',required=True)
    parser.add_argument('--certificate',type=Path,required=True,help='DER-encoded pinned release signing certificate')
    parser.add_argument('--isolated-only',action='store_true')
    args=parser.parse_args()
    build(args.output.resolve(),args.version,args.certificate,args.isolated_only)

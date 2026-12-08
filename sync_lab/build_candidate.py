"""Freeze the isolated candidate. Supply a tested backend venv and cryptography dependency directory."""
import argparse,os,subprocess,sys
from pathlib import Path
parser=argparse.ArgumentParser()
for name in ("output","backend_site","crypto_site"): parser.add_argument(name,type=Path)
args=parser.parse_args()
out=args.output.resolve()
repo=Path(__file__).resolve().parents[1]
backend=repo/"preview-backend"
env=dict(os.environ,PYTHONPATH=os.pathsep.join(map(str,(args.crypto_site.resolve(),args.backend_site.resolve()))))
cmd=[sys.executable,"-m","PyInstaller","--noconfirm","--onefile","--windowed","--name","ZhijiSyncLab","--distpath",str(out),"--specpath",str(out),"--workpath",str(out/"py-work"),"--paths",str(backend),"--hidden-import","main","--collect-submodules","uvicorn","--add-data",str(repo/"frontend"/"dist")+os.pathsep+"frontend/dist","--icon",str(repo/"windows"/"shell"/"Zhiji.ico")]
sources=subprocess.check_output(["git","ls-files","preview-backend/*.py"],cwd=repo,text=True).splitlines()
for src in sources:
    if Path(src).name.startswith("test"):continue
    cmd+=["--add-data",str(repo/src)+os.pathsep+"preview-backend"]
cmd.append(str(repo/"sync_lab"/"windows_lab.py"))
subprocess.run(cmd,env=env,check=True,cwd=repo)

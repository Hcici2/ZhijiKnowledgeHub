"""Run the existing Vue/FastAPI workbench on a loopback-only socket with a lab profile."""
import os,queue,socket,sys,threading
from pathlib import Path

def load(root):
    packaged=getattr(sys,"_MEIPASS",None)
    base=Path(packaged) if packaged else Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(base/"preview-backend"))
    os.environ["ZHIJI_DATA_DIR"]=str(root)
    os.environ["ZHIJI_BACKUP_DIR"]=str(root/"backups")
    import main
    return main

def serve(api,events):
    import uvicorn
    from fastapi import Depends
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(64)
    origin="http://127.0.0.1:"+str(sock.getsockname()[1])
    api.app.state.sync_lab_origin=origin
    @api.app.post("/api/sync-lab/open",dependencies=[Depends(api.require_session)])
    def panel():
        events.put("show");return {"ok":True}
    config=uvicorn.Config(api.app,log_config=None,access_log=False,loop="asyncio",http="h11",ws="none")
    server=uvicorn.Server(config)
    threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True).start()
    return origin,server

"""Isolated account workspace routing. Only included when a candidate endpoint exists."""
import importlib.util, json, secrets, sqlite3, threading, time, uuid
from contextlib import closing
from pathlib import Path
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from account_client import remote
from account_replica import Replica, positions, journal
from service import _dpapi

class Workspaces:
    def __init__(self,root,source,config):
        self.root=root/'account-v3'
        self.root.mkdir(exist_ok=True)
        self.config=json.loads(config.read_text())
        # Overrides select a different address, never a different trust root.
        override=root/'account-address.json'
        if override.exists():
            from service import private_address
            addr=json.loads(override.read_text())
            port=addr['port']
            if type(port)!=int or not 1024<=port<=65535:raise ValueError()
            self.config.update(host=str(private_address(addr['host'])),port=port)
        self.source=source
        self.lock=threading.RLock()
        self.current=None
        self.ticket=''
        self.store=self.root/'session.sqlite'
        with closing(sqlite3.connect(self.store)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS identity(id INTEGER PRIMARY KEY,data BLOB)')
            db.execute('CREATE TABLE IF NOT EXISTS installation(id INTEGER PRIMARY KEY,data BLOB)')
            if not db.execute('SELECT 1 FROM installation').fetchone():
                db.execute('INSERT INTO installation VALUES(1,?)',(_dpapi(secrets.token_hex(32).encode(),protect=True),))
                db.commit()
    def activate(self,s):
        if self.current and self.current[0]['token']==s['token']:return
        folder=self.root/str(uuid.UUID(s['uid']))
        spec=importlib.util.spec_from_file_location('zh_workspace',self.source)
        mod=importlib.util.module_from_spec(spec)
        mod.WORKSPACE=folder
        spec.loader.exec_module(mod)
        replica=Replica(mod.DB_PATH)
        self.current=(s,mod,replica)
        self.ticket=secrets.token_urlsafe(32)
    def dispatch(self,req):
        op=req['op']
        if op in ('login','load','local'):
            with self.lock, closing(sqlite3.connect(self.store)) as db:
                if op=='login':
                    if db.execute('SELECT 1 FROM identity').fetchone():return dict(error='active')
                    proof=_dpapi(db.execute('SELECT data FROM installation').fetchone()[0],protect=False).decode()
                    s=remote(self.config,'login',dict(req['payload'],platform='Windows',installation=proof))
                    if 'error' in s:return s
                    self.activate(s)
                    db.execute('INSERT INTO identity VALUES(1,?)',(_dpapi(json.dumps(s).encode(),protect=True),))
                    db.commit()
                else:
                    row=db.execute('SELECT data FROM identity').fetchone()
                    if not row:return {}
                    self.activate(json.loads(_dpapi(row[0],protect=False)))
                s=self.current[0]
                return dict(uid=s['uid'],name=s['name'],device=s['device'],ticket=self.ticket)
        with self.lock:
            if not self.current or req.get('ticket')!=self.ticket:return dict(error='auth')
            s,mod,replica=self.current
            if op=='logout':
                with journal.transaction(self.store) as db:db.execute("DELETE FROM identity")
                self.current=None
                self.ticket=''
        def rpc(path,body):
            if op!='logout' and self.ticket!=req['ticket']:raise PermissionError()
            result=remote(self.config,path,body,s['token'])
            if result.get('error')=='auth':raise PermissionError()
            if result.get('error'):raise ValueError()
            return result
        if op=='sync':return replica.exchange(s['device'],rpc)
        if op=='wait':
            with journal.transaction(replica.path) as db:p=positions(db)
            return rpc('wait',dict(p,desktopWait=True))
        if op=='logout':
            try:rpc('logout',{})
            except Exception:pass
            return {}
        if op not in ('devices','revoke','conflicts'):raise ValueError()
        return rpc(op,req.get('payload',{}))

    def attach(self,app):
        @app.post('/api/workspace')
        def workspace(payload:dict,request:Request):
            if request.headers.get('x-zhiji-workspace')!='1':raise HTTPException(403)
            try:
                response=JSONResponse(self.dispatch(payload))
                if payload['op'] in ('login','load') and self.ticket:
                    response.set_cookie('zh_workspace',self.ticket,httponly=True,samesite='strict')
                if payload['op']=='logout' or not self.ticket:response.delete_cookie('zh_workspace')
                return response
            except PermissionError:return {'error':'auth'}
            except Exception:
                import logging
                logging.getLogger(__name__).warning('Account operation unavailable')
                return {'error':'unavailable'}
        app.add_middleware(Route,hub=self)

class Route:
    def __init__(self,app,hub):
        self.app=app
        self.hub=hub
    async def __call__(self,scope,receive,send):
        path=scope.get('path','')
        if scope['type']=='http' and path.startswith('/api/') and path not in ('/api/workspace','/api/health','/api/desktop/status'):
            req=Request(scope)
            ticket=req.cookies.get('zh_workspace')
            claimed=req.headers.get('x-zhiji-ticket')
            if ticket or claimed or self.hub.current:
                active=self.hub.current
                if not active or ticket!=self.hub.ticket or (claimed!=ticket and (claimed or req.method!='GET')):
                    return await JSONResponse({'detail':'请重新打开当前资料库'},status_code=401)(scope,receive,send)
                if path=='/api/auth/status':
                    return await JSONResponse(dict(authenticated=True,needs_setup=False))(scope,receive,send)
                if path.startswith(('/api/auth/','/api/sync','/api/account','/api/attachments/storage')):
                    return await JSONResponse({'detail':'账号模式不支持此本机操作'},status_code=403)(scope,receive,send)
                private_scope=dict(scope,workspace_authorized=active[1].DATA_DIR)
                return await active[1].app(private_scope,receive,send)
        return await self.app(scope,receive,send)

"""Exercise the installed FastAPI lifespan and HTTP health endpoint before admitting user traffic."""
import asyncio
import json
import os
import socket
from urllib.request import ProxyHandler, build_opener

from desktop import PROFILE, sandbox
from main import app, get_db
import uvicorn


async def check():
    if sandbox and os.getenv('ZH_TEST_FAIL') == 'startup':
        raise RuntimeError('Simulated startup failure')

    async def restricted(scope, receive, send):
        if scope['type'] == 'http' and scope['path'] != '/api/health':
            await send({'type': 'http.response.start', 'status': 503, 'headers': []})
            await send({'type': 'http.response.body', 'body': b''})
            return
        await app(scope, receive, send)

    def probe(port):
        with build_opener(ProxyHandler({})).open(f'http://127.0.0.1:{port}/api/health', timeout=3) as response:
            data = json.load(response)
        if not data['success'] or not data['desktop_ready'] or (sandbox and os.getenv('ZH_TEST_FAIL') == 'health'):
            raise RuntimeError('新版本服务健康检查未通过')
        with get_db() as db:
            if db.execute('pragma quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('新版数据库完整性检查失败')

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        server = uvicorn.Server(uvicorn.Config(restricted, lifespan='on', access_log=False))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError('新版本服务启动失败')
                await asyncio.sleep(.05)
            await asyncio.to_thread(probe, sock.getsockname()[1])
        finally:
            server.should_exit = True
            await task


if __name__ == '__main__':
    asyncio.run(check())

"""Exercise the installed FastAPI lifespan and HTTP health endpoint before admitting user traffic."""
import asyncio
import json
from hashlib import sha256
import os
import socket
import sqlite3
from contextlib import closing
from urllib.request import ProxyHandler, build_opener

from desktop import BUNDLE, PROFILE, SCHEMA, VERSION, sandbox, version_file

# Must be set before importing the application: its ordinary bootstrap migrates the DB.
os.environ['ZHIJI_UPDATE_PROBE_PID'] = str(os.getpid())
from main import app, DB_PATH, SCHEMA_VERSION, UPDATE_PROBE
import uvicorn


def validate_bundle(root, version, isolated):
    info = json.loads((root / 'app/build-info.json').read_text(encoding='utf-8'))
    source = {'release': 'github-releases', 'candidate-offline': 'offline'}
    channel = info.get('channel')
    if (info.get('version') != version or channel not in source or
            source[channel] != info.get('update_source') or
            (channel == 'candidate-offline' and not isolated)):
        raise RuntimeError('软件版本或更新通道不一致')
    files = info.get('resources', {})
    required = {'app/Zhiji.exe', 'app/version.txt', 'preview-backend/main.py',
                'preview-backend/sync_runtime.py', 'sync_lab/service.py',
                'frontend/dist/index.html', 'licenses/dependencies.json'}
    if not required.issubset(files):
        raise RuntimeError('安装资源清单不完整')
    for name, digest in files.items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError('安装资源校验失败')


async def check():
    if not UPDATE_PROBE or DB_PATH != (PROFILE / 'data' / 'zhiji.db').resolve():
        raise RuntimeError('升级探测必须在隔离的只读进程中运行')
    if version_file.exists():
        validate_bundle(BUNDLE, VERSION, bool(sandbox))
    if sandbox and os.getenv('ZH_TEST_FAIL') == 'startup':
        raise RuntimeError('Simulated startup failure')

    async def restricted(scope, receive, send):
        if scope['type'] == 'http' and (scope['method'] != 'GET' or scope['path'] != '/api/health'):
            await send({'type': 'http.response.start', 'status': 503, 'headers': []})
            await send({'type': 'http.response.body', 'body': b''})
            return
        await app(scope, receive, send)

    def probe(port):
        with build_opener(ProxyHandler({})).open(f'http://127.0.0.1:{port}/api/health', timeout=3) as response:
            data = json.load(response)
        required = ('success', 'desktop_ready', 'upgrade_probe', 'sync_integrated')
        if any(data.get(field) is not True for field in required) or (sandbox and os.getenv('ZH_TEST_FAIL') == 'health'):
            raise RuntimeError('新版本服务健康检查未通过')
        with closing(sqlite3.connect(DB_PATH.as_uri() + '?mode=ro', uri=True)) as db:
            if not SCHEMA == SCHEMA_VERSION == db.execute('pragma user_version').fetchone()[0]:
                raise RuntimeError('新版数据库版本不兼容')
            if db.execute('pragma quick_check').fetchall() != [('ok',)] or db.execute('pragma foreign_key_check').fetchone():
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

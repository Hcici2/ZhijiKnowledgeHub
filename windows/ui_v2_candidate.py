"""Isolated UI V2 delivery only. Does not register services or change the installed app."""
import ctypes
import json
import os
import ssl
import subprocess
import sys
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE / 'service'
BUNDLE = Path(sys.executable).parent.parent
sys.path[:0] = [str(BASE / 'cloud'), str(BUNDLE / 'sync_lab')]


def notify(text):
    ctypes.windll.user32.MessageBoxW(None, text, '知己 · UI V2 本机验收', 0x40)


def main():
    from hub import Hub, Server, Handler, certificate, private_address, _dpapi
    from deploy import lease
    if BUNDLE.parent.parent.resolve() != BASE / 'desktop/program':
        raise ValueError('unexpected runtime')
    cfg = json.loads((ROOT / 'endpoint.json').read_text())
    client = json.loads((BUNDLE / 'preview-backend/account-endpoint.json').read_text())
    if cfg != client or cfg['host'] != '127.0.0.1':
        raise ValueError('unexpected endpoint')
    if sys.argv[1:] == ['accounts']:
        accounts = json.loads(_dpapi((ROOT / 'qa.dpapi').read_bytes(), protect=False))
        notify('仅用于此电脑的隔离候选版，请勿使用个人资料。\n\n' +
               '\n\n'.join(name + '    ' + value for name, value in accounts.items()))
        return
    exe = str(BUNDLE / 'app/Zhiji.exe')
    with lease(ROOT):
        chain, key, pin, _, password = certificate(ROOT, private_address(cfg['host']))
        if pin != cfg['pin'] or not (ROOT / 'accounts.sqlite').is_file():
            raise ValueError('identity mismatch')
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(chain, key, password=password)
        if sys.argv[1:] == ['check']:
            print('Verified loopback and matching service identity')
            return
        class Local(Server):
            daemon_threads = False
        with Local((cfg['host'], cfg['port']), Handler) as server:
            server.accounts = Hub(ROOT)
            server.context = tls
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                subprocess.run([exe], cwd=BUNDLE/'app', check=True)
            finally:
                server.shutdown()
                worker.join()


if __name__ == '__main__':
    import sqlite3
    try:
        main()
    except Exception as e:
        if sys.argv[1:] == ['check']:
            raise
        if isinstance(e, sqlite3.OperationalError) and 'locked' in str(e):
            subprocess.run([str(BUNDLE / 'app/Zhiji.exe')], cwd=BUNDLE/'app')
        else:
            notify('本机测试服务未启动，请检查 39678 端口和本机配置。仍可打开 desktop 目录内 program 下的 launch.vbs 进入本机模式。')

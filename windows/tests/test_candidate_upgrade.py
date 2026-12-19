"""Regression from the accepted Sync003 candidate, always isolated and on loopback."""
import argparse
from contextlib import closing
from hashlib import sha256
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import tempfile
import time
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

BASELINE = "c853368fcd2650d990fe98c252bef34f992672c185a1dd223025efd16a1c2b2e"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run(old, candidate):
    if digest(old) != BASELINE:
        raise ValueError('仅接受已核对的 0.3.2 隔离安装包')
    if candidate:
        metadata = json.loads(candidate.with_name('build-info.json').read_text(encoding='utf-8'))
        if metadata['channel'] != 'candidate-offline' or digest(candidate) != candidate.with_name('SHA256.txt').read_text().split()[0]:
            raise ValueError('仅接受独立候选包，摘要须与构建记录一致')
    with tempfile.TemporaryDirectory(prefix='zhiji-handover-') as directory:
        root = Path(directory)
        program = root / 'program'
        data = root / 'profile/data'
        db = data / 'zhiji.db'
        with socket.socket() as picker:
            picker.bind(('127.0.0.1', 0))
            port = picker.getsockname()[1]
        origin = 'http://127.0.0.1:' + str(port)
        env = dict(os.environ, ZHIJI_N1_SANDBOX=directory, ZH_TEST_PORT=str(port), ZH_TEST_FAIL='')
        for key in ('PYTHONPATH', 'PYTHONHOME', 'ZHIJI_BACKUP_DIR', 'ZHIJI_DATA_DIR'):
            env.pop(key, None)
        credentials = {'password': secrets.token_urlsafe(18)}

        def setup(exe, fault=''):
            result = subprocess.run([str(exe), '--isolated', directory], env=dict(env, ZH_TEST_FAIL=fault),
                                    capture_output=True, timeout=120)
            if bool(result.returncode) != bool(fault):
                raise RuntimeError('Unexpected installer result: '+str(result.returncode)+' '+
                                   result.stderr.decode('utf8', 'replace')[-800:])

        def generation():
            return (program / 'current.txt').read_text().strip()

        def bundle():
            return program / 'versions' / generation()

        def service(action):
            here = bundle()
            subprocess.run([str(here / 'runtime/python.exe'), '-B', str(here / 'app/desktop.py'), action,
                            '--headless'], cwd=here, env=env, check=True, timeout=35)
            # The embedded interpreter removes its PID file before closing DLLs and logs.
            if action == 'stop':
                time.sleep(1)

        def request(endpoint, value=None, verb='POST'):
            data = value if isinstance(value, bytes) else json.dumps(value).encode() if value is not None else None
            content = 'application/octet-stream' if isinstance(value, bytes) else 'application/json'
            req = Request(origin+'/api/'+endpoint, data=data, method=verb if value is not None else 'GET',
                          headers={'Origin': origin, 'Content-Type': content})
            with client.open(req, timeout=8) as reply:
                return json.load(reply) if reply.headers.get_content_type() == 'application/json' else reply.read()

        def snapshot():
            with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn:
                assert conn.execute('pragma integrity_check').fetchall() == [('ok',)]
                assert not conn.execute('pragma foreign_key_check').fetchall()
                return {t: conn.execute('select * from "'+t+'"').fetchall()
                        for t, in conn.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")}

        setup(old)
        previous = generation()
        assert previous.startswith('0.3.2-')
        client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        service('start')
        try:
            assert request('desktop/status')['version'] == '0.3.2'
            request('auth/setup', credentials)
            attachment = request('attachments?name=offline.txt', b'test-media')['id']
            record = request('records', {'content': '换代测试', 'attachment_ids': [attachment]})['record']
            task = request('tasks', {'record_id': record['id'], 'title': '保留任务'})
            sync = request('sync/settings', {'enabled': True, 'bind_address': '127.0.0.1', 'port': 0}, 'PUT')
            assert sync['running'] and sync['active_address'] == '127.0.0.1'
            request('sync/check', {})
        finally:
            service('stop')
        before = snapshot()
        assert before['sync_info'] and before['attachments'] and before['records'] and before['note_tasks']
        files = {p: digest(p) for p in (data/'attachments').iterdir() if p.is_file()}
        assert files
        public_identity = digest(data / 'tls-ca.pem')
        assert not (data / 'tls-transport.dpapi').exists()
        print('PASS isolated 0.3.2 install, synthetic login, note, task, attachment and loopback TLS', flush=True)
        if not candidate:
            return
        for fault in ('health', 'crash-after-data', 'crash-after-pointer'):
            setup(candidate, fault)
            if fault.startswith('crash'):
                names = (program/'repair.txt').read_text().splitlines()
                assert names[0] == previous
                subprocess.run([str(program/'versions'/previous/'runtime/python.exe'), '-B',
                                str(program/'versions'/names[1]/'app/provision.py'), '--repair'], env=env,
                               check=True, timeout=45)
            assert generation() == previous and before == snapshot()
            assert digest(data / 'tls-ca.pem') == public_identity
            assert not (data / 'tls-transport.dpapi').exists()
            assert all(digest(p) == value for p, value in files.items())
            assert not (root/'profile/runtime/upgrade-pending/before.json').exists()
            print('PASS rollback after', fault, 'all previous SQLite rows and original hashes intact', flush=True)

        setup(candidate)
        assert generation().startswith(metadata['version'] + '-')
        assert not (data / 'tls-transport.dpapi').exists(), 'probe activated LAN before commit'
        assert json.loads((bundle()/'app/build-info.json').read_text()) == metadata
        for name, expected in metadata['resources'].items():
            assert digest(bundle()/name) == expected, name
        assert sorted(p.stem for p in (bundle()/'sync_lab').glob('*.py')) == metadata['sync_modules']
        assert not {'workbench', 'focus', 'windows_lab'}.intersection(metadata['sync_modules'])
        assert not (bundle()/'runtime/Lib/tkinter').exists()
        client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        service('start')
        try:
            assert request('desktop/status')['version'] == metadata['version']
            assert request('auth/login', credentials)['authenticated']
            assert request('health')['sync_integrated']
            assert request('records')['records'][0]['content'] == record['content']
            assert request('tasks')['tasks'][0]['id'] == task['id']
            assert request('attachments/'+attachment+'/file') == b'test-media'
            status = request('sync/status')
            assert status['running'] and status['active_address'] == '127.0.0.1'
        finally:
            service('stop')
        assert digest(data / 'tls-ca.pem') == public_identity
        assert (data / 'tls-transport.dpapi').is_file()
        after = snapshot()
        assert before['sync_info'] == after['sync_info'] and before['sync_ids'] == after['sync_ids']
        assert all(digest(p) == value for p, value in files.items())
        print('PASS recovery and retry ->', metadata['version'], 'login, note, task, attachment, original identity,',
              len(metadata['resources']), 'resource digests and', len(metadata['sync_modules']), 'runtime sync modules')


if __name__ == '__main__':
    cmd = argparse.ArgumentParser()
    cmd.add_argument('old', type=Path)
    cmd.add_argument('candidate', nargs='?', type=Path)
    args = cmd.parse_args()
    run(args.old.resolve(), args.candidate.resolve() if args.candidate else None)

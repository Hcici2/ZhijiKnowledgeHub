"""Validate hard process interruption with a real loopback server and a disposable account."""
from contextlib import contextmanager
from http.cookiejar import CookieJar
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request
from uuid import uuid4


@contextmanager
def process(backend):
    log=backend/'uvicorn-test.log'
    with log.open('wb') as stream:
        code=(f'import sys;sys.path[:0]={[str(backend),*filter(None,sys.path)]!r};'
              "import uvicorn;uvicorn.run('main:app',host='127.0.0.1',port=0)")
        child=subprocess.Popen([sys._base_executable,'-c',code],stdout=stream,stderr=subprocess.STDOUT)
        try:
            for _ in range(100):
                match=re.search(r'Uvicorn running on (http://127\.0\.0\.1:\d+)',log.read_text(errors='replace'))
                if match: break
                if child.poll() is not None: raise RuntimeError(log.read_text(errors='replace'))
                time.sleep(.05)
            else: raise TimeoutError('isolated server did not start')
            session=build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
            def api(path,method='GET',body=None):
                req=Request(match[1]+'/api/'+path,method=method,data=json.dumps(body).encode() if body is not None else None,
                            headers={'Origin':'http://127.0.0.1:18766','Content-Type':'application/json'})
                with session.open(req,timeout=5) as resp: return json.load(resp)
            yield api
        finally:
            child.kill()  # the subprocess object created in this test only
            child.wait(timeout=5)


class ProcessRecovery(unittest.TestCase):
    def test_hard_exit_then_expired_countdown(self):
        with tempfile.TemporaryDirectory() as temp:
            backend=Path(temp)
            for name in ('main','attachments','timer','local_auth','excel_export','record_export'):
                shutil.copy2(Path(__file__).with_name(name+'.py'),backend)
            password={'password':uuid4().hex}
            with process(backend) as api:
                api('auth/setup','POST',password)
                rid=api('records','POST',{'content':'恢复验证'})['record']['id']
                tid=api('tasks','POST',{'title':'截止后恢复','record_id':rid})['id']
                api(f'timer/tasks/{tid}/action','POST',{'action':'start','op_id':str(uuid4()),'seconds':2,'policy':'complete'})
            time.sleep(4)
            with process(backend) as api:
                api('auth/login','POST',password)
                for _ in range(2):
                    data=api(f'timer/tasks/{tid}')
                    self.assertEqual(data['runs'][0]['work'],2)
                    events=[e for e in data['events'] if e['kind']=='due']
                    self.assertEqual(len(events),1)
                    self.assertGreater(events[0]['written'],events[0]['effective'])
                self.assertIsNotNone(api('tasks')['tasks'][0]['completed_at'])

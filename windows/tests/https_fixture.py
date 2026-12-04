"""Serve the two GitHub Releases asset paths over TLS without external publication."""
from contextlib import contextmanager
from functools import partial
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import ssl
import subprocess
import threading


@contextmanager
def release_server(stage, directory):
    key, cert = stage/'qa-tls.key', stage/'qa-tls.pem'
    openssl = shutil.which('openssl') or r'C:\Program Files\Git\usr\bin\openssl.exe'
    subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=localhost', '-keyout', str(key), '-out', str(cert)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    seen = []
    class Assets(SimpleHTTPRequestHandler):
        def do_GET(self):
            prefix = '/Hcici2/ZhijiKnowledgeHub/releases/latest/download/'
            leaf = self.path.removeprefix(prefix)
            if self.path != prefix+leaf or leaf not in ('Zhiji-Setup-x64.exe','zhiji-release.p7m'):
                self.send_error(404)
                return
            seen.append(leaf)
            self.path = '/'+leaf
            super().do_GET()

    server = ThreadingHTTPServer(('127.0.0.1',0),partial(Assets,directory=str(directory)))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert,key)
    server.socket = ctx.wrap_socket(server.socket,server_side=True)
    worker = threading.Thread(target=server.serve_forever,daemon=True)
    worker.start()
    try:
        yield str(server.server_port),sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        assert seen == ['zhiji-release.p7m','Zhiji-Setup-x64.exe']
    finally:
        server.shutdown()
        server.server_close()
        worker.join()

"""Build the x64 WinForms host from a pinned Microsoft SDK; no runtime download."""
from hashlib import sha256
from pathlib import Path
import os
import re
import shutil
import subprocess
from zipfile import ZipFile

SDK_SHA = 'ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74'
HERE = Path(__file__).resolve().parent

def update_channel(pin, isolated_only):
    approved = (HERE / 'publisher.sha256').read_text(encoding='ascii').strip().lower()
    if not re.fullmatch('[0-9a-f]{64}', approved) or not re.fullmatch('[0-9a-f]{64}', pin):
        raise ValueError('发布证书指纹配置无效')
    if isolated_only:
        if approved == pin:
            raise ValueError('隔离候选版不得使用正式发布证书')
        return 'candidate-offline'
    if approved != pin:
        raise ValueError('正式构建需要经审查的 windows/publisher.sha256，与长期发布证书一致')
    return 'release'


def build_shell(staging, version, cert, isolated_only):
    sdk = Path(os.environ['ZHIJI_WEBVIEW2_NUPKG'])
    if sha256(sdk.read_bytes()).hexdigest() != SDK_SHA:
        raise ValueError('WebView2 SDK hash mismatch')
    pin = sha256(cert.read_bytes()).hexdigest()
    update_channel(pin, isolated_only)
    dest = staging/'shell'
    dest.mkdir()
    with ZipFile(sdk) as z:
        for name in ('lib/net462/Microsoft.Web.WebView2.Core.dll','lib/net462/Microsoft.Web.WebView2.WinForms.dll',
                     'runtimes/win-x64/native/WebView2Loader.dll','LICENSE.txt','NOTICE.txt'):
            (dest/Path(name).name).write_bytes(z.read(name))
    product = staging/'Product.cs'
    product.write_text('internal static class Product { internal const bool IsolatedOnly='+('true' if isolated_only else 'false')+'; internal const string Version="'+version+'", Pin="'+pin+'";}')
    icon = HERE/'shell/Zhiji.ico'
    shutil.copy2(icon,dest/icon.name)
    compiler = Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    refs = ['System.Windows.Forms','System.Drawing','System.Security','System.Web.Extensions','System.Net.Http']
    subprocess.run([str(compiler),'/nologo','/target:winexe','/platform:x64','/utf8output','/codepage:65001',
                    '/win32icon:'+str(icon),'/out:'+str(dest/'Zhiji.exe'),
                    *['/r:'+r+'.dll' for r in refs],*['/r:'+str(p) for p in dest.glob('Microsoft.*.dll')],
                    str(product),*map(str,(HERE/'shell').glob('*.cs'))],check=True)
    return dest

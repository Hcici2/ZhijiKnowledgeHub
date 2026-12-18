"""Compile both updater policies. No Internet, certificate store or real profile needed."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import shell_build
import build


class ChannelTest(unittest.TestCase):
    def test_only_required_sync_modules_are_included(self):
        modules = build.sync_modules(HERE.parent)
        self.assertEqual(modules, sorted(build.SYNC))
        self.assertTrue({'service', 'journal', 'native_rows'}.issubset(modules))
        self.assertTrue({'focus', 'windows_lab', 'workbench'}.isdisjoint(modules))
        for wrong in (modules + ['focus'], modules + ['windows_lab'], modules[1:]):
            with self.assertRaisesRegex(ValueError, '同步模块'):
                build.sync_modules(HERE.parent, wrong)

    def test_candidate_pin_must_not_be_the_official_pin(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path / 'publisher.sha256').write_text('a' * 64)
            with patch.object(shell_build, 'HERE', path):
                for isolated in (True, False):
                    valid, invalid = ('b' * 64, 'a' * 64) if isolated else ('a' * 64, 'b' * 64)
                    self.assertEqual(shell_build.update_channel(valid, isolated),
                                     'candidate-offline' if isolated else 'release')
                    with self.assertRaises(ValueError):
                        shell_build.update_channel(invalid, isolated)

    def run_updater(self, isolated):
        fixture = os.getenv('ZHIJI_PUBLIC_UPDATE_FIXTURE')
        pin = (HERE / 'publisher.sha256').read_text().strip()
        manifests = []
        if not fixture and isolated:
            pin = 'b' * 64
        if fixture:
            test = Path(fixture)
            other = sha256((test / 'test.cer').read_bytes()).hexdigest()
            self.assertNotEqual(pin, other)
            if isolated:
                pin = other
            manifests = [str(test / 'v2/zhiji-release.p7m')]
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            product = folder / 'Product.cs'
            product.write_text('internal class Product{internal static readonly bool IsolatedOnly='
                               + str(isolated).lower() + ';internal const string Version="0.3.0", Pin="'+pin+'";}')
            exe = folder / 'ChannelTest.exe'
            compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
            subprocess.run([str(compiler), '/nologo', '/r:System.Security.dll', '/r:System.Net.Http.dll',
                            '/r:System.Web.Extensions.dll', '/out:' + str(exe), str(product),
                            str(HERE / 'shell/Updater.cs'), str(HERE / 'tests/ChannelTest.cs')], check=True)
            test = subprocess.run([str(exe), temp, *manifests], timeout=15)
            self.assertEqual(test.returncode, 0)

    def test_candidate_rejects_the_release_feed_even_for_download_retries(self):
        self.run_updater(True)

    def test_release_uses_the_configured_feed_and_refuses_candidate_signature(self):
        self.run_updater(False)


if __name__ == '__main__':
    unittest.main()

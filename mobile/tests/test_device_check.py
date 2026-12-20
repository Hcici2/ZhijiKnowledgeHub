import unittest
import subprocess
import sys
import tempfile
from pathlib import Path
from device_check import info, target, PACKAGE, TEST_CERT


class DeviceGateTest(unittest.TestCase):
    def test_cli_refuses_mismatched_digest_before_contacting_device(self):
        source = Path(__file__).with_name("device_check.py")
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "synthetic.apk"
            sample.write_bytes(b"test")
            run = subprocess.run([sys.executable, "-X", "utf8", str(source), "no-adb", "no-tools",
                                  str(sample), "0"*64], capture_output=True, encoding="utf8")
        self.assertEqual(run.returncode, 1)
        self.assertIn("摘要不符", run.stderr)
        self.assertNotIn("Traceback", run.stderr)

    def test_no_ambiguous_or_unauthorized_device(self):
        row = "synthetic device product:test transport_id:15"
        self.assertEqual(target(row, "synthetic"), "15")
        for bad in ("", row+"\nother device", row+"\nother offline", "synthetic unauthorized",
                    "synthetic offline", row.replace("synthetic", "other"), row.replace(":15", ":abc")):
            with self.assertRaises(ValueError):
                target(bad, "synthetic")

    def test_only_original_test_signer_and_package(self):
        meta = f"package: name='{PACKAGE}' versionCode='10' versionName='0.1.9-test'"
        cert = "Signer #1 certificate SHA-256 digest: "+TEST_CERT
        self.assertEqual(info(meta, cert), (10, "0.1.9-test"))
        for m, c in ((meta, cert+"0"), (meta, cert+"\n"+cert), (meta.replace(".test", ""), cert),
                     (meta.replace("-test", ""), cert), (meta, "")):
            with self.assertRaises(ValueError):
                info(m, c)

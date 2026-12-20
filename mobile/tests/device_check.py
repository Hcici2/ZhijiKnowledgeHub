"""Read-only USB gate for Zhiji test builds. Never print logs, tokens or serial numbers."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

PACKAGE = "com.zhiji.knowledgehub.test"
# Public SHA-256 of the original test certificate, not a release trust root.
TEST_CERT = "eb25b0b9066aa2e3a4cedf724eba9f3dd06842da1a0df76f4eb1ae3fc7a6b341"
SYMPTOMS = ("FATAL EXCEPTION", "SQLiteException", "SSLHandshakeException", "SocketTimeoutException",
            "ConnectException", "SecurityException", "Uncaught", "ERR_CONNECTION", "ANR in " + PACKAGE)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def target(listing, usb_serial):
    rows = [line.split() for line in listing.splitlines()
            if re.search(r"^\S+\s+(device|unauthorized|offline|sideload|recovery)\b", line)]
    require(len(rows) == 1 and rows[0][1] == "device", "仅连接一台已授权的 USB 手机")
    row = rows[0]
    require(row[0] == usb_serial and not row[0].startswith("emulator-"), "USB 目标不匹配")
    ids = [word[13:] for word in row if word.startswith("transport_id:")]
    require(len(ids) == 1 and ids[0].isdigit(), "没有确定唯一 USB 连接")
    return ids[0]


def info(badging, verification):
    version = re.match(r"package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", badging)
    require(version and version[1] == PACKAGE and re.fullmatch(r"\d+\.\d+\.\d+-test", version[3]),
            "必须使用知己 Android 测试包")
    certs = re.findall(r"Signer #\d+ certificate SHA-256 digest: ([a-fA-F0-9]+)", verification)
    require(certs == [TEST_CERT], "测试证书不一致")
    return int(version[2]), version[3]


def check(adb, tools, apk, sha256):
    def run(*argv, optional=False):
        r = subprocess.run(argv, capture_output=True, timeout=40)
        if r.returncode and not (optional and r.returncode == 1 and not r.stdout.strip() and not r.stderr.strip()):
            raise ValueError("命令失败，请检查 USB 授权、安装状态或本机 SDK")
        return r.stdout.decode("utf-8", "replace").strip()

    def inspect(p):
        return info(run(tools / "aapt.exe", "dump", "badging", p),
                    run(tools / "apksigner.bat", "verify", "--print-certs", p))

    require(apk.suffix == ".apk" and hashlib.sha256(apk.read_bytes()).hexdigest() == sha256.lower(),
            "待验收 APK 文件摘要不符")
    new_code, new_name = inspect(apk)
    tid = target(run(adb, "devices", "-l"), run(adb, "-d", "get-serialno"))

    def phone(*args, **kw):
        return run(adb, "-t", tid, *args, **kw)

    require(phone("shell", "am", "get-current-user") == "0", "手机用户已变化，停止核对")
    path = phone("shell", "pm", "path", "--user", "0", PACKAGE)
    require(re.fullmatch(r"package:/data/app/[^\r\n]+/base\.apk", path), "测试应用未安装或包含拆分 APK")
    with tempfile.TemporaryDirectory() as tmp:
        original = Path(tmp) / "base.apk"
        phone("pull", path[8:], original)
        code, name = inspect(original)
        same = hashlib.sha256(original.read_bytes()).hexdigest() == sha256.lower()
    require(new_code > code or (same and new_code == code), "旧版本或同版本不同文件，不允许覆盖")
    pid = phone("shell", "pidof", PACKAGE, optional=True)
    result = dict(package=PACKAGE, installed=name, installedCode=code, candidate=new_name,
                  candidateCode=new_code, sameApk=same, sameTestSigner=True, running=bool(pid))
    if pid:
        require(pid.isdigit(), "无法确定唯一调试进程")
        logs = phone("logcat", "-d", "--pid=" + pid, "-t", "800", "-v", "brief")
        require(pid == phone("shell", "pidof", PACKAGE), "进程已变化，请重测")
        result["recentErrors"] = {name: logs.count(name) for name in SYMPTOMS if name in logs}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="只读核验当前 USB 手机的知己测试版，不执行安装或备份")
    parser.add_argument("adb", type=Path)
    parser.add_argument("tools", type=Path)
    parser.add_argument("apk", type=Path)
    parser.add_argument("sha256")
    try:
        print(json.dumps(check(**vars(parser.parse_args())), ensure_ascii=False))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, (str(exc) if isinstance(exc, ValueError) else "无法执行 SDK 核验") + "\n")

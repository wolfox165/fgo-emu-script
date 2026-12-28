# -*- coding: utf-8 -*-
"""adbwrap 单测：超时异常类型（B5）+ 临时文件清理（B12）。

只读探测：不注入（不调 tap/swipe/key），仅 devices/超时 shell；
adb 未安装时跳过。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import adbwrap  # noqa: E402

ADB = adbwrap.DEFAULT_ADB
WORKDIR = os.path.join(ROOT, "tests", "_tmp", "adbw")


def _device_online():
    """设备已在线（adb devices 输出含 <serial> device）。
    旧逻辑只检查 adb.exe 存在——无模拟器/未连接时 test_shell 直接报错，
    '全绿'口径需要在离线环境可复现（2026-09-07 修订）。"""
    if not os.path.exists(ADB):
        return False
    try:
        a = adbwrap.Adb(adb=ADB, workdir=WORKDIR, dry_run=True)
        rc, data, _err = a._run(["devices"], timeout=20)
    except Exception:
        return False
    if rc != 0:
        return False
    for line in data.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if (len(parts) >= 2 and parts[0] == adbwrap.DEFAULT_SERIAL
                and parts[1] == "device"):
            return True
    return False


class TestAdbwrap(unittest.TestCase):
    def setUp(self):
        os.makedirs(WORKDIR, exist_ok=True)
        for f in os.listdir(WORKDIR):
            os.remove(os.path.join(WORKDIR, f))

    def _make(self):
        return adbwrap.Adb(adb=ADB, workdir=WORKDIR, dry_run=True)

    def test_devices_temp_cleanup(self):
        """B12：成功调用后 _out_/_err_ 临时文件不残留（screencap 目标除外）。"""
        if not os.path.exists(ADB):
            self.skipTest("adb 未安装")
        a = self._make()
        rc, data, err = a._run(["devices"], timeout=20)
        self.assertEqual(rc, 0)
        left = [f for f in os.listdir(WORKDIR)
                if f.startswith("_out_") or f.startswith("_err_")]
        self.assertEqual(left, [], "临时文件未清理: %s" % left)

    def test_timeout_raises_adb_error(self):
        """B5：subprocess timeout 必须抛 AdbError（而非裸 TimeoutExpired）——
        plan_runner/emu_runner 统一按 AdbError 处理。"""
        if not os.path.exists(ADB):
            self.skipTest("adb 未安装")
        a = adbwrap.Adb(adb=ADB, workdir=WORKDIR, dry_run=True)
        with self.assertRaises(adbwrap.AdbError):
            a._run(["shell", "sleep 3"], timeout=1)

    def test_timeout_cleans_temp_out(self):
        """B13（2026-09-07）：超时路径必须清理临时 _out_*.bin（B12 只承诺
        保留 _err_*.txt 供排查；_out 残留=高频超时下无限累积泄漏）。"""
        if not os.path.exists(ADB):
            self.skipTest("adb 未安装")
        a = adbwrap.Adb(adb=ADB, workdir=WORKDIR, dry_run=True)
        with self.assertRaises(adbwrap.AdbError):
            a._run(["shell", "sleep 3"], timeout=1)
        left_out = [f for f in os.listdir(WORKDIR) if f.startswith("_out_")]
        self.assertEqual(left_out, [],
                         "超时后 _out_ 临时文件未清理: %s" % left_out)

    def test_shell_ok_is_readonly(self):
        if not _device_online():
            self.skipTest("adb 设备未连接（emulator-5554 不在线）")
        a = adbwrap.Adb(adb=ADB, workdir=WORKDIR, dry_run=True)
        out, err = a.shell("getprop ro.build.version.release")
        self.assertTrue(out.strip() or err.strip())


if __name__ == "__main__":
    unittest.main()

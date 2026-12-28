# -*- coding: utf-8 -*-
"""adbwrap 的两处真机回归（2026-11-14 19:45 那次 rc=99 的直接原因）。

① 工作目录被清理工具删掉后 `open(outfile, "wb")` 抛
   `FileNotFoundError(2, 'No such file or directory')`（**不带文件名**，
   现场看不出路径）→ 现在每次调用前重建工作目录。
② 真机见过 `rc=143 len=1919798`：adb 被信号收掉但 PNG 整帧写完了，
   旧判据 `rc != 0` 一律当失败 → 现在按「字节数 + PNG 尾标」判定。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures')
import os
import shutil
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "runner"))

import adbwrap  # noqa: E402

FIXTURE = os.path.join(_HERE, "fixtures", "result_page_live.png")


def _png_bytes():
    with open(FIXTURE, "rb") as f:
        return f.read()


class TestWorkdirSelfHeal(unittest.TestCase):
    """工作目录没了要能自愈，不能把整场战斗带崩。"""

    def setUp(self):
        self.tmp = os.path.join(_ROOT, "tests", "_tmp", "_adb_heal")
        shutil.rmtree(self.tmp, ignore_errors=True)
        os.makedirs(self.tmp, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.calls = []
        self._orig = adbwrap.subprocess.call

    def tearDown(self):
        adbwrap.subprocess.call = self._orig

    def _stub_call(self, cmd, stdout=None, stderr=None, timeout=None):
        self.calls.append(cmd)
        return 0

    def test_run_recreates_deleted_workdir(self):
        adb = adbwrap.Adb(dry_run=False, workdir=os.path.join(self.tmp, "_adb"))
        adbwrap.subprocess.call = self._stub_call
        # 模拟清理工具把这个目录整个删掉（真机就是 loop_<时间戳> 被 prune 掉）
        shutil.rmtree(adb.workdir)
        self.assertFalse(os.path.isdir(adb.workdir))
        rc, out, err = adb._run(["shell", "input", "tap", "1", "2"])
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.isdir(adb.workdir),
                        "工作目录应被重建，否则下一个 open() 又是 FileNotFoundError")

    def test_tap_after_workdir_removed_does_not_raise(self):
        adb = adbwrap.Adb(dry_run=False, workdir=os.path.join(self.tmp, "_adb"))
        adbwrap.subprocess.call = self._stub_call
        shutil.rmtree(adb.workdir)
        adb.tap(1420, 770)          # 注入路径，旧实现在这里抛 FNF
        self.assertEqual(len(self.calls), 1)


class TestScreencapTolerance(unittest.TestCase):
    """rc 非 0 但图完整 → 算成功；图被截断 → 仍算失败。"""

    def setUp(self):
        self.tmp = os.path.join(_ROOT, "tests", "_tmp", "_adb_cap")
        shutil.rmtree(self.tmp, ignore_errors=True)
        os.makedirs(self.tmp, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.adb = adbwrap.Adb(dry_run=False, workdir=self.tmp)
        self._orig = self.adb._run

    def tearDown(self):
        self.adb._run = self._orig

    def _fake(self, rc, data):
        def _f(args, outfile=None, timeout=30):
            with open(outfile, "wb") as f:
                f.write(data)
            return rc, data, ""
        return _f

    def test_rc143_with_full_png_is_accepted(self):
        data = _png_bytes()
        self.adb._run = self._fake(143, data)
        p = os.path.join(self.tmp, "shot.png")
        self.assertEqual(self.adb.screencap(p), p)

    def test_rc143_with_truncated_png_still_raises(self):
        data = _png_bytes()[:2000]          # 尾标必然缺失
        self.adb._run = self._fake(143, data)
        p = os.path.join(self.tmp, "shot.png")
        with self.assertRaises(adbwrap.AdbError):
            self.adb.screencap(p)

    def test_rc0_short_data_still_raises(self):
        self.adb._run = self._fake(0, b"x" * 10)
        with self.assertRaises(adbwrap.AdbError):
            self.adb.screencap(os.path.join(self.tmp, "shot.png"))

    def test_success_path_unchanged(self):
        self.adb._run = self._fake(0, _png_bytes())
        p = os.path.join(self.tmp, "shot.png")
        self.assertEqual(self.adb.screencap(p), p)


if __name__ == "__main__":
    unittest.main()

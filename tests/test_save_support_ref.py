# -*- coding: utf-8 -*-
"""`runner/save_support_ref.py`：存/验助战参照的一行命令。

真机背景（2026-11-14）：好友列表按「登录顺序」排、随时间翻动，参照失效是常态
（那天原参照「墨鱼不是摸鱼」直接掉出列表，脚本 fail-closed 停在人工接管）。
以前重存只能在 GUI 里点，或者手搓 `BL.save_support_ref` 还要先 `load_support_ref`
+ 置好 `support_cfg`/`km`，否则自检抛 AttributeError。这个 CLI 就是那条路。

钉三件事：
1. 存完在那张图上**能认回来**（自检不是走过场）；
2. 行号超出屏幕行数 → 明确拒绝，不是静默截断；
3. 没有参照时 `--check` 报"无从校验"，不是假装通过。
"""
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import save_support_ref as S     # noqa: E402
import battle_loop as BL         # noqa: E402

SUPPORT_FRAME = os.path.join(ROOT, "tests", "fixtures", "support_ref_live.png")
TMP = os.path.join(ROOT, "tests", "_tmp", "save_support_ref")


class TestSaveAndCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.exists(SUPPORT_FRAME):
            raise unittest.SkipTest("缺 fixture：%s" % SUPPORT_FRAME)

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)
        self.qd = os.path.join(TMP, "大空洞")
        os.makedirs(self.qd, exist_ok=True)
        BL.clear_support_ref()

    def tearDown(self):
        BL.clear_support_ref()
        shutil.rmtree(TMP, ignore_errors=True)

    def test_save_then_check_roundtrip(self):
        rc = S.main(["--quest", self.qd, "--row", "1",
                     "--label", "第1行·测试", "--png", SUPPORT_FRAME])
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(
            os.path.join(self.qd, "support_ref.json")))
        self.assertEqual(S.main(["--quest", self.qd, "--row", "1", "--check",
                                 "--png", SUPPORT_FRAME]), 0)

    def test_row_out_of_range_is_refused(self):
        rc = S.main(["--quest", self.qd, "--row", "9", "--png", SUPPORT_FRAME])
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(
            os.path.join(self.qd, "support_ref.json")))

    def test_check_without_ref_is_not_a_pass(self):
        rc = S.main(["--quest", self.qd, "--check", "--png", SUPPORT_FRAME])
        self.assertEqual(rc, 2)

    def test_missing_png_is_usage_error(self):
        rc = S.main(["--quest", self.qd, "--png",
                     os.path.join(TMP, "不存在.png")])
        self.assertEqual(rc, 2)

    def test_saved_ref_points_at_requested_row(self):
        """存第 2 行，`--check` 就必须认第 2 行；拿第 1 行去问要判不通过。"""
        self.assertEqual(S.main(["--quest", self.qd, "--row", "2",
                                 "--png", SUPPORT_FRAME]), 0)
        self.assertEqual(S.main(["--quest", self.qd, "--row", "2", "--check",
                                 "--png", SUPPORT_FRAME]), 0)
        # 参照在第 2 行，却问"第 1 行对不对" → 必须判不通过
        self.assertEqual(S.main(["--quest", self.qd, "--row", "1", "--check",
                                 "--png", SUPPORT_FRAME]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

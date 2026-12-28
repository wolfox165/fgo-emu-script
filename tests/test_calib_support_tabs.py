# -*- coding: utf-8 -*-
"""职阶页签体检工具（runner/calib_support_tabs.py）的判据单测。

工具本体是"点一下页签、比前后两帧"——这条判据不依赖颜色也不依赖图标长相，
所以值得钉死：两个高亮位置一变，差异列组必须同时出现在旧位置和新位置上，
`_which()` 才能在**错误的坐标**上正确地报"没落上"。
"""
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import calib_support_tabs as CT  # noqa: E402


def frame_with_blocks(blocks, h=900, w=1600):
    """黑底帧；blocks=[(x0, x1, v)] 在页签条范围内画竖直亮块。"""
    img = np.zeros((h, w, 3), dtype=np.uint8)
    y0, y1 = CT.STRIP_Y
    for x0, x1, v in blocks:
        img[y0:y1, x0:x1] = v
    return img


class TestChangedGroups(unittest.TestCase):
    def test_highlight_moving_is_detected_at_both_positions(self):
        a = frame_with_blocks([(100, 180, 200)])
        b = frame_with_blocks([(300, 380, 200)])
        groups = CT._changed_groups(a, b)
        self.assertTrue(groups)
        self.assertIsNotNone(CT._which(groups, 140), "旧高亮位置没被算作变化")
        self.assertIsNotNone(CT._which(groups, 340), "新高亮位置没被算作变化")

    def test_wrong_x_does_not_pass(self):
        """点歪了（画面上什么都没变）→ 不能"蒙过"坐标校验。"""
        a = frame_with_blocks([(100, 180, 200)])
        b = frame_with_blocks([(100, 180, 200)])
        self.assertIsNone(CT._which(CT._changed_groups(a, b), 140))

    def test_tolerance_window(self):
        a = frame_with_blocks([(100, 180, 200)])
        b = frame_with_blocks([(400, 480, 200)])
        groups = CT._changed_groups(a, b)
        self.assertIsNotNone(CT._which(groups, 460, tol=28), "容差内的邻近点应通过")
        self.assertIsNone(CT._which(groups, 520, tol=28), "超出容差必须判否")


class TestCanonicalOrder(unittest.TestCase):
    def test_order_matches_game_tab_row(self):
        """顺序硬编码在工具里（全体→七职阶→EX→合）；改了要同步改这里的断言。"""
        self.assertEqual(CT.CANON_ORDER, [
            "all", "saber", "archer", "lancer", "rider", "caster",
            "assassin", "berserker", "extra", "mixed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

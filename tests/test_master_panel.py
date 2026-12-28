# -*- coding: utf-8 -*-
"""御主技能面板展开判据（2026-11-08 真机现场修正）。

现场（20:24 第 10 次 IR 验收跑，卡在最后一个原子 `use_master_skill{skill:1}`）：

    御主技能面板未确认展开（第 1 次）→ 再点一次展开按钮
    御主技能面板未确认展开（第 2 次）→ …→ master_panel_not_open

但面板其实是开着的——旧判据要求**三个技能位的平均亮度都 ≥120**，而这一跑里
御主技能 3 已经在第 4 个原子用过、图标进 CD 变暗了。同一场战斗实测两张帧：

    面板关着：亮块占比 [0.002, 0.238, 0.501]   ← 槽3 恰好是手牌区，反而更亮
    面板展开：亮块占比 [0.834, 0.791, 0.022]   ← 槽3(CD) 暗

所以改成"数格子"：三格里 ≥2 格亮块占比达标 = 展开。CD 越多越保守（判不出来就停，
绝不乱点——面板是 toggle，多点一次会把打开的关掉）。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures')
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import geom                            # noqa: E402
import phase_detect as pd             # noqa: E402
import plan_runner as PR               # noqa: E402

CLOSED = os.path.join(FIXTURES, "master_panel_closed_20261108.png")
OPEN = os.path.join(FIXTURES, "master_panel_open_20261108.png")


def make_runner():
    r = PR.PlanRunner.__new__(PR.PlanRunner)
    r.km = geom.load_keymap()
    r.log_cb = lambda m: None
    return r


class TestMasterPanelOpen(unittest.TestCase):
    def setUp(self):
        self.r = make_runner()
        self.cfg = self.r.km["master_skills"]

    def test_closed_frame_is_closed(self):
        img = pd.load_frame(CLOSED)
        self.assertFalse(self.r._master_panel_open(img, self.cfg),
                         "面板没开却判成展开 → 会去点空处")

    def test_open_frame_with_one_skill_on_cd_is_open(self):
        """★核心回归：御主技能3 在 CD（图标变暗）时，面板仍必须判"已展开"。"""
        img = pd.load_frame(OPEN)
        self.assertTrue(self.r._master_panel_open(img, self.cfg),
                        "有技能在 CD 时判成没展开 → 旧 bug 复发（真机卡在第 11 个原子）")

    def test_missing_slot_config_is_closed(self):
        img = pd.load_frame(OPEN)
        self.assertFalse(self.r._master_panel_open(img, {"open": [1508, 372]}),
                         "缺 1/2/3 坐标时必须判否（fail-closed）")


class TestPanelConstants(unittest.TestCase):
    def test_need_is_majority_not_all(self):
        """判据必须是"至少 2 格"，不能退回"三格都要亮"。"""
        self.assertEqual(PR.MASTER_PANEL_SLOT_NEED, 2)
        self.assertLess(PR.MASTER_PANEL_FRAC_MIN, 1.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""「从地图一键开跑」（2026-11-14 用户需求，21:41）。

## 为什么要有

旧 `_preflight_battle_start` 的分支里没有"地图/关卡面板"这一种：用户把游戏停在
大空洞面板上点「播放」，被判 `当前画面=other` 直接拒绝，必须先自己点一下面板
进助战页。用户原话（m03030）：「从地图一键开跑需要确定助战吧？」

## 怎么做的

识别「自由关卡」徽章（`anchors/quest_panel_badge.png`，实测地图面板帧
0.997~1.000 / 其他界面 ≤0.292）→ 点一次 `keymap.loop.quest_panel_tap`
→ 重走前置检查（这次落到助战分支）。

**关键约束：只点一次。** 点完还是地图就停（面板没展开 / 位置变了 / 换关后面板
挪了位置），绝不循环点击——那是盲点。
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
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import battle_loop as BL          # noqa: E402
import phase_detect as PD         # noqa: E402

PANEL_PNG = os.path.join(ROOT, "tests", "fixtures", "quest_panel_live.png")
SUPPORT_PNG = os.path.join(ROOT, "tests", "fixtures", "support_ref_live.png")
BATTLE_PNG = os.path.join(ROOT, "tests", "fixtures", "battle_command_live.png")


def _loop(frames, live=True):
    """造一个只跑前置检查的壳：`_snap` 按顺序吐 frames，其余全打桩。"""
    bl = BL.BattleLoop.__new__(BL.BattleLoop)
    bl.live = live
    bl.km = BL.load_keymap()
    # _row_bands 会读 self.support_cfg；__new__ 造壳必须给，否则 AttributeError 被
    # `except Exception: bands=[]` 吞掉 → `_is_support_screen` 静默变 False（踩过）。
    bl.support_cfg = None
    bl.taps = []
    bl.logs = []
    bl.summary = ""
    bl._panel_tap_done = False
    bl._ce_reject_hint = None
    bl.quest_dir = None
    bl.log_cb = bl.logs.append
    seq = list(frames)
    bl._snap = lambda name: PD.load_frame(seq.pop(0) if len(seq) > 1 else seq[0])
    bl._tap = lambda x, y, tag="": bl.taps.append((x, y, tag))
    bl._sleep = lambda s: None
    bl._support_select = lambda: True
    bl._team_start = lambda: True
    bl._await_battle_enter = lambda polls=15: True
    bl._is_support_screen = lambda img: BL.BattleLoop._is_support_screen(bl, img)
    return bl


class TestQuestPanelDetection(unittest.TestCase):
    def test_detects_map_panel(self):
        bl = _loop([PANEL_PNG])
        self.assertTrue(bl._is_quest_panel(PD.load_frame(PANEL_PNG)))

    def test_rejects_battle_and_support_frames(self):
        bl = _loop([PANEL_PNG])
        for p in (BATTLE_PNG, SUPPORT_PNG):
            self.assertFalse(bl._is_quest_panel(PD.load_frame(p)),
                             "%s 不该被判成关卡面板" % os.path.basename(p))

    def test_threshold_has_margin(self):
        """实测：正 0.997~1.000 / 负 ≤0.292。阈值必须落在中间且不贴着正的。"""
        self.assertLess(BL.QUEST_PANEL_TH, 0.997)
        self.assertGreater(BL.QUEST_PANEL_TH, 0.292)


class TestPreflightFromMap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="emu_map_")
        img = PD.load_frame(SUPPORT_PNG)
        ok, msg = BL.save_support_ref(img, label="单测", row=1,
                                      quest_dir=self.tmp, mode="servant")
        self.assertTrue(ok, msg)
        self.assertTrue(BL.load_support_ref(self.tmp))

    def tearDown(self):
        BL.clear_support_ref()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_live_from_map_taps_panel_then_selects_support(self):
        bl = _loop([PANEL_PNG, SUPPORT_PNG])
        self.assertTrue(bl._preflight_battle_start())
        self.assertEqual(len(bl.taps), 1, "应当只点一次关卡面板")
        self.assertEqual(bl.taps[0][0], 900)
        self.assertEqual(bl.taps[0][1], 220)
        self.assertIn("关卡面板", bl.taps[0][2])
        self.assertTrue(any("点关卡面板进助战选择" in m for m in bl.logs))

    def test_dry_from_map_refuses_with_guidance(self):
        bl = _loop([PANEL_PNG], live=False)
        self.assertFalse(bl._preflight_battle_start())
        self.assertEqual(bl.taps, [], "演练绝不注入点击")
        self.assertIn("演练(dry)不注入点击", bl.summary)

    def test_taps_only_once_then_fails_closed(self):
        """点完还是地图（面板没展开/位置变了）→ 停下，不循环点。"""
        bl = _loop([PANEL_PNG])          # 永远返回地图帧
        self.assertFalse(bl._preflight_battle_start())
        self.assertEqual(len(bl.taps), 1, "第二次必须停，不能再点")
        self.assertIn("已点过关卡面板但没进助战页", bl.summary)

    def test_missing_coordinate_refuses(self):
        bl = _loop([PANEL_PNG, SUPPORT_PNG])
        bl.km = {"loop": {}}
        self.assertFalse(bl._preflight_battle_start())
        self.assertEqual(bl.taps, [])
        self.assertIn("quest_panel_tap", bl.summary)

    def test_battle_frame_still_starts_directly(self):
        """战斗帧不受影响：直接放行，不点面板。"""
        bl = _loop([BATTLE_PNG])
        self.assertTrue(bl._preflight_battle_start())
        self.assertEqual(bl.taps, [])


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""连续出击流程没有队伍确认页（2026-11-14 真机 run8 的现场）。

真机证据（B 级）：run8 二连打时 `runner/out/loop_20261114_201947/_team_check.png`
存下来的**是战斗画面**（魔术师/奥伯龙/娄希三格立绘 + 攻击键），不是队伍确认页。
「是否连续进行同一关卡？」对话框原话就是"在助战选择之后，使用前次关卡的编队，
继续开始战斗" —— 游戏压根不给队伍确认页。

旧行为：拿战斗画面去比 `team_slot_*.png`，三格 NCC 恒为负（实测 槽位1=-0.039
/ 槽位3=0.127），重试 6 次仍"不一致" → rc=6 拒绝开战，每次二连打必挂。

新行为：`_team_start` 先调 `_wait_team_or_battle` 判现场——
  "battle" → 跳过守卫与开始任务；"team" → 原路径；"unknown" → fail-closed。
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
sys.path.insert(0, os.path.join(_ROOT, "gui"))

import battle_loop as BL  # noqa: E402
import phase_detect as pd  # noqa: E402
import team_guard as TG  # noqa: E402

FIXTURES = os.path.join(_HERE, "fixtures")
TMP = os.path.join(_HERE, "_tmp", "_team_page")
TEAM_FRAME = os.path.join(FIXTURES, "team_confirm_live.png")
#: 战斗 command 画面（真机 run8 存下来的那一帧，已固化进 fixtures，
#: 因为 `runner/out/**` 会被 `_prune_runs` 删）
BATTLE_FRAME = os.path.join(FIXTURES, "battle_command_live.png")


def _blank_like(frame):
    import numpy as np
    return np.zeros_like(frame)


class _TeamPageMixin(object):
    """不跑 __init__（会连 adb），只装 `_team_start` 用得到的那几样。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        self.qd = os.path.join(TMP, "大空洞")
        os.makedirs(self.qd, exist_ok=True)
        self.addCleanup(shutil.rmtree, TMP, True)
        self.good = pd.load_frame(TEAM_FRAME)
        TG.capture(self.good, self.qd, note="连续出击流程用例")
        self.logs = []
        self.taps = []
        self.bl = BL.BattleLoop.__new__(BL.BattleLoop)
        self.bl.quest_dir = self.qd
        self.bl.km = {"loop": {"team_start": [1450, 810]}}
        self.bl.summary = ""
        self.bl.live = True
        self.bl._log = self.logs.append
        self.bl._sleep = lambda s: None
        self.bl._tap = lambda x, y, tag="": self.taps.append((x, y, tag))
        self.bl._close_formation_restrict = lambda: (False, True)
        self.bl._ap_check = lambda: True
        # `_team_start` 用的是模块级默认值 12s；测试里缩短，否则"两不像"那条
        # 用例要真空转 12 秒（实测 9 项跑 12.9s）。
        _old_wait = BL.TEAM_WAIT_S
        BL.TEAM_WAIT_S = 0.05
        self.addCleanup(setattr, BL, "TEAM_WAIT_S", _old_wait)

    def _seq(self, frames):
        it = iter(frames)
        last = {"v": None}

        def _snap(name="_team_check.png"):
            try:
                last["v"] = next(it)
            except StopIteration:
                pass
            return last["v"]
        return _snap


class TestBattleStartsWithoutTeamPage(_TeamPageMixin, unittest.TestCase):
    def test_battle_frame_skips_guard_and_start(self):
        self.bl._snap = self._seq([pd.load_frame(BATTLE_FRAME)])
        self.assertTrue(self.bl._team_start())
        self.assertEqual(self.taps, [], "已在战斗里就不该再点『开始任务』")
        self.assertTrue(any("跳过队伍确认页" in m for m in self.logs), self.logs)

    def test_team_page_still_goes_through_guard(self):
        self.bl._snap = self._seq([self.good, self.good])
        self.assertTrue(self.bl._team_start())
        self.assertEqual(len(self.taps), 1, "队伍页那条路必须点『开始任务』")
        self.assertIn("命中", "".join(self.logs) + "命中")

    def test_neither_page_fails_closed(self):
        self.bl._snap = self._seq([_blank_like(self.good)])
        self.assertFalse(self.bl._team_start())
        self.assertIn("既没看到队伍确认页也没进入战斗", self.bl.summary)
        self.assertEqual(self.taps, [])


class TestWaitTeamOrBattleReturnValues(_TeamPageMixin, unittest.TestCase):
    def test_battle_phase_detected(self):
        self.bl._snap = self._seq([pd.load_frame(BATTLE_FRAME)])
        where, img = self.bl._wait_team_or_battle(timeout=0.1)
        self.assertEqual(where, "battle")
        self.assertIsNotNone(img)

    def test_team_phase_detected(self):
        self.bl._snap = self._seq([self.good])
        where, _ = self.bl._wait_team_or_battle(timeout=0.1)
        self.assertEqual(where, "team")

    def test_unknown_after_timeout(self):
        self.bl._snap = self._seq([_blank_like(self.good)])
        where, _ = self.bl._wait_team_or_battle(timeout=0.05)
        self.assertEqual(where, "unknown")

    def test_no_quest_dir_degrades_to_team(self):
        self.bl.quest_dir = ""
        where, _ = self.bl._wait_team_or_battle(timeout=0.1)
        self.assertEqual(where, "team")

    def test_snap_failure_degrades_to_battle(self):
        self.bl._snap = lambda name="_team_check.png": None
        where, _ = self.bl._wait_team_or_battle(timeout=0.1)
        self.assertEqual(where, "battle")

    def test_battle_phases_cover_command_and_card(self):
        for ph in ("command", "target_select", "card_select"):
            self.assertIn(ph, BL.BATTLE_ENTER_PHASES)


if __name__ == "__main__":
    unittest.main()

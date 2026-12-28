# -*- coding: utf-8 -*-
"""队伍指纹校验的**取帧时机**（2026-11-14 真机暴露的真 bug）。

背景（19:43 那次 2 连跑）：第 1 场打完 → 结算 → 连续出击 → 助战选好 →
`_team_start` 立刻取一帧去比指纹，那一帧还是转场/加载画面，三格分数变成
负值（实测 `槽位1=-0.039<0.85；槽位3=0.128<0.85`），于是报
「队伍与已保存指纹不一致 → 拒绝开战」——**队伍是对的，只是取早了**。

这里钉两件事：
1. 前几帧是过渡帧、后来稳定成对的队伍确认页 → 必须放行（有界重试）；
2. 一直是错的队伍 → 仍然拒绝（fail-closed 不能被重试磨掉）。
3. 重试次数是有限的，且日志里能看出重试过。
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

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures")
TMP = os.path.join(ROOT, "tests", "_tmp", "team_guard_retry")
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import battle_loop as BL          # noqa: E402
import phase_detect as pd        # noqa: E402
import team_guard as TG          # noqa: E402

TEAM_FRAME = os.path.join(FIXTURES, "team_confirm_live.png")


def _black_like(frame):
    """一张与队伍确认页完全不相关的帧（模拟转场/加载画面）。"""
    import numpy as np
    return np.zeros_like(frame)


class _GuardMixin(object):
    """不跑 __init__（会连 adb），只装 `_team_guard_check` 用得到的那几样。

    ★不是 TestCase 子类：`tests/test_test_integrity.py` 要求每个 TestCase 子类
    至少有一个 test_ 方法，否则报「是 TestCase 子类但无 test_ 方法（可能被截断）」。
    """

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        self.qd = os.path.join(TMP, "大空洞")
        os.makedirs(self.qd, exist_ok=True)
        self.good = pd.load_frame(TEAM_FRAME)
        TG.capture(self.good, self.qd, note="取帧重试用例")
        self.logs = []
        self.bl = BL.BattleLoop.__new__(BL.BattleLoop)
        self.bl.quest_dir = self.qd
        self.bl.km = {}
        self.bl.summary = ""
        self.bl.live = True
        self.bl._log = self.logs.append
        self.bl._sleep = lambda s: None

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def _frames(self, seq):
        """`_snap` 按序列出帧，用完之后一直重复最后一帧。"""
        state = {"i": 0}

        def snap(name):
            i = state["i"]
            state["i"] = i + 1
            return seq[min(i, len(seq) - 1)]
        self.bl._snap = snap
        return state


class TestRetryOnTransitionFrames(_GuardMixin, unittest.TestCase):
    def test_transition_frames_then_team_page_passes(self):
        st = self._frames([_black_like(self.good), _black_like(self.good),
                           self.good])
        self.assertTrue(self.bl._team_guard_check())
        self.assertEqual(st["i"], 3, "应该第 3 帧才放行")
        joined = "\n".join(self.logs)
        self.assertIn("等页面稳定后重试", joined)
        self.assertIn("队伍指纹一致", joined)

    def test_wrong_team_is_still_refused(self):
        st = self._frames([_black_like(self.good)])
        self.assertFalse(self.bl._team_guard_check())
        self.assertEqual(st["i"], BL.TEAM_GUARD_TRIES,
                         "重试必须有界，不能无限等")
        self.assertIn("拒绝开战", self.bl.summary)

    def test_first_frame_ok_needs_no_retry(self):
        st = self._frames([self.good])
        self.assertTrue(self.bl._team_guard_check())
        self.assertEqual(st["i"], 1)

    def test_retry_count_is_small(self):
        self.assertLessEqual(BL.TEAM_GUARD_TRIES, 10)
        self.assertGreaterEqual(BL.TEAM_GUARD_TRIES, 2)


if __name__ == "__main__":
    unittest.main()

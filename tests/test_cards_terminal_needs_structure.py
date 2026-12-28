# -*- coding: utf-8 -*-
"""出卡后**单帧**判 result 不能当战斗结束（2026-11-15 弓冠现场回归守卫）。

现场（`弓冠借提妈`，冠位戴冠战·弓兵，无消耗）：
  计划两回合都跑完了，第 2 回合出卡后 **2 秒**就打了
  `rc=0 出卡阶段遇终态（result，战斗提前结束，剩余序列跳过）`，
  而战斗还在打（boss 还剩 1,643,002 血、仍 1/1 面、2 回合）。
  用户的原话就是：「第一回合执行完它就结束了」。

根因：
  `play_cards` 的「确认离开选卡界面」循环里写着

      ph4, _ = self._poll(2.0, allow_probe=True)
      if ph4 in ("result", "defeat"):
          return True, ph4        # 战斗已结束（终态）

  —— **没有过 `_terminal_confirmed`**。而冠位战的宝具演出/亮金背景会让
  `classify` 落 `result`（本 fixture 实测 bright_frac=0.608，
  victory=0.140、banner=0.112，结构阈值是 0.75 / 0.6，**一条都不中**），
  于是「演出白屏」被当成「战斗结束」，且以 rc=0 正常退出，看不出错。

修法（C15）：该循环里的 result/defeat 一律先过 `_terminal_confirmed(
strict_result=True)`（结构命中才算）；结构没命中就记成 `soft_term`
继续等离开选卡界面，循环结束后再用宽松双静止复核兜底（白色报酬页
没有结构，bright=1.0 是唯一线索——这条老路径必须留着）。

本文件钉三件事：
  1. 这张真机帧**确实**会被 classify 判 result（所以这个坑随时会复发）；
  2. 同一帧的结构分远低于阈值 ⇒ strict 复核必须拒绝它；
  3. 源码里那个循环不许再出现"单帧 result 直接 return"的写法。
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

import phase_detect as pd          # noqa: E402
import plan_runner as PR           # noqa: E402

FRAME = os.path.join(FIXTURES, "bright_false_result_20261115.png")


def _runner_for(frame):
    """造一个只会吐同一帧的 PlanRunner 壳（只用到 _terminal_confirmed）。"""
    r = PR.PlanRunner.__new__(PR.PlanRunner)
    r._log_lines = []
    r._log = lambda msg: r._log_lines.append(msg)
    r._sleep = lambda s: None
    r._stopped = lambda: False
    r._poll = lambda tmo, allow_probe=False: ("result", frame)
    return r


class TestBrightFrameLooksLikeResult(unittest.TestCase):
    def test_frame_classifies_as_result(self):
        """这张帧会被判 result —— 这就是"演出白屏"那一类误判。"""
        ph, _feat = pd.classify(pd.load_frame(FRAME))
        self.assertEqual(ph, "result")

    def test_structure_scores_are_far_below_threshold(self):
        """但它的结构证据几乎为零：victory/banner 都远低于阈值。"""
        cfg = pd.PhaseConfig()
        img = pd.load_frame(FRAME)
        self.assertLess(pd._victory_score(img, cfg), cfg.victory_tpl_score)
        self.assertLess(pd._result_banner_score(img, cfg),
                        cfg.result_banner_score)


class TestTerminalConfirmation(unittest.TestCase):
    def test_strict_rejects_bright_false_result(self):
        """strict 复核必须拒绝它（否则就是这次的提前结束）。"""
        img = pd.load_frame(FRAME)
        r = _runner_for(img)
        self.assertFalse(r._terminal_confirmed("result", strict_result=True))
        self.assertTrue(any("结构未命中" in m for m in r._log_lines),
                        "拒绝时必须留一行可读日志：%r" % (r._log_lines,))

    def test_loose_still_accepts_static_frame(self):
        """宽松路径（白色报酬页没有结构）必须仍然放行 —— 老能力不能丢。"""
        img = pd.load_frame(FRAME)
        r = _runner_for(img)
        self.assertTrue(r._terminal_confirmed("result", strict_result=False))


class TestLeaveCardSelectLoopIsGuarded(unittest.TestCase):
    """源码守卫：那个循环不许再"单帧 result 直接 return"。"""

    def setUp(self):
        with open(os.path.join(ROOT, "runner", "plan_runner.py"),
                  encoding="utf-8") as f:
            self.lines = f.read().splitlines()

    def _region(self):
        start = next(i for i, ln in enumerate(self.lines)
                     if "出卡完成：%d 张；等待演出" in ln)
        end = next(i for i, ln in enumerate(self.lines)
                   if "演出开始（已离开选卡界面）" in ln)
        self.assertLess(start, end)
        return start, end

    def test_every_result_branch_in_loop_is_confirmed(self):
        start, end = self._region()
        hits = [i for i in range(start, end)
                if 'if ph4 in ("result", "defeat"):' in self.lines[i]]
        self.assertTrue(hits, "找不到那个分支，测试过期了")
        for i in hits:
            nxt = self.lines[i + 1].strip()
            self.assertNotIn(
                "return True, ph4", nxt,
                "第 %d 行之后又是单帧 result 直接 return（C15 的坑）" % (i + 1))
        # 必须走 _terminal_confirmed，且留下 soft_term 的兜底
        block = "\n".join(self.lines[start:end])
        self.assertIn("_terminal_confirmed", block)
        self.assertIn("soft_term", block)


if __name__ == "__main__":
    unittest.main()

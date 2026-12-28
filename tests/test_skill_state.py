# -*- coding: utf-8 -*-
"""技能可用性识别（`runner/skill_state.py`，S3-1 下半的前置）。

**现场事实**（用户 2026-11-07 确认）：技能 CD 中**没有数字倒计时，只有变色**。
所以判据只能是图标亮度，且**不能用绝对阈值**——同一批真机帧里 9 个键的饱和度
本来就差很远（b=220、a=128），绝对阈值会把某种图标永久判成"不可用"。

这里钉四件事（全部用**真机帧**，`tests/fixtures/skill/*.jpg`）：

1. 全就绪帧 → 9 个键全 `ready`；
2. 部分 CD 帧 → 恰好 `a/b/g/i` 判 `on_cd`（与 trace 里那些段用掉的技能一致），
   其余 `ready`；
3. 淡出帧（技能演出/收尾白屏）→ 全 `unknown` + `frame=dark`
   （**绝不能**被当成"全队 CD"）；
4. `prime()` 拒绝在暗帧上采基线。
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
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))
import skill_state as SS  # noqa: E402
import geom  # noqa: E402
import phase_detect as pd  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "skill")
READY = os.path.join(FIX, "ready_all.jpg")
PARTIAL = os.path.join(FIX, "partial_cd.jpg")
DARK = os.path.join(FIX, "dark.jpg")


def km():
    return geom.load_keymap()


class TestGeometry(unittest.TestCase):
    def test_nine_skill_keys(self):
        k = km()
        self.assertEqual(len(k["skill_keys"]), 9)
        self.assertEqual(len(k["skills_slots"]), 3)
        for row in k["skills_slots"]:
            self.assertEqual(len(row), 3)

    def test_slot_key_mapping(self):
        k = km()
        self.assertEqual(SS.slot_key(k, 1, 1), "a")
        self.assertEqual(SS.slot_key(k, 3, 3), "i")
        self.assertIsNone(SS.slot_key(k, 4, 1))
        self.assertIsNone(SS.slot_key(k, 1, 9))


class TestStats(unittest.TestCase):
    def test_stats_for_all_keys(self):
        img = pd.load_frame(READY)
        st = SS.slot_stats(img, km())
        self.assertEqual(sorted(st), list("abcdefghi"))
        for k, v in st.items():
            self.assertGreater(v["v"], 40, k)      # 就绪帧不应该有近黑键

    def test_stats_on_dark_frame_are_low(self):
        """淡出帧整体偏暗（中位亮度低）；注意 a 键仍是 117 —— 它在 CD，
        淡出不会把它抹成全黑，所以判据必须看**整帧中位数**而不是最大值。"""
        img = pd.load_frame(DARK)
        st = SS.slot_stats(img, km())
        vals = sorted(v["v"] for v in st.values())
        self.assertLess(vals[len(vals) // 2], 60, vals)
        self.assertGreater(st["a"]["v"], 100, "a 在 CD（117），不是全黑")


class TestWatcher(unittest.TestCase):
    def setUp(self):
        self.w = SS.SkillWatcher(km())

    def test_prime_from_ready_frame(self):
        self.assertTrue(self.w.prime(pd.load_frame(READY)))
        self.assertTrue(self.w.primed)
        self.assertEqual(len(self.w.baseline), 9)

    def test_prime_refuses_dark_frame(self):
        """淡出帧不能当基线（否则之后的"就绪"全被算成 CD）。"""
        self.assertFalse(self.w.prime(pd.load_frame(DARK)))
        self.assertFalse(self.w.primed)

    def test_all_ready(self):
        self.w.prime(pd.load_frame(READY))
        st = self.w.states(pd.load_frame(READY))
        self.assertEqual(st.pop("_frame"), "lit")
        for k, v in st.items():
            self.assertEqual(v, "ready", k)

    def test_partial_cd_matches_trace(self):
        """真机帧里 a/b/g/i 在 CD（与 S1 用 g、S2 用 a/b/i 的 trace 一致）。"""
        self.w.prime(pd.load_frame(READY))
        st = self.w.states(pd.load_frame(PARTIAL))
        self.assertEqual(st.pop("_frame"), "lit")
        on_cd = sorted(k for k, v in st.items() if v == "on_cd")
        self.assertEqual(on_cd, ["a", "b", "g", "i"])
        for k in ("c", "d", "e", "f", "h"):
            self.assertEqual(st[k], "ready", k)

    def test_dark_frame_is_unknown_not_cd(self):
        """★ 演出淡出时绝不能判成"全队 CD"——那是误停/误换人的根源。"""
        self.w.prime(pd.load_frame(READY))
        st = self.w.states(pd.load_frame(DARK))
        self.assertEqual(st.pop("_frame"), "dark")
        self.assertEqual(set(st.values()), {"unknown"})

    def test_is_ready_tristate(self):
        self.w.prime(pd.load_frame(READY))
        self.assertTrue(self.w.is_ready(pd.load_frame(READY), "a"))
        self.assertFalse(self.w.is_ready(pd.load_frame(PARTIAL), "a"))
        # 暗帧 → 既不是 True 也不是 False，而是 None（调用方必须 fail-closed）
        self.assertIsNone(self.w.is_ready(pd.load_frame(DARK), "a"))

    def test_no_baseline_is_unknown(self):
        st = self.w.states(pd.load_frame(READY))
        self.assertEqual(set(st.values()), {"unknown"})

    def test_describe_mentions_frame_state(self):
        self.w.prime(pd.load_frame(READY))
        txt = self.w.describe(pd.load_frame(PARTIAL))
        self.assertIn("frame=lit", txt)
        self.assertIn("g=on_cd", txt)


if __name__ == "__main__":
    unittest.main(verbosity=2)

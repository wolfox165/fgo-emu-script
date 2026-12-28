# -*- coding: utf-8 -*-
"""出卡界面的**两个相位**必须分得开（2026-11-08 真机踩坑的回归守卫）。

背景（现场 15:20，大空洞 IR 验收跑）：
  FGO 现在的回合开始是**两步**：

    command（扇形待机，右下角一个「攻击」青色圆盘）
        → 点「攻击」
    card_select（5 张平铺，才是 card_slots_layout 那套 x=180+N·320, y=660）

  旧 `play_cards` 被卡牌**飞入期那一拍** card_select 骗过 `_wait`，静置 3s 后
  画面已塌回扇形，却仍拿这张帧读手牌 → 报"5 张卡全 1.00"（其实是 3 个从者立绘）
  → 三个点击落在立绘上、弹出「宝具详细」→ 卡一张没出 → card_stop，白花 7 AP。

  这两张真机帧就是那天的现场证据，钉在这里防"两张画面被当成同一张"：
  · `cardsel_fan_20261108.png`     → 必须是 **command**
  · `cardsel_noah_b03_ok.png`      → 必须是 **card_select**（09-14 基线，平铺）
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

import phase_detect as pd  # noqa: E402

FAN = os.path.join(FIXTURES, "cardsel_fan_20261108.png")      # 扇形待机（点攻击前）
SPREAD = os.path.join(FIXTURES, "cardsel_noah_b03_ok.png")    # 平铺（点攻击后）


class TestTwoStepCardSelect(unittest.TestCase):
    def test_fan_frame_is_command_not_card_select(self):
        img = pd.load_frame(FAN)
        ph, feat = pd.classify(img)
        self.assertEqual(ph, "command",
                         "扇形待机帧被判成 %s —— 这一错会让出卡流程直接"
                         "在扇形上读手牌（现场=card_stop + 7 AP）" % ph)
        cfg = pd.PhaseConfig()
        self.assertGreaterEqual(feat["attack_px"], cfg.attack_min_px,
                                "扇形帧的「攻击」圆盘证据丢了（attack_px=%d）"
                                % feat["attack_px"])

    def test_spread_frame_is_card_select(self):
        img = pd.load_frame(SPREAD)
        ph, feat = pd.classify(img)
        self.assertEqual(ph, "card_select")
        cfg = pd.PhaseConfig()
        self.assertLess(feat["attack_px"], cfg.attack_min_px,
                        "平铺帧不该有攻击圆盘（attack_px=%d）" % feat["attack_px"])

    def test_fan_and_spread_differ_in_attack_disc(self):
        """两条帧的判别量就是「攻击圆盘」：一个有明显蓝盘、一个没有。"""
        _p1, f1 = pd.classify(pd.load_frame(FAN))
        _p2, f2 = pd.classify(pd.load_frame(SPREAD))
        self.assertGreater(f1["attack_px"], f2["attack_px"],
                           "扇形帧的圆盘证据应当强于平铺帧")


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""S4-D1 卡身份聚类（`runner/card_identity.py`）。

素材：2026-11-07 收口跑的三张真机手牌帧（`tests/fixtures/cards/hand{1,2,3}.jpg`）。
**人工标注**（肉眼看立绘，15 张卡）：O=奥伯龙（兜帽黑发）/ L=娄希（白发）/
C=夏洛特（礼帽眼镜），后缀是卡色：

    hand1: O-green  L-red   L-blue  C-blue  L-green
    hand2: C-blue   O-red   O-green L-red   C-green
    hand3: C-blue   O-red   O-blue  L-green C-red

⇒ 15 张卡里**恰好 9 种身份**（同从者不同色算不同身份——它们击出来的效果不同）。

钉四件事：
1. **同卡跨帧 0.83~0.95 / 异卡 ≤0.78**，阈值 0.75 两侧都有余量；
2. 位移搜索是必需的（切片同尺寸时 matchTemplate 只有唯一位置）；
3. **只按立绘聚类会把同从者的三色并成一簇**（实测 5 张一簇）→ 必须叠加颜色；
4. 聚类结果与人工标注**完全一致**（9 簇，逐簇成员相同）。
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
import card_identity as CI  # noqa: E402
import card_find as CF  # noqa: E402
import geom  # noqa: E402
import phase_detect as pd  # noqa: E402

CARDS = os.path.join(ROOT, "tests", "fixtures", "cards")
FRAMES = [os.path.join(CARDS, "hand%d.jpg" % i) for i in (1, 2, 3)]

#: 人工标注（与 FRAMES × 5 槽同序）
TRUTH = ["O-green", "L-red", "L-blue", "C-blue", "L-green",
         "C-blue", "O-red", "O-green", "L-red", "C-green",
         "C-blue", "O-red", "O-blue", "L-green", "C-red"]


def load_all():
    km = geom.load_keymap()
    slots = km["card_slots_layout"]["cards"]
    crops, colors, meta = [], [], []
    for fi, fp in enumerate(FRAMES, 1):
        img = CI._load(fp)
        detected = {c["slot"]: c for c in CF.find_cards(img)}
        for si, c in enumerate(CI.load_hand_crops(fp, slots), 1):
            crops.append(c)
            got = detected.get(si) or {}
            colors.append(got.get("color"))
            meta.append({"file": "hand%d" % fi, "slot": si,
                         "color": got.get("color")})
    return crops, colors, meta


class TestSeparation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crops, cls.colors, cls.meta = load_all()

    def test_card_count(self):
        self.assertEqual(len(self.crops), 15)
        self.assertEqual(len(self.colors), 15)
        self.assertTrue(all(self.colors), self.colors)

    def test_same_always_scores_above_different(self):
        """同卡最低分 > 异卡最高分（0.830 vs 0.781）——但**余量只有 0.05**。"""
        same, diff = [], []
        for i in range(15):
            for j in range(i + 1, 15):
                s = CI.ncc(self.crops[i], self.crops[j])
                (same if TRUTH[i] == TRUTH[j] else diff).append(s)
        self.assertTrue(same and diff)
        self.assertGreater(min(same), max(diff), (min(same), max(diff)))
        self.assertGreater(min(same) - max(diff), 0.03)

    def test_ncc_alone_is_not_enough_here(self):
        """★ 只用 NCC 会误并：娄希三色是同一张立绘加色偏（0.73~0.78）。

        这几对**颜色不同**、NCC 却高于 0.75 —— 单靠立绘无法区分"同一从者的
        三种卡"，所以合并规则必须是 `NCC ≥ 0.75 且颜色一致`。
        """
        risky = []
        for i in range(15):
            for j in range(i + 1, 15):
                if TRUTH[i] == TRUTH[j]:
                    continue
                if self.colors[i] == self.colors[j]:
                    continue        # 同色异卡才是"该靠什么区分"的下一题
                s = CI.ncc(self.crops[i], self.crops[j])
                if s >= CI.NCC_TH:
                    risky.append((round(s, 3), TRUTH[i], TRUTH[j]))
        self.assertTrue(risky,
                        "同色异卡里没有高于阈值的对——素材变了？请重标阈值")
        # 它们的共同点：**同从者、不同色**（立绘相同，只有色偏）
        for _s, a, b in risky:
            self.assertEqual(a.split("-")[0], b.split("-")[0], (a, b))

    def test_roi_excludes_stats_strip(self):
        """ROI 只取立绘带（下半是生命/宝具%数值，逐帧会变）。"""
        crop = self.crops[0]
        full = pd.load_frame(FRAMES[0])
        self.assertLess(crop.shape[0], full.shape[0] * 0.5)


class TestClustering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crops, cls.colors, cls.meta = load_all()
        cls.sim = CI.similarity_matrix(cls.crops)

    def test_clusters_match_manual_labels(self):
        groups = CI.cluster(self.sim, CI.NCC_TH, keys=self.colors)
        self.assertEqual(len(groups), 9, groups)
        got = sorted(sorted(TRUTH[i] for i in g) for g in groups)
        want = sorted(sorted(v for v in TRUTH if v == t)
                      for t in set(TRUTH))
        self.assertEqual(got, want)

    def test_without_color_the_servant_variants_merge(self):
        """★ 只用立绘会出错：同从者三色是同一张立绘加色偏 → 并成一大簇。"""
        groups = CI.cluster(self.sim, CI.NCC_TH, keys=None)
        self.assertLess(len(groups), 9, groups)
        self.assertTrue(any(len(g) >= 4 for g in groups), groups)

    def test_color_mixing_is_reported(self):
        bad = [[0, 1, 2, 3, 4]]            # 故意造一个混合色簇
        issues = CI.check_clusters(bad, self.meta)
        self.assertTrue(any(i["why"] == "color_mixed" for i in issues), issues)

    def test_oversized_cluster_is_suspect(self):
        issues = CI.check_clusters([[0, 1, 2, 3]], self.meta)
        self.assertTrue(any(i["why"] == "suspect_too_big" for i in issues))

    def test_clean_clusters_have_no_issues(self):
        groups = CI.cluster(self.sim, CI.NCC_TH, keys=self.colors)
        self.assertEqual(CI.check_clusters(groups, self.meta), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

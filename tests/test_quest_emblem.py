# -*- coding: utf-8 -*-
"""P2 quest_emblem 离线单测（真实帧 w1_cardsel.png + 合成注册表）。"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures')
import json
import os
import shutil
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "runner"))
import quest_emblem as QE  # noqa: E402
import phase_detect as pd  # noqa: E402
import card_find as CF  # noqa: E402

FRAME = os.path.join(FIXTURES, "w1_cardsel.png")
KEYMAP = os.path.join(ROOT, "gui", "keymap.json")
TMP = os.path.join(ROOT, "tests", "_tmp", "qe")
BADGES = [(255, 515), (575, 515), (895, 515), (1215, 515), (1535, 515)]


def mkdir_clean(p):
    shutil.rmtree(p, ignore_errors=True)
    os.makedirs(p, exist_ok=True)
    return p


def make_reg(quest_dir, specs):
    """specs: [(id,color,name,tpl_img)] → 写注册表并返回。"""
    os.makedirs(quest_dir, exist_ok=True)
    emblems = []
    for eid, color, name, tpl in specs:
        import cv2
        rel = os.path.join("emblems", eid + ".png")
        path = os.path.join(quest_dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        cv2.imencode(".png", tpl)[1].tofile(path)
        emblems.append({"id": eid, "color": color, "name": name,
                        "name3": name[:3], "file": rel})
    reg = {"quest": os.path.basename(quest_dir),
           "geometry": {"badge": list(QE.WINDOW), "badges_abs": BADGES},
           "threshold": {"top1": 0.86, "margin": 0.03,
                         "scales": [0.95, 1.0, 1.05]},
           "emblems": emblems}
    QE.save_registry(quest_dir, reg)
    return QE.load_registry(quest_dir)


class TestCalibrationLoop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img = pd.load_frame(FRAME)

    def test_scan_apply_classify_real_frame(self):
        qd = mkdir_clean(TMP)
        sys.path.insert(0, os.path.join(ROOT, "gui"))
        try:
            import calibrate_emblems as cal
        finally:
            sys.path.pop()
        cand = cal.scan_frame(FRAME, qd, legacy_dir=os.path.join(ROOT, "gui", "card_refs"))
        self.assertEqual(len(cand["slots"]), 5)
        # 建议：槽1=沙海（1.00）、槽2=花之魔术师（1.00）
        s1 = next(x for x in cand["slots"] if x["slot"] == 1)
        self.assertAlmostEqual(s1["suggested_score"], 1.00, places=2)
        self.assertEqual(s1["suggested_name"], "沙海的海市蜃楼")
        # 用户贴标（模拟）：A/B=有纹章 token（可带名字），none=无纹章参照
        cal.apply_fill(cand, "1=A:沙海的海市蜃楼,2=A:花之魔术师"
                             ",3=B:天之女主人(待确认),4=none,5=none")
        cand_path = os.path.join(qd, "candidates.json")
        with open(cand_path, "w", encoding="utf-8") as f:
            json.dump(cand, f, ensure_ascii=False, indent=2)
        reg = cal.apply_candidates(qd, cand_path)
        self.assertEqual(len(reg["emblems"]), 3)
        self.assertEqual(len(reg["no_emblem_refs"]), 2)   # 蓝/绿各一
        reg2 = QE.load_registry(qd)
        res = QE.classify_frame(self.img, reg2, BADGES)
        self.assertEqual(res[1]["emblem_id"], "A")
        self.assertGreaterEqual(res[1]["score"], 0.99)
        self.assertEqual(res[2]["emblem_id"], "A")
        self.assertEqual(res[3]["emblem_id"], "B")
        self.assertEqual(res[4]["emblem_id"], None)
        self.assertEqual(res[5]["emblem_id"], None)
        # 分类器与 card_find 集成（含无纹章闸门）
        cards = CF.find_cards(self.img, quest=reg2)
        by_slot = {c["slot"]: c for c in cards}
        self.assertEqual(by_slot[1]["emblem_id"], "A")
        self.assertEqual(by_slot[1]["emblem_engine"], "quest")
        self.assertEqual(by_slot[1]["has_emblem"], True)
        self.assertEqual(by_slot[3]["emblem_id"], "B")
        self.assertEqual(by_slot[3]["has_emblem"], True)
        self.assertEqual(by_slot[2]["emblem_id"], "A")       # 蓝纹章 token 独立
        self.assertEqual(by_slot[4]["has_emblem"], False)    # 闸门判无纹章
        self.assertGreaterEqual(by_slot[4]["emblem_gate"], 0.5)
        self.assertEqual(by_slot[5]["emblem_id"], None)

    def test_unknown_is_legal_result(self):
        img = self.img
        # 无注册表 → unknown 且不抛错
        r = QE.classify_badge(img, *BADGES[0], "red", None)
        self.assertIsNone(r["emblem_id"])
        self.assertIsNone(r["has_emblem"])

    def test_margin_rule_rejects_identical(self):
        qd = mkdir_clean(TMP + "_same")
        tpl = QE.crop_badge(self.img, *BADGES[0])
        import cv2
        reg = make_reg(qd, [("aaa", "red", "模板A", tpl),
                            ("bbb", "red", "模板B", tpl)])
        r = QE.classify_badge(self.img, *BADGES[0], "red", reg)
        self.assertIsNone(r["emblem_id"])             # 完全相同 → margin<0.05 → 拒绝

    def test_oversize_template_guarded(self):
        qd = mkdir_clean(TMP + "_big")
        with open(os.path.join(ROOT, "gui", "card_refs", "emblem_red_b.png"), "rb") as f:
            import numpy as np
            import cv2
            tpl = cv2.imdecode(np.frombuffer(f.read(), np.uint8), cv2.IMREAD_COLOR)
        self.assertGreaterEqual(tpl.shape[1], 120)     # 125x130 > 窗口宽 100
        reg = make_reg(qd, [("big", "red", "大模板", tpl)])
        r = QE.classify_badge(self.img, *BADGES[0], "red", reg)
        self.assertIsNone(r["emblem_id"])              # 不崩、不命中

    def test_perf_100_frames(self):
        qd = mkdir_clean(TMP + "_perf")
        reg = make_reg(qd, [("sha_hai", "red", "沙海的海市蜃楼",
                             QE.crop_badge(self.img, *BADGES[0])),
                            ("tian_nv", "red", "天之女主人",
                             QE.crop_badge(self.img, *BADGES[2])),
                            ("hua_zi", "blue", "花之魔术师",
                             QE.crop_badge(self.img, *BADGES[1]))])
        t0 = time.time()
        for _ in range(100):
            QE.classify_frame(self.img, reg, BADGES)
        dt = time.time() - t0
        # 大窗滑动匹配约 100ms/帧；实际每回合只调用一次（plan_runner），预算放宽
        # classify_frame 为标定浏览路径（运行时走 classify_badge，仅单色+闸门，约15ms/槽）
        self.assertLess(dt, 25.0, "100 帧分类 %.2fs 超出预算" % dt)


class TestBadgeFloatLocation(unittest.TestCase):
    """2026-09-04 月光 2T 现场：纹章徽章随卡面浮动，固定锚点窗口可能恰好切掉
    徽章（红A 徽章实测在 (846,441)，锚点窗 x=847 起差 1px → classify_badge
    整窗全空 score 0.000 → 纹章 A 未识别 → 出卡只解析 2 张 → rc=6）。
    修复：`locate_badge` 滑窗定位 + 模板命中分≥0.72 直接采信。
    现场帧 work/badges_float_live.png（22:26 T2 出卡帧，已入库）。"""

    def test_badge_float_frame_recover(self):
        img = pd.load_frame(os.path.join(FIXTURES, "badges_float_live.png"))
        reg = QE.load_registry(os.path.join(ROOT, "quests", "月光学姐杀狐2T"))
        out = CF.find_cards(img, quest=reg)
        by_slot = {}
        for c in out:
            if c["color"] == "none":
                continue
            by_slot[(c["slot"], c["color"])] = c
        self.assertEqual(by_slot[(2, "red")]["emblem_id"], "B")
        self.assertEqual(by_slot[(3, "red")]["emblem_id"], "A")   # 旧逻辑=未识别
        self.assertTrue(by_slot[(3, "red")]["has_emblem"])
        # v4 核心窗口：固定锚点整窗判定旧逻辑 0.0；核心窗口直接命中 ≥0.80
        # （2026-09-05：整窗 TM_CCOEFF 受边缘 UI/浮动干扰上限 0.787 < top1 0.80，
        # 核心窗=立绘主体子窗，实测固定锚点即 0.888 —— 无需滑窗回退已可识别）。
        r = QE.classify_badge(img, 895, 515, "red", reg)
        self.assertEqual(r["emblem_id"], "A")
        self.assertGreaterEqual(r["score"], 0.80)

    def test_first_turn_frame_recover(self):
        """2026-09-05 月光首回合现场（loop_20260904_072434/_hand.png）：
        槽4 红 A 整窗匹配仅 0.678（左缘橙色暴击星标+3px 浮动），旧逻辑判
        '无纹章' → 出卡只解析 2 张 → rc=6 中断。核心窗口 v4：固定锚点 0.880
        直接命中 → s3:B + s4:A + np 恰好 3 次点击。
        注：该现场帧位于 runner/out（09-05 B12 运行清理已将其删除、快照 zip
        未含）——帧缺失时跳过；下次月光首回合演练帧请归档到 work/ 后再恢复
        本用例断言。"""
        p = os.path.join(ROOT, "runner", "out",
                         "loop_20260904_072434", "battle_01", "_hand.png")
        if not os.path.exists(p):
            self.skipTest("现场帧 loop_20260904_072434/_hand.png 已随 "
                          "runner/out 清理删除（B12）；请归档新帧恢复本用例")
        img = pd.load_frame(p)
        reg = QE.load_registry(os.path.join(ROOT, "quests", "月光学姐杀狐2T"))
        out = CF.find_cards(img, quest=reg)
        by_slot = {}
        for c in out:
            if c["color"] == "none":
                continue
            by_slot[(c["slot"], c["color"])] = c
        self.assertEqual(by_slot[(3, "red")]["emblem_id"], "B")
        self.assertEqual(by_slot[(4, "red")]["emblem_id"], "A")   # 旧逻辑=未识别
        self.assertGreaterEqual(by_slot[(4, "red")]["emblem_score"], 0.80)
        self.assertTrue(by_slot[(4, "red")]["has_emblem"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
# -*- coding: utf-8 -*-
"""`enemy_bars`：读「场上还有几个敌人、分别在第几槽」，供 `select_enemy` 用。

为什么需要它：`select_enemy` 原来是**按 keymap 点固定像素**。敌人一死槽位就空掉，
`index=2` 会落到两个活槽之间的空白 —— 真机表现为「点了没反应 / 停在第二面不动」。
这个模块把「第几个敌人」和「第几个槽位」拆成两件事。

本文件钉死的几条（每条都对应一次真实误判）：
  1. **血条不随敌数重排**：2 敌 = 槽 1 + 槽 3（中间空），1 敌 = 只剩最右槽；
  2. **只认红填充会读空**：Boss 帧/残血帧红填充可低到 0.00，金线仍在 —— 三路投票；
  3. **白数字不能做主判据**：card_select 的全屏卡面会让白像素占满槽位；
  4. **非战斗画面必须拒**，且拒的理由要说清（空表 ≠ 敌人全灭）；
  5. **降采样帧要先升回基准**：0.6 倍的帧里血条只剩 6 行，行数判据不成立。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('work')
import os
import sys
import unittest

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import enemy_bars as EB                 # noqa: E402
import phase_detect as pd               # noqa: E402

LIVE = os.path.join(ROOT, "work", "_live")


def _live(name):
    return pd.load_frame(os.path.join(LIVE, name))


def _blank(w=1600, h=900):
    return np.zeros((h, w, 3), dtype=np.uint8)


#: (文件名, 期望槽数, 期望 cx 列表)。全部是**真机截图**，读数经目视确认。
CASES = (
    ("work/annotated_enemies.png", 3, [194, 506, 818]),   # 3 敌满血
    ("work/_live/s0.png", 2, [194, 818]),                 # 2 敌：1、3 槽
    ("work/_live/s1.png", 2, [194, 818]),
    ("work/_live/s2.png", 2, [194, 818]),
    ("work/_live/t1.png", 2, [194, 818]),
    ("temp/_probe/now2.png", 2, [194, 818]),              # Boss 帧：红填充几乎归零
)

#: 必须**拒**的帧（空表 + 说明理由）。
REJECT = (
    ("work/_live/s3.png", "no_band"),        # 全屏卡面：白像素占满但无血条
    ("work/_live/t0.png", "not_battle"),     # 有零星金/红像素，无槽过门限
    ("temp/_probe/now.png", "no_band"),      # 宝具演出强光帧
)


class TestSlots(unittest.TestCase):
    """读得对、拒得对。"""

    @classmethod
    def setUpClass(cls):
        cls.cfg = EB.load_config()

    def test_known_readings(self):
        bad = []
        for rel, n, cxs in CASES:
            got = EB.detect(pd.load_frame(os.path.join(ROOT, rel)), self.cfg)
            got_cx = [s[0] for s in got]
            if len(got) != n or got_cx != cxs:
                bad.append((rel, n, cxs, len(got), got_cx))
        self.assertEqual(bad, [], "槽位读数不对：%r" % (bad,))

    def test_margin_between_clusters(self):
        """正样本的 prim 要远高于门限，空槽要恒等于 0 —— 中间不能有灰带。

        实测：有敌人 0.29–0.86，空槽 0.00，门限 0.20。留这么宽是因为
        红填充随血量变化，金线随抗锯齿变化，不能贴着簇边设门限。
        """
        cfg = self.cfg
        lo, hi = 1.0, 0.0
        for rel, _n, _c in CASES:
            info = {}
            EB.detect(pd.load_frame(os.path.join(ROOT, rel)), cfg, info)
            for s in info["slots"]:
                if s["alive"]:
                    lo = min(lo, s["prim"])
                else:
                    hi = max(hi, s["prim"])
        # 下限 0.29（`now2.png` 槽 3：Boss 血条左端被金色星形图标盖住，
        # 满血却只有 gold 0.291/red 0.343）。门限 0.20 因此有 0.09 的余量，
        # 而空槽是 0.00 —— 真实分界在两个簇之间，不在边沿上。
        self.assertGreaterEqual(lo, 0.25, "最小的活槽 prim 只有 %.3f" % lo)
        self.assertLessEqual(hi, 0.05, "空槽的 prim 高达 %.3f" % hi)

    def test_reject_reasons(self):
        for rel, want in REJECT:
            info = {}
            got = EB.detect(pd.load_frame(os.path.join(ROOT, rel)), self.cfg, info)
            self.assertEqual(got, [], "%s 不该读出槽位，却读到 %r" % (rel, got))
            self.assertEqual(info.get("why"), want,
                             "%s 的拒因是 %r，期望 %r" % (rel, info.get("why"), want))

    def test_empty_frame_never_raises(self):
        """空帧/坏帧/None 一律返回空表 + 原因，**绝不抛**（它会跑在战斗循环里）。"""
        for img in (None, _blank(0, 0), _blank(10, 10)):
            info = {}
            self.assertEqual(EB.detect(img, self.cfg, info), [])
            self.assertTrue(info.get("why"))

    def test_downscaled_frame_still_reads(self):
        """0.6 倍降采样（960x540）必须与全尺寸读出一致的槽位。

        旧实现直接在原图上取 y47:57 —— 降采样后那条带只剩 6 行，
        「8/10 行是红」永远不成立，会把活着的敌人读成没有。
        """
        full = _live("s0.png")
        small = _live("s0_small.png")
        self.assertEqual(full.shape[1], 1600)
        self.assertLess(small.shape[1], 1600)
        a = [s[0] for s in EB.detect(full, self.cfg)]
        b = [s[0] for s in EB.detect(small, self.cfg)]
        self.assertEqual(a, b, "降采样后读数变了：%r vs %r" % (a, b))

    def test_cy_is_inside_the_bar(self):
        """返回的 cy 必须落在血条带内；调用方靠它判断"这不是立绘点"。"""
        for rel, _n, _c in CASES:
            for _cx, cy, _span in EB.detect(pd.load_frame(os.path.join(ROOT, rel)),
                                            self.cfg):
                self.assertGreaterEqual(cy, 41)
                self.assertLessEqual(cy, 57)


class TestPick(unittest.TestCase):
    """`pick` 是 index → 槽位的翻译层，越界必须给 None（不许夹到端点）。"""

    @classmethod
    def setUpClass(cls):
        cls.cfg = EB.load_config()

    def test_index_is_among_the_living(self):
        """2 敌（1、3 槽）时：index=2 必须落到**槽 3**，不是槽 2。"""
        spots = EB.detect(_live("s0.png"), self.cfg)
        self.assertEqual([s[0] for s in spots], [194, 818])
        self.assertEqual(EB.pick(spots, 1)[0], 194)
        self.assertEqual(EB.pick(spots, 2)[0], 818)
        self.assertIsNone(EB.pick(spots, 3))

    def test_bad_index(self):
        spots = EB.detect(_live("s0.png"), self.cfg)
        for bad in (0, -1, None, "x", 3.7 and 4):
            self.assertIsNone(EB.pick(spots, bad), "index=%r 不该有结果" % (bad,))

    def test_slot_number_mapping(self):
        """槽位几何 → 槽号：2 敌时两个活槽必须是 1 和 3。"""
        spots = EB.detect(_live("s0.png"), self.cfg)
        nums = [PlanRunnerShim.slot_no(self.cfg, x0, x1) for _cx, _cy, (x0, x1) in spots]
        self.assertEqual(nums, [1, 3])


class PlanRunnerShim(object):
    """复用 `PlanRunner._enemy_slot_no`（静态方法，不需要实例化 runner）。

    ★故意不 new 一个 PlanRunner：它的 __init__ 要 adb/计划文件，
      而这个映射是纯几何，测试只该钉那条逻辑。
    """

    @staticmethod
    def slot_no(cfg, x0, x1):
        import plan_runner as PR
        return PR.PlanRunner._enemy_slot_no(cfg, x0, x1)


class TestSelectedSlots(unittest.TestCase):
    """选中态：读**「目标」标记**（`selected_slots`）。

    标记 = 菱形双圈 + 中心「目标」二字，画在**立绘胸口**（cy≈237），不在血条上。

    三条钉死的理由（每条都对应一次真实误判）：
      1. **不能用职阶徽章的亮蓝描边**：Saber/Caster 徽章本身就是蓝青色星芒，
         未选中时蓝像素也远超门限（2026-12-10 标注图复核）。
      2. **不能只认红**：标记有红/蓝两种配色，同位置同尺寸，只认一色漏一半帧。
      3. **不能按血条 cx 开竖窗**：标记锚点 x = 151/359/546，血条中心是
         193/505/818 —— 两者差 42px，竖窗会整段读空。
    """

    FRAMES = (
        ("_t.png", [2]),
        ("m_bar1.png", [1]),
        ("m_bar3.png", [3]),
        ("post_back1.png", [1]),      # BACK 关弹窗后选中不变
        ("work/_live/now2.png", [3]),  # 红配色标记（H≈177）
        ("work/_live/t1.png", [3]),
        ("work/_live/s0.png", []),     # target_select 相位：还没选目标
        ("work/_live/s3.png", []),     # card_select：全屏卡面
        # ★ 2026-12-10 真机 card_select 相位（整屏压暗 ~0.68 倍，严格门限读不到）：
        #   这三张是同一场战斗里依次点槽 1 → 槽 3 → 槽 2 后拍的，用来钉死
        #   「选卡界面里也读得出选中态」——修复前它们全返回 []，导致
        #   `play_select_enemy` 三次重试后报 `select_enemy_not_selected`。
        ("cardsel_marker_slot1.png", [1]),
        ("cardsel_marker_slot3.png", [3]),
        ("cardsel_marker_slot2.png", [2]),
    )

    @classmethod
    def setUpClass(cls):
        cls.cfg = EB.load_config()

    def _load(self, name):
        if "/" in name or os.sep in name:
            return pd.load_frame(os.path.join(ROOT, name))
        return pd.load_frame(os.path.join(ROOT, "tests", "fixtures", "enemy", name))

    def test_reads_the_selected_slot(self):
        for name, want in self.FRAMES:
            info = {}
            got = EB.selected_slots(self._load(name), self.cfg, info)
            self.assertEqual(got, want, "%s 选中态读成 %r" % (name, got))
            if want:
                self.assertTrue(info.get("markers"),
                                "%s 读到了就要把簇明细写进 info" % name)
                hit = [m for m in info["markers"] if m["slot"] in want]
                self.assertEqual(len(hit), len(want), name)
                for m in hit:
                    # 实测面积 1614~2822、高 82~100、宽 51~56（含标记漂移到 dx=87 的帧）
                    self.assertGreaterEqual(m["px"], self.cfg["marker_min_area"], name)
                    self.assertGreaterEqual(m["h"], self.cfg["marker_min_h"], name)
                    self.assertLessEqual(m["h"], self.cfg["marker_max_h"], name)
                    self.assertGreaterEqual(m["w"], self.cfg["marker_min_w"], name)
                    self.assertLessEqual(m["w"], self.cfg["marker_max_w"], name)

    def test_two_tier_fallback_covers_dark_card_select(self):
        """card_select 相位整屏压暗 ⇒ 严格门限读不到，必须退到宽松门限。

        ★ 2026-12-10 真机实测（同一枚标记，两个相位）：
          command 相位     V 峰值 254 / S≈213 / 几何 w52 h100  → 严格门限 OK
          card_select 相位 V 峰值 179 / S≈213 / 几何 w52 h100  → 严格门限切成碎片
                          （h66..76、area 516..599），被 `marker_min_h=78` 挡掉 ⇒ 读空

        表现：选卡界面里 `play_select_enemy` 点完读不到选中框，三次重试后
        `select_enemy_not_selected` —— 也就是**用户在选卡界面切不了目标**。

        判据是 V（亮度）而非 S（饱和度）：S 两相位都是 213，只有 V 掉到 0.70 倍。
        所以第二级只降 V，不降 S —— 同时降 S 会让背景连成大片（738 帧扫描里
        10 张原真值帧反而读空）。
        """
        cfg = self.cfg
        self.assertLess(cfg["marker_blue_v_loose"], cfg["marker_blue_v"])
        self.assertLess(cfg["marker_red_v_loose"], cfg["marker_red_v"])
        # S 两级必须一致：放宽 S 会把背景并进来（见 docstring）
        for name in ("cardsel_marker_slot1.png", "cardsel_marker_slot3.png",
                     "cardsel_marker_slot2.png"):
            info = {}
            got = EB.selected_slots(self._load(name), cfg, info)
            self.assertTrue(got, "%s 压暗帧读空了（两级门限没兜住）" % name)
            self.assertEqual(info.get("selected_level"), "loose",
                             "%s 应该走第二级（宽松）才读到" % name)

    def test_marker_anchors_are_not_bar_centers(self):
        """`marker_cx` 是**标记锚点**，与血条中心不是同一组数。

        实测标记簇心 151/359/546，血条中心 193/505/818 —— 差 42px。
        拿血条 cx 去开竖窗会整段读空（2026-12-10 踩过）。
        """
        cfg = EB.load_config()
        bars = [int((int(a) + int(b)) / 2.0) for a, b in cfg["slots"]]
        for a, b in zip(cfg["marker_cx"], bars):
            self.assertLess(int(a), b, "标记锚点应在血条中心左侧")
            self.assertGreater(int(b) - int(a), 20)
        self.assertGreater(cfg["marker_min_area"], 0)
        self.assertGreater(cfg["marker_close"], 2)

    def test_false_positive_frames_stay_empty(self):
        """非战斗帧上的红块（立绘/砖墙/徽章/弹窗）不能读成选中态。

        ★ 2026-12-10 之前只卡下限（area 700、h 70、w<=90），于是：
          `overlay_dark_b04.png` 剧情立绘的脸侧红块 → 误报 [2]；
          `bright_false_result_20261115.png` / `temp/_live/a4.png` 砖墙 → 误报 [1]；
          `cardsel_noah_b03_ok.png`(h131) / `badges_float_live.png`(w67) 卡面/徽章 → 误报。
        修法 = 尺寸**双侧有界**（44..64 / 78..118）+ 底端填充率（菱形下端收尖，
        立绘/砖墙/徽章是齐边）。下限 0.30 是被 `overlay_dark_b04` 的 0.664 逼出来的：
        真标记最坏 0.208，必须留出这段空隙。
        """
        cases = [
            ("tests/fixtures/overlay_dark_b04.png", []),
            ("tests/fixtures/bright_false_result_20261115.png", []),
            ("tests/fixtures/cardsel_noah_b03_ok.png", []),
            ("tests/fixtures/badges_float_live.png", []),
            ("tests/fixtures/formation_restrict_live.png", []),
            ("temp/_live/a4.png", []),
            ("temp/_live/s82.png", []),
        ]
        for name, want in cases:
            path = os.path.join(ROOT, name)
            if not os.path.exists(path):
                continue
            got = EB.selected_slots(pd.load_frame(path), self.cfg)
            self.assertEqual(got, want, "%s 非战斗帧读成了 %r" % (name, got))

    def test_alive_slots_disambiguate_drift(self):
        """归槽只在**活着的槽**里找最近锚点。

        实测 `temp/_live_c/now3.png`：画面只剩槽 2（槽 1、3 的血条都没了），
        标记漂到 **cx=459** —— 到锚点 359 差 100、到 546 差 87，全局就近会归到
        **槽 3**（画面上根本没这个敌人）。传 `alive=[2]` 才能归对。
        """
        path = os.path.join(ROOT, "temp", "_live_c", "now3.png")
        if not os.path.exists(path):
            self.skipTest("now3.png 不在本机")
        frame = pd.load_frame(path)
        self.assertEqual(EB.selected_slots(frame, self.cfg), [3],
                         "不传 alive 时保持旧行为（全局就近）")
        self.assertEqual(EB.selected_slots(frame, self.cfg, alive=[2]), [2],
                         "只和活槽比距离应归到槽 2")
        self.assertEqual(EB.selected_slots(frame, self.cfg, alive=[1, 3]), [3],
                         "槽 2 不在活槽里时仍归槽 3")

    def test_crop_frame_is_rejected(self):
        """裁剪帧（1760x240 顶栏切片）不能拿去判选中 —— 窗口会落到画面外。"""
        crop = self._load("topbar.png")
        self.assertEqual(EB.selected_slots(crop, self.cfg), [])
        self.assertFalse(EB.status_popup(crop, self.cfg))

    def test_none_never_raises(self):
        self.assertEqual(EB.selected_slots(None, self.cfg), [])
        self.assertFalse(EB.status_popup(None, self.cfg))


class TestStatusPopup(unittest.TestCase):
    """「状态变化详细」弹窗：`phase_detect.classify()` 认不出它（实测判 command），
    所以 `select_enemy` 必须自己判，否则点下去全落在弹窗上。
    """

    @classmethod
    def setUpClass(cls):
        cls.cfg = EB.load_config()

    def _load(self, name):
        return pd.load_frame(os.path.join(ROOT, "tests", "fixtures", "enemy", name))

    def test_known_popups(self):
        for name in ("cm_popup.png", "p13_popup.png"):
            self.assertTrue(EB.status_popup(self._load(name), self.cfg), name)

    def test_known_non_popups(self):
        for name in ("_t.png", "m_bar1.png", "post_back1.png"):
            self.assertFalse(EB.status_popup(self._load(name), self.cfg), name)

    def test_title_band_is_the_criterion(self):
        """判据是标题带（y226:244, x620:980）的白像素占比，不是整屏亮度。

        整屏亮度不可用：card_select 变体同样偏暗，与别的深色 UI 重叠。
        """
        cfg = EB.load_config()
        y0, y1 = cfg["popup_band_y"]
        x0, x1 = cfg["popup_band_x"]
        self.assertEqual((y0, y1), (226, 244))
        self.assertEqual((x0, x1), (620, 980))
        self.assertGreater(cfg["popup_white_frac"], 0)
        self.assertLess(cfg["popup_white_frac"], 0.10)


class TestConfig(unittest.TestCase):
    def test_config_is_in_cv_json(self):
        """参数必须真的挂在 cv.json 上——否则改它等于改代码，用户改不动。"""
        import cv as cv_lib
        data = cv_lib.load()
        self.assertIn("enemy_bars", data)
        cfg = EB.load_config(data)
        self.assertEqual(tuple(map(tuple, cfg["slots"])),
                         ((108, 279), (420, 591), (732, 903)))

    def test_bad_config_falls_back(self):
        """坏配置回落到默认值，不抛（现场手改 cv.json 是常事）。"""
        for bad in ({"enemy_bars": {"slots": []}},
                    {"enemy_bars": {"slots": ["x"]}},
                    {"enemy_bars": {"gold_band_y": "zzz", "prim_min_frac": None}}):
            cfg = EB.load_config(bad)
            self.assertEqual(tuple(map(tuple, cfg["slots"])),
                             EB.DEFAULTS["slots"])
            self.assertGreater(cfg["prim_min_frac"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

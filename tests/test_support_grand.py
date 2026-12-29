# -*- coding: utf-8 -*-
"""冠位 / 普通 双布局 + 礼装 AND 判定（2026-11-07，用户实测需求）。

用户说明（2026-11-07）：
  · 同一次助战刷新里**既有冠位从者行、也有普通行**；
  · 冠位行的礼装在头像**右侧、三段竖排**（中间是牵绊礼装，可能空缺）；
    普通行的礼装在头像**下方、单张**（可能为空）；
  · 冠位行御主名右移（实测 1600x900：普通 x≈302..471 / 冠位 x≈480..740）；
  · **礼装是判定项（AND）**：好友换了礼装 = 不是我们验证过的那套配置，
    宁可停下重选，也不要拿变了的礼装去跑 3 回合（会 NP/伤害不够）。

本文件钉四件事：
  1. 行类型判定（`概念礼装` 标签模板）在混排帧上准确；
  2. 冠位行参照只命中冠位行、普通行参照只命中普通行；
  3. 礼装被换掉 → 名字/头像都对也**不算命中**（AND 语义）；
  4. 旧版参照（v1/v2 或缺模板）一律拒绝载入并说明原因（2026-12-29 统一为唯一判定流程 v3；
     屏幕底部被截断的行取不到礼装模板，保存时也拒绝）。
"""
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
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
TMP = os.path.join(ROOT, "tests", "_tmp", "support_grand")
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))
import battle_loop as BL  # noqa: E402
import phase_detect as pd  # noqa: E402

MIXED_FRAME = os.path.join(FIXTURES, "support_grand_mixed_live.png")
#: 该帧三行的行带（由 _row_bands 实测，写死便于断言）
BANDS = [(245, 468), (495, 718), (745, 888)]


def make_loop():
    bl = BL.BattleLoop.__new__(BL.BattleLoop)
    bl.live = False
    bl.support_cfg = {}
    bl.km = {}
    bl.outdir = TMP
    bl.log_cb = lambda m: None
    bl.stop_event = None
    bl._sleep = lambda s: None
    bl._snap = lambda name: None
    return bl


class TestRowKind(unittest.TestCase):
    def setUp(self):
        self.img = pd.load_frame(MIXED_FRAME)

    def test_mixed_frame_kinds(self):
        """行1=冠位、行2/3=普通（用户截图那张帧的真实结构）。"""
        kinds = [BL._row_kind(self.img, y0, y1) for y0, y1 in BANDS]
        self.assertEqual(kinds, ["grand", "normal", "normal"])

    def test_grand_rows_have_three_ce_slots_normal_have_one(self):
        self.assertEqual(len(BL.SUP_CE_BOX["grand"]), 3)
        self.assertEqual(len(BL.SUP_CE_BOX["normal"]), 1)

    def test_name_windows_differ_by_kind(self):
        """冠位行的名字列比普通行右移（这就是旧窗口假阴性的根因）。"""
        self.assertLess(BL.SUP_NAME_BOX["normal"][0], BL.SUP_NAME_BOX["grand"][0])
        self.assertGreaterEqual(BL.SUP_NAME_BOX["grand"][0]
                                - BL.SUP_NAME_BOX["normal"][0], 120)


class TestPerRowRefs(unittest.TestCase):
    def setUp(self):
        self.img = pd.load_frame(MIXED_FRAME)
        self.bl = make_loop()

    def test_each_row_ref_hits_only_itself(self):
        """完整可见的行（1、2 行）保存后只命中自己。"""
        for row in (1, 2):
            ok, msg = BL.save_support_ref(self.img, row=row)
            self.assertTrue(ok, msg)
            hit = self.bl._scan_support_page(self.img, BL.get_support_ref())
            self.assertIsNotNone(hit, "第%d行参照在本帧上没命中" % row)
            self.assertEqual(hit[0], row, "第%d行参照命中了第%d行" % (row, hit[0]))

    def test_truncated_bottom_row_cannot_be_saved(self):
        """第 3 行贴屏幕底部、礼装槽被截断取不到模板 → 保存必须拒绝并说明。"""
        ok, msg = BL.save_support_ref(self.img, row=3)
        self.assertFalse(ok)
        self.assertIn("第 3 行", msg)
        self.assertIn("礼装模板", msg)

    def test_grand_ref_records_three_ce_crops(self):
        BL.save_support_ref(self.img, row=1)
        ref = BL.get_support_ref()
        self.assertEqual(ref["kind"], "grand")
        self.assertEqual(len(ref["ce"]), 3)
        self.assertIsNotNone(ref["ce"][0])

    def test_normal_ref_records_one_ce(self):
        BL.save_support_ref(self.img, row=2)
        ref = BL.get_support_ref()
        self.assertEqual(ref["kind"], "normal")
        self.assertEqual(len(ref["ce"]), 1)


class TestCeIsAnd(unittest.TestCase):
    """礼装不同 = 配置不同 = 不命中（用户 2026-11-07 明确要求 AND）。"""

    def setUp(self):
        self.img = pd.load_frame(MIXED_FRAME).copy()
        self.bl = make_loop()
        BL.save_support_ref(self.img, row=1)          # 冠位行参照
        self.ref = BL.get_support_ref()

    def _paint_ce(self, slot=2):
        """把第 slot 个礼装槽涂成纯色（模拟"好友换了礼装"）。"""
        import numpy as np
        x1, x2, dy1, dy2 = BL.SUP_CE_BOX["grand"][slot]
        y0 = BANDS[0][0]
        self.img[y0 + dy1:y0 + dy2, x1:x2] = np.full(
            (dy2 - dy1, x2 - x1, 3), 127, dtype=self.img.dtype)

    def test_same_frame_still_hits_without_tampering(self):
        hit = self.bl._scan_support_page(self.img, self.ref)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], 1)

    def test_changed_ce_rejects_the_row(self):
        self._paint_ce(2)
        hit = self.bl._scan_support_page(self.img, self.ref)
        self.assertIsNone(hit, "礼装被换掉却仍然命中 → AND 语义没生效")

    def test_changed_ce_does_not_fall_back_to_other_rows(self):
        """第 1 行礼装不符时，不能"退而求其次"点第 2 行（那是另一个人）。"""
        self._paint_ce(0)
        hit = self.bl._scan_support_page(self.img, self.ref)
        self.assertIsNone(hit)


class TestCeMismatchHint(unittest.TestCase):
    """礼装不符时必须给出**可操作**提示（用户 2026-11-07 要求）。"""

    def setUp(self):
        import numpy as np
        self.img = pd.load_frame(MIXED_FRAME).copy()
        self.bl = make_loop()
        BL.save_support_ref(self.img, row=1)
        self.ref = BL.get_support_ref()
        x1, x2, dy1, dy2 = BL.SUP_CE_BOX["grand"][1]
        y0 = BANDS[0][0]
        self.img[y0 + dy1:y0 + dy2, x1:x2] = np.full(
            (dy2 - dy1, x2 - x1, 3), 127, dtype=self.img.dtype)

    def test_hint_mentions_resave_action(self):
        self.assertIsNone(self.bl._scan_support_page(self.img, self.ref))
        hint = getattr(self.bl, "_ce_reject_hint", None)
        self.assertIsNotNone(hint, "礼装不符没有留下提示")
        self.assertIn("保存参照行", hint, "提示里没告诉用户怎么修")
        self.assertIn("#2=", hint, "提示里没说清是哪一张礼装")

    def test_summary_is_set_so_gui_shows_it(self):
        self.bl._scan_support_page(self.img, self.ref)
        summary = getattr(self.bl, "summary", "")
        self.assertIn("礼装", summary, "GUI 摘要里没有礼装相关提示")
        self.assertIn("保存参照行", summary)


class TestOldRefRejected(unittest.TestCase):
    """v1/v2 旧参照（缺从者名条 / 带 mode 开关）必须拒绝，不猜、不降级。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)
        self.qd = TMP
        self.img = pd.load_frame(MIXED_FRAME)
        BL.clear_support_ref()

    def tearDown(self):
        BL.clear_support_ref()
        shutil.rmtree(TMP, ignore_errors=True)

    def test_v1_payload_is_rejected_with_reason(self):
        name = self.img[BANDS[1][0] + 12:BANDS[1][0] + 52, 296:540]
        port = BL._crop_box(self.img, BANDS[1][0], BL.SUP_PORT_BOX["normal"])
        payload = {"version": 1, "label": "旧参照", "row": 2,
                   "name_png": BL._b64_png(name),
                   "portrait_png": BL._b64_png(port)}
        with open(BL._support_ref_path(self.qd), "w", encoding="utf-8") as f:
            json.dump(payload, f)
        self.assertFalse(BL.load_support_ref(self.qd))
        self.assertIn("version", BL.support_ref_error())
        self.assertIsNone(BL.get_support_ref())


class TestCeHintOnlyForNameMatch(unittest.TestCase):
    """礼装提示只能发给**名字已对上**的行（2026-11-08 现场修复）。

    现场（大空洞 IR 验收跑 14:53）：页签点错 → 扫到的三行是伊吹童子/摩根/八云武
    （名字 IoU 0.33~0.37，离 0.82 门槛很远），但礼装门排在名字门**之前**，
    于是每页都打印「行N 礼装不符 → 请重存参照」并把 summary 写成"本页没有礼装
    全过的行"。用户看到的结论是"好友换了礼装"，实际是"页签/参照不对"——
    差一点就把一份还能用的参照重存掉（重存到错行 = 之后会点错人）。

    判据：名字门不过的行，**不许**产生 `_ce_reject_hint`，也不许把 summary
    写成礼装相关；同时"名字过了但礼装不过"的提示必须保留（见 TestCeMismatchHint）。
    """

    def setUp(self):
        import numpy as np
        self.img = pd.load_frame(MIXED_FRAME).copy()
        self.bl = make_loop()
        BL.save_support_ref(self.img, row=1)          # 冠位行参照
        self.ref = BL.get_support_ref()
        # 把所有行的名字横幅涂成噪声 → 谁都不再"对上名字"；礼装一并涂坏
        rng = np.random.default_rng(20261108)
        for y0, y1 in BANDS:
            kind = BL._row_kind(self.img, y0, y1)
            x1, x2 = BL.SUP_NAME_BOX.get(kind, BL.SUP_NAME_BOX["normal"])
            dy1, dy2 = BL.SUP_NAME_DY
            self.img[y0 + dy1:y0 + dy2, x1:x2] = rng.integers(
                0, 255, (dy2 - dy1, x2 - x1, 3), dtype=np.uint8)
            for box in (BL.SUP_CE_BOX.get(kind) or []):
                a, b, c, d = box
                self.img[y0 + c:y0 + d, a:b] = 127

    def test_no_ce_hint_when_name_does_not_match(self):
        hit = self.bl._scan_support_page(self.img, self.ref)
        self.assertIsNone(hit, "名字全被涂掉了，仍然命中了？")
        self.assertIsNone(getattr(self.bl, "_ce_reject_hint", None),
                          "名字门都没过就发「请重存参照」→ 会把页签点错误诊成礼装过期")

    def test_summary_does_not_blame_ce_when_name_does_not_match(self):
        self.bl._scan_support_page(self.img, self.ref)
        self.assertNotIn("礼装", getattr(self.bl, "summary", "") or "",
                         "GUI 摘要把失败原因归到礼装上，但名字根本没对上")

    def test_hint_is_cleared_between_attempts(self):
        """上一局留下的礼装提示不能串到下一局（旧实现只 setattr、从不复位）。"""
        self.bl._ce_reject_hint = "上一局的旧提示"
        self.bl._snap = lambda name: self.img
        self.bl._row_bands = lambda img: BANDS
        self.bl._drag_support_rail = lambda down=True: None
        self.bl._tap_support_refresh = lambda: None
        self.bl.quest_dir = None
        BL.save_support_ref(pd.load_frame(MIXED_FRAME))   # 内存参照（避免读盘）
        self.bl._support_select()
        self.assertNotEqual(self.bl._ce_reject_hint, "上一局的旧提示",
                            "_support_select 入口没有清掉旧的礼装提示")


if __name__ == "__main__":
    unittest.main(verbosity=2)

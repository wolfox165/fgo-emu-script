# -*- coding: utf-8 -*-
"""按**从者**选助战（`support_ref.json` 的 `mode="servant"`，2026-11-14）。

## 为什么要有这条路径

旧参照钉的是"某一位好友的那一行"（主键 = 御主名横幅 + 头像否决）。
好友列表按「登录顺序」排、随时间翻动，实测 2026-11-14 一天里同一份参照失效
两次，每次都是 fail-closed 停在人工接管。用户要求能不能"隔一小时也能跑"。

实测（B 级）说明该用哪块像素：

| 判据 | 同从者异好友 | 异从者（同一御主） |
|---|---|---|
| 御主名横幅 IoU/CC | 0.18 / 0.15 | 1.00 / 1.00 |
| 从者名条 CCOEFF | 0.862 ~ 0.954 | 0.226 ~ 0.484 |
| 立绘 CCOEFF | 0.64 ~ 0.82 | -0.20（但 2026-09-21 标定过：同从者换灵基会掉到 0.61，
而硬负样本能到 0.648 —— 重叠，不能当主键） |

所以主键取「从者名条」，礼装继续做 AND 门；立绘只做粗否决。

## 本文件测什么

纯函数 `pick_servant_row`（不含图像）的取舍规则 + 真实页面上的一次保存/回读，
以及旧 `mode="name"` 参照的零回归。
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

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import battle_loop as BL          # noqa: E402
import phase_detect as PD         # noqa: E402

FIXTURE = os.path.join(ROOT, "tests", "fixtures", "support_ref_live.png")


def _bare():
    bl = BL.BattleLoop.__new__(BL.BattleLoop)
    bl.support_cfg = None
    bl.km = {}
    bl.log_cb = lambda m: None
    bl._ce_reject_hint = None
    return bl


def _row(i, y0, h=223, s=0.0, ce_bad=None, kind="normal"):
    return {"i": i, "y0": y0, "h": h, "s": s, "port": 0.0,
            "kind": kind, "ce": [], "ce_bad": ce_bad or []}


class TestPickServantRow(unittest.TestCase):
    """取舍规则——全部不碰图像。"""

    def test_picks_highest_above_threshold(self):
        rows = [_row(1, 245, s=0.86), _row(2, 495, s=0.95), _row(3, 745, s=0.30)]
        top, why = BL.pick_servant_row(rows, servant_th=0.70)
        self.assertEqual(top["i"], 2, "应取分最高的那行")
        self.assertIn("0.950", why)

    def test_all_below_threshold_fails_closed(self):
        rows = [_row(1, 245, s=0.48), _row(2, 495, s=0.37)]
        top, why = BL.pick_servant_row(rows, servant_th=0.70)
        self.assertIsNone(top, "全不达标必须返回 None（绝不盲点）")
        self.assertIn("没有这个从者", why)

    def test_truncated_row_is_excluded(self):
        """列表底部的半截行名条不全 → 分数会被拉低，必须整行排除。

        实测：完整行 h=223，截断行 h=142。若不排除，截断行可能*恰好*高分。
        """
        rows = [_row(1, 245, h=142, s=0.99), _row(2, 495, h=223, s=0.80)]
        top, _ = BL.pick_servant_row(rows, servant_th=0.70, min_h=200)
        self.assertEqual(top["i"], 2)

    def test_only_truncated_rows_fails_closed(self):
        rows = [_row(1, 745, h=142, s=0.99)]
        top, why = BL.pick_servant_row(rows, servant_th=0.70, min_h=200)
        self.assertIsNone(top)
        self.assertIn("没有完整行", why)

    def test_require_ce_excludes_mismatched_row(self):
        rows = [_row(1, 245, s=0.95, ce_bad=[(1, 0.31)])]
        top, why = BL.pick_servant_row(rows, servant_th=0.70, require_ce=True)
        self.assertIsNone(top)
        self.assertIn("礼装", why)

    def test_ce_mismatch_is_tolerated_when_not_required(self):
        """默认不强制礼装：好友把礼装满破/换一张，不影响这个从者能不能用。"""
        rows = [_row(1, 245, s=0.95, ce_bad=[(1, 0.31)])]
        top, why = BL.pick_servant_row(rows, servant_th=0.70, require_ce=False)
        self.assertEqual(top["i"], 1)
        self.assertIn("礼装不符", why, "不否决但要留痕，便于事后解释")

    def test_empty_rows(self):
        top, why = BL.pick_servant_row([])
        self.assertIsNone(top)
        self.assertIn("行带为空", why)


class TestServantStripGeometry(unittest.TestCase):
    """名条窗口的几何：尺寸固定、贴底返回 None。"""

    def test_window_shape(self):
        img = PD.load_frame(FIXTURE)
        crop = BL._servant_strip_crop(img, 245)
        self.assertIsNotNone(crop)
        self.assertEqual(crop.shape[0], BL.SUP_SERVANT_DY[1] - BL.SUP_SERVANT_DY[0])
        self.assertEqual(crop.shape[1],
                         BL.SUP_SERVANT_X[1] - BL.SUP_SERVANT_X[0])

    def test_bottom_edge_returns_none(self):
        img = PD.load_frame(FIXTURE)
        h = img.shape[0]
        self.assertIsNone(BL._servant_strip_crop(img, h - 10),
                          "贴底取不到 44px 高的条 → 必须返回 None 而不是抛")

    def test_threshold_matches_calibration(self):
        """阈值必须落在实测分离度中间：异从者上限 0.484、同从者下限 0.862。"""
        self.assertGreater(BL.SUP_SERVANT_TH, 0.484)
        self.assertLess(BL.SUP_SERVANT_TH, 0.862)


class TestVerticalShift(unittest.TestCase):
    """「从者」这一行在行内的纵向位置**不固定**（2026-11-14 21:56 真机发现）。

    有御主留言的行比没留言的行低约 17px。固定窗下同一条「奥伯龙」在留言行只有
    0.104，位移搜索后 0.939（s81：两位不同好友、都是奥伯龙）。这条 bug 会让
    "跨好友认人"在最该生效的地方失效——因为一页里只要有一行带留言就会漏。
    """

    def _shifted_canvas(self, dy):
        img = PD.load_frame(FIXTURE)
        y0 = _bare()._row_bands(img)[0][0]
        tpl = BL._servant_strip_crop(img, y0).copy()
        canvas = np.full_like(img, 30)
        ya = y0 + BL.SUP_SERVANT_DY[0] + dy
        x1 = BL.SUP_SERVANT_X[0]
        canvas[ya:ya + tpl.shape[0], x1:x1 + tpl.shape[1]] = tpl
        return canvas, tpl, y0

    def test_shift_search_finds_offset_strip(self):
        canvas, tpl, y0 = self._shifted_canvas(-17)
        self.assertGreater(BL._servant_score(canvas, y0, tpl), 0.95)

    def test_fixed_window_would_have_missed_it(self):
        """把旧口径写死进断言：证明这条测试真的能挡住回退。"""
        canvas, tpl, y0 = self._shifted_canvas(-17)
        y1 = y0 + BL.SUP_SERVANT_DY[0]
        y2 = y0 + BL.SUP_SERVANT_DY[1]
        crop = canvas[y1:y2, BL.SUP_SERVANT_X[0]:BL.SUP_SERVANT_X[1]]
        self.assertLess(BL._tpl_score(crop, tpl), 0.5)

    def test_shift_span_covers_observed_offset(self):
        self.assertGreaterEqual(BL.SUP_SERVANT_SHIFT, 17,
                                "实测偏移 17px；span 小于它就会漏")

    def test_all_blank_frame_scores_zero(self):
        img = PD.load_frame(FIXTURE)
        blank = np.full_like(img, 30)
        tpl = BL._servant_strip_crop(img, _bare()._row_bands(img)[0][0])
        self.assertLess(BL._servant_score(blank, 245, tpl), 0.3)


class TestSaveAndScanServantMode(unittest.TestCase):
    """真实页面上的保存 → 回读 → 重新识别。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="emu_servant_")
        self.img = PD.load_frame(FIXTURE)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_roundtrip_hits_same_row(self):
        ok, msg = BL.save_support_ref(self.img, label="单测", row=1,
                                      quest_dir=self.tmp, mode="servant")
        self.assertTrue(ok, msg)
        self.assertTrue(BL.load_support_ref(self.tmp))
        ref = BL.get_support_ref()
        self.assertEqual(ref["mode"], "servant")
        self.assertIsNotNone(ref["servant"], "servant 模板必须能读回来")
        got = _bare()._scan_support_page(self.img, ref)
        self.assertIsNotNone(got)
        self.assertEqual(got[0], 1)

    def test_json_records_mode_and_threshold(self):
        import json
        BL.save_support_ref(self.img, row=1, quest_dir=self.tmp, mode="servant")
        with open(os.path.join(self.tmp, BL.SUPPORT_REF_JSON),
                  encoding="utf-8") as f:
            d = json.load(f)
        self.assertEqual(d["mode"], "servant")
        self.assertTrue(d["servant_png"])
        self.assertFalse(d["require_ce"])
        self.assertEqual(d["servant_box"],
                         list(BL.SUP_SERVANT_X) + list(BL.SUP_SERVANT_DY))

    def test_name_mode_ref_still_works(self):
        """旧参照（无 mode 字段 / mode=name）必须零回归。"""
        BL.save_support_ref(self.img, row=1, quest_dir=self.tmp)
        self.assertTrue(BL.load_support_ref(self.tmp))
        ref = BL.get_support_ref()
        self.assertEqual(ref["mode"], "name")
        self.assertIsNone(ref["servant"])
        got = _bare()._scan_support_page(self.img, ref)
        self.assertIsNotNone(got)
        self.assertEqual(got[0], 1)

    def test_servant_mode_without_template_is_rejected(self):
        """声明了 servant 模式却没有模板 = 坏参照，必须拒绝载入（否则会静默走名字门）。"""
        import json
        BL.save_support_ref(self.img, row=1, quest_dir=self.tmp, mode="servant")
        p = os.path.join(self.tmp, BL.SUPPORT_REF_JSON)
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        d["servant_png"] = None
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        BL.clear_support_ref()
        self.assertFalse(BL.load_support_ref(self.tmp))

    def test_clear_resets_mode(self):
        BL.save_support_ref(self.img, row=1, quest_dir=self.tmp, mode="servant")
        BL.clear_support_ref()
        self.assertIsNone(BL.get_support_ref())
        self.assertEqual(BL._SUPPORT_REF["mode"], "name")


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""助战参照唯一判定流程（schema v3，2026-12-29 统一）。

## 为什么统一

历史上并存两条路：
  · 按好友名（name 模式）：名字横幅 + 头像粗门，礼装看 require_ce 开关；
  · 按从者（servant 模式）：从者名条 + 礼装。
2026-12-29 现场（好友名「饿时知道吃饭」在列表里同名出现两次，一次挂杀狐、
一次挂烟雾镜，名字 IoU/CC 过门、头像 0.325 擦过 0.30 粗门 → 误点烟雾镜）
证明：只有「名字横幅 + 头像 + 从者名条 + 礼装」全部 AND 才够。
用户要求：整个助战参照判定流程统一到只有一个最新版；参照不符合的一律中止
并写明报错信息。

## 本文件测什么

  · 保存/回读：schema v3，无 mode/require_ce，四类模板缺一拒绝保存；
  · 载入：旧版/缺模板/坏 JSON → False + 具体原因（support_ref_error）；
  · 扫描：同名不同从者必须 fail-closed；不合规内存参照也不扫；
  · 从者名条几何与位移搜索（判据本身未变）。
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


class TestSupportRefProblem(unittest.TestCase):
    """内存参照的合规检查（纯数据，不碰图像）。"""

    def _ok_ref(self):
        return {"name": object(), "portrait": object(), "servant": object(),
                "ce": [object()], "kind": "normal", "row": 1}

    def test_good_ref_has_no_problem(self):
        self.assertEqual(BL.support_ref_problem(self._ok_ref()), "")

    def test_missing_pieces_reported(self):
        cases = [
            ("name", "名字"),
            ("portrait", "头像"),
            ("servant", "从者名条"),
            ("ce", "礼装"),
        ]
        for key, word in cases:
            ref = self._ok_ref()
            ref[key] = None
            prob = BL.support_ref_problem(ref)
            self.assertIn(word, prob, "%s 缺失必须报出（实际：%r）" % (key, prob))

    def test_ce_all_none_is_missing(self):
        ref = self._ok_ref()
        ref["ce"] = [None, None]
        self.assertIn("礼装", BL.support_ref_problem(ref))

    def test_bad_kind_and_row(self):
        ref = self._ok_ref()
        ref["kind"] = "unknown"
        self.assertIn("行类型", BL.support_ref_problem(ref))
        ref = self._ok_ref()
        ref["row"] = 0
        self.assertIn("行号", BL.support_ref_problem(ref))

    def test_empty_ref(self):
        self.assertIn("没有", BL.support_ref_problem(None))
        self.assertIn("没有", BL.support_ref_problem({}))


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


class TestSaveAndScanUnified(unittest.TestCase):
    """真实页面上的保存 → 回读 → 重新识别（唯一判定流程 v3）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="emu_unified_")
        self.img = PD.load_frame(FIXTURE)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _read_json(self):
        with open(os.path.join(self.tmp, BL.SUPPORT_REF_JSON),
                  encoding="utf-8") as f:
            return json.load(f)

    def _write_json(self, d):
        with open(os.path.join(self.tmp, BL.SUPPORT_REF_JSON),
                  "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)

    def test_roundtrip_hits_same_row(self):
        ok, msg = BL.save_support_ref(self.img, label="单测", row=1,
                                      quest_dir=self.tmp)
        self.assertTrue(ok, msg)
        self.assertTrue(BL.load_support_ref(self.tmp))
        ref = BL.get_support_ref()
        self.assertNotIn("mode", ref, "统一流程后不应再有 mode 字段")
        self.assertNotIn("require_ce", ref)
        for k in ("name", "portrait", "servant", "ce"):
            self.assertIsNotNone(ref[k], "%s 模板必须能读回来" % k)
        got = _bare()._scan_support_page(self.img, ref)
        self.assertIsNotNone(got)
        self.assertEqual(got[0], 1)

    def test_json_records_schema_v3_without_switches(self):
        BL.save_support_ref(self.img, row=1, quest_dir=self.tmp)
        d = self._read_json()
        self.assertEqual(d["version"], 3)
        self.assertEqual(d["version"], BL.SUPPORT_REF_VERSION)
        self.assertNotIn("mode", d)
        self.assertNotIn("require_ce", d)
        self.assertNotIn("name_win", d)
        self.assertTrue(d["name_png"])
        self.assertTrue(d["portrait_png"])
        self.assertTrue(d["servant_png"])
        self.assertTrue(any(d["ce_png"]))
        self.assertEqual(d["servant_box"],
                         list(BL.SUP_SERVANT_X) + list(BL.SUP_SERVANT_DY))

    def test_missing_servant_template_rejected(self):
        """缺从者名条 = 不合规参照，载入必须失败并给出具体原因。"""
        BL.save_support_ref(self.img, row=1, quest_dir=self.tmp)
        d = self._read_json()
        d.pop("servant_png", None)
        self._write_json(d)
        BL.clear_support_ref()
        self.assertFalse(BL.load_support_ref(self.tmp))
        err = BL.support_ref_error()
        self.assertIn("从者名条", err)
        self.assertIn("保存参照行", err)
        self.assertIsNone(BL.get_support_ref())

    def test_old_version_ref_rejected(self):
        """version=2 旧参照（含 mode/require_ce）一律拒绝，报出版本不符。"""
        BL.save_support_ref(self.img, row=1, quest_dir=self.tmp)
        d = self._read_json()
        d["version"] = 2
        d["mode"] = "name"
        d["require_ce"] = True
        self._write_json(d)
        BL.clear_support_ref()
        self.assertFalse(BL.load_support_ref(self.tmp))
        err = BL.support_ref_error()
        self.assertIn("version", err)
        self.assertIn("3", err)

    def test_bad_json_rejected_with_reason(self):
        with open(os.path.join(self.tmp, BL.SUPPORT_REF_JSON),
                  "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertFalse(BL.load_support_ref(self.tmp))
        self.assertIn("解析失败", BL.support_ref_error())

    def test_scan_rejects_incompliant_memory_ref(self):
        """内存里塞一份缺从者模板的参照 → 不扫描、不命中、写日志。"""
        BL.save_support_ref(self.img, row=1, quest_dir=self.tmp)
        ref = BL.get_support_ref()
        ref["servant"] = None
        logs = []
        bl = _bare()
        bl.log_cb = lambda m: logs.append(m)
        self.assertIsNone(bl._scan_support_page(self.img, ref))
        self.assertTrue(any("不符合唯一判定流程" in m for m in logs), logs)

    def test_unified_flow_rejects_same_name_other_servant(self):
        """2026-12-29 现场：御主名相同（画面能对上），从者名条不同 → 必须拒。

        构造：存第 2 行（normal 行，礼装槽 x74..256 不与名条 x370..670 重叠）为
        参照；把第 2 行的从者名条换成第 1 行的（异从者）。名字/头像/礼装原封
        不动——名字门与头像门都照样通过，必须被从者名条门拦下。
        """
        BL.save_support_ref(self.img, row=2, quest_dir=self.tmp)
        self.assertTrue(BL.load_support_ref(self.tmp))
        ref = BL.get_support_ref()
        self.assertIsNotNone(ref["servant"])
        bl = _bare()
        bands = bl._row_bands(self.img)
        fix = bl._grid_top_y0(bands)
        y0_row1, y0_row2 = fix[0][0], fix[1][0]
        src = BL._servant_strip_crop(self.img, y0_row1).copy()
        canvas = self.img.copy()
        ya = y0_row2 + BL.SUP_SERVANT_DY[0]
        x1 = BL.SUP_SERVANT_X[0]
        canvas[ya:ya + src.shape[0], x1:x1 + src.shape[1]] = src
        self.assertGreater(
            BL._name_score(BL._name_banner_crop(canvas, y0_row2, fix[1][1],
                                                "normal"), ref["name"])[1],
            BL.SUP_NAME_IOU_TH, "构造后名字应当还是对得上的")
        self.assertLess(
            BL._servant_score(canvas, y0_row2, ref["servant"]),
            BL.SUP_SERVANT_TH, "构造后从者名条应当不像参照")
        got = bl._scan_support_page(canvas, ref)
        self.assertIsNone(got, "同名但不同从者必须 fail-closed，不能误点")

    def test_save_rejects_incomplete_row(self):
        """行被屏幕边缘截断（取不到礼装模板）→ 保存必须拒绝并说明。"""
        mixed = PD.load_frame(os.path.join(
            ROOT, "tests", "fixtures", "support_grand_mixed_live.png"))
        ok, msg = BL.save_support_ref(mixed, row=3, quest_dir=self.tmp)
        self.assertFalse(ok)
        self.assertIn("第 3 行", msg)
        self.assertIn("礼装模板", msg)
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp, BL.SUPPORT_REF_JSON)),
            "被拒绝的参照不应落盘")

    def test_clear_resets_state(self):
        BL.save_support_ref(self.img, row=1, quest_dir=self.tmp)
        BL.clear_support_ref()
        self.assertIsNone(BL.get_support_ref())
        self.assertIsNone(BL._SUPPORT_REF["servant"])
        self.assertIsNone(BL._SUPPORT_REF["kind"])


if __name__ == "__main__":
    unittest.main()

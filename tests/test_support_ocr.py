# -*- coding: utf-8 -*-
"""B2（2026-09-21）：可选 OCR 名字确认的离线单测。

本文件**不依赖任何 OCR 引擎**（本机默认没装）：验证的是"闸门与语义"——
关闭时必须完全不影响匹配、开启时只否决不新增点击、文本归一化正确。
引擎本身的实测结论见 gui/support_ocr.py 的模块 docstring。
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
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import battle_loop as BL      # noqa: E402
import support_ocr as SO      # noqa: E402
from phase_detect import load_frame  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")
REF_FRAME = os.path.join(FIXTURES, "support_ref_live.png")
OTHER_FRAME = os.path.join(FIXTURES, "support_live2.png")


def make_loop():
    bl = BL.BattleLoop.__new__(BL.BattleLoop)
    bl.support_cfg = {}
    bl.km = {"loop": {}}
    bl.live = False
    bl.outdir = os.path.join(ROOT, "runner", "out", "_tmp_test")
    bl._log = lambda m: None
    return bl


class TestNormalize(unittest.TestCase):
    def test_strips_decorations_and_spaces(self):
        self.assertEqual(SO.normalize(" 水 银 "), "水银")
        self.assertEqual(SO.normalize("咕哒子酱♥"), "咕哒子酱")
        self.assertEqual(SO.normalize("阿撒托丝！"), "阿撒托丝")
        self.assertEqual(SO.normalize("A B-C"), "abc")
        self.assertEqual(SO.normalize(None), "")
        self.assertEqual(SO.normalize("   "), "")

    def test_fullwidth_folds_to_halfwidth(self):
        self.assertEqual(SO.normalize("ＡＢＣ"), "abc")


class TestGateSemantics(unittest.TestCase):
    """关闭时零影响；开启时只否决。"""

    def test_disabled_by_default(self):
        # 仓库 keymap 未设 support_ocr → 默认关闭
        self.assertFalse(SO.enabled())

    def test_confirm_returns_none_when_disabled(self):
        img = load_frame(REF_FRAME)
        self.assertIsNone(SO.confirm(img, img))

    def test_confirm_none_when_no_engine(self):
        """即使开关打开，本机无引擎也必须返回 None（不否决、不新增点击）。"""
        saved = SO._KM[0]
        SO._KM[0] = {"loop": {"support_ocr": "on"}}
        try:
            if SO.engine_status()[0]:
                self.skipTest("本机存在 OCR 引擎，跳过'无引擎'分支")
            img = load_frame(REF_FRAME)
            self.assertIsNone(SO.confirm(img, img))
        finally:
            SO._KM[0] = saved

    def test_scan_unaffected_when_ocr_off(self):
        """默认关闭：同一参照帧自扫仍命中第 1 行（与 v4 图像判据完全一致）。"""
        img = load_frame(REF_FRAME)
        self.assertTrue(BL.save_support_ref(img)[0])
        hit = make_loop()._scan_support_page(img, BL.get_support_ref())
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], 1)

    def test_scan_vetoed_when_ocr_reports_mismatch(self):
        """开启 OCR 且两侧文本不同 → 该行被否决（不点击）。

        用打桩替掉 support_ocr.confirm（battle_loop 调的是模块属性，可在调用点
        被替换），从而不依赖真实引擎。
        """
        img = load_frame(REF_FRAME)
        self.assertTrue(BL.save_support_ref(img)[0])
        saved = SO.confirm
        SO.confirm = lambda a, b: False
        try:
            self.assertIsNone(make_loop()._scan_support_page(
                img, BL.get_support_ref()))
        finally:
            SO.confirm = saved

    def test_scan_accepted_when_ocr_confirms(self):
        """开启 OCR 且文本一致 → 照常命中第 1 行（OCR 不会新增点击，只放行）。"""
        img = load_frame(REF_FRAME)
        self.assertTrue(BL.save_support_ref(img)[0])
        saved = SO.confirm
        SO.confirm = lambda a, b: True
        try:
            hit = make_loop()._scan_support_page(img, BL.get_support_ref())
            self.assertIsNotNone(hit)
            self.assertEqual(hit[0], 1)
        finally:
            SO.confirm = saved

    def test_ocr_failure_never_breaks_scan(self):
        """OCR 抛异常 → 容错包装返回 None，扫描照常命中（可选增强不得影响主流程）。"""
        img = load_frame(REF_FRAME)
        self.assertTrue(BL.save_support_ref(img)[0])

        def boom(a, b):
            raise RuntimeError("engine exploded")
        saved = SO.confirm
        SO.confirm = boom
        try:
            hit = make_loop()._scan_support_page(img, BL.get_support_ref())
            self.assertIsNotNone(hit)
            self.assertEqual(hit[0], 1)
        finally:
            SO.confirm = saved

    def test_confirm_semantics_with_stubbed_reader(self):
        """confirm() 的三种返回：任一侧读不出→None；都读出且不同→False。"""
        saved_km, saved_read = SO._KM[0], SO.read_name
        SO._KM[0] = {"loop": {"support_ocr": "on"}}
        try:
            SO.read_name = lambda img: None
            self.assertIsNone(SO.confirm(object(), object()))
            SO.read_name = lambda img: "水银"
            self.assertTrue(SO.confirm(object(), object()) is True)
            seq = iter(["水银", "绾红绫"])
            SO.read_name = lambda img: next(seq)
            self.assertFalse(SO.confirm(object(), object()))
            seq2 = iter(["水银", " 水 银♥"])
            SO.read_name = lambda img: next(seq2)
            self.assertTrue(SO.confirm(object(), object()) is True)
            SO.read_name = lambda img: "多行\n文本"
            self.assertIsNone(SO.confirm(object(), object()))
        finally:
            SO._KM[0], SO.read_name = saved_km, saved_read


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    unittest.main()

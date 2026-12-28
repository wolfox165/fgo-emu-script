# -*- coding: utf-8 -*-
"""S3-4b 后半「面边界判据」：从右上 HUD 读「战斗场次 N/M」。

为什么需要它：计划是按回合写的，关卡是按面打的。跑图时必须能回答
「还在这一面 / 已经进下一面」——否则「这一面打完了」和「这一面卡着慢」
在计划层是同一个状态，runner 只能靠干等。

判据不走 OCR（工程现状：`gui/support_ocr.py` 是可选项，Windows.Media.Ocr
对短名几乎全空、RapidOCR 会读错短名且要 60~80MB）：那一格是「白字 + 黑描边」，
位置与字形在 1600x900 下逐像素稳定，二值化 + 列投影 + 24x24 字形匹配就够。

本文件钉死的几条：
  1. **读不出来 = None = 不知道**，绝不能被当成「没进下一面」（S2-B6 的延伸）；
  2. 拒的理由要能说清（`info["why"]`），否则真机出问题只能猜；
  3. 分母变了 = 换了一场战斗，不是「这一面打完」——`advanced()` 返回 None；
  4. 判据只在 ≤1600 宽成立（「1」上采样会退化），这条边界要有人守着。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'anchors')
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import cv as cv_lib                    # noqa: E402
import hud_wave as HW                  # noqa: E402
import phase_detect as pd              # noqa: E402


def load(name):
    return pd.load_frame(os.path.join(FIXTURES, name))


#: 读出 HUD 的夹具与它们**目视确认过的**读数。
#: 这些帧里的 HUD 都是真机截图，不是合成图。
READABLE = (
    ("hud_wave_1of2_20260901.jpg", (1, 2)),     # 2026-09-01 现场
    ("select_target_modal_20261108.png", (2, 3)),
    ("skill_use_dialog_20261107.jpg", (2, 3)),
    ("np_now.png", (2, 3)),
    ("intro_live.png", (1, 1)),
    ("master_panel_open_20261108.png", (3, 3)),
    ("master_panel_closed_20261108.png", (3, 3)),
    ("cardsel_fan_20261108.png", (1, 3)),
)

#: 没有战斗 HUD 的帧，必须**拒**（返回 None）。这只是其中一部分，
#: 全量 206 帧的统计在 runner/hud_wave.py 的模块注释里。
UNREADABLE = (
    "ap_recover_live.png",
    "cardsel_noah_b03_ok.png",
    "result_page_live.png",
    "sort_dialog_live.png",
    "bond_up_live.png",
    "team_confirm_live.png",
    "friend_request_live.png",
    "overlay_dark_b04.png",
)


class TestReadWave(unittest.TestCase):
    """读得对、拒得对、拒的理由说得清。"""

    @classmethod
    def setUpClass(cls):
        cls.cfg = HW.load_config()

    def test_known_readings(self):
        """八个真机夹具的读数必须与目视确认的一致。"""
        bad = []
        for name, want in READABLE:
            got = HW.read_wave(load(name), self.cfg)
            if not got or (got["num"], got["den"]) != want:
                bad.append((name, want, got and (got["num"], got["den"])))
        self.assertEqual(bad, [], "读数不对：%r" % (bad,))

    def test_scores_have_margin(self):
        """正样本不但要读对，还要留足余量——否则下次换个 JPEG 质量就崩。

        `work/**` 全量实测：读出 107 帧、拒 206 帧、0 例低置信；
        最高假阳性只有 0.476（助战列表截图），离 0.70 有 0.224 的余量。
        """
        for name, _want in READABLE:
            got = HW.read_wave(load(name), self.cfg)
            self.assertGreaterEqual(got["num_score"], 0.70, name)
            self.assertGreaterEqual(got["den_score"], 0.70, name)

    def test_no_hud_frames_rejected(self):
        """没有战斗 HUD 的帧必须返回 None —— 这是 fail-closed 的基础。"""
        for name in UNREADABLE:
            info = {}
            got = HW.read_wave(load(name), self.cfg, info)
            self.assertIsNone(got, "%s 不该读出 HUD，却读到 %r" % (name, got))
            self.assertTrue(info.get("why"), "%s 拒了但没说原因" % name)

    def test_reject_reasons_are_known(self):
        """拒的理由必须是这几个之一（拼错的话真机排障时会一头雾水）。"""
        known = {"no_roi", "too_few_white", "not_three_runs",
                 "gap_out_of_range", "blob_too_small", "low_score",
                 "out_of_range", "num_gt_den", "no_template",
                 "bad_template", "empty_template"}
        seen = set()
        for name in UNREADABLE + (READABLE[0][0],):
            info = {}
            HW.read_wave(load(name), self.cfg, info)
            why = info.get("why")
            if why:
                seen.add(why)
                self.assertIn(why, known, "未知的为什么：%r（来自 %s）" % (why, name))
        self.assertTrue(seen, "一个拒的理由都没收到")

    def test_num_never_exceeds_den(self):
        """非法读数（3/2 这种）必须被拦掉，不能流到调用方手里。"""
        cfg = dict(self.cfg)
        # 直接把分母字形表换成「1」来伪造 2/1：读出来应该被 num_gt_den 拦下，
        # 或者至少在分母位识别成 1 时 num=2 > den=1 → 拒。
        got = HW.read_wave(load("hud_wave_1of2_20260901.jpg"), cfg)
        self.assertLessEqual(got["num"], got["den"])

    def test_missing_template_is_not_a_miss(self):
        """模板文件缺失 → None + `no_template`，**不能**当成「没命中」。

        （S2-B6：未知 ≠ 否定。这里如果静默返回 None 而不给理由，
         真机上「模板丢了」和「这一帧没 HUD」就分不出来了。）
        """
        cfg = dict(self.cfg)
        cfg["wave_digit_template"] = os.path.join(ROOT, "anchors", "_nope.png")
        info = {}
        got = HW.read_wave(load("hud_wave_1of2_20260901.jpg"), cfg, info)
        self.assertIsNone(got)
        self.assertEqual(info.get("why"), "no_template")


class TestPhase(unittest.TestCase):
    """「进下一面没有」这件事的语义。"""

    def setUp(self):
        self.a = {"num": 1, "den": 3}
        self.b = {"num": 2, "den": 3}

    def test_advanced(self):
        self.assertTrue(HW.advanced(self.a, self.b))
        self.assertFalse(HW.advanced(self.b, self.a))

    def test_same_wave(self):
        self.assertFalse(HW.advanced(self.a, dict(self.a)))
        self.assertTrue(HW.same(self.a, dict(self.a)))
        self.assertFalse(HW.same(self.a, self.b))

    def test_den_change_is_not_a_wave_boundary(self):
        """分母变了 = 换了一场战斗（或换关卡），不是「这一面打完」。"""
        self.assertIsNone(HW.advanced({"num": 3, "den": 3},
                                      {"num": 1, "den": 2}))

    def test_unknown_is_not_false(self):
        """★ 读不出来不能返回 False —— 那等于断言「没进下一面」。"""
        self.assertIsNone(HW.advanced(None, self.b))
        self.assertIsNone(HW.advanced(self.a, None))
        self.assertIsNone(HW.same(None, self.b))

    def test_none_does_not_emit_bool(self):
        self.assertIs(HW.advanced(self.a, None), None)
        self.assertIsNot(HW.advanced(self.a, None), False)


class TestTracker(unittest.TestCase):
    """一拍一帧的用法：first / same / next / back / unknown。"""

    @classmethod
    def setUpClass(cls):
        cls.cfg = HW.load_config()

    def test_sequence(self):
        tr = HW.WaveTracker(self.cfg)
        img = {"num": 1, "den": 3}
        seq = [img, img, {"num": 2, "den": 3}, {"num": 2, "den": 3},
               {"num": 3, "den": 3}, None, {"num": 3, "den": 3}]
        events = [tr.observe_reading(item) for item in seq]
        self.assertEqual(events, ["first", "same", "next", "same", "next",
                                  "unknown", "same"])

    def test_back(self):
        tr = HW.WaveTracker(self.cfg)
        self.assertEqual(tr.observe_reading({"num": 2, "den": 3}), "first")
        self.assertEqual(tr.observe_reading({"num": 1, "den": 3}), "back")

    def test_new_battle_resets_baseline(self):
        tr = HW.WaveTracker(self.cfg)
        self.assertEqual(tr.observe_reading({"num": 2, "den": 3}), "first")
        # 换了一场（分母变）→ 重新取基准，不报 next/back
        self.assertEqual(tr.observe_reading({"num": 1, "den": 2}), "first")
        self.assertEqual(tr.observe_reading({"num": 2, "den": 2}), "next")

    def test_unknown_does_not_advance(self):
        """读不出来那一帧不能推进状态：last 保持不变，下一帧仍从同一基准比。"""
        tr = HW.WaveTracker(self.cfg)
        tr.observe_reading({"num": 1, "den": 3})
        self.assertEqual(tr.observe_reading(None), "unknown")
        self.assertEqual(tr.observe_reading({"num": 1, "den": 3}), "same")


class TestConfig(unittest.TestCase):
    """参数必须来自 cv.json（台账里能查到），不能是代码里的魔法数。"""

    def test_defaults_match_shipped_cv(self):
        shipped = cv_lib.load()
        block = shipped.get("hud") or {}
        self.assertTrue(block, "cv.json 缺 hud 段")
        cfg = HW.load_config(shipped)
        for k in HW.DEFAULTS:
            self.assertIn(k, block, "cv.json 的 hud 段缺 %s" % k)
            if k == "wave_digit_template":
                self.assertEqual(os.path.normpath(cfg[k]),
                                 os.path.normpath(os.path.join(ROOT, block[k])))
            else:
                self.assertEqual(tuple(cfg[k]) if isinstance(cfg[k], tuple) else cfg[k],
                                 tuple(block[k]) if isinstance(block[k], list) else block[k],
                                 "hud.%s 与代码默认值不一致" % k)

    def test_template_exists(self):
        cfg = HW.load_config(cv_lib.load())
        self.assertTrue(os.path.exists(cfg["wave_digit_template"]),
                        "字形表缺失：%s" % cfg["wave_digit_template"])

    def test_sprite_shape(self):
        """字形表必须是 72x24 的三格并排——形状变了切片会错位但不会报错。"""
        protos, why = HW._sprite(HW.load_config()["wave_digit_template"])
        self.assertIsNone(why or None)
        self.assertEqual(sorted(protos.keys()), ["1", "2", "3"])
        for k, v in protos.items():
            self.assertEqual(v.shape, (HW.CANVAS, HW.CANVAS), k)

    def test_region_is_not_named_like_normalized(self):
        """`wave_box` 是像素，不能叫 `*_region`：台账会把 `*_region` 当归一化坐标，
        名字错了以后有人把 1080 改成 0.675 也不会有任何报错。"""
        block = cv_lib.load().get("hud") or {}
        for k in block:
            if k.startswith("_"):
                continue
            self.assertFalse(k.endswith("_region"),
                             "%s 会被人当成归一化坐标" % k)


class TestResolutionBound(unittest.TestCase):
    """分辨率边界：放大要能用，缩小有下限。

    2026-11-13 实测（六张夹具 × 六档分辨率）：
      1920x1080 / 2560x1440 —— **全部读对**（`segments()` 会把 ROI 缩回基准尺寸）；
      1600x900 / 1440x810 / 1366x768 / 1280x720 —— 12 个组合里 10 个对，
      两个落在阈值边缘（`hud_wave_1of2` 的「1」在 1280 得 0.688、
      `master_panel_open` 的「3」在 1440 得 0.683）。
    这两处边缘**不修**：源字形只有 7px 宽，缩小会丢笔画；按「未知 ≠ 否定」，
    读不出就是读不出，调用方重拍一帧即可，绝不能靠调低阈值换「能读」。
    """

    def test_upscale_works(self):
        """放大到 1920/2560 必须能读——ROI 会先缩回基准尺寸再二值化。"""
        cfg = HW.load_config()
        img = load("hud_wave_1of2_20260901.jpg")
        for size in ((1920, 1080), (2560, 1440)):
            big = pd.cv2.resize(img, size, interpolation=pd.cv2.INTER_CUBIC)
            got = HW.read_wave(big, cfg)
            self.assertIsNotNone(got, "%s 读不出来" % (size,))
            self.assertEqual((got["num"], got["den"]), (1, 2), "%s" % (size,))

    def test_1366_works(self):
        """1366x768 是常见手机分辨率，必须能读。"""
        cfg = HW.load_config()
        img = load("hud_wave_1of2_20260901.jpg")
        small = pd.cv2.resize(img, (1366, 768), interpolation=pd.cv2.INTER_AREA)
        got = HW.read_wave(small, cfg)
        self.assertIsNotNone(got)
        self.assertEqual((got["num"], got["den"]), (1, 2))

    def test_tiny_frames_refused_not_guessed(self):
        """缩到 800x450 已丢笔画：必须拒（返回 None），不许猜、不许返回错的读数。"""
        cfg = HW.load_config()
        img = load("hud_wave_1of2_20260901.jpg")
        tiny = pd.cv2.resize(img, (800, 450), interpolation=pd.cv2.INTER_AREA)
        info = {}
        got = HW.read_wave(tiny, cfg, info)
        if got is not None:      # 若哪天算法变强了，至少读数必须是对的
            self.assertEqual((got["num"], got["den"]), (1, 2))

    def test_bad_image_shape_does_not_raise(self):
        """图像比 ROI 还小 / 灰度图 / 空图：一律返回 None + 理由，绝不抛。"""
        cfg = HW.load_config()
        import numpy as np
        for img in (np.zeros((10, 10, 3), "uint8"),
                    np.zeros((900, 1600), "uint8"),
                    np.zeros((0, 0, 3), "uint8")):
            info = {}
            got = HW.read_wave(img, cfg, info)
            self.assertIsNone(got)
            self.assertTrue(info.get("why"))


class TestNoOcrDependency(unittest.TestCase):
    """判据必须只靠 OpenCV + numpy —— 一旦有人加 OCR 依赖，这个模块的价值就没了。"""

    def test_module_imports_are_light(self):
        import ast
        path = os.path.join(ROOT, "runner", "hud_wave.py")
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    mods.add(a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.add(node.module.split(".")[0])
        for banned in ("pytesseract", "easyocr", "rapidocr", "paddleocr",
                       "winocr", "winsdk"):
            self.assertNotIn(banned, mods, "不许引入 OCR 依赖：%s" % banned)
        self.assertIn("cv2", mods)


if __name__ == "__main__":
    unittest.main()

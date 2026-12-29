# -*- coding: utf-8 -*-
"""助战列表滚动 + 行网格补顶行（2026-11-15，用户 m01217 现场报障；v7 一次一行）。

用户原话（2026-11-15）：
  「助战这里可能有个小问题，每次下拉的最佳距离最好是正好两个名字栏的宽度，
    这样不会导致某个助战栏有一半被遮挡导致无法判断。现在可能下拉长度超过了
    两个名字栏的宽度，我看着上次的助战被划过去了没有选中」

本文件钉三件事（全部来自 B 级真机实测，证据在 keymap 的 `_support_v5_note`）：
  1. **下滑距离**：v7（2026-12-29）起拖动量 ≈ 1×ROW_GAP（247px，外推值），
     时长走 keymap（默认 3000ms）。一次一行：无论窗口露出 2 栏还是 3 栏，
     相邻两帧至少重叠 1 整行，不会整行跳过。
     实测同一页面连滑 8 步、用"上一帧每行名字条在下一帧找对应"统计重叠行数：
     旧 330px/300ms 每步重叠 **0 行**（一次跨两行以上，中间行整段跳过）；
     500px/3000ms 前 6 步重叠 **1 行**（正好跨两行、每页留一行搭桥）。
  2. **顶行被扫描起点截断**：`_row_bands` 从 `SUP_SCAN_TOP`(220) 起扫，
     滑落点不是行距整数倍时顶行只露出下半截，行带被截成 `(220, y1)`，
     名字窗于是裁到行**中段**（`_text_mask` 几乎无墨迹）→ 分数暴跌。
     用"下一行 y0 − ROW_GAP"反推真实 y0 后恢复（实测 0.431→0.967 等）。
  3. **补 y0 只用于裁剪/打分/点击位**：`_row_bands` 的返回值不变，
     否则 `_is_support_screen` 等形状判据会被改（43 个 fixture 帧里 19 帧会变，
     `quest_panel_live.png` 甚至从 `[]` 变成 `[(157,297)]`）。
"""
# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures')
import io
import json
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
TMP = os.path.join(ROOT, "tests", "_tmp", "support_scroll")
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))
import battle_loop as BL  # noqa: E402
import phase_detect as pd  # noqa: E402

#: 顶行未被截断的帧（行 1 y0=245，整行可见）
FRAME_TOP_OK = os.path.join(FIXTURES, "support_ref_live.png")
#: 顶行被截断的帧（行带 y0 恰好 = SUP_SCAN_TOP，真实 y0 由网格反推）
FRAME_TRUNC = os.path.join(FIXTURES, "support_live2.png")
FRAME_TRUNC2 = os.path.join(FIXTURES, "support_refresh_live.png")
#: grand / normal 混排帧（行 1 冠位、行 2/3 普通）
FRAME_MIXED = os.path.join(FIXTURES, "support_grand_mixed_live.png")


class FakeAdb:
    """只记账的假 adb（swipe 要能拿到 ms，真 Adb 的签名是 (x1,y1,x2,y2,ms=200)）。"""

    def __init__(self):
        self.taps = []
        self.swipes = []

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))

    def keyevent(self, code):
        pass

    def swipe(self, x1, y1, x2, y2, ms=200):
        self.swipes.append((int(x1), int(y1), int(x2), int(y2), int(ms)))


def make_loop(live=True, km=None):
    bl = BL.BattleLoop.__new__(BL.BattleLoop)
    bl.live = live
    bl.adb = FakeAdb()
    bl.km = BL.load_keymap() if km is None else km
    bl.support_cfg = {}
    bl.outdir = TMP
    os.makedirs(TMP, exist_ok=True)
    bl.logs = []
    bl.log_cb = bl.logs.append
    bl.summary = ""
    bl.stop_event = None
    bl._sleep = lambda s: None
    bl._snap = lambda name: None
    return bl


class TestScrollKeymap(unittest.TestCase):
    """keymap 里的滚动参数（v7 起一次一行）。"""

    def setUp(self):
        self.km = BL.load_keymap()
        self.lp = self.km["loop"]

    def test_drag_is_one_row(self):
        """v7：每步只跨一行（拖动量 ≈ ROW_GAP，不再跨两行）。

        v6 的 495px 在 3000ms 下实测位移恰为两行（+3~8px 正偏差已由 495/500
        的差值吸收）；v7 改成一次一行，按同一条实测曲线（拖动≈位移，恒有
        +3~5px 正偏差）外推取 247px（D 级），所以不等于 ROW_GAP(250) 也不等于
        2×ROW_GAP(500)。一次一行后，哪怕可见窗口只有 2 栏，相邻两帧也重叠
        至少 1 整行——这正是用户 2026-12-29「窗口不是正好三栏时会漏」的修法。
        """
        self.assertEqual(BL.SUP_SCROLL_LEAD_PX, 247)
        self.assertNotEqual(BL.SUP_SCROLL_LEAD_PX, 2 * BL.ROW_GAP)
        self.assertAlmostEqual(BL.SUP_SCROLL_LEAD_PX, BL.ROW_GAP, delta=10,
                               msg="一次一行的拖动量必须贴近一个 ROW_GAP")
        for key in ("support_scroll_down", "support_scroll_up"):
            pts = self.lp[key]
            self.assertEqual(len(pts), 4, "%s 必须是 [x1,y1,x2,y2]" % key)
            self.assertEqual(abs(int(pts[3]) - int(pts[1])),
                             BL.SUP_SCROLL_LEAD_PX,
                             "%s 的纵向拖动量必须是 SUP_SCROLL_LEAD_PX(%d)"
                             % (key, BL.SUP_SCROLL_LEAD_PX))

    def test_up_is_down_reversed(self):
        d, u = self.lp["support_scroll_down"], self.lp["support_scroll_up"]
        self.assertEqual((d[0], d[1], d[2], d[3]), (u[2], u[3], u[0], u[1]),
                         "上滑必须是下滑的逆操作（否则回不到顶部，会漏扫）")

    def test_scroll_ms_is_configurable_and_long_enough(self):
        ms = int(self.lp["support_scroll_ms"])
        self.assertEqual(ms, 3000)
        # 实测 2000/2400 都不连续（多数步重叠 0 行），只有 3000 稳定；v7 沿用
        self.assertGreaterEqual(ms, 3000)

    def test_max_scrolls_covers_the_same_list_with_one_row_steps(self):
        """一次一行后单轮上限要翻倍（40→80），保持与 v6 两行/40 次同等覆盖。"""
        self.assertEqual(BL.SUP_MAX_SCROLLS, 80)
        self.assertEqual(self.lp.get("support_max_scrolls"), 80)

    def test_scan_top_is_220(self):
        """起扫点不许下移（下移到 100 会把地图面板判成助战列表）。"""
        self.assertEqual(BL.SUP_SCAN_TOP, 220)
        self.assertEqual(BL.ROW_GAP, 250)


class TestDragSupportRail(unittest.TestCase):
    """`_drag_support_rail` 必须按 keymap 拖动 + 用 support_scroll_ms 作时长。"""

    def test_down_swipes_with_keymap_points_and_ms(self):
        bl = make_loop()
        bl._drag_support_rail(down=True)
        self.assertEqual(len(bl.adb.swipes), 1)
        x1, y1, x2, y2, ms = bl.adb.swipes[0]
        self.assertEqual([x1, y1, x2, y2], list(bl.km["loop"]["support_scroll_down"]))
        self.assertEqual(ms, 3000)
        self.assertTrue(any("下滑一行" in m for m in bl.logs), bl.logs)

    def test_up_swipes_with_keymap_points_and_ms(self):
        bl = make_loop()
        bl._drag_support_rail(down=False)
        x1, y1, x2, y2, ms = bl.adb.swipes[0]
        self.assertEqual([x1, y1, x2, y2], list(bl.km["loop"]["support_scroll_up"]))
        self.assertEqual(ms, 3000)
        self.assertTrue(any("上滑一行" in m for m in bl.logs), bl.logs)

    def test_default_points_are_one_row(self):
        """keymap 缺滚动坐标时的兜底点也必须是一次一行（up 是 down 的逆操作）。"""
        km = BL.load_keymap()
        km["loop"].pop("support_scroll_down", None)
        km["loop"].pop("support_scroll_up", None)
        bl = make_loop(km=km)
        bl._drag_support_rail(down=True)
        bl._drag_support_rail(down=False)
        self.assertEqual(bl.adb.swipes[0][:4], (1100, 780, 1100, 533))
        self.assertEqual(bl.adb.swipes[1][:4], (1100, 533, 1100, 780))

    def test_scroll_ms_override_is_honoured(self):
        km = BL.load_keymap()
        km["loop"]["support_scroll_ms"] = 1800
        bl = make_loop(km=km)
        bl._drag_support_rail(down=True)
        self.assertEqual(bl.adb.swipes[0][4], 1800)

    def test_broken_scroll_ms_falls_back_to_3000(self):
        """keymap 被手改成字符串/None 时不许崩，退回默认 3000。"""
        for bad in ("fast", None, "", []):
            km = BL.load_keymap()
            km["loop"]["support_scroll_ms"] = bad
            bl = make_loop(km=km)
            bl._drag_support_rail(down=True)
            self.assertEqual(bl.adb.swipes[0][4], 3000, "bad=%r" % (bad,))

    def test_dry_run_does_not_swipe(self):
        bl = make_loop(live=False)
        bl._drag_support_rail(down=True)
        self.assertEqual(bl.adb.swipes, [])
        self.assertTrue(any("[DRY]" in m for m in bl.logs), bl.logs)


class TestGridTopY0(unittest.TestCase):
    """`_grid_top_y0`：只在"首带起点=扫描起点且下面还有行"时补，其余原样。"""

    def setUp(self):
        self.bl = make_loop(live=False)

    def test_no_shift_when_top_row_is_fully_visible(self):
        bands = [(245, 468), (495, 718), (745, 887)]
        self.assertEqual(self.bl._grid_top_y0(bands), bands)

    def test_shift_top_row_by_one_row_gap(self):
        bands = [(220, 396), (423, 646), (673, 887)]
        got = self.bl._grid_top_y0(bands)
        # 行距是恒定的：真实首行 y0 = 下一行 y0 − ROW_GAP = 423 − 250 = 173
        self.assertEqual(got[0], (173, 396))
        self.assertEqual(got[0][0], bands[1][0] - BL.ROW_GAP)
        # 其余行一律不动
        self.assertEqual(got[1:], bands[1:])

    def test_single_band_is_never_shifted(self):
        """只有一行时无从反推（没有下一行），必须保持原值。"""
        self.assertEqual(self.bl._grid_top_y0([(220, 396)]), [(220, 396)])

    def test_empty_bands(self):
        self.assertEqual(self.bl._grid_top_y0([]), [])

    def test_shift_would_make_a_silly_height_then_refuse(self):
        """fail-closed：补出来的行高不像一整行就不认（宁可不补，不瞎补）。

        bands=[(220,700),(750,900)]：下一行 y0−250=500，补出来的首行高
        700−500=200（够一整行）→ 认；但 bands=[(220,900)] 只有一行 → 不认。
        这里构造一个"补出来高度过大"的场景：(220,700) 配下一行 (400,600)
        时 guess=150、h=550 > ROW_GAP+10 → 必须拒绝。
        """
        bands = [(220, 700), (400, 600)]
        self.assertEqual(self.bl._grid_top_y0(bands), bands)

    def test_helper_is_pure(self):
        bands = [(220, 396), (423, 646)]
        before = list(bands)
        self.bl._grid_top_y0(bands)
        self.assertEqual(bands, before, "不得原地改调用方的行带")


class TestGridTopOnRealFrames(unittest.TestCase):
    """真实帧上：补 y0 让被截断的顶行名字窗回到名字条本身。"""

    def setUp(self):
        self.bl = make_loop(live=False)

    def test_truncated_frames_are_detected(self):
        for path in (FRAME_TRUNC, FRAME_TRUNC2):
            img = pd.load_frame(path)
            bands = self.bl._row_bands(img)
            fix = self.bl._grid_top_y0(bands)
            self.assertEqual(bands[0][0], BL.SUP_SCAN_TOP, path)
            self.assertLess(fix[0][0], bands[0][0], path)

    def test_full_top_frame_is_untouched(self):
        for path in (FRAME_TOP_OK, FRAME_MIXED):
            img = pd.load_frame(path)
            bands = self.bl._row_bands(img)
            self.assertEqual(self.bl._grid_top_y0(bands), bands, path)

    def test_shift_only_applies_to_the_first_row(self):
        img = pd.load_frame(FRAME_TRUNC)
        bands = self.bl._row_bands(img)
        fix = self.bl._grid_top_y0(bands)
        self.assertEqual([b[0] for b in fix[1:]], [b[0] for b in bands[1:]])

    def test_name_crop_gets_more_ink_after_shift(self):
        """补 y0 后名字窗里的"墨迹"（`_text_mask` 命中率）必须变多。

        机制：被截断时 `_name_banner_crop` 拿 220+12..220+52 去裁，窗口整体
        落在行**中段**——名字条只被切到一部分，剩下是纯色背景/分隔线，
        `_text_mask` 命中率低；补回真实 y0 后名字条才完整落进窗口。

        注意幅度：窗口高 40px 而行距 250px，只错开 20~47px 时窗口仍有一半
        压在名字条上，所以墨迹是"变多"而不是"从零变满"。真正会被拖垮的是
        `_name_score` 的 CC（掩码对不齐），这里只钉住方向性证据 + 形状不变。
        """
        for path in (FRAME_TRUNC, FRAME_TRUNC2):
            img = pd.load_frame(path)
            bands = self.bl._row_bands(img)
            fix = self.bl._grid_top_y0(bands)
            kind = BL._row_kind(img, bands[0][0], bands[0][1])
            crop_band = BL._name_banner_crop(img, bands[0][0], bands[0][1], kind)
            crop_fix = BL._name_banner_crop(img, fix[0][0], fix[0][1], kind)
            # 窗口形状不能变（否则 `_name_score` 的逐像素比较会退化）
            self.assertEqual(crop_band.shape, crop_fix.shape, path)
            # 内容必须真的换了（不是把同一块又裁一遍）
            self.assertFalse(np.array_equal(crop_band, crop_fix), path)
            ink_band = float(BL._text_mask(crop_band).mean())
            ink_fix = float(BL._text_mask(crop_fix).mean())
            self.assertGreater(
                ink_fix, ink_band,
                "%s：补 y0 后墨迹没变多（band=%.3f fix=%.3f）"
                % (os.path.basename(path), ink_band, ink_fix))

    def test_scan_support_page_returns_corrected_y0(self):
        """端到端：扫描同一帧必须命中，且返回的 y0 是**修正后**的真实行首。

        返回的 y0 会直接用于点击（`y0 + TAP_DY`），如果还留着被截断的 220，
        点击点会偏 12~20px，正好落在两行交界附近。
        """
        for path in (FRAME_TRUNC, FRAME_TRUNC2):
            img = pd.load_frame(path)
            ref = BL.make_support_ref(img, row=1) if hasattr(
                BL, "make_support_ref") else None
            ok, msg = BL.save_support_ref(img, row=1)
            self.assertTrue(ok, msg)
            ref = BL.get_support_ref()
            bl = make_loop(live=False)
            hit = bl._scan_support_page(img, ref)
            self.assertIsNotNone(hit, "%s 自己该命中自己" % path)
            bands = bl._row_bands(img)
            self.assertLess(hit[1], bands[0][0],
                            "返回的 y0 必须是修正后的真实行首（%s）" % path)
            self.assertEqual(hit[1], bl._grid_top_y0(bands)[0][0])


class TestSaveRefUsesSameGrid(unittest.TestCase):
    """保存参照与扫描必须共用同一口径，否则存下来的模板永远匹配不上。"""

    def test_saved_name_crop_is_the_real_name_strip(self):
        """被截断的帧：保存参照时也要先补 y0，存下来的才是名字条本体。"""
        img = pd.load_frame(FRAME_TRUNC)
        bands = BL.BattleLoop._row_bands(make_loop(live=False), img)
        fix = BL.BattleLoop._grid_top_y0(make_loop(live=False), bands)
        ok, msg = BL.save_support_ref(img, row=1)
        self.assertTrue(ok, msg)
        ref = BL.get_support_ref()
        kind = ref.get("kind")
        self.assertIsNotNone(kind)
        want = BL._name_banner_crop(img, fix[0][0], fix[0][1], kind)
        got = ref.get("name")
        self.assertIsNotNone(got)
        self.assertEqual(got.shape, want.shape)
        # 内容必须逐像素相同（同一窗口、同一帧、无压缩损失：都是 PNG 内嵌）
        self.assertGreater(_same_ratio(got, want), 0.98)


def _same_ratio(a, b):
    if a.shape != b.shape:
        return 0.0
    return float((a == b).all(axis=2).mean())


class TestScanLogsTheShift(unittest.TestCase):
    """日志必须写明"顶行被截断、按行距反推"，否则用户报障时无从判断。"""

    def test_shift_is_logged(self):
        img = pd.load_frame(FRAME_TRUNC)
        ok, _msg = BL.save_support_ref(img, row=1)
        self.assertTrue(ok)
        bl = make_loop(live=False)
        hit = bl._scan_support_page(img, BL.get_support_ref())
        self.assertIsNotNone(hit)
        self.assertTrue(any("顶行行带被截断" in m for m in bl.logs), bl.logs)

    def test_no_shift_log_on_a_full_frame(self):
        img = pd.load_frame(FRAME_TOP_OK)
        ok, _msg = BL.save_support_ref(img, row=1)
        self.assertTrue(ok)
        bl = make_loop(live=False)
        bl._scan_support_page(img, BL.get_support_ref())
        self.assertFalse(any("顶行行带被截断" in m for m in bl.logs), bl.logs)


if __name__ == "__main__":
    unittest.main()


class TestCeSlotFirstPassClamp(unittest.TestCase):
    """底部行的礼装槽被屏幕下缘截断（2026-11-15 现场实测发现的真 bug）。

    现象：保存"第 3 行"当参照时，grand 三段槽在 y0=745 的绝对 y 是
    789..847 / 851..907 / 911..965，而屏幕只有 900 高 ⇒ 槽2 从 56 行截成 49 行、
    槽3 直接出界。拿这种**残缺模板**去比对同一张礼装（位置正常的行），实测
    0.772 < 门限 0.85 ⇒ 之后永远命中不了。
    修法：被屏幕边缘截断的槽一律不采集（None），扫描侧 `want is None` 本就弃权。
    """

    FRAME = "support_ref_live.png"          # 900 高，行带 [(245,468),(495,718),(745,887)]

    def setUp(self):
        self.img = pd.load_frame(os.path.join(FIXTURES, self.FRAME))
        self.bl = make_loop()

    def test_bottom_row_does_not_record_clipped_ce(self):
        bands = self.bl._row_bands(self.img)
        fix = self.bl._grid_top_y0(bands)
        ok, msg = BL.save_support_ref(self.img, row=len(fix))
        self.assertTrue(ok, msg)
        ref = BL.get_support_ref()
        y0 = fix[-1][0]
        for si, box in enumerate(BL.SUP_CE_BOX.get(ref["kind"], [])):
            out_of_screen = (y0 + box[2] < 0) or (y0 + box[3] > self.img.shape[0])
            got = ref["ce"][si] if si < len(ref["ce"]) else None
            if out_of_screen:
                self.assertIsNone(
                    got, "槽%d 被屏幕截断（y0=%d dy=%s 帧高 %d）却仍被采集"
                         % (si + 1, y0, (box[2], box[3]), self.img.shape[0]))

    def test_top_row_still_records_every_ce(self):
        """完整行不能被这条修法误伤（否则礼装 AND 门形同虚设）。"""
        ok, _msg = BL.save_support_ref(self.img, row=1)
        self.assertTrue(ok)
        ref = BL.get_support_ref()
        self.assertEqual(len(ref["ce"]), len(BL.SUP_CE_BOX[ref["kind"]]))
        for si, c in enumerate(ref["ce"]):
            self.assertIsNotNone(c, "第 1 行的槽%d 是完整的，不该被丢弃" % (si + 1))

    def test_bottom_row_ref_still_hits_after_one_scroll(self):
        """回归本体：底部行参照 + 滚动一次后（该行升到第一行）必须还能命中。"""
        ok, _msg = BL.save_support_ref(self.img, row=3)
        self.assertTrue(ok)
        ref = BL.get_support_ref()
        # 构造"滚动一次后"的等效帧：把整体内容上移 500px（行距 250 × 2）
        shifted = np.full_like(self.img, 0)
        shifted[:-500] = self.img[500:]
        hit = self.bl._scan_support_page(shifted, ref)
        self.assertIsNotNone(hit, "底部行参照在滚动后匹配不上（礼装模板残缺）")
        self.assertEqual(hit[0], 1)

    def test_frozen_ce_still_rejects(self):
        """AND 门语义没变：真换了礼装（涂色）照样要拒。"""
        BL.save_support_ref(self.img, row=1)
        ref = BL.get_support_ref()
        bad = self.img.copy()
        x1, x2, dy1, dy2 = BL.SUP_CE_BOX["grand"][1]
        y0 = BL.BattleLoop.__new__(BL.BattleLoop)
        y0.support_cfg = {}
        top = y0._grid_top_y0(y0._row_bands(self.img))[0][0]
        bad[top + dy1:top + dy2, x1:x2] = 127
        self.assertIsNone(self.bl._scan_support_page(bad, ref),
                          "礼装被换了却仍命中 → AND 门失效")


class TestCeScoreVisibleShared(unittest.TestCase):
    """礼装槽比对：两条选助战路径必须走同一个"按可见部分比"的实现。

    ★ 2026-11-15 修的第二个 bug：早上只把名字模式（`_scan_support_page`）改成
    按可见部分比，`_scan_by_servant`（按从者选）仍走裸 `_ce_score`
    —— 同一个"底部行截断"问题在从者模式下还在：`_crop_box` 静默截断后
    `big.shape[0] < want.shape[0]` → 返回 0.0 → 被当成"礼装不符" → 拒掉正确的人。
    本类钉住：抽出的 `_ce_score_visible` 行为正确，且两条路径都用它。
    """

    FRAME = os.path.join(FIXTURES, "support_ref_live.png")

    def setUp(self):
        self.img = pd.load_frame(self.FRAME)
        self.bl = BL.BattleLoop.__new__(BL.BattleLoop)
        self.bl.support_cfg = {}
        self.bl.km = BL.load_keymap()
        self.bl.live = True
        self.bl.log_cb = lambda m: None
        self.logs = []
        self.bl._log = self.logs.append
        self.bl.summary = ""
        self.bl.quest_dir = None
        self.bl._ce_reject_hint = None
        BL.clear_support_ref()

    def test_fully_visible_slot_scores_high_and_is_used(self):
        """完整可见的槽：参与判定，且自匹配接近 1.0。"""
        y0 = self.bl._row_bands(self.img)[0][0]      # 245
        kind = BL._row_kind(self.img, y0, 468)
        box = BL.SUP_CE_BOX[kind][0]
        want = BL._crop_box(self.img, y0, box).copy()
        sc, used = BL._ce_score_visible(self.img, y0, box, want)
        self.assertTrue(used)
        self.assertGreater(sc, 0.95)

    def test_clipped_slot_uses_visible_part_instead_of_zero(self):
        """底部行的槽：旧路径因模板比窗口高而返回 0.0；新路径必须>0 且参与。"""
        y0 = 745                                     # 底部行
        kind = BL._row_kind(self.img, y0, 887)
        box = BL.SUP_CE_BOX[kind][1]                 # 第 2 槽：56 行里只露出 49 行
        want = self.img[245 + box[2]:245 + box[3],
                        box[0]:box[1]].copy()        # 用"顶部完整行"的模板
        self.assertGreater(want.shape[0], self.img.shape[0] - y0 - box[2],
                           "前提：该槽确实比可见高度高（否则本测试没意义）")
        old = BL._ce_score(self.img, y0, box, want)
        self.assertEqual(old, 0.0, "旧路径应当返回 0.0（这就是误拒来源）")
        sc, used = BL._ce_score_visible(self.img, y0, box, want)
        self.assertTrue(used)
        self.assertGreater(sc, 0.5, "按可见部分比应当拿到合理分数，而不是 0")

    def test_slot_almost_off_screen_is_skipped(self):
        """可见高度 < 8px：弃权（不参与 AND 门），而不是记 0 分。"""
        y0 = 745
        kind = BL._row_kind(self.img, y0, 887)
        boxes = BL.SUP_CE_BOX[kind]
        box = boxes[2]                               # 第 3 槽：911..965 全在屏幕外
        want = self.img[245 + box[2]:245 + box[3],
                        box[0]:box[1]].copy()
        sc, used = BL._ce_score_visible(self.img, y0, box, want)
        self.assertFalse(used)
        self.assertIsNone(sc)

    def test_scan_page_uses_the_same_visible_scoring(self):
        """按名字选（`_scan_support_page`）同样走共用实现。"""
        with io.open(os.path.join(ROOT, "gui", "battle_loop.py"),
                     encoding="utf-8") as fh:
            src = fh.read()
        body = src[src.index("def _scan_support_page"):]
        body = body[:body.index("\n    def ", 10)]
        self.assertIn("_ce_score_visible", body)
        self.assertNotIn("_ce_score(img", body)

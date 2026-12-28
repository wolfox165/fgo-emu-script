# -*- coding: utf-8 -*-
"""「请选择对象」目标选择（2026-11-08 真机需求）。

现场（第 5 次 IR 验收跑）：御主技能 3 点完弹出「请选择对象」模态，等选一名己方；
而 IR 里没有任何原子负责选目标 → 永远等不到 command → 超时停止（rc=2、fail-closed）。
用户当场拍板：这个技能**选娄希（先发槽 3）**。

两条铁律（本文件钉死）：
  1. **只有模态判据命中才允许点从者立绘**。模态没出现时那几个坐标上是战斗中的
     从者立绘，点中会弹「宝具详细」把整回合卡死（当天另一次现场就是这么卡住的）。
  2. 点完目标必须**复检模态已关闭**；两次都关不掉 → 停手报
     `select_target_failed`，绝不连点。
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
from types import SimpleNamespace

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import phase_detect as pd              # noqa: E402
import plan_runner as PR               # noqa: E402

MODAL = os.path.join(FIXTURES, "select_target_modal_20261108.png")
CARDSEL = os.path.join(FIXTURES, "cardsel_noah_b03_ok.png")
# 最难负样本：「技能使用」确认弹窗。它的「技能使」三个白字正好落在
# 「请选择对象」标题带的同一位置——旧模板（49x217，带右侧暗背景）在这帧上
# 打到 0.726，离阈值 0.70 只有 0.026 的余量，属于随时会误判的隐患。
SKILL_USE = os.path.join(FIXTURES, "skill_use_dialog_20261107.jpg")


def make_min_runner(slots=None):
    r = PR.PlanRunner.__new__(PR.PlanRunner)
    r.live = True
    # 注意：真实流程里 geom.load_keymap() 已把 0~1 归一化坐标换成像素，
    # 执行器拿到的是像素（这里直接给像素，等价于已转换后的状态）。
    r.km = {"select_target": {"slots": slots if slots is not None else
                              {"1": [340, 420],
                               "2": [690, 420],
                               "3": [1180, 420]}},
            "select_target_settle_s": 0.0,
            "select_target_tap_settle_s": 0.0}
    r.log_cb = lambda m: None
    r.taps = []
    r._sleep = lambda s: None
    r._trace = lambda *a, **k: None
    r._frame = lambda name="_x.png": SimpleNamespace(
        img=np.zeros((900, 1600, 3), dtype=np.uint8))
    r._tap = lambda x, y, tag="", img=None: (r.taps.append((int(x), int(y))),
                                             True)[1]
    return r


class TestSelectTargetScore(unittest.TestCase):
    """判据本身：模态帧必须过阈值，别的画面必须不过。"""

    def test_modal_frame_hits(self):
        th = pd.PhaseConfig().select_target_tpl_score
        sc = pd.select_target_score(pd.load_frame(MODAL))
        self.assertGreaterEqual(sc, th, "模态帧没过阈值（%.3f < %.2f）" % (sc, th))

    def test_card_select_frame_misses(self):
        th = pd.PhaseConfig().select_target_tpl_score
        sc = pd.select_target_score(pd.load_frame(CARDSEL))
        self.assertLess(sc, th, "出卡帧被判成「请选择对象」（%.3f）" % sc)
        self.assertLess(sc, th - 0.2, "分离度不足：出卡帧 %.3f 离阈值太近" % sc)

    def test_skill_use_dialog_misses_with_margin(self):
        """「技能使用」确认弹窗：同位置白字，必须留足余量。

        2026-11-13 修 bug 的直接动机：旧模板在这帧上是 0.726（阈值 0.70），
        真模态 1.000 vs 假阳性 0.726 = 余量只有 0.274。换纯文字带模板后
        这帧掉到 0.395，余量拉开到 0.524。
        """
        th = pd.PhaseConfig().select_target_tpl_score
        sc = pd.select_target_score(pd.load_frame(SKILL_USE))
        self.assertLess(sc, 0.50, "「技能使用」弹窗打到 %.3f（应 <0.50）" % sc)
        self.assertLess(sc, th - 0.25,
                        "分离度不足：技能使用弹窗 %.3f 离阈值 %.2f 太近" % (sc, th))

    def test_modal_score_is_near_certainty(self):
        """真模态帧必须接近满分（换模板不许把正样本一起做塌）。"""
        sc = pd.select_target_score(pd.load_frame(MODAL))
        self.assertGreaterEqual(sc, 0.95, "模态帧只有 %.3f，模板/区域退化了" % sc)


class TestClassifyDetectsModal(unittest.TestCase):
    """2026-11-13 修的真 bug：`classify` 的 target_select 分支曾是死代码。

    `classify` 原来调 `_target_score`（模板 anchors/target_dialog.png），但那张
    图的内容其实是「状态变化详细 Buff&Debuff」弹窗——真模态帧只有 -0.028、
    389 张 work 帧最高 0.332，阈值 0.7 下**永远不命中**。后果：真模态帧被
    classify 判成 `other`/`command`，`plan_runner` 的 popup 处理与
    `_resolve_skill_target` 之外的路径全都看不到它。
    """

    def test_modal_frame_classifies_as_target_select(self):
        ph, _ = pd.classify(pd.load_frame(MODAL))
        self.assertEqual(ph, "target_select",
                         "真「请选择对象」帧被 classify 判成 %r" % ph)

    def test_skill_use_dialog_still_classifies_as_command(self):
        """「技能使用」弹窗不是目标选择模态，classify 必须仍判 command。"""
        ph, _ = pd.classify(pd.load_frame(SKILL_USE))
        self.assertEqual(ph, "command", "技能使用弹窗被误判成 %r" % ph)


class TestCvJsonWiring(unittest.TestCase):
    """cv.json 的 target_select 元素必须挂**能用的**判据（防回退到 Buff 详情模板）。"""

    def test_target_select_uses_text_band_template(self):
        import cv as cv_lib
        data = cv_lib.load()
        conf = None
        for s, _v, el in cv_lib.iter_elements(data):
            if s == "target_select":
                conf = el.get("conf") or {}
                break
        self.assertIsNotNone(conf, "cv.json 里找不到 target_select 元素")
        self.assertNotIn("target_template", conf,
                         "target_select 又挂回 anchors/target_dialog.png 了"
                         "（那张图是 Buff 详情弹窗，真模态识别不出）")
        self.assertEqual(conf.get("select_target_template"),
                         "anchors/select_target_title.png")
        self.assertGreaterEqual(float(conf.get("select_target_tpl_score")), 0.6)

    def test_select_target_region_is_wide_enough(self):
        """区域右边界必须 ≥0.56：收到 0.5 会把纯文字带模板右半切掉。

        2026-11-13 实测：region 右边界收到 (800/1600)=0.5 时，12 张真模态帧
        全部从 1.000 掉到 0.264 —— 模板窄了但区域没跟着放宽，是同一个坑。
        """
        cfg = pd.PhaseConfig()
        x1, _y1, x2, y2 = cfg.select_target_region
        self.assertGreaterEqual(x2, 900, "select_target_region 右边界 %r < 900" % x2)
        self.assertEqual((x2 - x1, y2 - _y1), (380, 88),
                         "区域尺寸变了，模板与区域的匹配关系要重新验")


class TestResolveSkillTarget(unittest.TestCase):
    def test_taps_slot_when_modal_detected(self):
        r = make_min_runner()
        seq = iter([0.95, 0.10])          # 点之前命中、点之后关闭

        def score(img):
            return next(seq, 0.10)

        r.select_target_score_fn = score
        ok, reason = r._resolve_skill_target({"target": 3}, None)
        self.assertTrue(ok, reason)
        self.assertEqual(r.taps, [(1180, 420)], "没有点在娄希槽位上：%r" % (r.taps,))

    def test_does_not_tap_when_modal_absent(self):
        """模态没出现 → 一下都不许点（那几个坐标是战斗中的从者立绘）。"""
        r = make_min_runner()
        r.select_target_score_fn = lambda img: 0.2
        ok, reason = r._resolve_skill_target({"target": 3}, None)
        self.assertTrue(ok, reason)
        self.assertEqual(r.taps, [], "模态没出现却点了立绘：%r" % (r.taps,))

    def test_unexpected_modal_without_target_stops_at_once(self):
        """计划里没写 target 却弹出了模态 → **立刻**点名停手。

        2026-11-08 两次现场（御主技3 / 夏洛特技3）都是"没写 target → 模态悬着
        → 下一个原子等 command 超时 90s 才报含糊的 other"。防呆把它变成一次
        明确的 stop，reason=select_target_unexpected，且**一下都不点**。
        """
        r = make_min_runner()
        r.select_target_score_fn = lambda img: 0.98
        ok, reason = r._resolve_skill_target({"servant": 1, "skill": 3}, None)
        self.assertFalse(ok, "模态弹出来了却没有 target，不该放行")
        self.assertEqual(reason, "select_target_unexpected")
        self.assertEqual(r.taps, [], "没写 target 时也不许乱点立绘")

    def test_no_target_and_no_modal_keeps_going(self):
        """没写 target、也没弹模态（普通技能）→ 正常放行、不点击。"""
        r = make_min_runner()
        r.select_target_score_fn = lambda img: 0.2
        ok, reason = r._resolve_skill_target({}, None)
        self.assertTrue(ok, reason)
        self.assertEqual(r.taps, [])

    def test_uncalibrated_slot_stops(self):
        r = make_min_runner(slots={})
        ok, reason = r._resolve_skill_target({"target": 3}, None)
        self.assertFalse(ok)
        self.assertEqual(reason, "select_target_not_calibrated")
        self.assertEqual(r.taps, [])

    def test_modal_stuck_stops_after_two_taps(self):
        r = make_min_runner()
        r.select_target_score_fn = lambda img: 0.99   # 永远关不掉
        ok, reason = r._resolve_skill_target({"target": 3}, None)
        self.assertFalse(ok)
        self.assertEqual(reason, "select_target_failed")
        self.assertEqual(len(r.taps), 2, "应当有界重试 2 次后停手")


if __name__ == "__main__":
    unittest.main(verbosity=2)

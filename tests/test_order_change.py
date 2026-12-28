# -*- coding: utf-8 -*-
"""换人面板判据 + `order_change` 职责边界（2026-12-13 真机现场）。

## 现场

`quests/剑冠武藏/skills/wz_jg_s1.json` 的前五个原子是

    use_servant_skill … → use_master_skill{skill:3} → order_change{from:3,to:4}

「换人服」这个御主技能**本身就是开关**：第 4 个原子点完，前后排选择框已经
在屏上了。旧 `play_order_change` 却无条件再 `play_master_skill` 一次：

  * 面板是 toggle，第二下把它点**关**了；
  * 随后 `play_master_skill` 里的 `_wait(("command",), 30s)` 在换人面板上
    永远等不到 command（面板的相位归类是 `other`，bright 0.114 低于
    `overlay_bright_min` 0.16）→ 30 秒后 `master_panel_not_open` → 计划中断。

## 职责边界（2026-12-13 用户拍板）

**开面板不归 `order_change` 管。** 面板可能来自御主礼装「换人服」、从者技能、
甚至场地效果——这些都写成**前置原子**（它们只管按下去）。`order_change`
只做一件事：面板在屏 → 点 `from` → 点 `to` → 点「进行更替」。

所以 `keymap.order_change` 里**没有** `master_skill` 了，本文件的断言全部
按这个前提写：面板不在屏就直接停手，绝不自己去开、也绝不往战斗画面上点槽位。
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

#: 真机标定帧（2026-11-11，work/calib_order_change_20261111_022025/ 转存）
PANEL = os.path.join(FIXTURES, "order_change_panel_20261111.png")
CLOSED = os.path.join(FIXTURES, "order_change_closed_20261111.png")


def _km(slots=None):
    """执行器要的像素坐标（真实流程里 geom.load_keymap() 已换好）。

    ★**故意不含 `master_skill`**：职责收窄后它不再是标定件的一部分，
    残留的旧键会被忽略（老用户的 keymap 里可能还留着，不能因此报错）。
    """
    return {"order_change": {
        "slots": slots if slots is not None else {
            "1": [171, 433], "3": [671, 433], "4": [921, 433]},
        "confirm": [795, 785],
        "close": [1529, 176]}}


def _km_full():
    """**真** keymap（含 master_skills）——端到端链要同时走两个原子。"""
    import geom
    return geom.load_keymap()


def make_runner(panel_score=1.0, live=True):
    """最小 runner：只装 order_change 用得到的部分，点击/截图全部打桩。"""
    r = PR.PlanRunner.__new__(PR.PlanRunner)
    r.live = live
    r.km = _km()
    r.log_cb = lambda m: None
    r.taps = []
    r._sleep = lambda s: None
    r._trace = lambda *a, **k: None
    r._stopped = lambda: False
    r.order_change_score_fn = lambda img: panel_score
    r._fresh_img = lambda *a, **k: np.zeros((900, 1600, 3), dtype=np.uint8)
    r._frame = lambda name="_x.png": SimpleNamespace(
        img=np.zeros((900, 1600, 3), dtype=np.uint8))
    r._tap = lambda x, y, tag="", img=None: (r.taps.append((tag, int(x), int(y))),
                                             True)[1]
    # 收尾复检（面板该消失了）：默认"已消失"。打桩环境下 `time.time()` 不推进，
    # 真跑这个轮询会一直空转到超时（每个用例白烧 6s），所以这里必须换掉。
    r.close_checks = []

    def _fake_gone(timeout_s):
        r.close_checks.append(timeout_s)
        return (0.0, np.zeros((900, 1600, 3), dtype=np.uint8))

    r._wait_order_change_panel_gone = _fake_gone
    # ★守门断言：order_change **绝不允许**自己开面板。真有调用就炸在这里，
    #   而不是悄悄多出两下点击（toggle 点关的现场就是这么来的）。
    def _forbidden_master_skill(atom):
        raise AssertionError(
            "order_change 不许自己开面板（调用了 play_master_skill %r）；"
            "打开面板应由前置原子负责" % (atom,))

    r.play_master_skill = _forbidden_master_skill
    return r


class TestOrderChangeScore(unittest.TestCase):
    """判据本身：面板帧必须过阈值，面板关掉的帧必须不过。"""

    def test_panel_frame_hits(self):
        th = pd.PhaseConfig().order_change_tpl_score
        sc = pd.order_change_score(pd.load_frame(PANEL))
        self.assertGreaterEqual(sc, th,
                                "换人面板帧没过阈值（%.3f < %.2f）" % (sc, th))

    def test_panel_frame_is_near_perfect(self):
        """真面板帧应当是 1.000 量级（模板就是从它裁的）。"""
        sc = pd.order_change_score(pd.load_frame(PANEL))
        self.assertGreaterEqual(sc, 0.95, "真面板帧只有 %.3f" % sc)

    def test_closed_frame_misses_with_margin(self):
        th = pd.PhaseConfig().order_change_tpl_score
        sc = pd.order_change_score(pd.load_frame(CLOSED))
        self.assertLess(sc, th, "面板关着却判成展开（%.3f）" % sc)
        self.assertLess(sc, th - 0.3, "分离度不足：关闭帧 %.3f 离阈值太近" % sc)

    def test_missing_template_scores_zero(self):
        """模板缺失必须回 0.0（= "判不了"，不许当成命中）。"""
        cfg = pd.PhaseConfig()
        cfg.order_change_template = os.path.join(FIXTURES, "nope.png")
        sc = pd.order_change_score(pd.load_frame(PANEL), cfg)
        self.assertEqual(sc, 0.0)


class TestOrderChangeOnlyClicksInsidePanel(unittest.TestCase):
    """★核心回归：order_change 只在面板里点，不管面板怎么来的。"""

    def test_panel_open_taps_exactly_three_times(self):
        r = make_runner(panel_score=1.0)
        ok, ph = r.play_order_change({"from": 3, "to": 4})
        self.assertTrue(ok, ph)
        self.assertEqual(r.taps, [("swap:3", 671, 433),
                                  ("swap:4", 921, 433),
                                  ("swap:confirm", 795, 785)],
                         "面板已在屏时应恰好是「点两槽 + 进行更替」三下")

    def test_panel_not_open_stops_before_tapping_slots(self):
        """★面板不在屏 → 停手，一个槽位都不许点。

        那两个坐标在战斗画面上是从者立绘，点中会弹「宝具详细」把整回合卡死。
        """
        r = make_runner(panel_score=0.1)
        ok, ph = r.play_order_change({"from": 3, "to": 4})
        self.assertFalse(ok)
        self.assertEqual(ph, "order_change_panel_not_open")
        self.assertEqual(r.taps, [], "面板不在屏时一个槽位都不许点")

    def test_panel_not_open_never_tries_to_open_it(self):
        """★即使面板不在屏，也不许自己去点御主技能（职责边界）。"""
        r = make_runner(panel_score=0.1)
        # play_master_skill 被打桩成"一调就炸"，能跑到这里就说明没调
        r.play_order_change({"from": 3, "to": 4})

    def test_no_master_skill_key_needed(self):
        """职责收窄后 keymap 不需要 master_skill —— 缺了也必须能跑。"""
        r = make_runner(panel_score=1.0)
        self.assertNotIn("master_skill", r.km["order_change"])
        ok, ph = r.play_order_change({"from": 3, "to": 4})
        self.assertTrue(ok, ph)

    def test_legacy_master_skill_key_is_ignored(self):
        """老用户 keymap 里残留的 master_skill 不能被当成必填或报错。"""
        r = make_runner(panel_score=1.0)
        r.km["order_change"]["master_skill"] = 3       # 旧键
        ok, ph = r.play_order_change({"from": 3, "to": 4})
        self.assertTrue(ok, ph)
        self.assertEqual(len(r.taps), 3, "残留旧键不该改变点击序列")

    def test_dry_run_taps_without_scoring(self):
        """dry 演练不截图：不调判据，直接演练两槽 + 确认。"""
        r = make_runner(panel_score=1.0, live=False)
        ok, ph = r.play_order_change({"from": 3, "to": 4})
        self.assertTrue(ok, ph)
        self.assertEqual([t[0] for t in r.taps],
                         ["swap:3", "swap:4", "swap:confirm"])

    def test_missing_confirm_still_fail_closed(self):
        """老防线不许被这次改动带走：缺 confirm 就一下都不点。"""
        r = make_runner(panel_score=1.0)
        r.km["order_change"].pop("confirm")
        ok, ph = r.play_order_change({"from": 3, "to": 4})
        self.assertFalse(ok)
        self.assertEqual(ph, "order_change_uncalibrated")
        self.assertEqual(r.taps, [])

    def test_missing_slot_still_fail_closed(self):
        r = make_runner(panel_score=1.0)
        r.km["order_change"]["slots"].pop("4")
        ok, ph = r.play_order_change({"from": 3, "to": 4})
        self.assertFalse(ok)
        self.assertEqual(ph, "order_change_uncalibrated")
        self.assertEqual(r.taps, [])

    def test_panel_still_open_after_confirm_does_not_fail(self):
        """确认后画面没立刻收：只记证据，**不许**因此判失败。

        换人动画/网络抖动都会让面板多留一会儿；为它加一条中断路径，
        等于把刚修掉的"误中断"换个位置再犯。
        """
        r = make_runner(panel_score=1.0)
        r._wait_order_change_panel_gone = lambda t: (0.98, None)   # 一直没消失
        ok, ph = r.play_order_change({"from": 3, "to": 4})
        self.assertTrue(ok, "面板多留一会儿不该让换人失败：%s" % (ph,))

    def test_close_check_runs_after_confirm(self):
        """收尾复检确实跑了（它是排查"面板还挂着"的唯一现场）。"""
        r = make_runner(panel_score=1.0)
        r.play_order_change({"from": 3, "to": 4})
        self.assertEqual(len(r.close_checks), 1,
                         "确认键按下后应当做一次面板消失复检")


class TestOrderChangePreflight(unittest.TestCase):
    """开跑前的预检：不再把 master_skill 当必填。"""

    def _preflight(self, km):
        r = PR.PlanRunner.__new__(PR.PlanRunner)
        r.km = km
        return r._preflight_atoms([{"op": "order_change", "from": 3, "to": 4}])

    def test_preflight_does_not_require_master_skill(self):
        got = self._preflight(_km())
        self.assertIsNone(got, "预检不该再要求 master_skill：%r" % (got,))

    def test_preflight_still_requires_slots_and_confirm(self):
        km = _km()
        km["order_change"]["slots"].pop("3")
        self.assertEqual(self._preflight(km)[0], "order_change_uncalibrated")
        km2 = _km()
        km2["order_change"].pop("confirm")
        self.assertEqual(self._preflight(km2)[0], "order_change_uncalibrated")


class TestOrderChangeReasonRegistered(unittest.TestCase):
    """新失败码必须在 reasons 里登记，且在分发白名单里（否则塌成 tap_not_effective）。"""

    def test_reason_registered(self):
        import reasons
        info = reasons.REASONS["order_change_panel_not_open"]
        self.assertEqual(info.legacy_rc, 2)
        self.assertIn("换人面板", info.title)
        # 文案要指向前置原子，而不是让人去改 keymap
        self.assertIn("前置原子", info.hint)

    def test_reason_in_dispatch_whitelist(self):
        import inspect
        src = inspect.getsource(PR.PlanRunner.run)
        self.assertIn("order_change_panel_not_open", src,
                      "分发白名单里没登记 → 会塌成 tap_not_effective")


MASTER_PANEL = os.path.join(FIXTURES, "master_panel_open_20261108.png")


class TestMasterSkillThenOrderChangeEndToEnd(unittest.TestCase):
    """★这是本次现场本身：`use_master_skill{skill:3}` 紧接着 `order_change{3→4}`。

    用户报的就是这一对跑不通（`quests/剑冠武藏/skills/wz_jg_s1.json` 第 4/5 原子）。
    旧实现在第 5 个原子又点了一次 `master:open`（toggle 把面板点关）→ 30s 后
    `master_panel_not_open` → 中断。

    这里用**两张真机帧**把整条链跑一遍：原子4 拍御主技能面板、原子5 拍换人面板。
    断言的是**点击序列**——它必须与真机标定 trace 逐点相同：
        (1508,372) master:open → (1370,382) master:3
        → (671,433) swap:3 → (921,433) swap:4 → (795,785) swap:confirm
    """

    def _runner(self, frames):
        import tempfile
        r = PR.PlanRunner.__new__(PR.PlanRunner)
        r.km = _km_full()
        r.live = True
        r.shadow = False
        r.log_cb = lambda m: None
        r.taps = []
        r.traces = []
        r._sleep = lambda s: None
        r._trace = lambda k, **kw: r.traces.append(k)
        r._stopped = lambda: False
        r._last_img = None
        r._last_img_ts = 0.0
        r._g3_screen = (0.0, None)
        r._forbidden_zones = []
        r.outdir = tempfile.mkdtemp()
        r.adb = type("A", (), {
            "tap": lambda self, x, y: r.taps.append((int(x), int(y)))})()
        r._tap = lambda x, y, tag="", img=None: (
            r.taps.append((int(x), int(y))), True)[1]
        # 已站在 command 相位（原子4 的入口条件）
        r._wait = lambda wants, t, **kw: ("command", None)
        state = {"cur": frames[0]}

        class _F(object):
            def __init__(self, img):
                self.img = img
        r._frame = lambda name="_x.png": _F(state["cur"])
        r._snap = lambda name: state["cur"]
        r._wait_order_change_panel = lambda t: (
            pd.order_change_score(state["cur"]), state["cur"])
        r._wait_order_change_panel_gone = lambda t: (
            pd.order_change_score(state["cur"]), state["cur"])
        return r, state

    def test_full_chain_taps_match_real_trace(self):
        master = pd.load_frame(MASTER_PANEL)
        swap = pd.load_frame(PANEL)
        r, state = self._runner([master])

        ok4, ph4 = r.play_master_skill({"op": "use_master_skill", "skill": 3})
        self.assertTrue(ok4, ph4)
        # 原子4 点完，面板已经换成换人面板（现场就是这样）
        state["cur"] = swap
        n4 = len(r.taps)

        ok5, ph5 = r.play_order_change({"op": "order_change",
                                       "from": 3, "to": 4})
        self.assertTrue(ok5, ph5)

        self.assertEqual(
            r.taps,
            [(1508, 372), (1370, 382),      # 原子4：展开 + 点技能3
             (671, 433), (921, 433), (795, 785)],   # 原子5：槽3 + 槽4 + 进行更替
            "整条链的点击必须与真机标定 trace 逐点相同；"
            "实际=%s" % (r.taps,))
        self.assertEqual(len(r.taps) - n4, 3,
                         "★原子5 只允许 3 下点击（旧实现会多出一次 master:open）")
        self.assertIn("order_change_panel_open", r.traces)
        self.assertIn("order_change", r.traces)

    def test_master_skill_frame_is_not_mistaken_for_swap_panel(self):
        """御主技能面板帧不能被换人面板判据命中（否则会对着技能面板点槽位）。"""
        master = pd.load_frame(MASTER_PANEL)
        th = pd.PhaseConfig().order_change_tpl_score
        sc = pd.order_change_score(master)
        self.assertLess(sc, th,
                        "御主技能面板被误判成换人面板（%.3f ≥ %.2f）" % (sc, th))


if __name__ == "__main__":
    unittest.main(verbosity=2)

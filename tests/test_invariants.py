# -*- coding: utf-8 -*-
"""S1-A6：不变量测试（把铁律变成会红的断言）。

## 为什么单独一个文件

铁律现在散在三处：代码注释（`battle_loop` 头部一大段）、KB、以及若干
零散测试。注释会过期、KB 不会被 CI 跑、零散测试看不出"这是一条铁律"。

本文件把这些**不可协商的行为**集中成显式断言，命名就是规则本身，
失败信息直接说明"破坏的是哪条铁律"。

## 覆盖范围

| 铁律 | 断言方式 |
|---|---|
| 出卡恰好 3 击（否则游戏卡死在选卡） | 行为：多种 pick 组合，点击数必须 =3 |
| 出卡前必须核对"要打的槽"= "要点的坐标"（闸门2） | 行为：坐标偏移 → 一张都不点 |
| 绝不点『申请好友』 | 常量：结束键与推进键必须不同 |
| AP 绝不点圣晶石行 | 常量：AP_STONE_MARGIN > 0 且小于行距 |
| 卡槽间距与闸门容差的比例 | 常量：容差必须远小于半槽距 |
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'anchors')
import importlib
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import card_find  # noqa: E402
import plan_runner as PR  # noqa: E402

FRAME = os.path.join(FIXTURES, "w1_cardsel.png")
TMP = os.path.join(ROOT, "tests", "_tmp", "invariants")


class FakeAdb:
    dry_run = False

    def __init__(self):
        self.taps = []
        self.keys = []

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))

    def dbltap(self, x, y, gap_ms=120):
        self.tap(x, y)

    def swipe(self, *a, **k):
        pass

    def keyevent(self, code):
        self.keys.append(int(code))

    def screencap(self, path):
        import shutil as _sh
        _sh.copyfile(FRAME, path)
        return path


class ScriptedPhases:
    def __init__(self, seq):
        self.seq = list(seq)
        self.i = 0

    def __call__(self, img):
        v = self.seq[self.i] if self.i < len(self.seq) else self.seq[-1]
        self.i += 1
        return v, {"attack_px": 0, "bright_frac": 0.2,
                   "card_bucket_counts": [0] * 6}


#: 出卡后离开选卡 → 演出 → 复检 → 终态（与既有测试同一套相位脚本）
CARDS_SEQ = ["command", "card_select", "command", "command", "command",
             "result"]


def _cards_plan(picks):
    return {"plan_version": 1, "quest": "inv", "record_store": "record_store",
            "sequence": [{"type": "cards", "turn": 1, "needs_attack": True,
                          "picks": picks}]}


def _three_any():
    return [{"role": "any", "missing": "any"} for _ in range(3)]


class TestExactlyThreeTaps(unittest.TestCase):
    """铁律：一场出卡必须恰好 3 击。少一次游戏永远停在选卡（2026-09-01 现场）。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)
        self.qd = os.path.join(TMP, "q")
        os.makedirs(self.qd, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def _run(self, picks):
        adb = FakeAdb()
        runner = PR.PlanRunner(_cards_plan(picks), self.qd, live=True, adb=adb,
                               phase_fn=ScriptedPhases(CARDS_SEQ),
                               outdir=os.path.join(TMP, "out"),
                               log_cb=lambda m: None,
                               state_cb=lambda d: None)
        runner._sleep = lambda s: None
        runner.km["segment_entry_settle_s"] = 0.0
        runner.km["after_cards_settle_s"] = 0.0
        runner.km["command_confirm_polls"] = 1
        runner._np_ready = lambda img: []
        rc, summary = runner.run()
        return rc, summary, adb, runner

    def test_plain_any_picks_taps_exactly_three(self):
        rc, summary, adb, _ = self._run(_three_any())
        self.assertEqual(rc, 0, summary)
        self.assertEqual(len(adb.taps), 4,
                         "应为 1 次攻击键 + 3 次卡槽；实际 %r" % (adb.taps,))
        self.assertEqual(adb.taps[0], (1420, 770), "第一击必须是攻击键")

    def test_color_picks_still_three(self):
        picks = [{"role": "color", "color": "red", "missing": "any"},
                 {"role": "color", "color": "red", "missing": "any"},
                 {"role": "any", "missing": "any"}]
        rc, summary, adb, _ = self._run(picks)
        self.assertEqual(rc, 0, summary)
        self.assertEqual(len(adb.taps), 4, "实际 %r" % (adb.taps,))

    def test_mixed_np_and_any_three(self):
        picks = [{"role": "np", "missing": "any"},
                 {"role": "any", "missing": "any"},
                 {"role": "any", "missing": "any"}]
        rc, summary, adb, _ = self._run(picks)
        self.assertEqual(rc, 0, summary)
        self.assertEqual(len(adb.taps), 4, "实际 %r" % (adb.taps,))


class TestGate2TargetConsistency(unittest.TestCase):
    """闸门2：要打的槽 与 要点的坐标 必须是同一张卡，否则**一张都不点**。

    背景（借自 cdp_apply_verified 的「数据一致」闸门）：`resolve` 决定
    "打第 N 槽"，真正点的却是 `card_find` 检测到的坐标。检测跑偏时点下去
    就是另一张卡——正是本项目历史上"助战匹配上了却点错人"同类事故。
    """

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)
        self.qd = os.path.join(TMP, "q")
        os.makedirs(self.qd, exist_ok=True)

    def tearDown(self):
        card_find.find_cards = self._orig
        shutil.rmtree(TMP, ignore_errors=True)

    def _run_with_shim(self, dx):
        """把检测坐标整体平移 dx 像素，模拟"检测跑偏"。"""
        self._orig = card_find.find_cards

        def shim(img, quest=None):
            cards = self._orig(img, quest=quest)
            return [dict(c, cx=c["cx"] + dx) for c in cards]

        card_find.find_cards = shim

        adb = FakeAdb()
        runner = PR.PlanRunner(_cards_plan(_three_any()), self.qd, live=True,
                               adb=adb, phase_fn=ScriptedPhases(CARDS_SEQ),
                               outdir=os.path.join(TMP, "out"),
                               log_cb=lambda m: None,
                               state_cb=lambda d: None)
        runner._sleep = lambda s: None
        runner.km["segment_entry_settle_s"] = 0.0
        runner.km["after_cards_settle_s"] = 0.0
        runner.km["command_confirm_polls"] = 1
        runner._np_ready = lambda img: []
        rc, summary = runner.run()
        return rc, summary, adb, runner

    def test_misaligned_detection_blocks_all_card_taps(self):
        rc, summary, adb, runner = self._run_with_shim(200)  # 远超 60px 容差
        self.assertEqual(rc, 6, summary)
        self.assertEqual(runner.reason, "card_target_mismatch")
        # 关键：攻击键已按（进入选卡前），但**三张卡一张都没点**
        card_taps = [t for t in adb.taps if t != (1420, 770)]
        self.assertEqual(card_taps, [],
                         "闸门2 失效：偏移 200px 仍然点了卡 %r" % (card_taps,))

    def test_normal_detection_passes_gate(self):
        """零偏移必须正常通过（闸门不能把正常路径也拦掉）。"""
        rc, summary, adb, runner = self._run_with_shim(0)
        self.assertEqual(rc, 0, summary)
        self.assertNotEqual(runner.reason, "card_target_mismatch")

    def test_small_jitter_within_tolerance_passes(self):
        """检测抖动（±20px，远小于半槽距）不得触发闸门。"""
        rc, summary, adb, runner = self._run_with_shim(20)
        self.assertEqual(rc, 0, summary)
        self.assertNotEqual(runner.reason, "card_target_mismatch")


class TestIronRuleConstants(unittest.TestCase):
    """常量级铁律：改了这些数就直接破坏安全边界，必须会红。"""

    def setUp(self):
        self.bl = importlib.import_module("battle_loop")

    def test_friend_end_is_not_loot_next(self):
        """『结束』(412,767) 与 主推进键(1389,798) 语义相反，绝不可相同。

        现场：通用推进键正压在右下『申请好友』上——两者一旦混淆，
        非好友结算会误发好友申请（不可撤回）。
        """
        self.assertNotEqual(self.bl.FRIEND_REQ_END_TAP,
                            self.bl.LOOT_NEXT_TAP)
        self.assertNotIn(self.bl.FRIEND_REQ_END_TAP,
                         self.bl.SETTLEMENT_GENERIC_TAPS,
                         "『结束』键不得进入通用推进序列")

    def test_ap_stone_margin_is_safe(self):
        """AP 行距 ≈178px；余量必须 >0 且 < 行距，否则要么点得到圣晶石、
        要么连黄金果实都不敢点。"""
        self.assertGreater(self.bl.AP_STONE_MARGIN, 0)
        self.assertLess(self.bl.AP_STONE_MARGIN, 178)

    def test_gate_tolerance_is_far_below_half_slot(self):
        """闸门容差必须远小于半槽距（160px），否则整槽错位挡不住。"""
        self.assertGreater(PR.CARD_SLOT_TOL, 0)
        self.assertLess(PR.CARD_SLOT_TOL, 160)

    def test_back_key_is_android_back(self):
        """BACK 必须是 Android 返回键（4）；改成别的键会变成"发 HOME/音量"。"""
        self.assertEqual(PR.BACK_KEY, 4)


class TestNoSaintQuartzPath(unittest.TestCase):
    """静态铁律：AP 圣晶石守门必须是**活代码**，不能只剩一个没人用的常量。"""

    def test_ap_handler_actually_uses_stone_margin(self):
        """`AP_STONE_MARGIN` 必须在 `_handle_ap_dialog` 里被真正引用。

        只定义不用 = 守卫退化成装饰；这条断言防止有人重构时把行约束删掉
        却留着常量（那种情况下行为测试可能因为用例覆盖不全而漏过）。
        """
        import inspect
        bl = importlib.import_module("battle_loop")
        src = inspect.getsource(bl.BattleLoop._handle_ap_dialog)
        self.assertIn("AP_STONE_MARGIN", src,
                      "AP 弹窗处理器不再引用 AP_STONE_MARGIN —— "
                      "圣晶石行守门被删掉了")

    def test_ap_stone_margin_covers_real_row_gap(self):
        """余量必须小于真实行距（178px），否则连黄金果实都点不到。"""
        bl = importlib.import_module("battle_loop")
        self.assertLess(bl.AP_STONE_MARGIN, 178)


class TestGate1And3Invariants(unittest.TestCase):
    """闸门1（点击后复检/有界重试）与闸门3（禁止区）的铁律级断言。

    2026-11-07 真机实证：`点击区有变化 ≠ 操作已生效`（S2 段尾攻击被技能演出
    吞掉，画面变化 0.386 来自按钮光效，段退出校验 40s 超时 rc=2）。
    """

    def setUp(self):
        import inspect
        import tap_gate
        self.tg = tap_gate
        self.pr_src = inspect.getsource(PR)

    # ---- 闸门3 ----
    def test_forbidden_zones_cover_cmd_spell_and_menu(self):
        """令咒/战斗菜单必须在默认禁区里：它们是"不用令咒""不乱点"的唯一硬保障。"""
        names = [z["name"] for z in self.tg.DEFAULT_FORBIDDEN_ZONES]
        self.assertIn("cmd_spell", names)
        self.assertIn("battle_menu", names)
        for z in self.tg.DEFAULT_FORBIDDEN_ZONES:
            self.assertEqual(len(z["rect"]), 4, z)
            x1, y1, x2, y2 = z["rect"]
            self.assertGreater(x2, x1, z)
            self.assertGreater(y2, y1, z)
            self.assertTrue(z.get("why"), "禁区必须写明为什么（%s）" % z)

    def test_friend_apply_button_never_static(self):
        """『申请好友』(984,727)-(1389,809) **不得**进静态禁区：它压在九键上，
        静写会把 S2 的 (1097,740) 合法技能点击拦死（该段实测坐标）。"""
        for x, y in ((1097, 740), (1110, 726), (997, 721)):
            self.assertIsNone(self.tg.forbidden_hit(x, y), (x, y))

    def test_all_adb_taps_go_through_guarded_entry(self):
        """所有 `self.adb.tap/dbltap/swipe` 只能出现在 `_tap` / `_poll`（探针）/
        `_inject_gesture`（唯一的注入实现）里——多一处绕过就等于关掉闸门3。"""
        import ast
        import inspect
        src = inspect.getsource(PR)
        tree = ast.parse(src)
        hits = []

        class V(ast.NodeVisitor):
            cur = None

            def visit_FunctionDef(self, node):      # noqa: N802
                old = self.cur
                self.cur = node.name
                self.generic_visit(node)
                self.cur = old

            def visit_Call(self, node):             # noqa: N802
                f = node.func
                if (isinstance(f, ast.Attribute) and f.attr in
                        ("tap", "dbltap", "swipe")
                        and isinstance(f.value, ast.Attribute)
                        and f.value.attr == "adb"):
                    hits.append((self.cur, f.attr, node.lineno))
                self.generic_visit(node)

        V().visit(tree)
        allowed = {"_tap", "_poll", "_inject_gesture"}
        bad = [h for h in hits if h[0] not in allowed]
        self.assertEqual(bad, [], "这些点击绕过了闸门3：%r" % (bad,))
        self.assertTrue(any(h[0] == "_tap" for h in hits), "_tap 必须真的发点击")
        # _inject_gesture 只许被"过闸门"的两个包装调用
        for wrapper in ("_inject_tap_guarded", "_inject_gesture_guarded"):
            self.assertIn("self._inject_gesture(g)", inspect.getsource(
                getattr(PR.PlanRunner, wrapper)),
                "%s 没有真正注入（或在绕过闸门）" % wrapper)

    def test_poll_probe_is_guarded(self):
        """overlay 试探点击也必须先过闸门3（AP 弹窗正是 overlay 的高频来源）。

        2026-11-07 收口：探针点击也统一走 `_tap`（唯一入口），所以这里断言
        `_poll` 里出现过 `self._tap(`，且 `_tap` 内部先闸门3再注入。
        """
        import inspect
        src = inspect.getsource(PR.PlanRunner._poll)
        self.assertIn("self._tap(", src, "试探点击没走唯一入口 _tap（闸门3）")
        self.assertNotIn("self.adb.tap", src,
                         "_poll 里出现裸 adb.tap —— 绕过了闸门3/影子模式")

    # ---- 闸门1 ----
    def test_retry_attempts_are_bounded(self):
        """重试必须有硬上限（≤3）：技能二次释放是事故，不是效率问题。"""
        adb = FakeAdb()
        runner = PR.PlanRunner(_cards_plan(_three_any()),
                               os.path.join(TMP, "q"), live=True, adb=adb,
                               phase_fn=ScriptedPhases(["command"]),
                               outdir=os.path.join(TMP, "out"),
                               log_cb=lambda m: None, state_cb=lambda d: None)
        for raw in (0, -5, 99, 1000, "x", None):
            runner.km["tap_verify_max_attempts"] = raw
            self.assertLessEqual(runner._tap_attempts(True), 3, raw)
            self.assertGreaterEqual(runner._tap_attempts(True), 1, raw)
        runner.km["tap_verify_max_attempts"] = 2
        self.assertEqual(runner._tap_attempts(False), 1,
                         "不可重试的角色（技能/御主/弹窗项）恒为 1 次")

    def test_attack_is_the_only_retry_role_by_default(self):
        """重试白名单：攻击键必在；卡槽/敌人名牌/弹窗项必不在。"""
        sys.path.insert(0, os.path.join(ROOT, "gui"))
        import geom
        km = geom.load_keymap()      # S2-B3：归一化坐标 → 像素
        self.assertEqual(self.tg.tap_role(1420, 770, km), self.tg.ROLE_ATTACK)
        self.assertEqual(self.tg.tap_role(180, 660, km), self.tg.ROLE_CARD)

    def test_tap_only_after_gate3(self):
        """`_tap` 的实现顺序：先 `_gate3`，再 `adb.tap`（顺序反了就是白做）。"""
        import inspect
        src = inspect.getsource(PR.PlanRunner._tap)
        self.assertLess(src.find("_gate3"), src.find("self.adb.tap"))

    def test_reasons_registered(self):
        """新增的两个失败码必须已登记（未登记会 KeyError → fail-closed）。"""
        import reasons
        for code in ("tap_not_effective", "tap_forbidden_zone",
                     "tap_forbidden_screen"):
            self.assertIn(code, reasons.REASONS)
            self.assertNotEqual(reasons.rc_of(code), 0)


if __name__ == "__main__":
    unittest.main()

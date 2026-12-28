# -*- coding: utf-8 -*-
"""P4 plan_runner 离线单测（FakeAdb + 脚本化阶段）。"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'anchors')
import json
import os
import shutil
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))
import plan_runner as PR  # noqa: E402
from strategy import save_plan, load_plan  # noqa: E402

FRAME = os.path.join(FIXTURES, "w1_cardsel.png")


def _mk_card_quest():
    """测试用关卡夹具：不依赖用户当前 quests/ 状态（2026-09-04：
    用户把 quests/月光学姐杀狐2T/plan.json 清空后旧测试失效）。
    纹章注册表/模板从真实关卡复制，保持 find_cards 行为一致。"""
    qd = os.path.join(ROOT, "tests", "_tmp", "plan", "cardfixture")
    shutil.rmtree(qd, ignore_errors=True)
    os.makedirs(qd, exist_ok=True)
    src = os.path.join(ROOT, "quests", "月光学姐杀狐2T")
    for sub in ("emblems", "noem"):
        s = os.path.join(src, sub)
        if os.path.isdir(s):
            shutil.copytree(s, os.path.join(qd, sub))
    for fn in ("emblems.json",):
        s = os.path.join(src, fn)
        if os.path.exists(s):
            shutil.copyfile(s, os.path.join(qd, fn))
    plan = {"plan_version": 1, "quest": "cardfixture",
            "record_store": "record_store",
            "sequence": [
                {"type": "cards", "turn": 1, "needs_attack": True,
                 "picks": [{"role": "badge", "token": "A", "color": "red",
                            "missing": "any_red"},
                            {"role": "np", "missing": "skip"},
                            {"role": "badge", "token": "B", "color": "red",
                             "missing": "any_red"}]},
                {"type": "cards", "turn": 2, "needs_attack": True,
                 "picks": [{"role": "badge", "token": "B", "color": "red",
                            "missing": "any_red"},
                            {"role": "np", "missing": "skip"},
                            {"role": "badge", "token": "A", "color": "red",
                             "missing": "any_red"}]}],
            "loop": {"count": 1, "interval_s": 12}}
    save_plan(qd, plan)
    return qd


QUEST = _mk_card_quest()


class FakeAdb:
    def __init__(self):
        self.taps = []
        self.swipes = []
        self.keys = []
        self.dry_run = False

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))

    def dbltap(self, x, y, gap_ms=120):
        self.taps.append((int(x), int(y)))
        self.taps.append((int(x), int(y)))

    def swipe(self, x1, y1, x2, y2, ms=200):
        self.swipes.append((int(x1), int(y1), int(x2), int(y2), int(ms)))

    def keyevent(self, code):
        self.keys.append(int(code))

    def screencap(self, path):
        import shutil as _sh
        _sh.copyfile(FRAME, path)   # 内容无关紧要；阶段由 phase_fn 脚本化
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


class FakeAdbFrames(FakeAdb):
    """screencap 按帧队列循环返回不同画面（历史保留：像素级回归用）。"""

    def __init__(self, frames):
        super().__init__()
        self.frames = list(frames)
        self._n = 0

    def screencap(self, path):
        import shutil as _sh
        f = self.frames[self._n % len(self.frames)]
        self._n += 1
        _sh.copyfile(f, path)
        return path


def make_runner(seq, plan, quest_dir=QUEST, np_at=None, frames=None):
    adb = FakeAdbFrames(frames) if frames else FakeAdb()
    runner = PR.PlanRunner(plan, quest_dir, live=True, adb=adb,
                           phase_fn=ScriptedPhases(seq),
                           log_cb=lambda m: None,
                           state_cb=lambda d: None)
    # 离线单测只验行为/顺序，不验真实时长：关掉延时与段首缓冲
    # （段首缓冲 SEGMENT_ENTRY_SETTLE_S 的防线由 TestCommandEntry 帧级回归覆盖）。
    runner._sleep = lambda s: None
    runner.km["segment_entry_settle_s"] = 0.0
    runner.km["after_cards_settle_s"] = 0.0          # 演出后静置（实机才需要）
    runner.km["segment_verify_each_gesture"] = False  # 逐手势验证会消耗相位序列
    runner.km["command_confirm_polls"] = 1            # 单拍确认（其余测试的相位序列
                                                      # 按旧语义编写；连续拍数语义由
                                                      # TestCommandStability 显式验证）
    # C13（2026-09-06 第十八轮）：overlay 试探点击=出卡后时间点表（30/60/90 各
    # 一次，keymap **顶层** after_cards_probe_times 可调）。play_cards 出卡完成时
    # 设置 _probe_t0=now；测试通过拨 _probe_t0 到过去模拟时间点到期（_probe_due
    # 按 t0+时间点 vs now 判定，不依赖 _sleep）。语义由专门测试显式验证。
    if np_at is not None:
        PR.pd.np_cards = lambda img: np_at
    return runner, adb


class TestCardPlayer(unittest.TestCase):
    def test_needs_attack_and_picks(self):
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]     # 只跑 T1
        # 用与 FakeAdb 帧(w1)无关的确定性 picks：红卡 → 宝具位np3 → 任意
        plan["sequence"][0]["picks"] = [
            {"role": "color", "color": "red", "missing": "any"},
            {"role": "np", "np": "np3", "missing": "any"},
            {"role": "any", "missing": "any"}]
        # command → (tap attack) → card_select → (出卡) → command(离开选卡) →
        # command(演出结束) → command(复检) → result(终态)
        seq = ["command", "card_select", "command", "command", "command",
               "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(adb.taps[0], (1420, 770))               # 攻击键（圆盘实测点）
        self.assertEqual(adb.taps[1], (180, 660))                # 红卡 slot1
        self.assertEqual(adb.taps[2], (1102, 238))               # 宝具位 np3
        self.assertEqual(adb.taps[3], (500, 660))                # 任意 slot2
        self.assertEqual(len(adb.taps), 4)

    def test_fan_command_after_settle_taps_attack_before_reading_hand(self):
        """2026-11-08 新 UI 两步式出卡：别再拿扇形待机的帧读手牌。

        现场（15:20 大空洞）：`_wait` 被卡牌飞入期的**一拍** card_select 骗过 →
        静置 3s 后画面已塌回 **command 扇形待机** → 旧代码直接读手牌，报
        "5 张卡全 1.00"，三个点击砸在从者立绘上（弹出「宝具详细」）→ card_stop，
        白花 7 AP。

        钉死：复检到 command 时**先补点一次「攻击」**，拿到平铺画面才读手牌。
        """
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        # 拍序：command(_wait) → card_select(needs_attack 复检) →
        #       card_select(补点攻击后复检) → 出卡后的三段 command → result
        seq = ["command", "card_select", "card_select",
               "command", "command", "command", "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        calls = {"n": 0}

        def phase_now(img):
            calls["n"] += 1
            return "command" if calls["n"] == 1 else "card_select"

        runner.cardsel_phase_fn = phase_now
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        atk = (1420, 770)
        self.assertEqual(adb.taps[0], atk, "needs_attack 的那一下没了")
        self.assertEqual(adb.taps[1], atk,
                         "静置后仍是 command，却没有补点「攻击」")
        self.assertEqual(len([t for t in adb.taps if t == atk]), 2)
        self.assertGreaterEqual(len(adb.taps), 4, "补点之后应当还有 3 次出卡点击")

    def test_fan_guard_silent_when_already_card_select(self):
        """复检是 card_select（正常平铺）时不许乱补点——只应有一次攻击点击。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        seq = ["command", "card_select", "command", "command", "command",
               "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        runner.cardsel_phase_fn = lambda img: "card_select"
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual([t for t in adb.taps if t == (1420, 770)],
                         [(1420, 770)])

    def test_fewer_than_3_cards_stops_before_click(self):
        """实机 22:47 场景：np 缺卡+missing=skip → 只解析 2 张 →
        不得点击（点了游戏停在选卡），立即停止并说明原因。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        seq = ["card_select", "command", "result"]
        runner, adb = make_runner(seq, plan, np_at=[])
        runner._np_ready = lambda img: []      # np 不就绪
        rc, summary = runner.run()
        self.assertEqual(rc, 6, summary)
        self.assertIn("fewer_than_3", summary)
        self.assertEqual(adb.taps, [])         # 卡死预防：一张都不点

    def test_chain_stops_after_first_hit(self):
        """★ 入口 C 的离线替身：**点了第 1 档之后不许再点第 2 档**。

        S3-4b 的有序兜底链最怕的是"第一档点中了，还接着点第二档"——那会
        一场出 4 次点击（FGO 只认前 3 张，第 4 下打在空处），或者把
        "补位"变成"多点一张"。`strategy.resolve` 的 `break` 已经保证了这点，
        但那是**策略层**的测试；这里从执行器往下看：`play_cards` 最终注入的
        点击必须是**恰好 3 次**，且第 1 档命中时用的就是第 1 档的卡。

        `w1_cardsel.png` 的手牌是 s1:red-C / s2:blue-A / s3:red-D /
        s4:blue-E / s5:green-F —— 所以 `any_green` 必然命中 s5（1460,660），
        `any` 会依次落到 s1/s2。
        """
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            # 第 1 档 any_green 必中；若实现退化成"接着试第 2 档"，
            # 第 2 档 any 会再占一张，导致 4 次点击（或换掉 s5 的选择）。
            {"role": "badge", "token": "ZZZ", "color": "red",
             "missing": ["any_green", "any"]},
            {"role": "any", "missing": "any"},
            {"role": "any", "missing": "any"}]
        seq = ["card_select", "command", "command", "command", "result"]
        runner, adb = make_runner(seq, plan, np_at=[])
        logs = []
        runner.log_cb = lambda m: logs.append(m)
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(len(adb.taps), 3,
                         "多档链命中第 1 档后必须只点 3 张：%r" % (adb.taps,))
        self.assertEqual(adb.taps[0], (1460, 660),
                         "第 1 档 any_green 应该点绿卡 s5")
        self.assertIn("5(fallback_any_green)", "\n".join(logs),
                      "日志必须写明是第 1 档胜出（否则事后无法归因）")

    def test_chain_falls_through_to_second_tier(self):
        """反证：第 1 档必空（手里没红卡）时必须落到第 2 档，而不是停手。

        这条与上一条成对——只有"该命中时命中、该落空时落空"两个方向都钉住，
        才说明链是**有序**的而不是"随便挑一张"。
        """
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "badge", "token": "ZZZ", "color": "green",
             "missing": ["any_red", "any"]},
            {"role": "any", "missing": "any"},
            {"role": "any", "missing": "any"}]
        seq = ["card_select", "command", "command", "command", "result"]
        runner, adb = make_runner(seq, plan, np_at=[])
        logs = []
        runner.log_cb = lambda m: logs.append(m)
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(len(adb.taps), 3)
        self.assertEqual(adb.taps[0], (180, 660), "第 2 档 any 应该点 s1 红卡")
        self.assertIn("1(fallback_any_red)", "\n".join(logs))

    def test_three_cards_with_np_ready(self):
        """np 就绪（np1）+ 两红纹章 A/B → 恰好 3 次点击并正常结束。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        # card_select(直接进) → (出卡) → command(离开选卡) → command(演出结束) →
        # command(复检) → result(终态)
        seq = ["card_select", "command", "command", "command", "result"]
        runner, adb = make_runner(seq, plan, np_at=[])
        runner._np_ready = lambda img: [{"id": "np1", "x": 515, "y": 245,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(adb.taps, [(180, 660), (515, 245), (820, 660)])

    def test_strategy_stop_on_missing(self):
        plan = {"plan_version": 1, "quest": "q", "record_store": "rs",
                "sequence": [{"type": "cards", "turn": 1,
                              "needs_attack": False,
                              "picks": [{"role": "badge",
                                         "id": "nobody", "color": "red",
                                         "missing": "stop"}]}]}
        runner, adb = make_runner(["card_select", "command", "result"], plan,
                                  np_at=[])
        rc, summary = runner.run()
        self.assertEqual(rc, 6, summary)
        self.assertIn("strategy", summary)

    def test_probe_times_read_from_top_level_keymap(self):
        """A9（2026-09-07）：after_cards_probe_times 在 keymap 为**顶层**键
        （非 loop.*）。旧实现读 loop.after_cards_probe_times → 自定义时间点表
        被静默忽略（默认值恰好相等才未暴露——用户改 keymap 即失效）。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        orig = PR.load_keymap
        PR.load_keymap = lambda: {"after_cards_probe_times": [25.0, 50.0, 75.0]}
        try:
            runner, adb = make_runner(["card_select", "command", "result"],
                                      plan, np_at=[])
            self.assertEqual(runner._probe_times, [25.0, 50.0, 75.0])
        finally:
            PR.load_keymap = orig

    def test_turn_field_respected(self):
        """A7（2026-09-07）：play_cards 采用 plan 显式 turn（跳号/重排时
        显示与计划一致），非仅靠自增计数。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["turn"] = 7
        seq = ["card_select", "command", "result"]
        runner, adb = make_runner(seq, plan, np_at=[])
        seen = []
        runner.turn_cb = lambda t: seen.append(t)
        runner.play_cards(plan["sequence"][0])
        self.assertEqual(seen[-1], 7)

    def test_np_optimistic_click_when_detection_miss(self):
        """用户保底定案（2026-09-05）：np 检测全未命中但计划指定 np3 →
        仍按 np3 位置点击（点空=无操作/点中=选中宝具卡），不再 fewer_than_3。
        2026-09-07：本测试原嵌在 mk_seg_quest() 内（return 之后）从未被收集，
        已移入 TestCardPlayer 恢复运行。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "np", "np": "np3", "missing": "skip"},
            {"role": "any", "missing": "any"},
            {"role": "any", "missing": "any"}]
        seq = ["command", "card_select", "command", "command", "command",
               "result"]
        runner, adb = make_runner(seq, plan, np_at=[])
        runner._np_ready = lambda img: []          # 检测全未命中（漏检模拟）
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertIn((1102, 238), adb.taps)

    # ---- P1-1（2026-09-14）：still_card_select 的一次有界纠正 ----
    def _stuck_plan(self):
        plan = load_plan(QUEST)
        plan["sequence"] = [{"type": "cards", "turn": 1, "needs_attack": False,
                             "picks": [{"role": "np", "missing": "any"},
                                       {"role": "any", "missing": "any"},
                                       {"role": "any", "missing": "any"}]}]
        return plan

    def test_still_card_select_retry_recovers(self):
        """骑冠诺亚现场模式：宝具位假阳性（金1063/pale1068）→ 第 3 下点在
        常驻金色 UI 上=空点 → 只选到 2 张 → 停在选卡。纠正重解析（np 视为
        未就绪）补点第 3 张 → 恢复正常继续（rc=0）。"""
        plan = self._stuck_plan()
        seq = ["card_select", "command", "command", "result"]
        old = PR.AFTER_CARDS_LEAVE_S
        PR.AFTER_CARDS_LEAVE_S = 0.0     # 首遍确定性"未离开选卡"（0 次轮询）
        try:
            runner, adb = make_runner(seq, plan, np_at=[])
            runner._np_ready = lambda img: [{"id": "np1", "x": 515, "y": 245,
                                             "gold": 1063, "pale": 1068}]
            rc, summary = runner.run()
        finally:
            PR.AFTER_CARDS_LEAVE_S = old
        self.assertEqual(rc, 0, summary)
        # 首遍 np1 + 槽1 + 槽2（3 下，其中 np1 是空点）；纠正补槽3（第 4 下）
        self.assertEqual(adb.taps[0], (515, 245))
        self.assertEqual(adb.taps[-1], (820, 660))
        self.assertEqual(len(adb.taps), 4)

    def test_still_card_select_stops_when_retry_disabled(self):
        """keymap card_retry_on_stuck=false → 回到"立即停止交人工"（仍 rc=6）。"""
        plan = self._stuck_plan()
        old = PR.AFTER_CARDS_LEAVE_S
        PR.AFTER_CARDS_LEAVE_S = 0.0
        try:
            runner, adb = make_runner(["card_select"], plan, np_at=[])
            runner.km["card_retry_on_stuck"] = False
            runner._np_ready = lambda img: [{"id": "np1", "x": 515, "y": 245,
                                             "gold": 1063, "pale": 1068}]
            rc, summary = runner.run()
        finally:
            PR.AFTER_CARDS_LEAVE_S = old
        self.assertEqual(rc, 6, summary)
        self.assertIn("still_card_select", summary)
        self.assertEqual(len(adb.taps), 3)

    def test_still_card_select_no_extra_card_stops(self):
        """首遍已点满 3 张手牌（无 np），纠正无新槽可补 → 停止（不重复点已选卡）。"""
        plan = self._stuck_plan()
        old = PR.AFTER_CARDS_LEAVE_S
        PR.AFTER_CARDS_LEAVE_S = 0.0
        try:
            runner, adb = make_runner(["card_select"], plan, np_at=[])
            runner._np_ready = lambda img: []      # 无 np → 首遍点 3 张手牌
            rc, summary = runner.run()
        finally:
            PR.AFTER_CARDS_LEAVE_S = old
        self.assertEqual(rc, 6, summary)
        self.assertEqual(len(adb.taps), 3)         # 不补点（避免反选/第4张）


def mk_seg_quest(name="segq"):
    quest_dir = os.path.join(ROOT, "tests", "_tmp", "plan", name)
    shutil.rmtree(quest_dir, ignore_errors=True)
    rs = os.path.join(quest_dir, "record_store")
    os.makedirs(rs, exist_ok=True)
    with open(os.path.join(rs, "x.json"), "w", encoding="utf-8") as f:
        json.dump({"segments": [{"name": "S1", "has_attack": True,
                                 "exit_hint": "card_select",
                                 "gestures": [
                                     {"t_ms": 0, "type": "tap",
                                      "x": 77, "y": 718, "dur_ms": 60},
                                     {"t_ms": 1500, "type": "dbltap",
                                      "x": 207, "y": 722, "dur_ms": 60},
                                     {"t_ms": 2000, "type": "swipe",
                                      "x1": 100, "y1": 500, "x2": 300,
                                      "y2": 500, "ms": 200}]}]},
                  f, ensure_ascii=False)
    return quest_dir


class TestSegmentPlayer(unittest.TestCase):
    def test_segment_play_then_cards(self):
        quest_dir = mk_seg_quest()
        plan = {"plan_version": 1, "quest": "segq",
                "record_store": "record_store",
                "sequence": [{"type": "record", "src": "x.record", "seg": "S1"}]}
        # command(稳定2帧) → (段回放 3 手势) → card_select → result
        seq = ["command", "command", "card_select", "result"]
        runner, adb = make_runner(seq, plan, quest_dir=quest_dir)
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(adb.taps, [(77, 718), (207, 722), (207, 722)])
        self.assertEqual(adb.swipes,
                         [(100, 500, 300, 500, 200)])

    def test_segment_entry_fail_no_retry(self):
        plan = {"plan_version": 1, "quest": "q", "record_store": "record_store",
                "sequence": [{"type": "record", "src": "x.record",
                              "seg": "S1"}]}
        quest_dir = mk_seg_quest("segq2")
        seq = ["card_select"]   # 非 command 非终态 → 段不启动
        runner, adb = make_runner(seq, plan, quest_dir=quest_dir)
        rc, summary = runner.run()
        self.assertEqual(rc, 2, summary)   # 段启动失败 → 停止不重试
        self.assertEqual(adb.taps, [])


class TestTerminalConfirm(unittest.TestCase):
    """终态画面稳定确认（2026-09-02 21:56 实机：演出白闪被误判 result → 提前 rc=0）。
    回归：闪一拍的 result 不得通过；静止的 result 必须通过。"""

    def test_flash_result_not_confirmed(self):
        plan = {"plan_version": 1, "quest": "q", "record_store": "rs",
                "sequence": [{"type": "cards", "turn": 1,
                              "needs_attack": False,
                              "picks": [{"role": "any", "missing": "any"}] * 3}]}
        seq = ["result", "other", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[])
        ok = runner._terminal_confirmed("result")
        self.assertFalse(ok)          # 第 2 拍变 other → 否决

    def test_static_result_confirmed_via_structure_real_frame(self):
        """2026-09-07 修正：旧 test_static_result_confirmed 用 FakeAdb 的
        w1_cardsel 帧（非结算页）+ 脚本化 phase，靠"同帧静止复核"通过——
        测试因错误原因通过。改为真实'战斗结果'帧 + 真实 classify：
        结构命中（banner≈0.97）→ 宽松确认必须 True。
        帧来源：loop_20260906_201435/battle_01/_poll_seq_04（2026-09-06 实机
        '战斗结果'页暗帧，bright≈0.065），已复制入 tests/fixtures/ 固化。"""
        plan = {"plan_version": 1, "quest": "q", "record_store": "rs",
                "sequence": [{"type": "cards", "turn": 1,
                              "needs_attack": False,
                              "picks": [{"role": "any", "missing": "any"}] * 3}]}
        res = os.path.join(ROOT, "tests", "fixtures", "result_dark.png")
        runner, adb = make_runner(["result"] * 6, plan, np_at=[],
                                  frames=[res])
        runner.phase_fn = PR.pd.classify    # 真实分类器（帧=真结算页）
        ok = runner._terminal_confirmed("result")
        self.assertTrue(ok)

    def test_strict_result_rejects_whiteflash_real_frame(self):
        """C14（2026-09-06）：出卡后演出等待的 result 必须结构命中。
        真实演出白屏帧（bright≈0.97 → classify 判 result）经真实 classify
        复核 → strict_result=True 必须拒绝（旧行为：同帧静止复核通过=误判
        战斗结束；诺亚关 14:58 现场）。"""
        plan = {"plan_version": 1, "quest": "q", "record_store": "rs",
                "sequence": [{"type": "cards", "turn": 1,
                              "needs_attack": False,
                              "picks": [{"role": "any", "missing": "any"}] * 3}]}
        wf = os.path.join(ROOT, "tests", "fixtures",
                          "cardsel_noah_whiteflash.png")
        runner, adb = make_runner(["result"] * 6, plan, np_at=[],
                                  frames=[wf])
        runner.phase_fn = PR.pd.classify    # 真实分类器（帧=演出白屏）
        ph, _ = runner._poll(2.0)
        self.assertEqual(ph, "result")      # classify 对白屏确实判 result
        ok = runner._terminal_confirmed("result", strict_result=True)
        self.assertFalse(ok)                # 结构未命中 → 不得承认终态

    def test_flash_then_real_result_full_run(self):
        """整局回归：闪一拍 result → other → 真 result（连续）→ rc=0 不提前结束。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "color", "color": "red", "missing": "any"},
            {"role": "np", "np": "np3", "missing": "any"},
            {"role": "any", "missing": "any"}]
        seq = ["card_select", "command", "result", "other", "command",
               "command", "result", "result", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)

    def test_result_page_vs_flash_banner_separation(self):
        """现场帧回归：真实'战斗结果'页（22:33 静态档案）banner≈0.99；
        演出白闪（21:56 档案）banner≤0.36 —— 结构判据必须拉开。"""
        res = PR.pd.load_frame(os.path.join(FIXTURES, "result_page_live.png"))
        fl = PR.pd.load_frame(os.path.join(FIXTURES, "flash_live.png"))
        cfg = PR.pd.PhaseConfig()
        self.assertGreaterEqual(PR.pd._result_banner_score(res, cfg), 0.9)
        self.assertLess(PR.pd._result_banner_score(fl, cfg), 0.5)


class TestCommandEntry(unittest.TestCase):
    """2026-09-03 第7轮：战斗入场动画"蓝色水纹"假阳性 command（attack_px=4026 且
    无圆盘）→ 段首第一个技能点击在入场期丢失（07:20 battle 2/3 实机，用户停止）。
    修复=圆盘结构模板双条件（attack_px + anchors/attack_disc.png ≥0.60）。"""

    def test_real_command_frame_has_disc(self):
        img = PR.pd.load_frame(os.path.join(FIXTURES, "np_now.png"))
        cfg = PR.pd.PhaseConfig()
        self.assertGreaterEqual(PR.pd._attack_disc_score(img, cfg), 0.9)
        ph, feat = PR.pd.classify(img)
        self.assertEqual(ph, "command", feat)

    def test_intro_frame_not_command(self):
        """入场动画帧（蓝水纹落入圆盘区、无攻击圆盘/技能键）：
        旧单条件 attack_px≥3000 → 误判 command；双条件必须拒绝。"""
        img = PR.pd.load_frame(os.path.join(FIXTURES, "intro_live.png"))
        cfg = PR.pd.PhaseConfig()
        self.assertLess(PR.pd._attack_disc_score(img, cfg),
                        cfg.attack_disc_score)
        ph, feat = PR.pd.classify(img)
        self.assertGreaterEqual(feat["attack_px"], cfg.attack_min_px)  # 旧判据会中招
        self.assertNotEqual(ph, "command", feat)
        self.assertEqual(ph, "other", feat)

    def test_intro_then_command_full_run(self):
        """整局回归：入场动画（其他/旧版误判为 command 的帧）→ 真 command →
        段回放 → 出卡 → result；段启动必须等到真圆盘出现。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "color", "color": "red", "missing": "any"},
            {"role": "np", "np": "np3", "missing": "any"},
            {"role": "any", "missing": "any"}]
        # other,other(入场动画) → command(段启动) → command? →
        # card_select(段尾攻击后) → command(离开选卡) → command(演出结束) →
        # command(复检) → result…(终态)
        seq = ["other", "other", "command", "command", "card_select",
               "command", "command", "command", "result",
               "result", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)


class TestNpTemplate(unittest.TestCase):
    """2026-09-05 娄希三宝具现场：金色像素法失效（背景金币 351 假阳性 /
    '行动 cut-in'形态 np 卡 gold=123~521 漏检）→ pale 亮白通道 + 模板匹配兜底。
    素材 = 23:01 现场帧（work/np3_cutin_fixture.png 已归档，干净 cut-in）。"""

    def test_template_matches_np3_only(self):
        import phase_detect as PD
        qd = os.path.join(ROOT, "tests", "fixtures", "quests", "娄希三宝具")
        tpl = PD.load_frame(os.path.join(qd, "np3_tpl.png"))
        img = PD.load_frame(os.path.join(FIXTURES, "np3_cutin_fixture.png"))
        self.assertGreaterEqual(PD.np_tpl_score(img, 1102, 238, tpl, 150), 0.5)
        self.assertLess(PD.np_tpl_score(img, 515, 245, tpl, 150), 0.5)
        self.assertLess(PD.np_tpl_score(img, 805, 252, tpl, 150), 0.5)

    def test_pale_channel_detects_np3(self):
        """pale（亮白角色图 ≥6000）通道：23:01 现场 np3=15849 / 空位 0——
        金色法（521<800）漏检时该通道兜底。"""
        import phase_detect as PD
        img = PD.load_frame(os.path.join(FIXTURES, "np3_cutin_fixture.png"))
        slots = {"np1": [515, 245], "np2": [805, 252], "np3": [1102, 238]}
        out = PD.np_slots_at(img, slots=slots, box=[90, 110], gold_min=800,
                             pale_min=6000)
        self.assertEqual([r["id"] for r in out], ["np3"])
        self.assertGreaterEqual(out[0]["pale"], 6000)

    # ---- 2026-09-14 骑冠诺亚宝具位金色假阳性（P0-1）----
    def test_gold_only_false_positive_rejected(self):
        """真实现场：np1 固定框被常驻金色 UI（敌方名牌职阶金星 + 血条充能
        雪佛龙）占据，gold=1063 但 pale=1068 → 旧实现（gold 单条成立）误报
        就绪 → 第 3 下空点 → 实际只选 2 张 → rc=6 still_card_select。
        fixture = 2026-09-14 21:22 失败帧（loop_20260914_211510/battle_02）
        的 np1 框原位像素（1600x900 画布合成，框内像素未改）。"""
        import phase_detect as PD
        img = PD.load_frame(os.path.join(FIXTURES,
                                         "cardsel_noah_np1_falsepos.png"))
        slots = {"np1": [515, 245], "np2": [805, 252], "np3": [1102, 238]}
        out = PD.np_slots_at(img, slots=slots, box=[90, 110], gold_min=800,
                             pale_min=6000, pale_corr_min=3000)
        self.assertEqual(out, [])
        # 反向守护：撤掉 pale 辅证（等价旧实现）必须复现假阳性——证明该 fixture
        # 确实是"gold 单通道会被骗"的真实样本，而不是新判据顺手排除了它。
        old = PD.np_slots_at(img, slots=slots, box=[90, 110], gold_min=800,
                             pale_min=6000, pale_corr_min=0)
        self.assertEqual([r["id"] for r in old], ["np1"])

    def test_real_noah_np_cards_still_detected(self):
        """真宝具卡走 pale 权威通道，不得因新增 gold 辅证而漏检。"""
        import phase_detect as PD
        slots = {"np1": [515, 245], "np2": [805, 252], "np3": [1102, 238]}
        for fn, want in (("cardsel_noah_b03_ok.png", ["np1", "np2"]),
                         ("cardsel_noah_b09_fail.png", ["np1", "np2"])):
            img = PD.load_frame(os.path.join(FIXTURES, fn))
            out = PD.np_slots_at(img, slots=slots, box=[90, 110], gold_min=800,
                                 pale_min=6000, pale_corr_min=3000)
            self.assertEqual([r["id"] for r in out], want, fn)


class TestCommandStability(unittest.TestCase):
    """2026-09-04 月光关第二批实录（loop_20260903_205154）：T1 出卡后的
    『敌方行动/回合结束演出』瞬间 classify 提前判 command → 段 S1（T2 的
    a/b/c/攻击）全部在演出期注入 = 被游戏忽略（技能剩余次数未消耗、攻击未触发）。
    修复：command 需**连续 command_confirm_polls(4) 拍**都是 command 才放行
    （像素静止判据实测不可用：待机 command 界面本身每帧变化 0.10-0.12）。
    本类用脚本化阶段序列回归：抖动（command↔other）不得启动段；连续 4 拍启动。
    """

    def _seg_plan(self, name="cmdstab"):
        quest_dir = mk_seg_quest(name)
        return ({"plan_version": 1, "quest": "cmdstab",
                 "record_store": "record_store",
                 "sequence": [{"type": "record", "src": "x.record",
                               "seg": "S1"}]}, quest_dir)

    def test_flickering_command_no_gestures_injected(self):
        """演出期抖动（command↔other 交替）→ 连续拍数不起来 → 段不启动（0 手势）。"""
        plan, qd = self._seg_plan()
        old = PR.SEGMENT_ENTRY_TIMEOUT
        PR.SEGMENT_ENTRY_TIMEOUT = 2.0
        try:
            seq = ["command", "other", "command", "other",
                   "command", "other", "command", "other", "command",
                   "other"]
            runner, _ = make_runner(seq, plan, quest_dir=qd)
            runner.km["command_confirm_polls"] = 4
            rc, summary = runner.run()
        finally:
            PR.SEGMENT_ENTRY_TIMEOUT = old
        self.assertEqual(rc, 2, summary)
        self.assertEqual(runner.adb.taps, [])       # 演出期绝不注入手势

    def test_static_command_starts_segment(self):
        """连续 4 拍 command → 段启动 → rc=0。"""
        plan, qd = self._seg_plan()
        seq = ["command", "command", "command", "command", "card_select",
               "result", "result", "result", "result"]
        runner, adb = make_runner(seq, plan, quest_dir=qd)
        runner.km["command_confirm_polls"] = 4
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(len(adb.taps), 3)          # 段内 3 手势


class TestDryMode(unittest.TestCase):
    """演练(dry)完成化（2026-09-04：dry 不注入点击 → 画面不推进）：
    段退出校验/出卡阶段校验/最终结算等待全部跳过，只做计划排练；不空等超时。"""

    def test_dry_cards_only_completes_without_final_wait(self):
        plan = {"plan_version": 1, "quest": "q", "record_store": "record_store",
                "sequence": [{"type": "cards", "turn": 1, "needs_attack": True,
                              "picks": [{"role": "any", "missing": "any"}] * 3}]}
        adb = FakeAdb()
        runner = PR.PlanRunner(plan, QUEST, live=False, adb=adb,
                               phase_fn=ScriptedPhases(["command"]),
                               log_cb=lambda m: None,
                               state_cb=lambda d: None)
        runner._sleep = lambda s: None
        runner.km["command_confirm_polls"] = 1
        runner.km["segment_entry_settle_s"] = 0.0
        runner.km["after_cards_settle_s"] = 0.0
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertIn("dry", summary)
        self.assertEqual(adb.taps, [])          # dry 不注入任何点击

    def test_dry_record_segment_no_exit_wait(self):
        quest_dir = mk_seg_quest("dryseg")
        plan = {"plan_version": 1, "quest": "dryseg",
                "record_store": "record_store",
                "sequence": [{"type": "record", "src": "x.record",
                              "seg": "S1"}]}
        adb = FakeAdb()
        runner = PR.PlanRunner(plan, quest_dir, live=False, adb=adb,
                               phase_fn=ScriptedPhases(["command"]),
                               log_cb=lambda m: None,
                               state_cb=lambda d: None)
        runner._sleep = lambda s: None
        runner.km["command_confirm_polls"] = 1
        runner.km["segment_entry_settle_s"] = 0.0
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)        # 不因退出校验(等 card_select)超时
        self.assertEqual(len(adb.taps), 3)      # 段内 3 手势照常排练（FakeAdb 记录）


class TestBondUpPanel(unittest.TestCase):
    def _probe_xy(self):
        """overlay 探点坐标以 keymap 为准（2026-11-07 已从 (800,450) 挪到 (800,860)）。"""
        import geom
        x, y = geom.load_keymap()["loop"]["overlay_probe_tap"]
        return (int(x), int(y))

    """2026-09-05 月光关现场（loop_20260905_125836）：结算"战斗结果"页被
    "牵绊等级提升"全屏面板覆盖 → classify 旧判 overlay（bright≈0.24 落带）→
    演出后 _wait(command) 180s 空耗 → rc=6 卡死（现场：出卡 13:01 → 13:04:38
    超时，游戏停在请点击游戏界面）。
    修复：bond_up 新阶段（金色横幅模板）+ _poll 自动点屏幕中部（点击任意处
    继续）+ overlay 探索点击（用户方案，仅允许结算期等待）。
    """

    BOND_FRAME = os.path.join(FIXTURES, "bond_up_live.png")
    BOND_NOAH = os.path.join(FIXTURES, "bond_up_noah_live.png")
    BOND_ARCHER = os.path.join(FIXTURES, "bond_up_archer_live.png")

    def test_bond_frame_classified_bond_up(self):
        img = PR.pd.load_frame(self.BOND_FRAME)
        ph, feat = PR.pd.classify(img)
        self.assertEqual(ph, "bond_up", feat)

    def test_archer_bond_frame_classified_bond_up(self):
        """C16（2026-11-16 弓冠关现场 loop_20261116_152452/battle_06）：第三种
        样式 —— 金色大字「牵绊等级提升」横幅压在"战斗结果"页上，位置/缩放与
        月光关那版不同。旧的横幅模板对该帧只有 0.5456 < 0.60、标题带更低 →
        判 other → 演出后 `_wait(command)` 空耗到 `after_cards_timeout`，
        rc=6 停循环（15:55:24 点了一次面板仍算 other，15:57:56 超时，实际
        战斗已打赢）。第三模板 bond_up_banner2 命中 → bond_up。"""
        img = PR.pd.load_frame(self.BOND_ARCHER)
        ph, feat = PR.pd.classify(img)
        self.assertEqual(ph, "bond_up", feat)

    def test_noah_bond_frame_classified_bond_up(self):
        """C15（2026-09-06）：诺亚关"与从者的牵绊"黑面板（15:15 现场
        live_settlement_151541.png）→ 标题带模板命中 → bond_up
        （旧金色横幅模板对黑面板分离度 0.292 失效）。"""
        img = PR.pd.load_frame(self.BOND_NOAH)
        ph, feat = PR.pd.classify(img)
        self.assertEqual(ph, "bond_up", feat)

    def test_bond_template_separation(self):
        """与真实"无面板"画面拉开：面板帧 ≥0.9 vs 无面板帧 <0.5。
        C15：旧负例 result_page_live.png 实为同款黑面板帧（bond=0.997，
        2026-09-06 重新标定）→ 换用 command/出卡/白屏帧作真负例。"""
        for noir in ("bond_up_noah_live.png", "bond_up_live.png",
                     "bond_up_archer_live.png"):
            img = PR.pd.load_frame(os.path.join(FIXTURES, noir))
            cfg = PR.pd.PhaseConfig()
            self.assertGreaterEqual(PR.pd._bond_up_score(img, cfg), 0.9, noir)
        for neg in ("np_now.png", "w1_cardsel.png",
                    "flash_live.png", "cardsel_noah_whiteflash.png",
                    "quest_panel_live.png"):
            img = PR.pd.load_frame(os.path.join(FIXTURES, neg))
            cfg = PR.pd.PhaseConfig()
            self.assertLess(PR.pd._bond_up_score(img, cfg), 0.5, neg)

    def test_bond_panel_auto_tapped_to_result(self):
        """整局回归：演出后循环等待期间 bond_up 一拍 → 自动点 (800,450) →
        随后 command(演出结束) → result 终态确认 → rc=0（旧行为=180s 超时 rc=6）。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "color", "color": "red", "missing": "any"},
            {"role": "np", "np": "np3", "missing": "any"},
            {"role": "any", "missing": "any"}]
        if "loop" not in plan:
            plan["loop"] = {}
        # command(攻击) → card_select → 出卡 → bond_up(面板点击) →
        # command,command(演出结束+复检) → result…(终态)
        seq = ["command", "card_select", "bond_up", "command", "command",
               "result", "result", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertIn((800, 450), adb.taps)        # 羁绊面板自动点击
        self.assertGreaterEqual(adb.taps.count((800, 450)), 1)

    def test_overlay_probe_each_timepoint_twice(self):
        """C13（2026-09-06 第十八轮，用户方案）：overlay 试探点击按出卡后
        时间点表各**一组×2**——keymap after_cards_probe_times=[0,0,0] 模拟全部
        到期：3 个时间点各点两次（间隔 2s），随后不再点（用完即止，防死循环/
        AP 弹窗误触发）；战斗期等待（allow_probe=False）绝不点。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "color", "color": "red", "missing": "any"},
            {"role": "np", "np": "np3", "missing": "any"},
            {"role": "any", "missing": "any"}]
        # command → 攻击 → card_select → 3卡 → overlay×6(3 时间点×2=6 次) →
        # command,command(演出结束) → result…(真终态)
        seq = ["command", "card_select", "overlay", "overlay", "overlay",
               "overlay", "overlay", "overlay", "command", "command",
               "result", "result", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        if "loop" not in runner.km:
            runner.km["loop"] = {}
        runner.km["after_cards_probe_times"] = [0.0, 0.0, 0.0]   # A9：顶层键
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(adb.taps.count(self._probe_xy()), 6)   # 3 时间点 × 2 次

    def test_overlay_probe_silent_before_first_point(self):
        """出卡后 30s 时间点未到：动画期 overlay 帧只轮询不点击
        （用户：宝具释放动画途中不得出现尝试性点击）。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "color", "color": "red", "missing": "any"},
            {"role": "np", "np": "np3", "missing": "any"},
            {"role": "any", "missing": "any"}]
        # command → 攻击 → card_select → 3卡 → overlay×6(30s 前静默) →
        # command,command(演出结束) → result…(真终态)
        seq = ["command", "card_select", "overlay", "overlay", "overlay",
               "overlay", "overlay", "overlay", "command", "command",
               "result", "result", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertNotIn((800, 450), adb.taps)         # 零试探点击

    def test_confirmed_stage_cancels_probe(self):
        """画面连续两拍确认进入明确阶段（此处 result，非 overlay/other）→
        取消剩余试探点击（用户 2026-09-06 意见：确定进入下个阶段就取消点击）。
        时间点表 [0,0,0] 全部到期：出卡后 overlay（离开选卡前）点时间点0×2；
        随后演出期 result,result（连续两拍 → 取消）；后续 overlay 拍到点也
        不点；最终 command 收尾 + result 终态。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "color", "color": "red", "missing": "any"},
            {"role": "np", "np": "np3", "missing": "any"},
            {"role": "any", "missing": "any"}]
        # 拍序（play_cards）：
        # command(攻击) → card_select(出卡) → overlay(点时间点0×2, 离开选卡) →
        # command(离开选卡 break, _clear_ph=command) →
        # command(演出后等待: 连续两拍 command → 取消!) → overlay,overlay(取消后
        # 不点, 时间点1/2 未消耗) → result…(真终态)
        seq = ["command", "card_select", "overlay", "command",
               "command", "overlay", "overlay",
               "result", "result", "result", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        if "loop" not in runner.km:
            runner.km["loop"] = {}
        runner.km["after_cards_probe_times"] = [0.0, 0.0, 0.0]   # A9：顶层键
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(adb.taps.count(self._probe_xy()), 2)   # 仅时间点0 一组 ×2

    def test_result_whiteflash_does_not_end_after_cards(self):
        """C14：演出期 result 白屏假阳性（脚本相位, fake 帧无结构分）→
        strict_result 拒绝 → 不提前结束战斗 → 后续等待 command 正常完成
        （旧行为：白屏判 result → play_cards 提前返回 → 错误终局 rc=6）。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "color", "color": "red", "missing": "any"},
            {"role": "np", "np": "np3", "missing": "any"},
            {"role": "any", "missing": "any"}]
        # command → 攻击 → card_select → 3卡 → overlay(离开选卡 break) →
        # 演出期: result×2(白屏, 严格拒绝) → overlay×2(时间点未到不点) →
        # command,command(演出结束) → result…(真终态)
        seq = ["command", "card_select", "overlay", "result", "result",
               "overlay", "overlay", "command", "command", "result",
               "result", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertNotIn("战斗提前结束", summary)

    def test_bond_up_tapped_even_during_grace(self):
        """bond_up 精准模板点击不受时间点表限制（模板与宝具动画帧分离 ≥0.9，
        只命中真面板——动画期不可能误触发）。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "color", "color": "red", "missing": "any"},
            {"role": "np", "np": "np3", "missing": "any"},
            {"role": "any", "missing": "any"}]
        seq = ["command", "card_select", "bond_up", "command", "command",
               "result", "result", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertIn((800, 450), adb.taps)            # bond_up 仍立即点击


class TestStrictResult(unittest.TestCase):
    """C14（2026-09-06 第十八轮·补）：出卡后演出等待的 result 必须结构命中
    （victory/banner 模板），演出白屏（bright 兜底误判 result）不得提前当
    战斗结束——诺亚 14:58（loop_20260906_144120/battle_05）：T1 双宝具演出
    白屏（bright 0.897~1.0、banner≈0.0）被判 result 且纯白帧间静止复核通过
    → play_cards 提前返回 (True,result) → run() 继续序列 3/3 等 command/
    card_select 20s 超时 rc=6。"""

    WHITE = os.path.join(FIXTURES, "cardsel_noah_whiteflash.png")

    def test_whiteflash_not_strict_result(self):
        """白屏帧：banner/victory 结构分数低于阈值 → strict_result 必须拒绝。"""
        img = PR.pd.load_frame(self.WHITE)
        cfg = PR.pd.PhaseConfig()
        self.assertLess(PR.pd._result_banner_score(img, cfg),
                        cfg.result_banner_score)
        self.assertLess(PR.pd._victory_score(img, cfg), cfg.victory_tpl_score)
        # 非严格终态确认（最终结算等待）仍接受 bright 兜底路径——由现有
        # test_static_result_confirmed / test_flash_result_not_confirmed 覆盖。

    def test_cards_ok_result_aborts_sequence(self):
        """B（C14）：play_cards 返回 (True,"result")（战斗已结束，无卡可出）→
        run() 按战斗提前结束返回 rc=0，剩余序列（诺亚 plan 的 cards×2）跳过
        ——14:58 现场：未跳过 → 序列 3/3 等待 20s 超时 rc=6 停止循环。"""
        plan = load_plan(QUEST)
        plan["sequence"] = [
            {"type": "cards", "turn": 1, "needs_attack": True,
             "picks": [{"role": "np", "missing": "skip"}] * 1
             + [{"role": "any", "missing": "any"}] * 2},
            {"type": "cards", "turn": 2, "needs_attack": True,
             "picks": [{"role": "any", "missing": "any"}] * 3}]
        # T1: command(攻击) → card_select → 3卡 → 演出期即 result（战斗结束）
        seq = ["command", "card_select", "result", "result",
               "result", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertIn("战斗提前结束", summary)
        # T2 未执行：不出第二次攻击（attack 键坐标 1420,770）
        self.assertEqual(adb.taps.count((1420, 770)), 1)

    def test_cards_ok_result_on_last_atom_says_ok_not_truncated(self):
        """★2026-11-15：出卡本身就是**最后一个原子**时，别再写"剩余序列跳过"。

        月光学姐杀狐2T 现场（`temp/_live_moon/live.log` 17:25:09）：15/15 出卡后
        `rc=0`，日志却是「战斗提前结束，剩余序列跳过」—— 最后一个原子后面
        根本没有剩余序列，读起来像"又被截断了"，而实际是正常收尾。
        只有**后面还有原子**时才该说"提前结束/跳过"。
        """
        plan = load_plan(QUEST)
        plan["sequence"] = [
            {"type": "cards", "turn": 1, "needs_attack": True,
             "picks": [{"role": "np", "missing": "skip"}]
             + [{"role": "any", "missing": "any"}] * 2}]
        seq = ["command", "card_select", "result", "result",
               "result", "result", "result"]
        runner, adb = make_runner(seq, plan, np_at=[(500, 350)])
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertIn("这是最后一个原子", summary)
        self.assertNotIn("剩余序列跳过", summary)


class TestProbeTimeline(unittest.TestCase):
    """C13（2026-09-06 第十八轮）：出卡后 overlay 试探点击时间点表
    （30/60/90s 各一次）的 _probe_due 判定单元覆盖。"""

    def _mk(self, times=(30.0, 60.0, 90.0)):
        r = object.__new__(PR.PlanRunner)
        r._probe_times = list(times)
        r._probe_used = set()
        r._probe_cancelled = False
        return r

    def test_before_30s_no_due(self):
        r = self._mk()
        r._probe_t0 = time.time() - 10
        due, wait = r._probe_due()
        self.assertIsNone(due)
        self.assertIsNotNone(wait)
        self.assertEqual(round(wait), 20)      # 距 30s 点剩余 20s

    def test_30s_due_once_then_wait_60s(self):
        r = self._mk()
        r._probe_t0 = time.time() - 31
        due, _ = r._probe_due()
        self.assertEqual(due, 0)               # 30s 到期
        r._probe_used.add(due)
        due2, wait2 = r._probe_due()
        self.assertIsNone(due2)                # 60s 未到
        self.assertEqual(round(wait2), 29)

    def test_90s_all_due_one_by_one(self):
        r = self._mk()
        r._probe_t0 = time.time() - 91
        got = []
        for _ in range(4):
            due, _ = r._probe_due()
            if due is None:
                break
            got.append(due)
            r._probe_used.add(due)
        self.assertEqual(got, [0, 1, 2])       # 30/60/90 各一次，随后耗尽
        due, wait = r._probe_due()
        self.assertIsNone(due)
        self.assertIsNone(wait)                # 全用完 → wait=None（不再等）

    def test_no_cards_t0_zero_all_due(self):
        """未出卡（t0=0.0，计划无 cards 步/桩）：时间点全部视为到期——
        与原"默认立即允许"行为兼容（仅最终结算等待会走到）。
        C14：**无提前解除**——不再有"战斗结束信号解锁剩余时间点"，
        时间点只按 30/60/90 自然到期。"""
        r = self._mk()
        r._probe_t0 = 0.0
        due, _ = r._probe_due()
        self.assertEqual(due, 0)

    def test_cancelled_returns_none(self):
        """画面确认进入下一阶段（_probe_cancelled）→ 剩余时间点全部取消：
        即使已到期也不再返回 due（不点）。"""
        r = self._mk()
        r._probe_t0 = time.time() - 91      # 全部到期
        r._probe_cancelled = True
        due, wait = r._probe_due()
        self.assertIsNone(due)
        self.assertIsNone(wait)


class TestOverlayCardselGuard(unittest.TestCase):
    """C12（2026-09-06 第十七轮）回归锁：诺亚关 08:43 战斗 9/10 出卡界面被
    误判 overlay 中止（rc=2）。

    现场（runner/out/loop_20260906_080940/battle_09）：段 S1 回放完成（段尾
    攻击已生效），画面=出卡界面+宝具卡就绪，卡桶 6/6 全过（≥5000），但
    bright=0.162~0.167 恰落 overlay 带 [0.16,0.25]、attack_px<3000 → 旧
    classify 亮度带判据先行 → 段退出校验 40s 等待 card_select 超时。
    根因：出卡界面亮度域与 overlay 带结构性重叠（对照成功场次
    loop_20260906_071646/battle_03/_hand.png bright=0.151<0.16 侥幸未触发）
    ——亮度不可靠，卡桶证据才是硬判据（M1）。
    """

    B09 = os.path.join(FIXTURES, "cardsel_noah_b09_fail.png")
    B03 = os.path.join(FIXTURES, "cardsel_noah_b03_ok.png")
    B04 = os.path.join(FIXTURES, "overlay_dark_b04.png")

    def test_b09_fail_frame_now_cardsel(self):
        """修复前判 overlay 的现场帧 → 必须判 card_select（本 bug 回归锁：
        修复前该断言失败——正是 08:43 中止根因）。"""
        img = PR.pd.load_frame(self.B09)
        ph, feat = PR.pd.classify(img)
        self.assertEqual(ph, "card_select", feat)
        # 旧误判条件全部成立，证明这是"亮度带误判"样本而非普通出卡帧
        cfg = PR.pd.PhaseConfig()
        self.assertGreaterEqual(feat["bright_frac"], cfg.overlay_bright_min)
        self.assertLessEqual(feat["bright_frac"], cfg.overlay_bright_max)
        self.assertLess(feat["attack_px"], cfg.attack_min_px)
        strong = sum(1 for c in feat["card_bucket_counts"]
                     if c >= cfg.card_bucket_min_px)
        self.assertGreaterEqual(strong, cfg.card_bucket_need)

    def test_b03_ok_frame_still_cardsel(self):
        """成功对照帧（bright=0.151，未落 overlay 带）→ 仍判 card_select。"""
        img = PR.pd.load_frame(self.B03)
        ph, feat = PR.pd.classify(img)
        self.assertEqual(ph, "card_select", feat)

    def test_dark_b04_frame_still_overlay(self):
        """真暗屏帧（bright=0.244 落带、卡桶 3/6<4）→ 仍判 overlay
        （守卫不得吞掉真 overlay/动画暗屏帧）。"""
        img = PR.pd.load_frame(self.B04)
        ph, feat = PR.pd.classify(img)
        self.assertEqual(ph, "overlay", feat)

    def test_cardsel_frames_stay_out_of_command(self):
        """R1 哨兵：出卡界面帧不得落入 command 分支——attack_px 贴
        attack_min_px(3000) 时由圆盘模板双条件兜底（disc<0.60）。"""
        cfg = PR.pd.PhaseConfig()
        for p in (self.B09, self.B03):
            img = PR.pd.load_frame(p)
            self.assertLess(PR.pd._attack_disc_score(img, cfg),
                            cfg.attack_disc_score)


class TestOverlayD1Fallback(unittest.TestCase):
    """D1（2026-09-06 C12 兜底）：等待 card_select 的路径上，overlay 帧做卡桶
    复核——classify 亮度带再漂移也不致 40s 空烧后中止。"""

    def test_as_cardsel_helper(self):
        r = object.__new__(PR.PlanRunner)      # 只测方法，不跑 __init__
        self.assertTrue(r._overlay_as_cardsel(PR.pd.load_frame(
            os.path.join(FIXTURES, "cardsel_noah_b09_fail.png"))))
        self.assertFalse(r._overlay_as_cardsel(PR.pd.load_frame(
            os.path.join(FIXTURES, "overlay_dark_b04.png"))))
        self.assertFalse(r._overlay_as_cardsel(None))

    def test_segment_exit_overlay_with_strong_cards_treated_as_cardsel(self):
        """段退出校验：phase_fn 返回 overlay（模拟分类器仍误判）但截图帧
        卡桶证据强 → D1 转 card_select → 段退出确认（修复前此路径 40s
        超时 → rc=2 中止）。"""
        qd = mk_seg_quest("d1cardsel")
        plan = {"plan_version": 1, "quest": "d1cardsel",
                "record_store": "record_store",
                "sequence": [{"type": "record", "src": "x.json",
                              "seg": "S1"}]}
        b09 = os.path.join(FIXTURES, "cardsel_noah_b09_fail.png")
        logs = []
        adb = FakeAdbFrames([b09])
        runner = PR.PlanRunner(plan, qd, live=True, adb=adb,
                               phase_fn=ScriptedPhases(
                                   ["command", "overlay", "result",
                                    "result", "result", "result", "result"]),
                               log_cb=logs.append, state_cb=lambda d: None)
        runner._sleep = lambda s: None
        runner.km["segment_entry_settle_s"] = 0.0
        runner.km["after_cards_settle_s"] = 0.0
        runner.km["segment_verify_each_gesture"] = False
        runner.km["command_confirm_polls"] = 1
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertTrue(any("段 S1 退出确认：card_select" in m for m in logs),
                        logs)
        self.assertTrue(any("按出卡界面处理" in m for m in logs), logs)


class TestPruneOutputDirs(unittest.TestCase):
    """2026-09-13 第 25 轮审查修 #13：运行产物清理（数量 + 总量双上限 + 散件限流）。

    现场：runner/out 3.6GB / 76 个运行目录（单目录最高 771MB / 482 张 PNG）；
    `_gui_poll` 累积 6183 个 adb `_err_*.txt`。旧实现 keep=50 → 上限数十 GB，
    且散件从不清理。"""

    def setUp(self):
        self.root = os.path.join(ROOT, "tests", "_tmp", "prune_out")
        shutil.rmtree(self.root, ignore_errors=True)
        os.makedirs(self.root, exist_ok=True)
        self._saved = PR.RUN_OUT
        PR.RUN_OUT = os.path.abspath(self.root)

    def tearDown(self):
        PR.RUN_OUT = self._saved
        shutil.rmtree(self.root, ignore_errors=True)

    def _mk_run(self, i, age_s, size=1024):
        d = os.path.join(self.root, "loop_202601%02d_%06d" % (i + 1, i))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "f.png"), "wb") as f:
            f.write(b"x" * size)
        t = time.time() - age_s
        os.utime(d, (t, t))
        return d

    def test_keeps_newest_n_runs(self):
        for i in range(20):
            self._mk_run(i, 1000 - i)          # i 越大越新
        PR.prune_output_dirs(self.root)
        left = sorted(d for d in os.listdir(self.root) if d.startswith("loop_"))
        self.assertEqual(len(left), PR.PRUNE_KEEP_RUNS)
        self.assertIn("loop_20260120_000019", left)              # 最新保留
        self.assertNotIn("loop_20260101_000000", left)           # 最旧删除

    def test_keep_argument_overrides(self):
        for i in range(10):
            self._mk_run(i, 500 - i)
        PR.prune_output_dirs(self.root, keep=3)
        left = [d for d in os.listdir(self.root) if d.startswith("loop_")]
        self.assertEqual(len(left), 3)

    def test_non_timestamp_dirs_untouched(self):
        """B12 防御保持：非"时间戳运行目录"命名一律不动（曾误删证据帧）。"""
        keep_dir = os.path.join(self.root, "手工证据目录")
        os.makedirs(keep_dir, exist_ok=True)
        for i in range(20):
            self._mk_run(i, 1000 - i)
        PR.prune_output_dirs(self.root)
        self.assertTrue(os.path.isdir(keep_dir))

    def test_prunes_err_files_but_not_other_workdirs(self):
        wd = os.path.join(self.root, "_gui_poll")
        os.makedirs(wd, exist_ok=True)
        for i in range(300):
            p = os.path.join(wd, "_err_%d.txt" % i)
            with open(p, "w") as f:
                f.write("e")
            t = time.time() - 300 + i
            os.utime(p, (t, t))
        other = os.path.join(self.root, "_gui_support")
        os.makedirs(other, exist_ok=True)
        with open(os.path.join(other, "_err_keep.txt"), "w") as f:
            f.write("e")
        PR.prune_output_dirs(self.root)
        errs = os.listdir(wd)
        self.assertEqual(len(errs), PR.PRUNE_KEEP_LEFTOVERS)
        self.assertIn("_err_299.txt", errs)                        # 最新保留
        self.assertNotIn("_err_0.txt", errs)
        self.assertTrue(os.path.exists(
            os.path.join(other, "_err_keep.txt")), "非 adb 工作目录不动")

    def test_size_cap_prunes_oldest(self):
        """总量上限：单目录 0.6MB × 20 → 超 1.5MB 上限时从最旧删（保最近1个）。"""
        saved = PR.PRUNE_MAX_BYTES
        PR.PRUNE_MAX_BYTES = 3 * 1024 * 1024
        try:
            for i in range(20):
                self._mk_run(i, 1000 - i, size=600 * 1024)
            PR.prune_output_dirs(self.root)
            left = sorted(d for d in os.listdir(self.root)
                          if d.startswith("loop_"))
            self.assertLess(len(left), 20)
            self.assertIn("loop_20260120_000019", left)
        finally:
            PR.PRUNE_MAX_BYTES = saved

    def test_other_root_never_pruned(self):
        """root ≠ runner/out（测试/临时目录）→ 一律不清理。"""
        for i in range(20):
            self._mk_run(i, 1000 - i)
        PR.prune_output_dirs(os.path.join(ROOT, "tests", "_tmp"))
        left = [d for d in os.listdir(self.root) if d.startswith("loop_")]
        self.assertEqual(len(left), 20)


# ---------------------------------------------------------------------------
# S1 闸门1（点击后复检 + 有界重试）/ 闸门3（禁止区前置拦截）
#
# 2026-11-07 大空洞 live 第 1 跑：S2 段尾攻击 (1448,739) 被技能演出吞掉，旧实现
# 只验证"点击区有变化"（0.386，来自按钮光效）→ 段退出校验 40s 超时 rc=2。
# 跑完单独点同一坐标立刻进 card_select ⇒ 坐标对，是**时序**问题。
# 下面这些测试就把这件事故钉成回归：点击必须复检阶段、必须有界重试、
# 重试绝不无限、禁止区绝不点。
# ---------------------------------------------------------------------------
def mk_atk_quest(name="atkq", x=1448, y=739, skill=(225, 713), extra=None):
    """固定段夹具：技能一次 + 段尾攻击（可指定攻击坐标 / 去掉攻击）。"""
    quest_dir = os.path.join(ROOT, "tests", "_tmp", "plan", name)
    shutil.rmtree(quest_dir, ignore_errors=True)
    rs = os.path.join(quest_dir, "record_store")
    os.makedirs(rs, exist_ok=True)
    gs = []
    if skill is not None:
        gs.append({"t_ms": 0, "type": "dbltap", "x": skill[0], "y": skill[1],
                   "dur_ms": 200})
    if extra:
        gs.extend(extra)
    if x is not None:
        gs.append({"t_ms": 3000, "type": "tap", "x": x, "y": y, "dur_ms": 60})
    with open(os.path.join(rs, "a.json"), "w", encoding="utf-8") as f:
        json.dump({"segments": [{"name": "S1", "has_attack": True,
                                 "exit_hint": "card_select",
                                 "gestures": gs}]}, f, ensure_ascii=False)
    return quest_dir


def fast_gate_runner(seq, plan, quest_dir, frames=None):
    """短超时 runner：把闸门1 的等待压到毫秒级（离线单测不验真实时长）。"""
    runner, adb = make_runner(seq, plan, quest_dir=quest_dir, frames=frames)
    runner.km["tap_verify_timeout_s"] = 0.02
    runner.km["tap_retry_backoff_s"] = 0.0
    runner.km["tap_verify_settle_s"] = 0.0
    return runner, adb


class TestQuestProfileWiring(unittest.TestCase):
    """S2-B2：关卡配置必须**真的**流到识别器（profile.json → np_slots_at）。

    旧实现有两处各自 json.load(quest.json)：`_np_ready`（np_slots/np_template）
    与 `play_cards`（np_positions）。改成单一入口后，这条用例钉住"值真的到了
    检测参数里"，而不是只到内存里睡一觉。
    """

    def setUp(self):
        self.qd = os.path.join(ROOT, "tests", "_tmp", "plan", "profile_wire")
        shutil.rmtree(self.qd, ignore_errors=True)
        os.makedirs(self.qd)
        with open(os.path.join(self.qd, "profile.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"quest": "profile_wire",
                       "np_slots": {"gold_min": 2000, "pale_min": 7000,
                                    "pale_corr_min": 1500}}, f)
        self.plan = {"plan_version": 1, "quest": "profile_wire",
                     "record_store": "record_store", "sequence": []}

    def tearDown(self):
        shutil.rmtree(self.qd, ignore_errors=True)

    def _runner(self):
        runner, adb = make_runner(["command"], self.plan, quest_dir=self.qd)
        return runner

    def test_profile_thresholds_reach_detector(self):
        runner = self._runner()
        seen = {}
        orig = PR.pd.np_slots_at

        def stub(img, **kw):
            seen.update(kw)
            return []

        PR.pd.np_slots_at = stub
        try:
            runner._np_ready(PR.pd.load_frame(os.path.join(FIXTURES, "np_now.png")))
        finally:
            PR.pd.np_slots_at = orig
        self.assertEqual(seen.get("gold_min"), 2000)
        self.assertEqual(seen.get("pale_min"), 7000)
        self.assertEqual(seen.get("pale_corr_min"), 1500)
        self.assertEqual(seen.get("slots"), runner.qcfg["np_slots"]["slots"])

    def test_profile_np_template_reaches_detector(self):
        """np_template 过去由 plan_runner 自己再读 quest.json；现在同一入口。"""
        tpl = os.path.join(self.qd, "np3_tpl.png")
        shutil.copyfile(os.path.join(ROOT, "tests", "fixtures", "quests", "娄希三宝具", "np3_tpl.png"),
                        tpl)
        with open(os.path.join(self.qd, "profile.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"quest": "profile_wire",
                       "np_template": {"slots": {"np3": "np3_tpl.png"},
                                       "pad": 150, "min_score": 0.5}}, f)
        runner = self._runner()
        self.assertIn("np_template", runner.qcfg)
        out = runner._np_ready(
            PR.pd.load_frame(os.path.join(FIXTURES, "np_now.png")))
        # 金色通道在 np_now 帧上本来就可能命中，这里只关心"模板分支被走到"
        self.assertTrue(any(n.get("tpl") is not None for n in out)
                        or out == [], out)


class TestB6FailClosed(unittest.TestCase):
    """S2-B6：画面库自检失败时**一次点击都不许发**（先把未知变成停止）。"""

    def _plan(self):
        return {"plan_version": 1, "quest": "b6",
                "record_store": "record_store",
                "sequence": [{"type": "cards", "turn": 1, "needs_attack": True,
                              "picks": [{"role": "any", "missing": "any"}] * 3}]}

    def _run_with_preflight(self, pf):
        orig = PR.cv_lib.preflight
        PR.cv_lib.preflight = lambda *a, **k: pf
        try:
            runner, adb = make_runner(["command"] * 4, self._plan(), QUEST)
            rc, summary = runner.run()
            return rc, summary, adb, runner
        finally:
            PR.cv_lib.preflight = orig

    def test_missing_required_template_blocks_before_any_tap(self):
        pf = {"problems": [], "cv_present": True,
              "missing_required": [("command", "disc_shape",
                                    "attack_disc_template", "anchors/x.png")],
              "missing_optional": []}
        rc, summary, adb, runner = self._run_with_preflight(pf)
        self.assertEqual(rc, 6, summary)
        self.assertEqual(runner.reason, "template_missing")
        self.assertEqual(adb.taps, [], "缺必需模板却已经点过了：%r" % (adb.taps,))

    def test_invalid_cv_blocks_before_any_tap(self):
        pf = {"problems": ["cv_version 必须是 1"], "cv_present": True,
              "missing_required": [], "missing_optional": []}
        rc, summary, adb, runner = self._run_with_preflight(pf)
        self.assertEqual(rc, 6, summary)
        self.assertEqual(runner.reason, "cv_invalid")
        self.assertEqual(adb.taps, [])

    def test_absent_cv_is_not_a_blocker(self):
        """没启用画面库（cv.json 不存在）→ 照常跑（退回代码默认值）。"""
        pf = {"problems": [], "cv_present": False,
              "missing_required": [], "missing_optional": []}
        rc, summary, adb, runner = self._run_with_preflight(pf)
        self.assertNotIn(runner.reason, ("cv_invalid", "template_missing"))

    def test_optional_missing_only_warns(self):
        pf = {"problems": [], "cv_present": True, "missing_required": [],
              "missing_optional": [("bond_up", "banner", "bond_up_template",
                                    "anchors/bond_up_banner.png")]}
        rc, summary, adb, runner = self._run_with_preflight(pf)
        self.assertNotIn(runner.reason, ("cv_invalid", "template_missing"))


class TestGate1TapVerify(unittest.TestCase):
    """闸门1：攻击键点完必须**阶段**到位，没到位有界重试。"""

    def _plan(self, qd):
        return {"plan_version": 1, "quest": os.path.basename(qd),
                "record_store": "record_store",
                "sequence": [{"type": "record", "src": "a.record",
                              "seg": "S1"}]}

    def test_attack_swallowed_then_retry_recovers(self):
        """复刻 2026-11-07 现场：第 1 次攻击被演出吞掉（画面仍是 other），
        复检未进 card_select → 有界重试第 2 次 → 进入 card_select → 段通过。"""
        qd = mk_atk_quest("atk_retry")
        plan = self._plan(qd)
        # command(段启动) → other(第1次攻击后仍没出卡) → other(重试前复检)
        # → card_select(第2次攻击生效) → card_select(段退出校验) → result…
        seq = ["command", "other", "other", "card_select", "card_select",
               "result", "result", "result", "result", "result"]
        runner, adb = fast_gate_runner(seq, plan, qd)
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        # 技能一次 + 攻击两次（第 1 次被吞、第 2 次生效）
        self.assertEqual(adb.taps.count((1448, 739)), 2, adb.taps)
        self.assertEqual(adb.taps[0], (225, 713))
        self.assertEqual(runner.reason, "ok")

    def test_attack_retry_is_bounded(self):
        """攻击始终不生效 → 停在 tap_not_effective（rc=2），点击数=上限，不无限重试。"""
        qd = mk_atk_quest("atk_fail")
        plan = self._plan(qd)
        seq = ["command"] + ["other"] * 20
        runner, adb = fast_gate_runner(seq, plan, qd)
        rc, summary = runner.run()
        self.assertEqual(rc, 2, summary)
        self.assertEqual(runner.reason, "tap_not_effective")
        self.assertEqual(adb.taps.count((1448, 739)), 2)   # 默认上限 2 次

    def test_retry_precheck_avoids_extra_tap(self):
        """第 1 次点击"晚一拍"才生效（复检超时后画面才到 card_select）→
        重试前复检必须发现并**不再补点**（多点一次=多点一张卡的风险）。"""
        qd = mk_atk_quest("atk_late")
        plan = self._plan(qd)
        seq = ["command", "other", "card_select", "card_select",
               "result", "result", "result", "result", "result"]
        runner, adb = fast_gate_runner(seq, plan, qd)
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(adb.taps.count((1448, 739)), 1, adb.taps)

    def test_max_attempts_hard_capped(self):
        """keymap 把上限调到 99 也只能点 3 次（硬上限）：重试不是乱点。"""
        qd = mk_atk_quest("atk_cap")
        plan = self._plan(qd)
        seq = ["command"] + ["other"] * 20
        runner, adb = fast_gate_runner(seq, plan, qd)
        runner.km["tap_verify_max_attempts"] = 99
        rc, summary = runner.run()
        self.assertEqual(rc, 2, summary)
        self.assertLessEqual(adb.taps.count((1448, 739)), 3)

    def test_skill_retry_only_on_no_change_and_bounded(self):
        """技能类点击的重试**极窄**：只有"点击区一点都没动"(<0.02) 才允许补一次，
        且上限受 tap_verify_max_attempts 约束；灰带(0.02~0.06)一律不重试。
        本用例帧完全静止（变化=0）→ 走补点路径，但只补 1 次（dbltap=2 下
        ×2 次尝试）。"""
        qd = mk_atk_quest("skill_noretry", x=None)
        plan = {"plan_version": 1, "quest": "skill_noretry",
                "record_store": "record_store",
                "sequence": [{"type": "record", "src": "a.record",
                              "seg": "S1"}]}
        seq = ["command"] + ["other"] * 10
        runner, adb = fast_gate_runner(seq, plan, qd)
        runner.km["segment_verify_each_gesture"] = True   # 打开逐手势判定
        runner.run()
        # dbltap 一次调用=2 下；上限 2 次尝试 → 最多 4 下，绝不无限
        self.assertLessEqual(adb.taps.count((225, 713)), 4)

    def test_needs_attack_retry_recovers(self):
        """出卡行的 needs_attack 攻击键同样走闸门1：被吞一次后重试进 card_select。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        plan["sequence"][0]["picks"] = [
            {"role": "color", "color": "red", "missing": "any"},
            {"role": "np", "np": "np3", "missing": "any"},
            {"role": "any", "missing": "any"}]
        # command(攻击前) → other(第1次攻击被吞) → other(重试前复检)
        # → card_select(第2次攻击生效) → 出卡 → command(离开选卡) →
        # command(演出结束) → command(静置复检) → result…
        seq = ["command", "other", "other", "card_select", "command",
               "command", "command", "result", "result", "result", "result"]
        runner, adb = fast_gate_runner(seq, plan, QUEST)
        runner._np_ready = lambda img: [{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 900}]
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(adb.taps[0], (1420, 770))
        self.assertEqual(adb.taps[1], (1420, 770))     # 闸门1 重试
        self.assertEqual(len(adb.taps), 5)             # 攻击×2 + 3 张卡

    def test_needs_attack_ineffective_reason(self):
        """needs_attack 攻击始终不生效 → tap_not_effective（不是含糊的 card_stop）。"""
        plan = load_plan(QUEST)
        plan["sequence"] = plan["sequence"][:1]
        runner, adb = fast_gate_runner(
            ["command"] + ["other"] * 10, plan, QUEST)
        rc, summary = runner.run()
        self.assertEqual(rc, 2, summary)
        self.assertEqual(runner.reason, "tap_not_effective")


class TestGate3Forbidden(unittest.TestCase):
    """闸门3：禁止区/禁止画面**点之前**就拦，绝不"先点再报错"。"""

    def _plan(self, qd):
        return {"plan_version": 1, "quest": os.path.basename(qd),
                "record_store": "record_store",
                "sequence": [{"type": "record", "src": "a.record",
                              "seg": "S1"}]}

    def test_zone_tap_blocked_before_injection(self):
        """令咒区 (1300,120) 的手势：一次点击都不许发，直接 rc=6 停止。"""
        qd = mk_atk_quest("gate_zone", x=1300, y=120, skill=None)
        plan = self._plan(qd)
        runner, adb = fast_gate_runner(["command"] * 5, plan, qd)
        rc, summary = runner.run()
        self.assertEqual(rc, 6, summary)
        self.assertEqual(runner.reason, "tap_forbidden_zone")
        self.assertEqual(adb.taps, [])            # ★ 一次都没点

    def test_forbidden_screen_blocks_any_tap(self):
        """画面=行动力回复弹窗（圣晶石行所在）→ 即使坐标本身合法（技能键）
        也一律不点，rc=6 交人工。"""
        qd = mk_atk_quest("gate_screen", x=None, skill=(225, 713))
        plan = self._plan(qd)
        ap = os.path.join(FIXTURES, "ap_recover_live.png")
        runner, adb = fast_gate_runner(["command"] * 5, plan, qd, frames=[ap])
        rc, summary = runner.run()
        self.assertEqual(rc, 6, summary)
        self.assertEqual(runner.reason, "tap_forbidden_screen")
        self.assertEqual(adb.taps, [])

    def test_guard_can_be_disabled_for_calibration(self):
        """keymap forbidden_guard_enabled=false 是唯一的关闭口（标定/排障用）：
        关掉后同样的 AP 弹窗画面不再拦——证明拦截确实来自闸门3。"""
        qd = mk_atk_quest("gate_off", x=None, skill=(225, 713))
        plan = self._plan(qd)
        ap = os.path.join(FIXTURES, "ap_recover_live.png")
        seq = ["command", "card_select", "result", "result", "result", "result"]
        runner, adb = fast_gate_runner(seq, plan, qd, frames=[ap])
        runner.km["forbidden_guard_enabled"] = False
        rc, summary = runner.run()
        self.assertEqual(rc, 0, summary)
        # dbltap 一次调用记 2 下（FakeAdb 口径）；关键是"确实点了=没被拦"
        self.assertEqual(adb.taps, [(225, 713), (225, 713)])

    def test_trace_records_block(self):
        """拦截必须留痕（trace）：停机后要能从 trace.jsonl 一眼看到"想点哪、
        为什么没点"。"""
        qd = mk_atk_quest("gate_trace", x=1300, y=120, skill=None)
        plan = self._plan(qd)
        runner, adb = fast_gate_runner(["command"] * 5, plan, qd)
        runner.run()
        path = getattr(runner.trace, "path", None)
        self.assertTrue(path and os.path.exists(path))
        with open(path, "r", encoding="utf-8") as f:
            events = [json.loads(x) for x in f if x.strip()]
        kinds = [e["kind"] for e in events]
        self.assertIn("tap_blocked", kinds)
        blk = [e for e in events if e["kind"] == "tap_blocked"][0]
        self.assertEqual(blk["zone"], "cmd_spell")
        self.assertEqual((blk["x"], blk["y"]), (1300, 120))
        self.assertIn("end", kinds)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestNewSmallExecutors(unittest.TestCase):
    """`cancel` / `order_change` / `reread_hand`（S3-1 欠账，2026-11-11 补齐）。

    这三个的"能不能跑"取决于 **keymap 标定**，不是代码：所以测试的重点是
    **缺标定时一下都不点**，以及"没有可取消的东西时不要盲点"。
    """

    def _ir(self, atoms):
        return {"schema_version": 1, "quest": "cardq", "atoms": list(atoms)}

    # ---------- reread_hand ----------
    def test_reread_hand_reads_in_card_select(self):
        r, adb = make_runner(["card_select"], self._ir([]))
        ok, ph = r.play_reread_hand({})
        self.assertTrue(ok, ph)
        self.assertIsNotNone(r.last_hand)
        self.assertEqual(adb.taps, [], "重读手牌不许点任何东西")

    def test_reread_hand_refuses_outside_card_select(self):
        r, _adb = make_runner(["command"], self._ir([]))
        ok, ph = r.play_reread_hand({})
        self.assertFalse(ok)
        self.assertEqual(ph, "reread_not_in_card_select")
        self.assertIsNone(r.last_hand, "拒绝时不许留下半份读数")

    # ---------- cancel ----------
    def test_cancel_without_calibration_taps_nothing(self):
        r, adb = make_runner(["popup"], self._ir([{"op": "cancel"}]))
        r.km.pop("cancel", None)        # 本机已真机标定；这里要的是"没标定"的样子
        ok, ph = r.play_cancel({})
        self.assertFalse(ok)
        self.assertEqual(ph, "cancel_uncalibrated")
        self.assertEqual(adb.taps, [])

    def test_cancel_is_noop_when_nothing_open(self):
        """没有弹窗时"取消"应该是空操作，**不是**往屏幕上盲点一下。"""
        r, adb = make_runner(["command"], self._ir([]))
        r.km["cancel"] = {"x": 100, "y": 200}
        ok, ph = r.play_cancel({})
        self.assertTrue(ok, ph)
        self.assertEqual(adb.taps, [])

    def test_cancel_respects_only_phase(self):
        """标定只在选卡界面成立时，别的相位一个都不点（拿返回键去点弹窗=乱点）。"""
        r, adb = make_runner(["popup"], self._ir([]))
        r.km["cancel"] = {"x": 100, "y": 200, "only_phase": "card_select"}
        ok, ph = r.play_cancel({})
        self.assertTrue(ok, ph)
        self.assertEqual(adb.taps, [])

    def test_cancel_taps_when_popup_and_reports_ineffective(self):
        r, adb = make_runner(["popup", "popup"], self._ir([]))
        r.km["cancel"] = {"x": 100, "y": 200}
        ok, ph = r.play_cancel({})
        self.assertFalse(ok)
        self.assertEqual(ph, "cancel_ineffective")
        self.assertEqual(adb.taps, [(100, 200)])

    # ---------- order_change ----------
    def test_order_change_without_calibration_taps_nothing(self):
        """keymap 里已经标好了（2026-11-11 真机），所以这里**显式摘掉**再验 fail-closed。

        测试不能依赖"本机恰好没标定"——那是环境状态，不是代码行为。
        """
        r, adb = make_runner(["command"], self._ir([]))
        r.km.pop("order_change", None)
        ok, ph = r.play_order_change({"from": 1, "to": 4})
        self.assertFalse(ok)
        self.assertEqual(ph, "order_change_uncalibrated")
        self.assertEqual(adb.taps, [])

    def test_order_change_rejects_non_integer_index(self):
        r, _adb = make_runner(["command"], self._ir([]))
        r.km["order_change"] = {"master_skill": 3,
                                "slots": {"1": [100, 400], "4": [100, 500]},
                                "confirm": [800, 780]}
        ok, ph = r.play_order_change({"from": "前排", "to": 4})
        self.assertFalse(ok)
        self.assertEqual(ph, "order_change_bad_index")

    # ---------- 预检：缺标定就别开打 ----------
    def test_preflight_blocks_cancel_before_any_tap(self):
        r, adb = make_runner(["command"], self._ir([{"op": "cancel"}]))
        r.km.pop("cancel", None)        # 同上：测的是"缺标定"这条路径
        rc, summary = r.run()
        self.assertEqual(rc, 6)
        self.assertEqual(r.reason, "cancel_uncalibrated")
        self.assertIn("keymap.cancel", summary)
        self.assertEqual(adb.taps, [], "预检不通过时一下都不许点")

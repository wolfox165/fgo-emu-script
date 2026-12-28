# -*- coding: utf-8 -*-
"""S3-4b 后半（第二、三步）：「战斗场次 N/M」接进执行器 —— 观测 + 分歧即停。

两个阶段，分开看
----------------
1. **观测**（2026-11-13 第一步）：读出 `wave` 事件写 trace，一次点击都不发、
   一次截图都不额外拍（复用调用方已经拿到的那一帧）。
2. **分歧即停**（2026-11-13 改，用户拍板）：读出的事件交给 `_wave_diverged()`
   判「计划是不是已经落后于现实」，是才停。

为什么不是「读到 next 就干预」
------------------------------
真机 trace（`temp/_live_run2/trace.jsonl`）里 3 条 `next` 全部落在 `pick`
之后、下一回合第一个技能之前：`seq2 pick → seq3(next 2/3) → seq8 next 3/3`。
那个位置本来就是「上一个回合出完卡、换面」的时刻，**计划与现实一致**，
这时候跳过剩余原子反而会跳掉下一面的技能。

真正的故障是另一种：**本回合还没出卡，面已经换了**。那时剩余原子的技能 CD、
目标、敌人全是按旧面写的，继续点就是拿金卡 CD 和错误目标去赌。

钉死五件事
----------
1. 读得出就落 `wave` 事件（`first`/`next`/`back` 才落，`same`/`unknown` 不落）；
2. 读不出/没有帧/任何异常 → 不抛、不发点击、**不算分歧**（未知 ≠ 否定）；
3. 默认**不额外截图**（每一步多拍一帧，真机 20 步就是 6~12 秒的纯开销）；
4. `_wave_diverged` 的真值表：只有「不是 `pick` 却换了面」和 `back` 才算分歧；
5. `run()` 里 `_observe_wave` 的返回值**只许喂给 `_wave_diverged`**（AST 守卫：
   别处再冒出 `if self._observe_wave(...) == "next":` 就红）。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'anchors')
import ast
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import phase_detect as pd              # noqa: E402
import plan_runner as PR               # noqa: E402

#: 有 HUD 的真机帧（读数见下）——全部来自 tests/fixtures，work/ 不入库。
W12 = os.path.join(FIXTURES, "hud_wave_1of2_20260901.jpg")          # 1/2
W13 = os.path.join(FIXTURES, "cardsel_fan_20261108.png")            # 1/3
W23 = os.path.join(FIXTURES, "select_target_modal_20261108.png")    # 2/3
W33 = os.path.join(FIXTURES, "master_panel_open_20261108.png")      # 3/3
#: 没有战斗 HUD 的画面（读不出 → 必须返回 None，不是瞎猜一个数）
NO_HUD = os.path.join(FIXTURES, "result_page_live.png")


def _img(path):
    img = pd.load_frame(path)
    assert img is not None, path
    return img


def make_min_runner(img=None, wave=True):
    """只造 `_observe_wave` 需要的那几个属性（不跑 __init__）。"""
    r = PR.PlanRunner.__new__(PR.PlanRunner)
    r._wave_on = wave
    r.wave = None
    r.wave_reading = None
    r.waves_seen = []
    r._last_img = img
    r.logs = []
    r.events = []
    r._log = lambda m: r.logs.append(m)
    r._trace = lambda kind, **kw: r.events.append((kind, kw))
    # 任何点击/截图都记下来：观测层一次都不许碰它们。
    r.taps = []
    r.snaps = []
    r._tap = lambda x, y, tag="", img=None: r.taps.append((x, y)) or True
    r._snap = lambda name: r.snaps.append(name) or None
    r._frame = lambda name="_poll.png": r.snaps.append(name) or None
    return r


class TestObserveWave(unittest.TestCase):
    """`_observe_wave` 本身：读出、落事件、不发点击、不补截图。"""

    def test_first_reading_logs_event(self):
        r = make_min_runner(_img(W12))
        ev = r._observe_wave(tag="before:pick")
        self.assertEqual(ev, "first")
        self.assertEqual(len(r.events), 1)
        kind, kw = r.events[0]
        self.assertEqual(kind, "wave")
        self.assertEqual((kw["num"], kw["den"], kw["event"]), (1, 2, "first"))
        self.assertEqual(kw["tag"], "before:pick")
        # 分数也进 trace：读错时能直接看出是哪一位没把握
        for k in ("num_score", "den_score"):
            self.assertIn(k, kw)
        self.assertEqual(r.waves_seen, [1])

    def test_same_reading_is_silent(self):
        """同一面里连续读同一对数字：只落第一条，后面不落（否则 trace 灌满）。"""
        r = make_min_runner(_img(W12))
        r._observe_wave()
        r._last_img = _img(W12)
        for _ in range(5):
            self.assertEqual(r._observe_wave(), "same")
        self.assertEqual(len(r.events), 1, "same 不该再落事件")

    def test_next_reading_logs_and_records(self):
        """同分母、分子 +1 = 真「进下一面」（`next`）。"""
        r = make_min_runner(_img(W13))          # 1/3
        self.assertEqual(r._observe_wave(), "first")
        r._last_img = _img(W23)                 # 2/3
        self.assertEqual(r._observe_wave(), "next")
        self.assertEqual(r.waves_seen, [1, 2])
        self.assertEqual(len(r.events), 2)

    def test_denominator_change_is_not_next(self):
        """分母变了 = 换了一场战斗，不是「进下一面」。"""
        r = make_min_runner(_img(W12))          # 1/2
        r._observe_wave()
        r._last_img = _img(W23)                 # 2/3
        self.assertEqual(r._observe_wave(), "first")
        self.assertEqual(r.waves_seen, [1, 2])

    def test_no_hud_logs_nothing(self):
        r = make_min_runner(_img(NO_HUD))
        # 读不出 → tracker 回 "unknown"（不是 None：None 只表示"这条通道没开"）
        self.assertEqual(r._observe_wave(), "unknown")
        self.assertEqual(r.events, [], "读不出不该落 wave 事件")
        self.assertEqual(r.waves_seen, [])

    def test_no_frame_is_not_an_error(self):
        """没有帧（第一次决策前、dry 模式）→ 返回 None，不补拍、不抛。"""
        r = make_min_runner(None)
        self.assertIsNone(r._observe_wave())
        self.assertEqual(r.snaps, [], "观测层不许自己截图")
        self.assertEqual(r.events, [])

    def test_never_taps_and_never_screenshots(self):
        for path in (W12, W13, W23, W33, NO_HUD):
            r = make_min_runner(_img(path))
            r._observe_wave()
            r._observe_wave()
            self.assertEqual(r.taps, [], "观测层不许点任何东西：%s" % path)
            self.assertEqual(r.snaps, [], "观测层不许自己截图：%s" % path)

    def test_disabled_is_noop(self):
        r = make_min_runner(_img(W13), wave=False)
        self.assertIsNone(r._observe_wave())
        self.assertIsNone(r.wave, "关掉时连 tracker 都不该建")
        self.assertEqual(r.events, [])

    def test_garbage_image_does_not_raise(self):
        """坏图/空图：异常必须被吞掉（观测层坏了不能把战斗搞停）。"""
        r = make_min_runner()
        r.wave = PR.hud_wave.WaveTracker()
        for bad in (None, object(), __import__("numpy").zeros((0, 0, 3), "uint8")):
            r._last_img = bad
            # 不抛就行；返回 "unknown"（没帧则直接 None）
            self.assertIn(r._observe_wave(), (None, "unknown"))

    def test_bare_instance_without_init(self):
        """`__new__` 造的替身（没有 `_wave_on`/`waves_seen`）也必须安全返回。"""
        r = PR.PlanRunner.__new__(PR.PlanRunner)
        r._log = lambda m: None
        r._trace = lambda *a, **k: None
        self.assertIsNone(r._observe_wave())


class TestWaveDiverged(unittest.TestCase):
    """`_wave_diverged` 的真值表——整个策略就压在这 8 行上。"""

    def test_next_after_pick_is_normal(self):
        """上个回合出完卡本来就该换面：这是**应该发生**的，不算分歧。"""
        self.assertFalse(PR.PlanRunner._wave_diverged("next", "pick"))

    def test_next_within_two_steps_of_pick_is_normal(self):
        """2026-12-03：换面读数会**晚到一拍**（出卡那步 HUD 还是旧面）。

        真机上 `pick` 之后紧跟一个技能原子时才读到 `next`——这是同一个换面
        事件，不是分歧。放宽到「上两步之内出现过 pick」。
        """
        for prev2 in ("pick",):
            for prev in ("use_servant_skill", "use_master_skill", "macro",
                         "wait_phase", "cancel", "order_change",
                         "select_enemy", "reread_hand", "include", None):
                self.assertFalse(
                    PR.PlanRunner._wave_diverged("next", prev, prev2),
                    "上两步是 %r、上一步 %r 之后换面是晚到，不该算分歧"
                    % (prev2, prev))

    def test_next_without_pick_is_divergence(self):
        """本回合还有技能没打，面却换了 → 剩余原子按旧面写的 → 停。"""
        for op in ("use_servant_skill", "use_master_skill", "macro",
                   "wait_phase", "cancel", "order_change", "select_enemy",
                   "reread_hand", "include", None):
            self.assertTrue(PR.PlanRunner._wave_diverged("next", op),
                            "上一步 %r 之后换面必须算分歧" % (op,))
            # 上两步也不是 pick ⇒ 确实跳过了整回合的技能，照样停。
            self.assertTrue(
                PR.PlanRunner._wave_diverged("next", op, "use_servant_skill"),
                "上两步 %r / 上一步 %r 之后换面必须算分歧" % (op, op))

    def test_back_is_always_divergence(self):
        """面数往回走，任何情况下都不是正常现场。"""
        for op in ("pick", "use_servant_skill", None):
            self.assertTrue(PR.PlanRunner._wave_diverged("back", op))

    def test_quiet_events_never_diverge(self):
        """`first`/`same`/`unknown`/None：读不出或没变，一律不干预。"""
        for ev in ("first", "same", "unknown", None):
            for op in ("pick", "use_servant_skill", None):
                self.assertFalse(PR.PlanRunner._wave_diverged(ev, op),
                                 "%r/%r 不该算分歧" % (ev, op))


class HUDAdb:
    """`screencap` 按脚本依次吐出不同帧（HUD 读数可控）；点击只记录不注入。"""

    def __init__(self, frames):
        self.frames = list(frames)
        self.n = 0
        self.taps = []
        self.dry_run = False

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))

    def dbltap(self, x, y, gap_ms=120):
        self.tap(x, y)
        self.tap(x, y)

    def swipe(self, *a, **k):
        pass

    def keyevent(self, code):
        pass

    def screencap(self, path):
        f = self.frames[min(self.n, len(self.frames) - 1)]
        self.n += 1
        shutil.copyfile(f, path)
        return path


def _wait_atoms(n):
    return [{"op": "wait_phase", "phases": ["command"], "timeout_s": 5}
            for _ in range(n)]


def make_run_runner(frames, phases, atoms, wave=True):
    """跑 `run()` 的最小执行器：HUD 帧可控、相位脚本化、延时不真实等待。

    `live=False`（dry）：序列跑完不会去等 300s 的结算画面——这几条测试只验
    「读到分歧时停不停」，不需要真的把战斗推完。
    """
    plan = {"schema_version": 1, "quest": "wavefixture", "atoms": atoms}
    adb = HUDAdb(frames)
    r = PR.PlanRunner(plan, quest_dir=os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞"),
                      live=False, adb=adb,
                      phase_fn=lambda img: (phases.pop(0) if len(phases) > 1
                                            else phases[0],
                                            {"attack_px": 0, "bright_frac": 0.2,
                                             "card_bucket_counts": [0] * 6}),
                      log_cb=lambda m: None, state_cb=lambda d: None,
                      wave=wave)
    r._sleep = lambda s: None
    r.km["command_confirm_polls"] = 1
    r.km["after_cards_settle_s"] = 0.0
    return r, adb


class TestRunStopsOnDivergence(unittest.TestCase):
    """`run()` 级：真读到「不是 pick 却换面」时必须停，且一下都不点。"""

    def test_stops_with_wave_boundary_unexpected(self):
        # 3 个 wait_phase：第 1 步之前没有帧（_last_img=None）；
        # 第 1 步轮询到 1/3；第 2 步用 1/3 建立基准并轮询到 2/3；
        # 第 3 步采样到 2/3 → next，而上一步是 wait_phase → 分歧 → 停。
        r, adb = make_run_runner(frames=[W13, W23],
                                 phases=["command"], atoms=_wait_atoms(3))
        rc, summary = r.run()
        self.assertEqual(rc, 2, summary)
        self.assertEqual(r.reason, "wave_boundary_unexpected")
        self.assertIn("面边界分歧", summary)
        self.assertEqual(adb.taps, [], "分歧时不许再点任何东西")

    def test_no_wave_flag_disables_the_check(self):
        """`--no-wave`：同一批帧、同一序列，不许停（观测层被关掉）。"""
        r, _adb = make_run_runner(frames=[W13, W23],
                                  phases=["command"], atoms=_wait_atoms(3),
                                  wave=False)
        rc, summary = r.run()
        self.assertNotEqual(r.reason, "wave_boundary_unexpected", summary)

    def test_same_wave_never_stops(self):
        """同一面里反复读同一个数：全程不停。"""
        r, _adb = make_run_runner(frames=[W13, W13],
                                  phases=["command"], atoms=_wait_atoms(3))
        rc, summary = r.run()
        self.assertNotEqual(r.reason, "wave_boundary_unexpected", summary)

    def test_late_next_one_step_after_pick_does_not_stop(self):
        """★ 2026-12-03：复现「第二面就不动了」的真机时间线。

        `娄希三宝具` 2026-11-24 09:14 那次：出卡（`pick`）刚点完，HUD 还显示
        旧面 1/3；**下一个**原子（技能）之前再读，才读到 2/3。此时紧邻上一步
        已经是 `use_servant_skill`、上两步才是 `pick`——旧判据在这里停手（rc=2）。
        新判据把「上两步之内有 pick」当成同一次换面，**不许停**。

        序列刻意摆成 `wait / pick / wait / wait`：第 4 步时 prev_op 是
        `wait_phase`（≠ pick）、prev2 才是 `pick`，正好卡在放宽的那一格上。
        """
        atoms = [{"op": "wait_phase", "phases": ["command"], "timeout_s": 5},
                 {"op": "pick", "turn": 1,
                  "slots": [{"role": "any"}, {"role": "any"},
                            {"role": "any"}]},
                 {"op": "wait_phase", "phases": ["command"], "timeout_s": 5},
                 {"op": "wait_phase", "phases": ["command"], "timeout_s": 5}]
        # 第 1 步建立 1/3 基准；第 2、3 步仍是 1/3（same）；
        # 第 4 步读到 2/3 → next，上一步 wait_phase、上两步 pick ⇒ 放行。
        # `_last_img` 比当前步**晚一拍**：第 4 步读到的是第 3 步拍的帧。
        r, _adb = make_run_runner(frames=[W13, W13, W23, W13],
                                  phases=["command"], atoms=atoms)
        r.run()
        self.assertNotEqual(r.reason, "wave_boundary_unexpected",
                            "pick 之后晚一拍的换面读数不该停")

    def test_two_steps_past_pick_still_stops(self):
        """放宽只到「上两步」为止：再往后就真是跳了整回合，必须停。"""
        atoms = [{"op": "wait_phase", "phases": ["command"], "timeout_s": 5},
                 {"op": "pick", "turn": 1,
                  "slots": [{"role": "any"}, {"role": "any"},
                            {"role": "any"}]},
                 {"op": "wait_phase", "phases": ["command"], "timeout_s": 5},
                 {"op": "wait_phase", "phases": ["command"], "timeout_s": 5},
                 {"op": "wait_phase", "phases": ["command"], "timeout_s": 5}]
        # 第 5 步读到 2/3：上一步、上两步都不是 pick（pick 在上三步）→ 停。
        r, adb = make_run_runner(frames=[W13, W13, W13, W23, W13],
                                 phases=["command"], atoms=atoms)
        rc, summary = r.run()
        self.assertEqual(rc, 2, summary)
        self.assertEqual(r.reason, "wave_boundary_unexpected")
        self.assertEqual(adb.taps, [])


class TestRunWiring(unittest.TestCase):
    """`run()` 的接线：调用点在每步之前，返回值**只喂给 `_wave_diverged`**。"""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "runner", "plan_runner.py"),
                  "r", encoding="utf-8") as f:
            cls.src = f.read()
        cls.tree = ast.parse(cls.src)

    def _method(self, name):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return node
        raise AssertionError("找不到方法 %s" % name)

    def test_run_calls_observe_wave(self):
        run = self._method("run")
        hits = [n for n in ast.walk(run)
                if isinstance(n, ast.Call)
                and getattr(n.func, "attr", "") == "_observe_wave"]
        self.assertEqual(len(hits), 1, "run() 里应当有且只有一次 _observe_wave")

    def test_observe_wave_result_only_feeds_the_judge(self):
        """**这是「不许多长出别的控制流」的机器守卫**。

        允许的唯一形态是 `self._wave_diverged(self._observe_wave(...), prev)`。
        一旦有人在别处写 `if self._observe_wave(...) == "next":`、
        或者把读数单独赋给别的变量再拿去做判断，这条就红——因为那些分支
        都没有设计过（见模块 docstring）。
        """
        run = self._method("run")
        obs = [n for n in ast.walk(run)
               if isinstance(n, ast.Call)
               and getattr(n.func, "attr", "") == "_observe_wave"]
        self.assertEqual(len(obs), 1)
        judged = [n for n in ast.walk(run)
                  if isinstance(n, ast.Call)
                  and getattr(n.func, "attr", "") == "_wave_diverged"]
        self.assertTrue(judged, "run() 里没有 _wave_diverged 调用")
        ok = any(any(a is obs[0] for a in n.args) for n in judged)
        self.assertTrue(ok, "`_observe_wave` 的返回值没有直接喂给 `_wave_diverged`")

    def test_judge_receives_the_previous_two_ops(self):
        """`_wave_diverged` 要拿到「上一步」和「上两步」两个 op。

        放宽成「上两步之内有 pick」之后必须把 `seq[i-3]` 也取出来传进去，
        否则放宽的那一半永远拿不到数据、等于没改。
        """
        run = self._method("run")
        judged = [n for n in ast.walk(run)
                  if isinstance(n, ast.Call)
                  and getattr(n.func, "attr", "") == "_wave_diverged"]
        self.assertTrue(judged)
        self.assertTrue(any(len(n.args) >= 3 for n in judged),
                        "`_wave_diverged` 只收到了两个实参，"
                        "上两步的 op 没有传进去")

    def test_observe_wave_is_not_used_elsewhere(self):
        """只有 `run()` 调用它（别在 play_xxx 里乱插：那些地方每拍都截图）。"""
        callers = set()
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and \
                        getattr(sub.func, "attr", "") == "_observe_wave":
                    callers.add(node.name)
        self.assertEqual(callers, {"run"}, "意外调用点：%s" % (sorted(callers),))

    def test_prev_op_is_looked_up_before_current_step(self):
        """`prev_op` 必须取 `seq[i - 2]`（上一步），不是当前步。"""
        self.assertIn("seq[i - 2]", self.src)


class TestReasonRegistered(unittest.TestCase):
    """新 reason code 必须登记（未登记的 code 会 KeyError，fail-closed）。"""

    def test_reason_exists_and_is_failure(self):
        import reasons as RS
        self.assertIn("wave_boundary_unexpected", RS.all_codes())
        info = RS.REASONS["wave_boundary_unexpected"]
        self.assertEqual(info.legacy_rc, 2)
        self.assertTrue(info.title.strip())
        self.assertTrue(info.hint.strip())
        self.assertTrue(RS.is_failure("wave_boundary_unexpected"))

    def test_hint_mentions_plan_check(self):
        """hint 要告诉现场怎么办：回合数与面数不一致怎么离线查。"""
        import reasons as RS
        hint = RS.REASONS["wave_boundary_unexpected"].hint
        self.assertIn("quest_data", hint)


class TestCli(unittest.TestCase):
    """`--no-wave` 开关存在且默认开。"""

    def test_flag_exists_and_defaults_to_on(self):
        with open(os.path.join(ROOT, "runner", "plan_runner.py"),
                  "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn('"--no-wave"', src)
        self.assertIn("wave=not args.no_wave", src)

    def test_constructor_default_is_on(self):
        import inspect
        sig = inspect.signature(PR.PlanRunner.__init__)
        self.assertTrue(sig.parameters["wave"].default)


if __name__ == "__main__":
    unittest.main()

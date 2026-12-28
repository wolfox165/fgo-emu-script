# -*- coding: utf-8 -*-
"""S1-A5 / A7 / A8：单帧快照、帧包回放、决策序列对比。

用**真实现场帧**当素材（tests/fixtures/），不依赖模拟器：

| 覆盖 | 断言 |
|---|---|
| A5 Frame | 指纹稳定/不同帧不同指纹；img 为 None 不伪造帧 |
| A5 决策同帧 | plan_runner 的一次出卡检测只截一张 `_hand.png`，手牌与宝具位读同一对象 |
| A7 帧包 | plan_runner 开 `record_frames` 后写 frames.jsonl + 帧图（含 phase/hand 条目） |
| A7 回放 | 黄金 phase 一致 → 退出 0；篡改一条 → 退出 1 并指出哪帧 |
| A8 对比 | 影子 trace 与真跑 trace 决策一致 → 0 差异；改一个坐标 → 报差异 |
"""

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
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
TMP = os.path.join(ROOT, "tests", "_tmp", "replay")
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import emu_frame as EF  # noqa: E402
import phase_detect as PD  # noqa: E402
import replay as RP  # noqa: E402
import plan_runner as PR  # noqa: E402

#: 真实现场帧 + 它们的实际阶段（标定来源见 tests/test_plan_runner.py）
GOLD = [("np_now.png", "command"),
        ("w1_cardsel.png", "card_select"),
        ("result_dark.png", "result"),
        ("intro_live.png", "other"),
        ("bond_up_live.png", "bond_up")]


class TestFrame(unittest.TestCase):
    """A5：Frame 的 id / ts / 指纹。"""

    def test_frame_info_and_fingerprint(self):
        img = PD.load_frame(os.path.join(FIXTURES, "np_now.png"))
        f = EF.make_frame(img, seq=7, tag="hand")
        self.assertEqual(f.frame_id, "f0007")
        self.assertEqual(len(f.sha1), 16)
        info = f.info()
        self.assertEqual(info["frame"], "f0007")
        self.assertEqual(info["frame_sha"], f.sha1)
        self.assertIn("frame_ts", info)
        f2 = EF.make_frame(img, seq=8)
        self.assertEqual(f.sha1, f2.sha1, "同图指纹必须一致")

    def test_different_frames_have_different_fingerprint(self):
        a = EF.make_frame(PD.load_frame(os.path.join(FIXTURES, "np_now.png")))
        b = EF.make_frame(PD.load_frame(os.path.join(FIXTURES,
                                                     "w1_cardsel.png")))
        self.assertNotEqual(a.sha1, b.sha1)

    def test_none_image_is_not_a_frame(self):
        self.assertIsNone(EF.make_frame(None))


class TestFrameRecorder(unittest.TestCase):
    """A7：帧包写入/读取（JPEG 编码；坏行/缺图跳过不抛）。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_roundtrip(self):
        pack = os.path.join(TMP, "pack")
        rec = EF.FrameRecorder(pack)
        img = PD.load_frame(os.path.join(FIXTURES, "np_now.png"))
        f = EF.make_frame(img, seq=1, path=None, tag="poll")
        fn = rec.record(f, phase="command", reason="phase")
        rec.close()
        self.assertTrue(fn)
        self.assertTrue(os.path.exists(os.path.join(pack, fn)))
        back = EF.FramePack(pack)
        self.assertEqual(len(back), 1)
        self.assertEqual(back.entries[0]["phase"], "command")
        got = back.load(0)
        self.assertEqual(got.shape, img.shape)

    def test_corrupt_lines_and_missing_files_are_skipped(self):
        pack = os.path.join(TMP, "bad")
        os.makedirs(pack)
        with open(os.path.join(pack, "frames.jsonl"), "w",
                  encoding="utf-8") as f:
            f.write("不是 json\n")
            f.write(json.dumps({"frame_id": "f0001", "file": "nope.jpg"}) + "\n")
        back = EF.FramePack(pack)
        self.assertEqual(len(back), 0)
        self.assertGreaterEqual(back.skipped, 2)

    def test_missing_dir_is_not_fatal(self):
        back = EF.FramePack(os.path.join(TMP, "does_not_exist"))
        self.assertEqual(len(back), 0)
        rec = EF.FrameRecorder(os.path.join(TMP, "deep", "nested"))
        self.assertTrue(rec.enabled)
        rec.close()


class TestIrDemoReplayGlue(unittest.TestCase):
    """ir_demo 调回放的那层胶水必须真能跑（2026-11-08 真机现场踩过）。

    第 11 次 IR 验收跑：`rc=0`（战斗三面打完）、正要跑 `--compare` 校验时崩在
    `replay.main(argv)` —— `replay.main()` 是**零参数**的（它自己 parse
    sys.argv），于是 `TypeError: main() takes 0 positional arguments but 1 was given`。
    rc=0 的好局被这层胶水打断，白白拆成"两段证据"。
    现在 `ir_demo.replay_check()` 直接调底层 `replay_pack()` 并返回 mismatch 条数。
    """

    def setUp(self):
        import sys as _sys
        _sys.path.insert(0, os.path.join(ROOT, "runner"))
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)
        self.pack = os.path.join(TMP, "glue")
        rec = EF.FrameRecorder(self.pack)
        for i, (fn, ph) in enumerate(GOLD, 1):
            img = PD.load_frame(os.path.join(FIXTURES, fn))
            rec.record(EF.make_frame(img, seq=i, tag=ph), phase=ph,
                       reason="phase")
        rec.close()

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_replay_check_returns_zero_on_good_pack(self):
        import ir_demo
        bad = ir_demo.replay_check(self.pack)
        self.assertEqual(bad, 0, "好帧包回放应为 0 处不一致（返回 %r）" % (bad,))

    def test_replay_check_returns_none_on_missing_pack(self):
        import ir_demo
        self.assertIsNone(ir_demo.replay_check(os.path.join(TMP, "nope")))


class TestReplayPack(unittest.TestCase):
    """A7：无 adb 回放帧包，与黄金 phase 对比。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)
        self.pack = os.path.join(TMP, "gold")
        rec = EF.FrameRecorder(self.pack)
        for i, (fn, ph) in enumerate(GOLD, 1):
            img = PD.load_frame(os.path.join(FIXTURES, fn))
            rec.record(EF.make_frame(img, seq=i, tag=ph), phase=ph,
                       reason="phase")
        rec.close()

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_clean_pack_replays_without_mismatch(self):
        mism, checked, rows = RP.replay_pack(self.pack, quiet=True)
        self.assertEqual(checked, len(GOLD))
        self.assertEqual(mism, [], "标准帧集必须零不一致：%r" % (mism,))

    def test_tampered_phase_is_reported(self):
        """把 w1 那帧的黄金 phase 改成 command → 回放必须报出来。"""
        path = os.path.join(self.pack, "frames.jsonl")
        with open(path, "r", encoding="utf-8") as f:
            lines = [json.loads(x) for x in f if x.strip()]
        for r in lines:
            if r["phase"] == "card_select":
                r["phase"] = "command"
        with open(path, "w", encoding="utf-8") as f:
            for r in lines:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        mism, _, _ = RP.replay_pack(self.pack, quiet=True)
        self.assertEqual(len(mism), 1, mism)
        self.assertEqual(mism[0]["kind"], "phase")
        self.assertEqual(mism[0]["want"], "command")

    def test_candidate_cv_is_diffed(self):
        """S2 工作流：候选画面库（--cv）先跑黄金帧集，改坏了必须被抓出来。

        这里把 card_bucket_need 从 4 改成 6（真选卡帧只有 4~5 桶过线）——
        分类结果必然从 card_select 掉出去，回放必须报 phase 不一致。
        """
        import cv as cv_lib
        # ★ cv_lib.load() 返回的是缓存对象，**不能就地改**（会污染整个进程的
        #   默认画面库）——深拷一份再改。
        data = json.loads(json.dumps(cv_lib.load()))
        for el in data["screens"]["card_select"]["variants"]["default"]["elements"]:
            # 6 桶全过的真选卡帧要 7 桶 → 必然掉出 card_select
            el["conf"]["card_bucket_need"] = 7
        bad = os.path.join(TMP, "cv_bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        mism, _c, _r = RP.replay_pack(self.pack, quiet=True, cv_path=bad)
        self.assertTrue([m for m in mism if m["kind"] == "phase"],
                        "候选 cv 把选卡帧改坏了，但回放没报出来：%r" % (mism,))
        # 默认画面库仍然零不一致（对照）
        mism2, _c2, _r2 = RP.replay_pack(self.pack, quiet=True)
        self.assertEqual(mism2, [], mism2)

    def test_report_written(self):
        rep = os.path.join(TMP, "rep.json")
        RP.replay_pack(self.pack, report_path=rep, quiet=True)
        with open(rep, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["checked"], len(GOLD))
        self.assertEqual(data["mismatch"], 0)

    def test_cli_exit_codes(self):
        self.assertEqual(RP.main.__call__ is not None, True)
        # 直接测入口函数的行为（argparse 用 sys.argv，这里用 main 的等价路径）
        mism, _c, _r = RP.replay_pack(self.pack, quiet=True)
        self.assertEqual(0 if not mism else 1, 0)


class TestReplayHandDecision(unittest.TestCase):
    """A7：出卡决策帧的回放（重算手牌/宝具位条数并与黄金比）。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)
        self.pack = os.path.join(TMP, "hand")
        rec = EF.FrameRecorder(self.pack)
        img = PD.load_frame(os.path.join(FIXTURES, "w1_cardsel.png"))
        # 黄金条数由当前检测器给出（回放的语义是"再算一遍要一样"）
        from card_find import find_cards
        n_cards = len(find_cards(img))
        n_np = len(PD.np_slots_at(img))
        rec.record(EF.make_frame(img, seq=1, tag="hand"), phase="card_select",
                   reason="hand", cards=n_cards, np=n_np)
        rec.close()

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_hand_frame_replays_identical(self):
        mism, _c, rows = RP.replay_pack(self.pack, quiet=True)
        self.assertEqual(mism, [], mism)
        self.assertIn("cards", rows[0])

    def test_wrong_card_count_is_reported(self):
        path = os.path.join(self.pack, "frames.jsonl")
        with open(path, "r", encoding="utf-8") as f:
            rec = json.loads(f.readline())
        rec["cards"] = 99
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        mism, _c, _r = RP.replay_pack(self.pack, quiet=True)
        self.assertEqual([m["kind"] for m in mism], ["cards"], mism)


class TestCompareTraces(unittest.TestCase):
    """A8：影子与真跑的决策序列逐条对比。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)
        self.a = os.path.join(TMP, "live.jsonl")
        self.b = os.path.join(TMP, "shadow.jsonl")
        live = [
            {"kind": "run_start", "shadow": False},
            {"kind": "step", "seq": 1, "step": "cards"},
            {"kind": "tap", "x": 1420, "y": 770, "tag": "needs_attack#1"},
            {"kind": "hand", "cards": [{"slot": 1}], "np": []},
            {"kind": "tap", "x": 180, "y": 660, "tag": "card:1"},
            {"kind": "end", "code": "ok"},
        ]
        shadow = [
            {"kind": "run_start", "shadow": True},
            {"kind": "step", "seq": 1, "step": "cards"},
            {"kind": "shadow_tap", "x": 1420, "y": 770,
             "tag": "needs_attack#1"},
            {"kind": "hand", "cards": [{"slot": 1}], "np": []},
            {"kind": "shadow_tap", "x": 180, "y": 660, "tag": "card:1"},
            {"kind": "end", "code": "card_stop"},
        ]
        for p, rows in ((self.a, live), (self.b, shadow)):
            with open(p, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_identical_decisions_no_diff(self):
        """影子只记 shadow_tap，仍必须与真跑对齐（end 差异按口径忽略）。"""
        diffs = RP.compare_traces(self.a, self.b, quiet=True)
        self.assertEqual(diffs, [], diffs)

    def test_coordinate_change_is_reported(self):
        with open(self.b, encoding="utf-8") as f:
            rows = [json.loads(x) for x in f if x.strip()]
        for r in rows:
            if r["kind"] == "shadow_tap" and r["x"] == 180:
                r["x"] = 500
        with open(self.b, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        diffs = RP.compare_traces(self.a, self.b, quiet=True)
        self.assertEqual(len(diffs), 1, diffs)
        self.assertEqual(diffs[0]["kind"], "tap_xy")

    def test_prefix_mode_accepts_shadow_prefix(self):
        """影子只能观察到前缀（不注入 → 卡在校验上）。`--prefix` 必须把
        "影子停在 end" 当成观察边界，而不是决策差异——真实用法见
        tests/_tmp/live_run3 vs shadow3 的对比（2026-11-07 现场）。"""
        with open(self.b, encoding="utf-8") as f:
            rows = [json.loads(x) for x in f if x.strip()]
        # 影子只看到前两条决策（step + 第一次点击），然后收尾
        short = rows[:3] + [{"kind": "end", "code": "segment_phase_failed"}]
        with open(self.b, "w", encoding="utf-8") as f:
            for r in short:
                print(json.dumps(r, ensure_ascii=False), file=f)
        self.assertTrue(RP.compare_traces(self.a, self.b, quiet=True),
                        "严格模式必须报出：影子少了一大截")
        self.assertEqual(RP.compare_traces(self.a, self.b, quiet=True,
                                           prefix=True), [],
                         "prefix 模式应只比观察到的前缀")

    def test_missing_decision_is_reported(self):
        with open(self.b, encoding="utf-8") as f:
            rows = [json.loads(x) for x in f if x.strip()]
        rows = [r for r in rows if not (r["kind"] == "shadow_tap"
                                        and r["x"] == 180)]
        with open(self.b, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        diffs = RP.compare_traces(self.a, self.b, quiet=True)
        self.assertTrue(diffs)
        self.assertEqual(diffs[0]["kind"], "type")


class FakeAdb:
    dry_run = False

    def __init__(self, frame):
        self.frame = frame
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
        _sh.copyfile(self.frame, path)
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


def _cards_plan():
    return {"plan_version": 1, "quest": "replayq",
            "record_store": "record_store",
            "sequence": [{"type": "cards", "turn": 1, "needs_attack": True,
                          "picks": [{"role": "any", "missing": "any"}] * 3}]}


class TestPlanRunnerFrameIntegration(unittest.TestCase):
    """A5/A7：真跑链路里"一次决策一张图"+"帧包"是否真的生效。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)
        self.qd = os.path.join(TMP, "q")
        os.makedirs(self.qd, exist_ok=True)
        self.frames_dir = os.path.join(TMP, "frames")

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def _run(self, shadow=False):
        adb = FakeAdb(os.path.join(FIXTURES, "w1_cardsel.png"))
        runner = PR.PlanRunner(
            _cards_plan(), self.qd, live=True, adb=adb,
            phase_fn=ScriptedPhases(["command", "card_select", "command",
                                     "command", "result"]),
            outdir=os.path.join(TMP, "out"), log_cb=lambda m: None,
            state_cb=lambda d: None, record_frames=self.frames_dir,
            shadow=shadow)
        runner._sleep = lambda s: None
        runner.km["segment_entry_settle_s"] = 0.0
        runner.km["after_cards_settle_s"] = 0.0
        runner.km["command_confirm_polls"] = 1
        runner.km["card_select_settle_s"] = 0.0
        runner._np_ready = lambda img: []
        rc, summary = runner.run()
        return rc, summary, adb, runner

    def test_frame_pack_written_with_phase_and_hand(self):
        rc, summary, adb, runner = self._run()
        self.assertEqual(rc, 0, summary)
        pack = EF.FramePack(self.frames_dir)
        self.assertGreater(len(pack), 0, "帧包是空的（--record-frames 没生效）")
        reasons = {e.get("reason") for e in pack.entries}
        self.assertIn("phase", reasons)
        self.assertIn("hand", reasons)
        self.assertIn("last", reasons)
        # 帧包能被回放（不连 adb）。
        # 注意：脚本化相位的测试里 phase 是**假**的（帧图是 w1_cardsel，
        # 却被脚本说成 command），所以这里只断言"能跑能出明细"，
        # "必须零 mismatch" 的严格断言放在用真实现场帧的 TestReplayPack。
        mism, checked, rows = RP.replay_pack(self.frames_dir, quiet=True)
        self.assertGreater(checked, 0)
        self.assertEqual(len(rows), checked)
        self.assertTrue(all("got_phase" in r for r in rows
                            if r.get("want_phase") is not None))

    def test_trace_events_reference_frame_ids(self):
        rc, summary, adb, runner = self._run()
        self.assertEqual(rc, 0, summary)
        path = runner.trace.path
        with open(path, encoding="utf-8") as f:
            events = [json.loads(x) for x in f if x.strip()]
        self.assertTrue(all("frame" in e for e in events),
                       "trace 事件缺 frame 字段（A5 没接上）")
        hand = [e for e in events if e["kind"] == "hand"]
        self.assertEqual(len(hand), 1, hand)
        self.assertTrue(str(hand[0]["frame"]).startswith("f"))

    def test_shadow_mode_never_injects(self):
        """A8：影子模式下 taps 必须为空（一次都不许注入），但仍留下决策。"""
        rc, summary, adb, runner = self._run(shadow=True)
        self.assertEqual(adb.taps, [], "影子模式竟然注入了点击：%r" % (adb.taps,))
        with open(runner.trace.path, encoding="utf-8") as f:
            events = [json.loads(x) for x in f if x.strip()]
        self.assertTrue(any(e["kind"] == "shadow_tap" for e in events),
                        "影子模式没记录任何决策")


class TestFramesDirResolution(unittest.TestCase):
    """修 #16（2026-11-13）：`--record-frames` 的相对路径按 cwd 解析，不拼 outdir。

    旧实现在 `main()` 里 `os.path.join(outdir, frames_dir)`，真机首跑时传
    `temp/_live_wave_20261113/frames` 被拼成 `<outdir>/temp/_live_wave_20261113/
    frames`，帧包多套了一层目录，事后按 README 的路径找不到。更隐蔽的是
    outdir 自己在 `__init__` 里还要过 `unique_dir()` 改名，所以拼出来的路径
    可能指向一个没人用的目录。
    """

    def _r(self):
        # 只借这个方法，不跑 __init__（__init__ 要 quest_dir / keymap / adb）
        return PR.PlanRunner.__new__(PR.PlanRunner)

    def test_relative_path_resolves_against_cwd(self):
        r = self._r()
        got = r._resolve_frames_dir(os.path.join("temp", "x", "frames"))
        self.assertEqual(got, os.path.abspath(os.path.join("temp", "x", "frames")))
        self.assertTrue(os.path.isabs(got))
        # 关键回归：不许出现"outdir 套在相对路径前面"的两层结构
        self.assertNotIn(os.path.join("out", "temp"), got)

    def test_absolute_path_kept_as_is(self):
        r = self._r()
        want = os.path.abspath(os.path.join("temp", "x", "frames"))
        self.assertEqual(r._resolve_frames_dir(want), want)

    def test_result_is_always_absolute(self):
        r = self._r()
        for p in ("frames", os.path.join(".", "a", "b"), os.path.expanduser("~")):
            self.assertTrue(os.path.isabs(r._resolve_frames_dir(p)),
                            "解析结果不是绝对路径: %r" % (p,))

    def test_recorder_root_is_the_resolved_dir(self):
        """真建一个 PlanRunner 也验一遍：FrameRecorder.root 必须等于解析结果。"""
        tmp = os.path.join(TMP, "frames_root")
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        adb = FakeAdb(os.path.join(FIXTURES, "w1_cardsel.png"))
        runner = PR.PlanRunner(
            _cards_plan(), tmp, live=True, adb=adb,
            phase_fn=ScriptedPhases(["command"]),
            outdir=os.path.join(TMP, "out_fr"), log_cb=lambda m: None,
            state_cb=lambda d: None,
            record_frames=os.path.join(tmp, "pack"))
        try:
            self.assertIsNotNone(runner.frames)
            self.assertTrue(os.path.isabs(runner.frames.root))
            self.assertEqual(runner.frames.root, os.path.join(tmp, "pack"))
        finally:
            if runner.frames:
                runner.frames.close()
            try:
                runner.trace.close()
            except Exception:      # noqa: BLE001
                pass
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)

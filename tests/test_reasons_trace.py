# -*- coding: utf-8 -*-
"""S1-A3/A4：失败原因分类 + 结构化 trace 的单测。

覆盖三件必须成立的事：
1. **原因码是闭环的**——每个 code 都有合法 legacy_rc，未登记即抛错；
2. **rc=6 确实被拆开了**——否则"分类"只是换了个名字；
3. **trace 绝不拖垮主流程**——写不进去时降级，而不是抛异常。

同时用一条真实失败路径（未知步骤类型）验证 PlanRunner 会把 reason 和
trace 一起落下来。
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
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import emu_trace  # noqa: E402
import plan_runner as PR  # noqa: E402
import reasons  # noqa: E402

TMP = os.path.join(ROOT, "tests", "_tmp", "reasons_trace")

#: 旧实现里出现过的全部 rc（reasons 的 legacy_rc 只能落在这个集合）。
LEGAL_RC = {0, 2, 3, 4, 5, 6, 7, 99}


class TestReasons(unittest.TestCase):
    def test_every_code_has_legal_rc(self):
        for code, info in reasons.REASONS.items():
            self.assertIn(info.legacy_rc, LEGAL_RC,
                          "%s 的 legacy_rc=%r 不在旧 rc 约定里"
                          % (code, info.legacy_rc))

    def test_title_and_hint_nonempty(self):
        """空标题会让日志只剩一个 code；空 hint 等于没给排障方向。"""
        for code, info in reasons.REASONS.items():
            self.assertTrue(info.title.strip(), "%s 缺 title" % code)
            self.assertTrue(info.hint.strip(), "%s 缺 hint" % code)

    def test_unknown_code_raises_keyerror(self):
        """fail-closed：不许再出现"随手写个 rc"的路径。"""
        with self.assertRaises(KeyError):
            reasons.rc_of("definitely_not_a_reason")

    def test_key_mappings_unchanged(self):
        """这些值是与旧调用方的契约，改了就等于悄悄改了 rc 语义。"""
        self.assertEqual(reasons.rc_of("ok"), 0)
        self.assertEqual(reasons.rc_of("dry_done"), 0)
        self.assertEqual(reasons.rc_of("user_stop"), 5)
        self.assertEqual(reasons.rc_of("card_target_popup"), 4)
        self.assertEqual(reasons.rc_of("settle_timeout"), 2)
        self.assertEqual(reasons.rc_of("exception"), 99)
        self.assertEqual(reasons.rc_of("card_stop"), 6)

    def test_rc6_is_actually_decomposed(self):
        """本模块存在的理由：旧 rc=6 混了至少 4 种成因，必须能拆开。"""
        six = [c for c, i in reasons.REASONS.items() if i.legacy_rc == 6]
        self.assertGreaterEqual(len(six), 4,
                                "rc=6 仍未被拆开：%r" % (six,))
        for need in ("plan_empty", "segment_missing", "card_stop",
                     "step_unknown"):
            self.assertIn(need, six)

    def test_rc2_is_actually_decomposed(self):
        two = [c for c, i in reasons.REASONS.items() if i.legacy_rc == 2]
        self.assertGreaterEqual(len(two), 2, "rc=2 仍未被拆开：%r" % (two,))

    def test_is_failure(self):
        self.assertFalse(reasons.is_failure("ok"))
        self.assertFalse(reasons.is_failure("dry_done"))
        self.assertTrue(reasons.is_failure("card_stop"))

    def test_all_codes_unique(self):
        codes = reasons.all_codes()
        self.assertEqual(len(codes), len(set(codes)))


class TestTrace(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_write_and_read_back(self):
        p = os.path.join(TMP, "trace.jsonl")
        t = emu_trace.open_trace(p)
        self.assertTrue(t.enabled)
        t.emit("run_start", seq_len=3)
        t.emit("fail", code="card_stop", rc=6)
        t.close()

        rows = emu_trace.read_trace(p)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["kind"], "run_start")
        self.assertEqual(rows[0]["seq_len"], 3)
        self.assertEqual(rows[1]["code"], "card_stop")
        # ts 必须是毫秒级整数（与帧文件 mtime 对齐用）
        self.assertIsInstance(rows[0]["ts"], int)
        self.assertGreater(rows[0]["ts"], 10 ** 12)

    def test_null_trace_writes_nothing(self):
        t = emu_trace.open_trace(None)
        self.assertIsInstance(t, emu_trace.NullTrace)
        self.assertFalse(t.enabled)
        t.emit("whatever", x=1)      # 不抛即通过
        t.close()

    def test_emit_survives_unserializable_field(self):
        """观测层不许把战斗搞停：字段不可 JSON 化时降级，而不是抛。"""
        p = os.path.join(TMP, "bad.jsonl")
        t = emu_trace.open_trace(p)
        t.emit("x", payload={1, 2, 3})       # set 不可序列化
        self.assertFalse(t.enabled)
        self.assertIsNotNone(t.error)
        t.emit("after", x=1)                 # 降级后再调也不抛
        t.close()

    def test_open_at_bad_path_degrades(self):
        """非法路径（父级是文件）→ NullTrace 语义，绝不抛。"""
        blocker = os.path.join(TMP, "blocker")
        with open(blocker, "w", encoding="utf-8") as f:
            f.write("x")
        t = emu_trace.open_trace(os.path.join(blocker, "sub", "t.jsonl"))
        self.assertFalse(t.enabled)
        t.emit("x")                          # 不抛

    def test_read_missing_file_returns_empty(self):
        self.assertEqual(emu_trace.read_trace(os.path.join(TMP, "nope.jsonl")), [])

    def test_read_skips_broken_lines(self):
        p = os.path.join(TMP, "broken.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write('{"kind":"a"}\n')
            f.write("这不是 JSON\n")
            f.write('{"kind":"b"}\n')
        rows = emu_trace.read_trace(p)
        self.assertEqual([r["kind"] for r in rows], ["a", "b"])


class FakeAdb:
    dry_run = False

    def __init__(self):
        self.taps = []

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))

    def dbltap(self, x, y, gap_ms=120):
        self.tap(x, y)

    def swipe(self, *a, **k):
        pass

    def keyevent(self, code):
        pass

    def screencap(self, path):
        return path


class TestRunnerReasonIntegration(unittest.TestCase):
    """真实走一遍 PlanRunner.run()：reason 与 trace 必须同时落地。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)
        self.qd = os.path.join(TMP, "q")
        os.makedirs(self.qd, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def _runner(self, plan):
        return PR.PlanRunner(plan, self.qd, live=False, adb=FakeAdb(),
                             outdir=os.path.join(TMP, "out"),
                             log_cb=lambda m: None,
                             state_cb=lambda d: None)

    def test_unknown_step_sets_reason_and_trace(self):
        plan = {"plan_version": 1, "quest": "q", "record_store": "rs",
                "sequence": [{"type": "bogus_step"}]}
        r = self._runner(plan)
        rc, summary = r.run()
        r.trace.close()

        self.assertEqual(rc, 6, summary)
        self.assertIn("bogus_step", summary)      # 旧文案保持不变
        self.assertEqual(r.reason, "step_unknown")

        rows = emu_trace.read_trace(r.trace.path)
        kinds = [x["kind"] for x in rows]
        self.assertEqual(kinds[0], "run_start")
        self.assertEqual(kinds[-1], "end")
        end = rows[-1]
        self.assertEqual(end["code"], "step_unknown")
        self.assertEqual(end["rc"], 6)
        self.assertIn("summary", end)

    def test_segment_missing_sets_specific_reason(self):
        """旧实现这里也是 rc=6，但成因是"配置错"，与出卡失败完全不同。"""
        plan = {"plan_version": 1, "quest": "q", "record_store": "rs",
                "sequence": [{"type": "record", "src": "不存在.record",
                              "seg": "S1"}]}
        r = self._runner(plan)
        rc, summary = r.run()
        r.trace.close()

        self.assertEqual(rc, 6, summary)
        self.assertEqual(r.reason, "segment_missing")
        self.assertEqual(r.reason_detail.get("src"), "不存在.record")

    def test_empty_sequence_is_dry_done_not_ok(self):
        """空序列 + dry 走 dry_done（rc=0）——成功码也要区分"演练"与"真完成"，
        否则回放无法判断这一轮到底打过没有。"""
        r = self._runner({"plan_version": 1, "quest": "q",
                          "record_store": "rs", "sequence": []})
        rc, summary = r.run()
        r.trace.close()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(r.reason, "dry_done")

    def test_trace_can_be_disabled(self):
        plan = {"plan_version": 1, "quest": "q", "record_store": "rs",
                "sequence": [{"type": "bogus_step"}]}
        r = PR.PlanRunner(plan, self.qd, live=False, adb=FakeAdb(),
                          outdir=os.path.join(TMP, "out"),
                          log_cb=lambda m: None, state_cb=lambda d: None,
                          trace=emu_trace.NullTrace())
        rc, _ = r.run()
        self.assertEqual(rc, 6)
        self.assertEqual(r.reason, "step_unknown")
        self.assertFalse(r.trace.enabled)


if __name__ == "__main__":
    unittest.main()

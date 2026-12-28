# -*- coding: utf-8 -*-
"""shortfall_audit 的测试：把「兜底链到底走了哪一档」钉成可重复的判据。

真实样本是 2026-11-14 大空洞探针那一跑（`temp/_live_chain_5/trace.jsonl` +
`temp/_probe_chain/plan.ir.json`）：回合 1 第 2 槽配了 `badge ZZZ → [any_red,
any]`，ZZZ 纹章不存在，真机点了 `card:2`。这里既验真实样本，也用合成样本
覆盖边界（对不齐、缺牌停手、np 点击、要求兜底但没兜底）。
"""
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import shortfall_audit as SA  # noqa: E402

REAL_TRACE = os.path.join(ROOT, "temp", "_live_chain_5", "trace.jsonl")
REAL_PLAN = os.path.join(ROOT, "temp", "_probe_chain", "plan.ir.json")


def _cards(*spec):
    """[(color, emblem)] → trace 的 hand.cards 形状（1 起槽号）。"""
    return [{"slot": i + 1, "color": c, "emblem": e,
             "score": 1.0 if e else 0.0}
            for i, (c, e) in enumerate(spec)]


def _hand(turn, cards, np=None):
    return {"kind": "hand", "turn": turn, "cards": cards,
            "np": np if np is not None else []}


def _tap(turn, tag):
    return {"kind": "tap", "turn": turn, "tag": tag,
            "role": "topr" if tag.startswith("np:") else "card"}


def _np(*ids):
    return [{"id": n, "x": 900 + i * 100, "y": 238}
            for i, n in enumerate(ids)]


class _Tmp(object):
    """把 trace/plan 写成临时文件（不碰仓库里的任何关卡）。"""

    def __init__(self, events, atoms):
        self.dir = tempfile.mkdtemp(prefix="shortfall_")
        self.trace = os.path.join(self.dir, "trace.jsonl")
        self.plan = os.path.join(self.dir, "plan.ir.json")
        with io.open(self.trace, "w", encoding="utf-8") as f:
            for e in events:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        with io.open(self.plan, "w", encoding="utf-8") as f:
            f.write(json.dumps({"atoms": atoms}, ensure_ascii=False))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def _pick(turn, slots):
    return {"op": "pick", "turn": turn, "attack": True, "slots": slots}


class TestRealRun(unittest.TestCase):
    """2026-11-14 大空洞探针：真 trace 必须逐项对齐，且兜底确实命中一次。"""

    def setUp(self):
        if not (os.path.exists(REAL_TRACE) and os.path.exists(REAL_PLAN)):
            self.skipTest("真机 trace 不在（temp/_live_chain_5 已被清理）")

    def test_real_trace_aligns_with_plan(self):
        rows, problems = SA.audit(REAL_TRACE, REAL_PLAN)
        self.assertEqual(problems, [])
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["aligned"] for r in rows))
        self.assertEqual(sum(len(r["fallback_hits"]) for r in rows), 1)

    def test_real_trace_fallback_is_the_badge_miss(self):
        rows, _ = SA.audit(REAL_TRACE, REAL_PLAN)
        self.assertEqual(rows[0]["fallback_hits"], ["fallback_any_red"])
        self.assertEqual(rows[0]["actual"], ["np:np3", "card:2", "card:1"])


class TestMismatch(unittest.TestCase):
    def test_wrong_order_is_a_problem(self):
        """按色指定时解析顺序是 card:2→card:1，真机却先点 1 后点 2。"""
        events = [_hand(1, _cards(("blue", "A"), ("red", "B"))),
                  _tap(1, "card:1"), _tap(1, "card:2")]
        atoms = [_pick(1, [{"role": "color", "color": "red", "missing": "stop"},
                           {"role": "color", "color": "blue", "missing": "stop"}])]
        with _Tmp(events, atoms) as t:
            rows, problems = SA.audit(t.trace, t.plan)
        self.assertFalse(rows[0]["aligned"])
        self.assertTrue(any("≠ 实际点击" in p for p in problems))

    def test_fewer_taps_than_resolved_is_a_problem(self):
        events = [_hand(1, _cards(("red", "A"), ("red", "B"))),
                  _tap(1, "card:1")]
        atoms = [_pick(1, [{"role": "any", "missing": "any"},
                           {"role": "any", "missing": "any"}])]
        with _Tmp(events, atoms) as t:
            _, problems = SA.audit(t.trace, t.plan)
        self.assertTrue(any("≠ 实际点击" in p for p in problems))

    def test_hand_count_vs_pick_count(self):
        events = [_hand(1, _cards(("red", "A")))]
        atoms = [_pick(1, [{"role": "any", "missing": "any"}]),
                 _pick(2, [{"role": "any", "missing": "any"}])]
        with _Tmp(events, atoms) as t:
            _, problems = SA.audit(t.trace, t.plan)
        self.assertTrue(any("hand 事件 1 条 ≠ pick 原子 2 个" in p
                            for p in problems))

    def test_turn_order_swap_is_a_problem(self):
        events = [_hand(2, _cards(("red", "A"))), _hand(1, _cards(("red", "B")))]
        atoms = [_pick(1, [{"role": "any", "missing": "any"}]),
                 _pick(2, [{"role": "any", "missing": "any"}])]
        with _Tmp(events, atoms) as t:
            _, problems = SA.audit(t.trace, t.plan)
        self.assertTrue(any("手牌顺序与计划不一致" in p for p in problems))


class TestFallback(unittest.TestCase):
    def test_badge_miss_falls_back_to_any_red(self):
        """ZZZ 不存在 → 命中 any_red；必须报 fallback_any_red 且与点击一致。"""
        events = [_hand(1, _cards(("blue", "D"), ("red", "E"), ("green", "F")),
                        _np("np3")),
                  _tap(1, "np:np3"), _tap(1, "card:2")]
        atoms = [_pick(1, [{"role": "np", "missing": "any"},
                           {"role": "badge", "token": "ZZZ", "color": "red",
                            "missing": ["any_red", "any"]}])]
        with _Tmp(events, atoms) as t:
            rows, problems = SA.audit(t.trace, t.plan)
        self.assertEqual(problems, [])
        self.assertTrue(rows[0]["aligned"])
        self.assertEqual(rows[0]["fallback_hits"], ["fallback_any_red"])

    def test_np_tap_counts_even_though_role_is_topr(self):
        """宝具位点击的 role 是 topr，不按 role 过滤才数得到它。"""
        events = [_hand(1, _cards(("red", "A")), _np("np2")),
                  _tap(1, "np:np2"), _tap(1, "card:1")]
        atoms = [_pick(1, [{"role": "np", "missing": "any"},
                           {"role": "any", "missing": "any"}])]
        with _Tmp(events, atoms) as t:
            rows, _ = SA.audit(t.trace, t.plan)
        self.assertTrue(rows[0]["aligned"])
        self.assertEqual(rows[0]["actual"], ["np:np2", "card:1"])

    def test_no_fallback_means_require_fallback_fails(self):
        events = [_hand(1, _cards(("red", "A"))), _tap(1, "card:1")]
        atoms = [_pick(1, [{"role": "any", "missing": "any"}])]
        with _Tmp(events, atoms) as t:
            self.assertEqual(SA.main(["--trace", t.trace, "--plan", t.plan,
                                      "--require-fallback", "--quiet"]), 1)

    def test_require_fallback_passes_when_chain_fired(self):
        events = [_hand(1, _cards(("blue", "D"), ("red", "E")), _np("np1")),
                  _tap(1, "np:np1"), _tap(1, "card:2")]
        atoms = [_pick(1, [{"role": "np", "missing": "any"},
                           {"role": "badge", "token": "ZZZ", "color": "red",
                            "missing": ["any_red", "any"]}])]
        with _Tmp(events, atoms) as t:
            self.assertEqual(SA.main(["--trace", t.trace, "--plan", t.plan,
                                      "--require-fallback", "--quiet"]), 0)


class TestStopRules(unittest.TestCase):
    def test_stop_issue_but_cards_still_tapped_is_a_problem(self):
        """missing=stop 且缺牌 → resolve 报 stop，真机却点了卡 = 更严重的问题。"""
        events = [_hand(1, _cards(("blue", "D"))), _tap(1, "card:1")]
        atoms = [_pick(1, [{"role": "badge", "token": "ZZZ", "color": "red",
                            "missing": "stop"}])]
        with _Tmp(events, atoms) as t:
            _, problems = SA.audit(t.trace, t.plan)
        self.assertTrue(any("rule=stop" in p for p in problems))

    def test_clean_stop_alone_is_not_a_problem(self):
        """缺牌停手、确实一张没点：对齐（空=空），不算问题。"""
        events = [_hand(1, _cards(("blue", "D")))]
        atoms = [_pick(1, [{"role": "badge", "token": "ZZZ", "color": "red",
                            "missing": "stop"}])]
        with _Tmp(events, atoms) as t:
            rows, problems = SA.audit(t.trace, t.plan)
        self.assertEqual(problems, [])
        self.assertEqual(rows[0]["actual"], [])
        self.assertEqual(rows[0]["issues"][0]["rule"], "stop")


class TestDataProblems(unittest.TestCase):
    def test_missing_file_exits_2(self):
        self.assertEqual(SA.main(["--trace", os.path.join(ROOT, "nope.jsonl"),
                                  "--plan", os.path.join(ROOT, "nope.json")]), 2)

    def test_plan_without_pick_atoms(self):
        events = [_hand(1, _cards(("red", "A")))]
        with _Tmp(events, [{"op": "use_servant_skill", "skill": 1}]) as t:
            _, problems = SA.audit(t.trace, t.plan)
        self.assertTrue(any("没有 pick 原子" in p for p in problems))

    def test_emblem_field_is_mapped_to_emblem_id(self):
        """trace 用 emblem，resolve 要 emblem_id——转换漏了就会 KeyError。"""
        hand = SA.build_hand(SA._to_cards(
            {"cards": _cards(("red", "E")), "turn": 1}))
        self.assertEqual(hand[0]["emblem_id"], "E")
        self.assertTrue(hand[0]["has_emblem"])
        self.assertEqual(hand[0]["cx"], 180)

    def test_card_x_follows_keymap_layout(self):
        cards = SA._to_cards({"cards": _cards(*[("red", "A")] * 5)})
        self.assertEqual([c["cx"] for c in cards], [180, 500, 820, 1140, 1460])
        self.assertTrue(all(c["cy"] == 660 for c in cards))


if __name__ == "__main__":
    unittest.main()

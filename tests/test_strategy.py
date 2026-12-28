# -*- coding: utf-8 -*-
"""P3 strategy resolve 单测（纯函数）。"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('quests')
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "runner"))   # quest_emblem（validate_plan 引用）
from strategy import (build_hand, resolve, has_stop, load_plan, save_plan,
                      load_record_segment, validate_plan,
                      validate_plan_levels)  # noqa: E402


def ids(r):
    """resolve 目标 id 列表：手牌=slot，宝具=np_id。"""
    return [s.get("slot") if s.get("kind") == "card" else s.get("np_id")
            for s in r["slots"]]

BASE = [
    {"slot": 1, "cx": 180, "color": "red", "emblem_id": "A",
     "emblem_name3": "沙海的", "emblem_score": 1.0, "emblem_margin": 0.4,
     "emblem_engine": "quest", "has_emblem": True, "emblem_gate": None},
    {"slot": 2, "cx": 500, "color": "blue", "emblem_id": "A",
     "emblem_name3": "花之魔", "emblem_score": 1.0, "emblem_margin": 0.4,
     "emblem_engine": "quest", "has_emblem": True, "emblem_gate": None},
    {"slot": 3, "cx": 820, "color": "red", "emblem_id": "B",
     "emblem_name3": "天之女", "emblem_score": 1.0, "emblem_margin": 0.4,
     "emblem_engine": "quest", "has_emblem": True, "emblem_gate": None},
    {"slot": 4, "cx": 1140, "color": "blue", "emblem_id": None,
     "emblem_name3": "", "emblem_score": 0.0, "emblem_margin": 0.0,
     "emblem_engine": "quest", "has_emblem": False, "emblem_gate": 0.61},
    {"slot": 5, "cx": 1460, "color": "green", "emblem_id": None,
     "emblem_name3": "", "emblem_score": 0.0, "emblem_margin": 0.0,
     "emblem_engine": "quest", "has_emblem": False, "emblem_gate": 0.7},
]
NP_AT = [(500, 350)]


def hand(np_at=NP_AT):
    return build_hand([dict(c) for c in BASE], np_at)


class TestHand(unittest.TestCase):
    def test_np_mapping(self):
        h = hand()
        by_slot = {c["slot"]: c for c in h}
        self.assertTrue(by_slot[2]["np"])       # 500 与 np 500 同位
        self.assertFalse(by_slot[1]["np"])


class TestResolve(unittest.TestCase):
    def test_happy_path_emblem_np(self):
        h = hand()
        picks = [{"role": "badge", "token": "A", "color": "red",
                  "missing": "any_red"},
                 {"role": "np", "missing": "skip"},
                 {"role": "badge", "token": "B", "color": "red",
                  "missing": "any_red"}]
        r = resolve(h, picks, np_ready=[{"id": "np3", "x": 1102, "y": 238,
                                         "gold": 1877}])
        self.assertEqual(ids(r), [1, "np3", 3])
        self.assertFalse(has_stop(r["issues"]))

    def test_any_np_fallback_uses_np_slot(self):
        """2026-09-05 修正：any_np 回退点击"宝具位"（np_ready 坐标），
        而非手牌槽；np_ready 为空 → 未处理（stop）。"""
        h = hand()
        picks = [{"role": "np", "missing": "any_np"},
                 {"role": "badge", "token": "A", "color": "red",
                  "missing": "stop"},
                 {"role": "badge", "token": "B", "color": "red",
                  "missing": "stop"}]
        r = resolve(h, picks,
                    np_ready=[{"id": "np2", "x": 805, "y": 252, "gold": 900}])
        self.assertEqual(ids(r), ["np2", 1, 3])
        self.assertFalse(has_stop(r["issues"]))
        # 无就绪宝具位：any_np 未处理 → 该 pick stop（不再静默抢手牌）
        r2 = resolve(h, picks, np_ready=[])
        self.assertTrue(has_stop(r2["issues"]))
        self.assertEqual(len(r2["slots"]), 2)

    def test_np_specific_servant(self):
        """pick['np'] 指定从者宝具位：同 id 命中（偏好优先）。"""
        h = hand()
        picks = [{"role": "np", "np": "np3", "missing": "skip"},
                 {"role": "badge", "token": "A", "color": "red",
                  "missing": "skip"},
                 {"role": "badge", "token": "B", "color": "red",
                  "missing": "skip"}]
        r = resolve(h, picks,
                    np_ready=[{"id": "np3", "x": 1102, "y": 238, "gold": 1000}])
        self.assertEqual(ids(r), ["np3", 1, 3])
        self.assertIn("np:np3", r["slots"][0]["reason"])

    def test_np_fallback_click_when_unready(self):
        """09-05 用户保底定案：np 全未就绪但计划指定 np3 → 仍按配置位置点击
        （乐观点击：点空=无操作/点中=选中宝具卡），不再 skip。未指定位置
        （自动）时保持原语义。"""
        h = hand()
        pos = {"np1": (515, 245), "np2": (805, 252), "np3": (1102, 238)}
        picks = [{"role": "np", "np": "np3", "missing": "skip"},
                 {"role": "any", "missing": "any"},
                 {"role": "any", "missing": "any"}]
        r = resolve(h, picks, np_ready=[], np_positions=pos)
        self.assertEqual(len(r["slots"]), 3)
        self.assertEqual(ids(r), ["np3", 1, 2])
        self.assertIn("保底", r["slots"][0]["reason"])
        self.assertFalse(has_stop(r["issues"]))
        # 未指定 np 位（自动）→ 无 nd 保底 → 走 missing（skip → 2 张）
        picks2 = [{"role": "np", "missing": "skip"},
                  {"role": "any", "missing": "any"},
                  {"role": "any", "missing": "any"}]
        r2 = resolve(h, picks2, np_ready=[], np_positions=pos)
        self.assertEqual(len(r2["slots"]), 2)
        self.assertTrue(any(i.get("rule") == "skip" for i in r2["issues"]))

    def test_optimistic_blind_click_marked_and_disableable(self):
        """P1-2（2026-09-14）：保底乐观点击标 confidence=low / optimistic=True
        （供运行器告警与 P1-1 自愈归因）；pick["optimistic"]=False 可关闭
        （转为走 missing 规则，不再盲点）。"""
        h = hand()
        pos = {"np1": (515, 245), "np2": (805, 252), "np3": (1102, 238)}
        picks = [{"role": "np", "np": "np3", "missing": "skip"},
                 {"role": "any", "missing": "any"},
                 {"role": "any", "missing": "any"}]
        r = resolve(h, picks, np_ready=[], np_positions=pos)
        self.assertEqual(ids(r), ["np3", 1, 2])
        self.assertTrue(r["slots"][0].get("optimistic"))
        self.assertEqual(r["slots"][0]["confidence"], "low")
        # 关闭保底盲点 → np 走 skip（只剩 2 张 + skip issue）
        picks_off = [dict(picks[0], optimistic=False)] + picks[1:]
        r2 = resolve(h, picks_off, np_ready=[], np_positions=pos)
        self.assertEqual(ids(r2), [1, 2])
        self.assertTrue(any(i["rule"] == "skip" for i in r2["issues"]))

    def test_fallback_exhausted_reason_visible(self):
        """P1-3（2026-09-14）：兜底"有候选但全被后续 badge 独占"时，issue 必须
        标 fallback_exhausted + exclusive——旧实现复用 pick 的 reason（"np"），
        日志里看不出"手牌有红卡、只是被后面 badge 预定了"，会误判成漏检。"""
        h = hand()
        picks = [{"role": "np", "missing": "any_red"},
                 {"role": "badge", "token": "A", "color": "red",
                  "missing": "any_red"},
                 {"role": "badge", "token": "B", "color": "red",
                  "missing": "any_red"}]
        r = resolve(h, picks, np_ready=[])
        problem = [i for i in r["issues"] if i["rule"] == "stop"]
        self.assertEqual(len(problem), 1, r["issues"])
        self.assertEqual(problem[0]["reason"], "fallback_exhausted")
        self.assertTrue(problem[0].get("exhausted"))
        self.assertEqual(problem[0]["exclusive"], [1, 3])   # 红卡 1/3 被 A/B 独占

    def test_missing_any_exhausted_when_all_reserved(self):
        """missing=any 的同类守护：手牌全是后续 badge 的独一无二命中 →
        标 fallback_exhausted（而不是复用 "color:green"）。"""
        h = build_hand([
            {"slot": 1, "cx": 180, "color": "red", "emblem_id": "A",
             "has_emblem": True, "emblem_engine": "quest"},
            {"slot": 2, "cx": 500, "color": "red", "emblem_id": "B",
             "has_emblem": True, "emblem_engine": "quest"},
            {"slot": 3, "cx": 820, "color": "red", "emblem_id": "C",
             "has_emblem": True, "emblem_engine": "quest"},
        ], [])
        picks = [{"role": "color", "color": "green", "missing": "any"},
                 {"role": "badge", "token": "A", "color": "red",
                  "missing": "stop"},
                 {"role": "badge", "token": "B", "color": "red",
                  "missing": "stop"},
                 {"role": "badge", "token": "C", "color": "red",
                  "missing": "stop"}]
        r = resolve(h, picks)
        p1 = [i for i in r["issues"] if i["pick_idx"] == 1]
        self.assertEqual(len(p1), 1)
        self.assertEqual(p1[0]["reason"], "fallback_exhausted")
        self.assertEqual(p1[0]["exclusive"], [1, 2, 3])

    def test_np_preference_fallback_when_target_unready(self):
        """09-05 用户反馈（娄希三宝具 22:17 实跑）：指定 np3 未就绪但 np2 就绪
        （宝具就绪 np2、计划 np3 → 旧逻辑只 2 张 → rc=6 中止）。
        现在回退到首个就绪位且 reason 标注回退来源。"""
        h = hand()
        picks = [{"role": "np", "np": "np3", "missing": "skip"},
                 {"role": "any", "missing": "any"},
                 {"role": "any", "missing": "any"}]
        r = resolve(h, picks,
                    np_ready=[{"id": "np2", "x": 805, "y": 252, "gold": 351}])
        self.assertEqual(ids(r), ["np2", 1, 2])
        self.assertIn("np:np2", r["slots"][0]["reason"])
        self.assertIn("回退:np3未就绪→np2", r["slots"][0]["reason"])
        self.assertFalse(has_stop(r["issues"]))
        # 全部未就绪 → 才走 missing（skip → 2 张 + skip issue）
        r2 = resolve(h, picks, np_ready=[])
        self.assertEqual(len(r2["slots"]), 2)
        self.assertTrue(any(i.get("rule") == "skip" for i in r2["issues"]))

    def test_emblem_and_badge_color_default_red(self):
        """B4：emblem/badge 缺省 color 均 = red（旧 badge 缺省 None 永不命中；
        语义与 emblem 对齐，避免"缺色静默"）。"""
        h = hand()      # slot1=红A(沙海) slot2=蓝A(花之魔) slot3=红B
        picks = [{"role": "badge", "token": "A", "missing": "skip"},
                 {"role": "badge", "token": "B", "missing": "skip"},
                 {"role": "any", "missing": "any"}]
        r = resolve(h, picks)
        self.assertEqual(ids(r), [1, 3, 2])

    def test_invalid_role_issue(self):
        """role 不在合法集 → invalid_role issue（rule=stop），不静默。"""
        h = hand()
        picks = [{"role": "xxx", "missing": "skip"},
                 {"role": "any", "missing": "any"},
                 {"role": "any", "missing": "any"}]
        r = resolve(h, picks)
        self.assertTrue(has_stop(r["issues"]))
        self.assertTrue(any(i.get("role") == "xxx" for i in r["issues"]))

    def test_empty_hand_stops(self):
        """空手牌：所有 pick 走 missing 规则（stop → 停止）。"""
        r = resolve([], [{"role": "color", "color": "red", "missing": "stop"}])
        self.assertTrue(has_stop(r["issues"]))
        self.assertEqual(ids(r), [])

    def test_np_fallback_never_crosses_color(self):
        """21:39 实机场景：无 NP 时 np(any_red) 不得抢占后续 A/B 唯一命中卡；
        且 any_red 兜底**绝不跨色**（B14，2026-09-07：旧实现在红色候选全被
        独占时退到整副手牌——本夹具 slot1 为绿色，旧行为会点出绿色卡）。"""
        h = build_hand([dict(c) for c in BASE]
                       if False else [
            {"slot": 1, "cx": 180, "color": "green", "emblem_id": None,
             "has_emblem": False, "emblem_gate": 0.7, "emblem_engine": "quest"},
            {"slot": 2, "cx": 500, "color": "blue", "emblem_id": None,
             "has_emblem": False, "emblem_gate": 0.6, "emblem_engine": "quest"},
            {"slot": 3, "cx": 820, "color": "red", "emblem_id": "A",
             "has_emblem": True, "emblem_engine": "quest"},
            {"slot": 4, "cx": 1140, "color": "blue", "emblem_id": None,
             "has_emblem": False, "emblem_gate": 0.65,
             "emblem_engine": "quest"},
            {"slot": 5, "cx": 1460, "color": "red", "emblem_id": "B",
             "has_emblem": True, "emblem_engine": "quest"},
        ], [])
        picks = [{"role": "np", "missing": "any_red"},
                 {"role": "badge", "token": "A", "color": "red",
                  "missing": "any_red"},
                 {"role": "badge", "token": "B", "color": "red",
                  "missing": "any_red"}]
        r = resolve(h, picks)
        # 红色候选(3/5)全为后续 badge 独占 → np 未解析为"跨色兜底"而点绿色；
        # 生成 stop issue（缺卡=人工处置），且后两条 badge 正常命中。
        self.assertEqual(ids(r), [3, 5])
        self.assertTrue(has_stop(r["issues"]))
        problem = [i for i in r["issues"] if i["rule"] == "stop"]
        self.assertEqual(len(problem), 1)
        self.assertEqual(problem[0]["pick_idx"], 1)   # np 行
        # 明确断言：没有卡片被误点（旧行为 ids=[1,3,5]，slot1=绿色）
        self.assertNotIn(1, ids(r))

    def test_missing_any_red_fallback(self):
        # 手牌无 badge-A（slot1 改无纹章红卡）
        h = build_hand([dict(c) for c in BASE if c["slot"] != 1] + [{
            "slot": 1, "cx": 180, "color": "red", "emblem_id": None,
            "emblem_name3": "", "emblem_score": 0.0, "emblem_margin": 0.0,
            "emblem_engine": "quest", "has_emblem": False,
            "emblem_gate": 0.6}], NP_AT)
        picks = [{"role": "badge", "token": "A", "color": "red",
                  "missing": "any_red"},
                 {"role": "np", "missing": "skip"}]
        r = resolve(h, picks, np_ready=[{"id": "np1", "x": 500, "y": 245,
                                         "gold": 900}])
        slots = ids(r)
        self.assertEqual(len(slots), 2)
        # any_red → 任一红卡（手牌顺序 slot3 先于 slot1）；np → 宝具位 np1
        self.assertEqual(slots, [3, "np1"])
        self.assertFalse(has_stop(r["issues"]))

    def test_missing_stop(self):
        h = hand()
        picks = [{"role": "badge", "token": "A", "color": "red",
                  "missing": "stop"},
                 {"role": "badge", "token": "X", "color": "red",
                  "missing": "stop"}]
        r = resolve(h, picks)
        self.assertTrue(has_stop(r["issues"]))
        self.assertEqual(len(r["slots"]), 1)      # 第一条已定位
        self.assertEqual(r["issues"][0]["rule"], "stop")

    def test_np_absent_skip(self):
        h = hand(np_at=[])
        picks = [{"role": "np", "missing": "skip"},
                 {"role": "color", "color": "red", "missing": "any"}]
        r = resolve(h, picks)
        self.assertEqual(len(r["slots"]), 1)
        self.assertEqual(r["issues"][0]["rule"], "skip")

    def test_no_duplicate_slots(self):
        h = hand()
        picks = [{"role": "color", "color": "red", "missing": "any"},
                 {"role": "color", "color": "red", "missing": "any"},
                 {"role": "color", "color": "red", "missing": "any"}]
        r = resolve(h, picks)
        slots = ids(r)
        self.assertEqual(len(slots), len(set(slots)))   # 绝不重复槽位
        self.assertEqual(len(slots), 3)                 # 2 红 + 1 兜底 any（蓝）
    def test_no_badge_role(self):
        h = hand()
        r = resolve(h, [{"role": "no_badge", "color": "blue",
                         "missing": "any"}])
        self.assertEqual(ids(r), [4])   # 无纹章蓝卡

    def test_badge_any_role(self):
        h = hand()
        r = resolve(h, [{"role": "badge", "color": "red", "missing": "any"}])
        self.assertEqual(ids(r), [1])   # 任一有纹章红卡

    def test_any_two_slots(self):
        h = hand()
        r = resolve(h, [{"role": "any", "missing": "any"},
                        {"role": "any", "missing": "any"}])
        slots = ids(r)
        self.assertEqual(len(slots), 2)
        self.assertNotEqual(slots[0], slots[1])

    # ---- 2026-12-16：宝具位不可重复选中（自动×2 曾都解析成 np1） ----
    def _np_ready(self, *names):
        coords = {"np1": (515, 245), "np2": (805, 252), "np3": (1102, 238)}
        return [{"id": n, "x": coords[n][0], "y": coords[n][1], "gold": 1200,
                 "pale": 13000} for n in names]

    def test_np_auto_two_slots_take_distinct_ready_positions(self):
        """实跑现场（术冠借水摩根 T3，2026-12-16 08:55:18）：
        两行都是 role=np + 自动 + missing=any，np1/np2 都就绪。
        旧实现两行都解析成 np1 → 同一坐标点两下（第二下=反选）→ 卡死。
        现在应依次取 np1、np2，第三行 any 取手牌槽1。"""
        h = hand()
        picks = [{"role": "np", "missing": "any"},
                 {"role": "np", "missing": "any"},
                 {"role": "any", "missing": "any"}]
        r = resolve(h, picks, np_ready=self._np_ready("np1", "np2"))
        self.assertEqual(ids(r), ["np1", "np2", 1])
        self.assertFalse(has_stop(r["issues"]))
        self.assertEqual(len(r["slots"]), 3)

    def test_np_auto_three_slots_with_three_ready(self):
        h = hand()
        picks = [{"role": "np", "missing": "any"}] * 3
        r = resolve(h, picks, np_ready=self._np_ready("np1", "np2", "np3"))
        self.assertEqual(ids(r), ["np1", "np2", "np3"])

    def test_np_auto_skips_already_used_position_then_falls_back(self):
        """只有 np1 就绪、却有两行自动 np：第一行取 np1，第二行不得再点 np1，
        按 missing=any 落到手牌槽（后续 any 再取下一张手牌）。"""
        h = hand()
        picks = [{"role": "np", "missing": "any"},
                 {"role": "np", "missing": "any"},
                 {"role": "any", "missing": "any"}]
        r = resolve(h, picks, np_ready=self._np_ready("np1"))
        self.assertEqual(ids(r), ["np1", 1, 2])
        self.assertFalse(has_stop(r["issues"]))

    def test_np_explicit_preference_falls_back_when_already_used(self):
        """两行都指定 np1：第一行用 np1，第二行回退到首个未占用的就绪位 np2，
        reason 标明是"已选"回退（区别于"未就绪"回退）。"""
        h = hand()
        picks = [{"role": "np", "np": "np1", "missing": "any"},
                 {"role": "np", "np": "np1", "missing": "any"},
                 {"role": "any", "missing": "any"}]
        r = resolve(h, picks, np_ready=self._np_ready("np1", "np2"))
        self.assertEqual(ids(r), ["np1", "np2", 1])
        self.assertIn("回退:np1已选→np2", r["slots"][1]["reason"])

    def test_np_explicit_does_not_blind_click_used_position(self):
        """指定 np1 已就绪并被第一行选中后，第二行指定 np1 即使开着乐观点击
        也不得再按 np_positions 点同一位置（否则等价于反选）。"""
        h = hand()
        pos = {"np1": (515, 245), "np2": (805, 252), "np3": (1102, 238)}
        picks = [{"role": "np", "np": "np1", "missing": "any"},
                 {"role": "np", "np": "np1", "missing": "any"},
                 {"role": "any", "missing": "any"}]
        r = resolve(h, picks, np_ready=self._np_ready("np1"),
                    np_positions=pos)
        self.assertEqual(ids(r), ["np1", 1, 2])
        self.assertFalse(any(s.get("optimistic") for s in r["slots"]))

    def test_any_np_fallback_skips_used_positions(self):
        """兜底链里的 any_np 也不能复用前面已经选过的宝具位。"""
        h = hand()
        picks = [{"role": "np", "missing": "any"},
                 {"role": "badge", "token": "ZZZ", "color": "red",
                  "missing": ["any_np", "any"]},
                 {"role": "badge", "token": "YYY", "color": "red",
                  "missing": ["any_np", "any"]}]
        r = resolve(h, picks, np_ready=self._np_ready("np1", "np2"))
        self.assertEqual(ids(r), ["np1", "np2", 1])
        self.assertEqual(r["slots"][1]["reason"], "fallback_any_np")
        self.assertEqual(r["slots"][2]["reason"], "fallback_any")


class TestPlanIO(unittest.TestCase):
    """计划读写 + 深度校验（2026-09-01 审核：原类只剩 setUp——当日截断事故残留，
    已恢复并补 validate_plan 校验规则测试）。"""

    def setUp(self):
        import shutil
        self.qd = os.path.join(ROOT, "tests", "_tmp", "plan", "q1")
        shutil.rmtree(self.qd, ignore_errors=True)
        os.makedirs(self.qd, exist_ok=True)

    def test_save_load_roundtrip(self):
        plan = {"plan_version": 1, "quest": "q1",
                "record_store": "record_store",
                "sequence": [{"type": "cards", "turn": 1,
                              "needs_attack": True,
                              "picks": [{"role": "np", "missing": "any"},
                                        {"role": "color", "color": "red",
                                         "missing": "any"},
                                        {"role": "any", "missing": "any"}]}]}
        save_plan(self.qd, plan)
        got = load_plan(self.qd)
        self.assertEqual(got, plan)

    def test_validate_u_plan_clean(self):
        """U奥尔加玛丽 plan 应校验通过（用户 2026-09-08 从 quests/ 删除该关，
        测试改为用归档副本 fixture——不依赖 live 关卡目录，防止"删除关卡即
        测试红"的隐性耦合）。"""
        qd = os.path.join(FIXTURES, "quest_u_archive")
        plan = load_plan(qd)
        self.assertIsNotNone(plan)
        self.assertEqual(validate_plan(qd, plan), [])

    def test_validate_emblem_id_and_skip_levels(self):
        """2026-09-13 修 #11：校验分三级——纹章不存在=错误；非 np 的 skip=告警；
        role=np 的 skip=提示（保底点击使其失效，不再当错误 → 校验不再"永久红"）。"""
        qd = os.path.join(ROOT, "quests", "月光学姐杀狐2T")
        plan = {"plan_version": 1, "quest": "月光",
                "record_store": "record_store",
                "sequence": [{"type": "cards", "turn": 1,
                              "needs_attack": True,
                              "picks": [
                                  {"role": "badge", "token": "A", "color": "red",
                                   "missing": "any_red"},
                                  {"role": "np", "missing": "skip"},
                                  {"role": "badge", "token": "Z", "color": "red",
                                   "missing": "any_red"}]}]}
        lv = validate_plan_levels(qd, plan)
        errs = "\n".join(lv["errors"])
        self.assertIn("纹章不存在", errs)
        self.assertIn("token=Z", errs)
        self.assertNotIn("missing=skip", errs)          # np+skip 不再算错误
        self.assertIn("missing=skip", "\n".join(lv["hints"]))
        # 非 np 角色的 skip 仍要人看（告警级）
        plan2 = json.loads(json.dumps(plan))
        plan2["sequence"][0]["picks"][0]["missing"] = "skip"
        lv2 = validate_plan_levels(qd, plan2)
        self.assertIn("missing=skip", "\n".join(lv2["warnings"]))
        self.assertIn("missing=skip", "\n".join(validate_plan(qd, plan2)))

    def test_validate_color_missing_contradiction(self):
        """2026-09-13 新增：color 与 missing=any_<异色> 自相矛盾 → 错误
        （现存实例：骑冠诺亚 T1 color=red + missing=any_green）。"""
        qd = os.path.join(ROOT, "quests", "月光学姐杀狐2T")
        plan = {"plan_version": 1, "quest": "月光",
                "record_store": "record_store",
                "sequence": [{"type": "cards", "turn": 1,
                              "needs_attack": True,
                              "picks": [{"role": "color", "color": "red",
                                         "missing": "any_green"},
                                        {"role": "any", "missing": "any"},
                                        {"role": "any", "missing": "any"}]}]}
        lv = validate_plan_levels(qd, plan)
        self.assertEqual(len(lv["errors"]), 1, lv)
        self.assertIn("矛盾", lv["errors"][0])
        # 同色 any_red 不报
        plan["sequence"][0]["picks"][0]["missing"] = "any_red"
        self.assertEqual(validate_plan_levels(qd, plan)["errors"], [])

    def test_validate_emblem_requires_token(self):
        """2026-09-13 新增：emblem/badge 缺 token/id → 错误（旧实现静默退化成
        "任意有纹章卡"，KB 教训#9 的下拉缺项场景）。"""
        qd = os.path.join(ROOT, "quests", "月光学姐杀狐2T")
        plan = {"plan_version": 1, "quest": "月光",
                "record_store": "record_store",
                "sequence": [{"type": "cards", "turn": 1,
                              "needs_attack": True,
                              "picks": [{"role": "badge", "color": "red",
                                         "missing": "any_red"},
                                        {"role": "any", "missing": "any"},
                                        {"role": "any", "missing": "any"}]}]}
        errs = "\n".join(validate_plan_levels(qd, plan)["errors"])
        self.assertIn("缺少纹章 token", errs)

    def test_validate_picks_count(self):
        qd = os.path.join(ROOT, "quests", "月光学姐杀狐2T")
        plan = {"plan_version": 1, "quest": "月光",
                "record_store": "record_store",
                "sequence": [{"type": "cards", "turn": 1,
                              "needs_attack": True,
                              "picks": [{"role": "np", "missing": "any"},
                                        {"role": "any", "missing": "any"}]}]}
        errs = "\n".join(validate_plan(qd, plan))
        self.assertIn("picks 数=2（应为3", errs)

    def test_validate_requires_emblem_color(self):
        """B4：emblem/badge 无 color → 校验报错（防止隐式 red 默认点错卡）。"""
        qd = os.path.join(ROOT, "quests", "月光学姐杀狐2T")
        plan = {"plan_version": 1, "quest": "月光",
                "record_store": "record_store",
                "sequence": [{"type": "cards", "turn": 1,
                              "needs_attack": True,
                              "picks": [{"role": "np", "missing": "any"},
                                        {"role": "badge", "token": "A",
                                         "missing": "any"},
                                        {"role": "any", "missing": "any"}]}]}
        errs = "\n".join(validate_plan(qd, plan))
        self.assertIn("缺少 color", errs)


class TestFallbackChain(unittest.TestCase):
    """S3-4b（2026-11-11）：`missing` 支持有序兜底链（数组）。

    单档字符串 → 一元链，行为与旧版逐字等价（上面 27 项老测试就是护栏）。
    多档 = "按顺序试，第一个点得到的档胜出；链尾的 skip/stop 决定全试完之后怎么办"。
    """

    def test_first_tier_wins(self):
        picks = [{"role": "badge", "token": "ZZZ", "color": "red",
                  "missing": ["any_green", "any"]}]
        r = resolve(hand(), picks)
        self.assertEqual(ids(r), [5], "应该按第一档 any_green 点绿卡")
        self.assertEqual(r["slots"][0]["reason"], "fallback_any_green")
        self.assertEqual(r["issues"], [])

    def test_second_tier_used_when_first_empty(self):
        """手牌没绿卡 ⇒ 第一档 any_green 空，落到第二档 any。"""
        h = [c for c in hand() if c["color"] != "green"]
        picks = [{"role": "badge", "token": "ZZZ", "color": "red",
                  "missing": ["any_green", "any"]}]
        r = resolve(h, picks)
        self.assertEqual(len(r["slots"]), 1)
        self.assertEqual(r["slots"][0]["reason"], "fallback_any")
        self.assertEqual(r["issues"], [])

    def test_chain_exhausted_tail_decides(self):
        """全试完：链尾 skip → 跳过（rule=skip）；链尾 stop → 停手。"""
        h = hand()
        picks = [{"role": "any", "missing": "any"}] * 1 + \
                [{"role": "any", "missing": "any"}] * 1
        # 先把 5 张点光
        picks = [{"role": "any", "missing": "any"} for _ in range(5)]
        picks.append({"role": "badge", "token": "ZZZ", "color": "red",
                      "missing": ["any_red", "skip"]})
        r = resolve(h, picks)
        self.assertEqual(r["issues"][-1]["rule"], "skip")
        self.assertEqual(r["issues"][-1]["reason"], "fallback_exhausted")
        self.assertEqual(r["issues"][-1]["chain"], ["any_red", "skip"])

    def test_chain_without_terminal_defaults_to_stop(self):
        """链尾没写 stop/skip ⇒ 全试完按 stop（fail-closed，不猜）。"""
        picks = [{"role": "badge", "token": "ZZZ", "color": "green",
                  "missing": ["any_red", "any_blue"]}]
        h = [c for c in hand() if c["color"] == "green"]   # 只剩绿卡可点
        r = resolve(h, picks)
        self.assertEqual(r["issues"][-1]["rule"], "stop")

    def test_np_tier_in_chain(self):
        picks = [{"role": "badge", "token": "ZZZ", "color": "red",
                  "missing": ["any_np", "any"]}]
        r = resolve(hand(), picks, np_ready=[{"id": "np3", "x": 1102,
                                              "y": 238, "id_num": 3}])
        self.assertEqual(r["slots"][0]["kind"], "np")
        self.assertEqual(r["slots"][0]["reason"], "fallback_any_np")

    def test_single_string_unchanged(self):
        picks = [{"role": "badge", "token": "ZZZ", "color": "red",
                  "missing": "any"}]
        r = resolve(hand(), picks)
        self.assertEqual(r["slots"][0]["reason"], "fallback_any")
        self.assertNotIn("chain", r["issues"][-1] if r["issues"] else {})


class TestFourColumnCoverage(unittest.TestCase):
    """2026-12-16 用户需求：主选 + 第2/3/4栏三栏，四类卡列全 → 任意手牌都能出满 3 张。

    出卡界面一共四种目标：宝具、红卡、蓝卡、绿卡。三行出卡槽各自把四类都排进
    自己的优先级（主选 + 三栏），逐行贪心挑选；这里穷举 5 张手牌的颜色分布
    （21 种）与宝具就绪情况，验证永远 3 个互不重复的合法目标、零 issue。
    """

    PICKS = [
        # 主选宝具，三栏 红 → 蓝 → 绿
        {"role": "np", "missing": ["any_red", "any_blue", "any_green"]},
        # 主选红卡，三栏 蓝 → 绿 → 宝具
        {"role": "color", "color": "red",
         "missing": ["any_blue", "any_green", "any_np"]},
        # 主选蓝卡，三栏 绿 → 红 → 宝具
        {"role": "color", "color": "blue",
         "missing": ["any_green", "any_red", "any_np"]},
    ]
    NP_AT = {"np1": (515, 245), "np2": (805, 252), "np3": (1102, 238)}
    NP_SETS = [(), ("np1",), ("np2",), ("np1", "np3"),
               ("np1", "np2", "np3")]

    @staticmethod
    def _hand(color_counts):
        """color_counts = (红张数, 绿张数, 蓝张数)，总数 5。"""
        colors = (["red"] * color_counts[0] + ["green"] * color_counts[1]
                  + ["blue"] * color_counts[2])
        cards = [{"slot": i + 1, "cx": 180 + 320 * i, "cy": 700,
                  "color": col} for i, col in enumerate(colors)]
        return build_hand(cards)

    def test_all_hands_and_np_states_fill_three_distinct_targets(self):
        hands = 0
        for red in range(6):
            for green in range(6 - red):
                blue = 5 - red - green
                h = self._hand((red, green, blue))
                for np_ids in self.NP_SETS:
                    np_ready = [{"id": nid, "x": self.NP_AT[nid][0],
                                 "y": self.NP_AT[nid][1],
                                 "id_num": int(nid[-1])} for nid in np_ids]
                    with self.subTest(red=red, green=green, blue=blue,
                                      np=np_ids):
                        r = resolve(h, self.PICKS, np_ready=np_ready)
                        self.assertEqual(r["issues"], [])
                        self.assertEqual(len(r["slots"]), 3)
                        got = ids(r)
                        self.assertEqual(len(set(got)), 3,
                                         "三张不能点到同一张卡/同一个宝具位")
                        n_np = sum(1 for s in r["slots"]
                                   if s["kind"] == "np")
                        self.assertLessEqual(n_np, len(np_ready))
                        for s in r["slots"]:
                            self.assertIn(s["confidence"], ("high", "low"))
                hands += 1
        self.assertEqual(hands, 21)

    def test_priority_order_is_primary_then_second_third_fourth(self):
        """手牌 红蓝绿… + 宝具就绪：第1行先宝具、第2行先红、第3行先蓝。"""
        h = self._hand((2, 1, 2))
        np_ready = [{"id": "np1", "x": 515, "y": 245, "id_num": 1}]
        r = resolve(h, self.PICKS, np_ready=np_ready)
        self.assertEqual(r["issues"], [])
        self.assertEqual([s["reason"] for s in r["slots"]],
                         ["np:np1", "color:red", "color:blue"])

    def test_fallbacks_are_used_in_column_order(self):
        """场景：主选宝具不可用，手牌只有蓝、绿 → 第2栏红失败、第3栏蓝先命中。"""
        h = self._hand((0, 2, 3))
        pick = {"role": "np",
                "missing": ["any_red", "any_blue", "any_green"]}
        r = resolve(h, [pick], np_ready=[])
        self.assertEqual(r["issues"], [])
        self.assertEqual(r["slots"][0]["reason"], "fallback_any_blue")
        self.assertEqual(r["slots"][0]["slot"], 3)

    def test_fallback_to_fourth_column_any_np(self):
        """主选未命中，第2栏红、第3栏绿都没有 → 第4栏宝具命中。"""
        pick = {"role": "badge", "token": "ZZZ", "color": "red",
                "missing": ["any_red", "any_green", "any_np"]}
        h = self._hand((0, 0, 5))            # 5 张全是蓝卡
        r = resolve(h, [pick], np_ready=[
            {"id": "np2", "x": 805, "y": 252, "id_num": 2}])
        self.assertEqual(r["issues"], [])
        self.assertEqual(r["slots"][0]["kind"], "np")
        self.assertEqual(r["slots"][0]["reason"], "fallback_any_np")

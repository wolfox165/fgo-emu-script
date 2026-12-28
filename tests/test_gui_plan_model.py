# -*- coding: utf-8 -*-
"""app2 GUI 的**纯模型**逻辑单测（无需 QApplication，无头可跑）。

覆盖 2026-09-13 第 25 轮审查修复：
- #16 新出卡行安全缺省（role=np + missing=any，不再 skip）——旧缺省"点确定
  即可得到会被校验报错、缺卡必然停在选卡的坏计划"（KB 教训#9 类）；
- #17 出卡行 turn 在新增/删除/上移下移后重排（旧实现留旧编号 → plan_runner
  告警 + 状态栏回合错位）。

注：app2 的**控件**行为仍无自动化测试（仅无头冒烟），与 README「已知限制」
一致；本文件只测不依赖 Qt 事件循环的纯函数/纯方法。
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import app2  # noqa: E402


def make_window(plan):
    """绕过 __init__（不建 Qt 控件/线程）构造载体，只测 plan 相关的纯方法。"""
    w = app2.MainWindow.__new__(app2.MainWindow)
    w.plan = plan
    return w


class TestDefaultPick(unittest.TestCase):
    def test_default_pick_is_safe(self):
        self.assertEqual(app2.DEFAULT_PICK["role"], "np")
        self.assertEqual(app2.DEFAULT_PICK["missing"], "any")
        self.assertNotEqual(app2.DEFAULT_PICK["missing"], "skip")

    def test_default_pick_matches_strategy_vocabulary(self):
        """缺省值必须是 strategy.resolve 认可的 role/missing（否则新行直接非法）。"""
        from strategy import VALID_MISSING, VALID_ROLES
        self.assertIn(app2.DEFAULT_PICK["role"], VALID_ROLES)
        self.assertIn(app2.DEFAULT_PICK["missing"], VALID_MISSING)


class TestRoleAlias(unittest.TestCase):
    """需求 6（2026-09-13）：`emblem` 与 `badge` 等价 → GUI 只保留 badge，
    emblem 作为旧别名在加载时归一化（旧计划/归档 fixtures 仍可读）。"""

    def test_gui_role_choices_exclude_legacy_emblem(self):
        self.assertIn("badge", app2.PICK_ROLES)
        self.assertNotIn("emblem", app2.PICK_ROLES)
        self.assertEqual(app2.PICK_ROLES[0], "np")

    def test_normalize_role_alias(self):
        self.assertEqual(app2.normalize_role("emblem"), "badge")
        for r in ("np", "badge", "no_badge", "color", "any"):
            self.assertEqual(app2.normalize_role(r), r)
        self.assertEqual(app2.normalize_role("???"), "???")

    def test_legacy_emblem_columns_still_defined(self):
        """归一化只影响显示；矩阵仍为 emblem 保留（防旧数据在别处引用时 KeyError）。"""
        self.assertEqual(app2.pick_columns("emblem"),
                         app2.pick_columns("badge"))

    def test_legacy_emblem_role_is_flagged_with_targeted_message(self):
        """`emblem` 角色已删除（2026-09-13 用户"可删"）：残留旧计划必须被校验
        **明确指出**并给出迁移办法（不是含糊的"角色非法"）。"""
        from strategy import validate_plan_levels
        qd = os.path.join(ROOT, "quests", "月光学姐杀狐2T")
        plan = {"plan_version": 1, "record_store": "record_store",
                "sequence": [{"type": "cards", "turn": 1, "needs_attack": True,
                              "picks": [
                                  {"role": "emblem", "id": "A", "color": "red",
                                   "missing": "any_red"},
                                  {"role": "any", "missing": "any"},
                                  {"role": "any", "missing": "any"}]}]}
        lv = validate_plan_levels(qd, plan)
        self.assertTrue(any("emblem 已删除" in e and "badge" in e
                            for e in lv["errors"]), lv)

    def test_no_plan_data_uses_emblem_anymore(self):
        """本仓数据已全量迁移：quests/ 与 tests/fixtures 的计划里不得再有 role=emblem。"""
        import glob
        bad = []
        for fp in (glob.glob(os.path.join(ROOT, "quests", "*", "plan.json"))
                   + glob.glob(os.path.join(ROOT, "tests", "fixtures",
                                            "*", "plan.json"))):
            with open(fp, encoding="utf-8-sig") as f:
                d = json.load(f)
            for st in d.get("sequence", []) or []:
                for pk in st.get("picks", []) or []:
                    if pk.get("role") == "emblem":
                        bad.append(fp)
        self.assertEqual(bad, [], "仍有计划使用已删除的 emblem 角色")


class TestPickColumns(unittest.TestCase):
    """需求 7（2026-09-13 用户）：出卡行编辑按角色灰锁无效列。

    用户问："角色=np 时纹章栏与颜色栏是否无效？能否锁住并用灰色表示？其他角色同理。"
    答+实现：矩阵见 app2.PICK_ROLE_COLUMNS（依据 strategy.resolve 的查找条件），
    无效列 setEnabled(False)（Qt 灰显）+ tooltip 说明 + 面板下方提示行；值保留。"""

    def test_np_locks_token_and_color(self):
        en = app2.pick_columns("np")
        self.assertTrue(en["np"])
        self.assertFalse(en["token"])
        self.assertFalse(en["color"])

    def test_emblem_and_badge_use_token_color_not_np(self):
        for role in ("emblem", "badge"):
            en = app2.pick_columns(role)
            self.assertTrue(en["token"], role)
            self.assertTrue(en["color"], role)
            self.assertFalse(en["np"], role)

    def test_no_badge_and_color_use_color_only(self):
        for role in ("no_badge", "color"):
            en = app2.pick_columns(role)
            self.assertFalse(en["token"], role)
            self.assertTrue(en["color"], role)
            self.assertFalse(en["np"], role)

    def test_any_locks_all_three(self):
        en = app2.pick_columns("any")
        self.assertEqual([k for k, v in en.items() if v], [])

    def test_unknown_role_locks_all(self):
        self.assertEqual([k for k, v in app2.pick_columns("???").items() if v], [])

    def test_ignore_columns_really_unused_by_resolve(self):
        """矩阵的语义保证：标 False 的列，resolve 对该角色确实不读——
        np 带垃圾 token/color 也不影响结果；any 带指定色也不按色挑。"""
        from strategy import build_hand, resolve
        hand = build_hand([{"slot": 1, "cx": 180, "cy": 660, "color": "red",
                            "emblem_id": None, "has_emblem": False},
                           {"slot": 2, "cx": 500, "cy": 660, "color": "blue",
                            "emblem_id": None, "has_emblem": False}])
        r1 = resolve(hand, [{"role": "np", "token": "ZZZ", "color": "blue",
                             "missing": "any_np"}],
                     np_ready=[{"id": "np1", "x": 515, "y": 245, "gold": 900}])
        self.assertEqual(r1["slots"][0]["kind"], "np")
        self.assertEqual(r1["slots"][0]["np_id"], "np1")
        r2 = resolve(hand, [{"role": "any", "color": "blue",
                             "missing": "any"}])
        self.assertEqual(r2["slots"][0]["slot"], 1)      # 与颜色无关 → 取首张


class TestRenumberTurns(unittest.TestCase):
    def test_renumber_after_delete_and_add(self):
        plan = {"sequence": [
            {"type": "record", "src": "a", "seg": "S1"},
            {"type": "cards", "turn": 7,
             "picks": [{"role": "any", "missing": "any"}] * 3},
            {"type": "record", "src": "b", "seg": "S1"},
            {"type": "cards", "turn": 9,
             "picks": [{"role": "any", "missing": "any"}] * 3},
        ]}
        w = make_window(plan)
        w._renumber_turns()
        turns = [s["turn"] for s in plan["sequence"] if s["type"] == "cards"]
        self.assertEqual(turns, [1, 2])

    def test_renumber_ignores_non_cards(self):
        plan = {"sequence": [{"type": "record", "src": "a", "seg": "S1",
                              "name": "S1"}]}
        w = make_window(plan)
        w._renumber_turns()                      # 无出卡行 → 不报错不改动
        self.assertNotIn("turn", plan["sequence"][0])

    def test_renumber_no_plan(self):
        w = make_window(None)
        w._renumber_turns()                      # 无计划 → 静默（不抛异常）


if __name__ == "__main__":
    unittest.main(verbosity=2)

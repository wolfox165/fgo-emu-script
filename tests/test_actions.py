# -*- coding: utf-8 -*-
"""S3-1：动作原子 + 稳定 IR（`runner/actions.py`）。

钉四件事：

1. **schema 版本钉死**——v1（`sequence`）自动转 IR、v2（`atoms`）直接校验、
   不认识的版本 fail-closed（绝不"猜着执行"）；
2. **现有 9 份真计划全部能转**（这是"不破坏现状"的硬证据）；
3. **角色词汇与 strategy 单一来源一致**（`pick.role` 的合法值只在
   `gui/strategy.VALID_ROLES` 定义，这里复制一份并用测试钉住防漂移）；
4. **未接执行器的原子**：加载阶段合法、执行阶段明确 `unsupported_atom` 停下
   ——先定契约再填实现，而不是"没这个概念就写不进去"。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'quests')
import glob
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))
import actions as ACT  # noqa: E402


def real_plans():
    return sorted(glob.glob(os.path.join(ROOT, "quests", "*", "plan.json")))


class TestVocabulary(unittest.TestCase):
    def test_pick_roles_match_strategy(self):
        """role 合法值必须与 gui/strategy.VALID_ROLES 完全一致（防漂移）。"""
        import strategy
        self.assertEqual(tuple(ACT.PICK_ROLES), tuple(strategy.VALID_ROLES))

    def test_schema_version_is_pinned(self):
        self.assertEqual(ACT.SCHEMA_VERSION, 1)

    def test_op_names_are_snake_case(self):
        for op in ACT.OPS:
            self.assertRegex(op, r"^[a-z][a-z_]*$", op)


class TestRealPlans(unittest.TestCase):
    def test_all_real_plans_convert(self):
        plans = real_plans()
        # 2026-11-15：`quests/终龙娘90++借杀狐` 整目录删除（限时活动结束）→ 9 → 8。
        self.assertGreaterEqual(len(plans), 8, "关卡数量不对：%r" % (plans,))
        for p in plans:
            plan = ACT.load_plan(p)
            self.assertEqual(plan.schema_version, ACT.SCHEMA_VERSION, p)
            self.assertTrue(len(plan) > 0, p)
            ops = {a["op"] for a in plan.atoms}
            self.assertTrue(ops <= {"macro", "pick"}, (p, ops))

    def test_converted_atoms_are_runnable(self):
        """现有计划转换后不能含"未接执行器"的原子（否则等于一跑就停）。"""
        for p in real_plans():
            plan = ACT.load_plan(p)
            self.assertEqual(ACT.unsupported_ops(plan), [], p)

    def test_macro_atoms_keep_src_and_seg(self):
        for p in real_plans():
            plan = ACT.load_plan(p)
            for a in plan.atoms:
                if a["op"] == "macro":
                    self.assertTrue(a["src"], p)
                    self.assertTrue(a["seg"], p)

    def test_pick_atoms_have_three_slots(self):
        """现有计划的每回合都是恰好 3 次点击（FGO 铁律）。"""
        for p in real_plans():
            plan = ACT.load_plan(p)
            for a in plan.atoms:
                if a["op"] == "pick":
                    self.assertEqual(len(a["slots"]), 3, (p, a))

    def test_roundtrip_v1_to_ir_and_back(self):
        """v1 → IR → v2 dict → 再加载，原子必须一致（可迁移性）。"""
        for p in real_plans():
            a = ACT.load_plan(p)
            b = ACT.plan_from_dict(a.to_dict(), p)
            self.assertEqual(a.atoms, b.atoms, p)
            self.assertEqual(a.loop, b.loop, p)


class TestValidation(unittest.TestCase):
    def test_unknown_version_rejected(self):
        with self.assertRaises(ACT.PlanError):
            ACT.plan_from_dict({"schema_version": 99, "atoms": []})

    def test_unknown_plan_version_rejected(self):
        with self.assertRaises(ACT.PlanError):
            ACT.plan_from_dict({"plan_version": 7, "sequence": []})

    def test_empty_sequence_is_allowed_but_empty(self):
        """空计划**不算非法**：旧行为里它是"连通性演练"（dry 下 dry_done rc=0）。"""
        plan = ACT.plan_from_dict({"plan_version": 1, "sequence": []})
        self.assertEqual(len(plan.atoms), 0)

    def test_unknown_op_rejected(self):
        errs = ACT.validate_atom({"op": "teleport"})
        self.assertTrue(errs)
        self.assertIn("未知 op", errs[0])

    def test_missing_required_field(self):
        errs = ACT.validate_atom({"op": "macro", "src": "x.record"})
        self.assertTrue(any("seg" in e for e in errs), errs)

    def test_typo_field_rejected(self):
        """拼错字段要报错，不能静默忽略（否则"以为生效了"）。"""
        errs = ACT.validate_atom({"op": "macro", "src": "a", "seg": "S1",
                                  "sgment": "S2"})
        self.assertTrue(any("未知字段" in e for e in errs), errs)

    def test_pick_slot_count_limited(self):
        four = {"op": "pick", "slots": [{"role": "any"}] * 4}
        self.assertTrue(ACT.validate_atom(four))
        two = {"op": "pick", "slots": [{"role": "any"}] * 2}
        self.assertEqual(ACT.validate_atom(two), [])

    def test_bad_role_rejected(self):
        errs = ACT.validate_atom({"op": "pick",
                                  "slots": [{"role": "purple"}]})
        self.assertTrue(any("role" in e for e in errs), errs)

    def test_badge_without_token_rejected(self):
        errs = ACT.validate_atom({"op": "pick",
                                  "slots": [{"role": "badge"}]})
        self.assertTrue(any("token" in e for e in errs), errs)

    def test_skill_range(self):
        self.assertTrue(ACT.validate_atom({"op": "use_servant_skill",
                                           "servant": 4, "skill": 1}))
        self.assertEqual(ACT.validate_atom({"op": "use_servant_skill",
                                            "servant": 3, "skill": 1}), [])

    def test_order_change_range(self):
        self.assertTrue(ACT.validate_atom({"op": "order_change",
                                           "from": 1, "to": 9}))
        self.assertEqual(ACT.validate_atom({"op": "order_change",
                                            "from": 6, "to": 1}), [])

    def test_atom_must_be_object(self):
        errs = ACT.validate_atom("macro")
        self.assertTrue(errs)


class TestUnsupportedAtoms(unittest.TestCase):
    def test_all_ops_are_runnable_now(self):
        """2026-11-11：S3-1 的欠账补完，**九个原子全部接了执行器**。

        缺标定的那两个（cancel / order_change）不是"没实现"，而是"实现好了但
        缺 keymap 坐标"——它们在开跑前的预检里就以 `*_uncalibrated` 停下，
        不会跑到一半才炸。
        """
        self.assertEqual(ACT.unsupported_ops(
            ACT.plan_from_dict({"schema_version": 1,
                                "atoms": [{"op": "order_change", "from": 1,
                                           "to": 4}]})), [])

    def test_runnable_ops(self):
        """全套可执行原子（含 include：它是加载期展开的引用，不需要执行器）。"""
        self.assertEqual(ACT.runnable_ops(),
                         ["cancel", "include", "macro", "order_change", "pick",
                          "reread_hand", "select_enemy", "use_master_skill",
                          "use_servant_skill", "wait_phase"])

    def test_plan_with_unrunnable_atom_is_still_flagged(self):
        """机制不能拆：将来再有"定义好、没实现"的原子，仍要能点名。"""
        old = ACT.OPS["order_change"]["runnable"]
        try:
            ACT.OPS["order_change"]["runnable"] = False
            d = {"schema_version": 1,
                 "atoms": [{"op": "order_change", "from": 1, "to": 4},
                           {"op": "pick", "slots": [{"role": "any"}] * 3}]}
            plan = ACT.plan_from_dict(d)
            self.assertEqual(ACT.unsupported_ops(plan), ["order_change"])
        finally:
            ACT.OPS["order_change"]["runnable"] = old

    def test_servant_skill_atom_is_runnable_now(self):
        d = {"schema_version": 1,
             "atoms": [{"op": "use_servant_skill", "servant": 3, "skill": 1},
                       {"op": "pick", "slots": [{"role": "any"}] * 3}]}
        plan = ACT.plan_from_dict(d)
        self.assertEqual(ACT.unsupported_ops(plan), [])


class TestNewExecutors(unittest.TestCase):
    """wait_phase / select_enemy 的参数校验与 fail-closed（不碰真机）。"""

    def _runner(self, plan):
        import plan_runner as PR
        return PR.PlanRunner(plan=plan,
                             quest_dir=os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞"),
                             live=False,
                             outdir=os.path.join(ROOT, "tests", "_tmp",
                                                 "actions_exec"),
                             log_cb=lambda m: None)

    def test_wait_phase_requires_targets(self):
        r = self._runner({"schema_version": 1, "atoms": []})
        ok, ph = r.play_wait_phase({"op": "wait_phase", "phases": []})
        self.assertFalse(ok)
        self.assertEqual(ph, "wait_phase_no_target")

    def test_select_enemy_rejects_bad_index(self):
        r = self._runner({"schema_version": 1, "atoms": []})
        for bad in (0, 4, "x", None):
            ok, ph = r.play_select_enemy({"op": "select_enemy", "index": bad})
            self.assertFalse(ok)
            self.assertEqual(ph, "select_enemy_bad_index", bad)

    def test_select_enemy_positions_come_from_keymap(self):
        """2026-12-10：`enemy_targets` 已降级为**备用落点**，但键必须仍在。

        主落点走 `enemy_bars.detect()` 读血条再点血条本体；这三组像素只在
        「血条被 Boss 图标整段遮住」的第三次尝试里兜底。键丢了不会让主线挂，
        却会让兜底链整段失效 —— 所以仍然钉死。
        """
        import geom
        km = geom.load_keymap()
        for i in (1, 2, 3):
            self.assertIn("enemy_%d" % i, km["enemy_targets"])

    def test_master_skill_is_calibrated_now(self):
        """2026-11-07 22:50 真机标定完成：四个坐标都在，且是**像素**值。"""
        import geom
        k = geom.load_keymap()          # load_keymap 会把 0~1 解析回像素
        ms = k.get("master_skills") or {}
        for key in ("open", "1", "2", "3"):
            self.assertIn(key, ms, ms)
            x, y = ms[key]
            self.assertGreater(x, 200, (key, ms[key]))
            self.assertGreater(y, 100, (key, ms[key]))
        # 三个技能键应当在同一行、等距（实测间隔 120px）
        xs = [ms[k][0] for k in ("1", "2", "3")]
        self.assertEqual(xs, sorted(xs))
        self.assertAlmostEqual(xs[1] - xs[0], 120, delta=6)
        self.assertAlmostEqual(xs[2] - xs[1], 120, delta=6)
        self.assertEqual(len({ms[k][1] for k in ("1", "2", "3")}), 1)

    def test_master_skill_fails_closed_when_uncalibrated(self):
        """坐标缺失时仍必须拒点（不能拿猜的坐标点危险位置）。"""
        r = self._runner({"schema_version": 1, "atoms": []})
        r.km = {}                        # 模拟未标定
        ok, ph = r.play_master_skill({"op": "use_master_skill", "skill": 1})
        self.assertFalse(ok)
        self.assertEqual(ph, "master_skill_not_calibrated")

    def test_master_skill_bad_index(self):
        r = self._runner({"schema_version": 1, "atoms": []})
        for bad in (0, 4, "x"):
            ok, ph = r.play_master_skill({"op": "use_master_skill", "skill": bad})
            self.assertFalse(ok)
            self.assertEqual(ph, "master_skill_bad_index", bad)

    def test_wait_phase_atom_goes_through_ir(self):
        d = {"schema_version": 1,
             "atoms": [{"op": "wait_phase", "phases": ["command"]}]}
        plan = ACT.plan_from_dict(d)
        self.assertEqual(ACT.unsupported_ops(plan), [])


class TestRunnerIntegration(unittest.TestCase):
    """plan_runner 走 IR：原子分派 + 未接原子明确停。"""

    def _runner(self, plan, quest_dir=None):
        import plan_runner as PR
        return PR.PlanRunner(plan=plan,
                             quest_dir=quest_dir or os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞"),
                             live=False, outdir=os.path.join(ROOT, "tests",
                                                             "_tmp",
                                                             "actions_run"),
                             log_cb=lambda m: None)

    def test_v1_plan_runs_through_ir(self):
        p = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞", "plan.json")
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        r = self._runner(d)
        self.assertTrue(hasattr(r, "plan_ir"))

    def test_uncalibrated_atom_stops_before_start(self):
        """换人/取消已实现但缺标定 ⇒ **开跑前**就停（不是跑到一半才炸）。

        2026-11-11 之前这里报 `unsupported_atom`（执行器没接）；现在执行器接了，
        缺的是 keymap 坐标，所以改成 `*_uncalibrated`，且**一下都不点**。
        """
        d = {"schema_version": 1,
             "quest": "大空洞",
             "atoms": [{"op": "order_change", "from": 1, "to": 4}]}
        r = self._runner(d)
        r.km.pop("order_change", None)      # 本机已真机标定；这里要的是"没标定"的样子
        rc, summary = r.run()
        self.assertEqual(rc, 6)
        self.assertEqual(r.reason, "order_change_uncalibrated")
        self.assertIn("keymap.order_change", summary)

    def test_bad_schema_stops_with_reason(self):
        d = {"schema_version": 42, "atoms": []}
        r = self._runner(d)
        rc, _summary = r.run()
        self.assertEqual(rc, 6)
        self.assertEqual(r.reason, "plan_schema_unsupported")


if __name__ == "__main__":
    unittest.main(verbosity=2)

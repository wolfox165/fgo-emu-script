# -*- coding: utf-8 -*-
"""S3-3 模板机制：`runner/templates.py`（跨关引用命名技能序列）。

只测**机制**（目录发现 / 展开 / 环检测 / 深度上限 / 硬约束），不造真实模板：
真实模板要等御主技能坐标标定完，才能把"录像里的技能序列"无损提出来。
"""
import json
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
import actions as ACT  # noqa: E402
import templates as TPL  # noqa: E402

TMP = os.path.join(ROOT, "tests", "_tmp", "templates")


def write(dirpath, name, payload):
    os.makedirs(dirpath, exist_ok=True)
    with open(os.path.join(dirpath, "%s.json" % name), "w",
              encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)


def tpl(name, atoms):
    return {"schema_version": ACT.SCHEMA_VERSION, "name": name, "atoms": atoms}


SKILL = {"op": "use_servant_skill", "servant": 3, "skill": 1}


class TestDiscovery(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(os.path.join(TMP, "skills"), exist_ok=True)
        write(os.path.join(TMP, "skills"), "a", tpl("a", [SKILL]))

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_find_template(self):
        self.assertTrue(TPL.find_template("a", TMP))
        self.assertIsNone(TPL.find_template("nope", TMP))

    def test_global_wins_over_quest_dir_for_now(self):
        """当前**全局优先**（关卡级覆盖未做）；这里钉住行为免得不小心改掉。"""
        qdir = os.path.join(TMP, "quests", "某关", "skills")
        write(qdir, "a", tpl("a", [{"op": "cancel"}]))
        atoms = TPL.load_template("a", TMP)
        self.assertEqual([x["op"] for x in atoms], ["use_servant_skill"])

    def test_quest_dir_is_searched(self):
        """只存在关卡目录里时也能找到。"""
        qdir = os.path.join(TMP, "quests", "另一关", "skills")
        write(qdir, "only_local", tpl("only_local", [{"op": "cancel"}]))
        atoms = TPL.load_template("only_local", TMP)
        self.assertEqual([x["op"] for x in atoms], ["cancel"])

    def test_missing_template_code(self):
        with self.assertRaises(ACT.PlanError) as ctx:
            TPL.load_template("nope", TMP)
        self.assertEqual(ctx.exception.code, "template_missing")


class TestValidation(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        self.d = os.path.join(TMP, "skills")
        os.makedirs(self.d, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_rejects_macro_in_template(self):
        """模板里不许塞 macro：录像是关卡绑定的，塞进全局命名空间会串场。"""
        write(self.d, "bad", tpl("bad", [{"op": "macro", "src": "x", "seg": "S1"}]))
        with self.assertRaises(ACT.PlanError) as ctx:
            TPL.load_template("bad", TMP)
        self.assertEqual(ctx.exception.code, "template_invalid")
        self.assertIn("macro", str(ctx.exception))

    def test_rejects_empty_atoms(self):
        write(self.d, "empty", {"schema_version": 1, "atoms": []})
        with self.assertRaises(ACT.PlanError) as ctx:
            TPL.load_template("empty", TMP)
        self.assertEqual(ctx.exception.code, "template_invalid")

    def test_rejects_wrong_schema(self):
        write(self.d, "old", {"schema_version": 99, "atoms": [SKILL]})
        with self.assertRaises(ACT.PlanError) as ctx:
            TPL.load_template("old", TMP)
        self.assertEqual(ctx.exception.code, "plan_schema_unsupported")

    def test_rejects_invalid_atom(self):
        write(self.d, "bad2", tpl("bad2", [{"op": "use_servant_skill",
                                            "servant": 9, "skill": 1}]))
        with self.assertRaises(ACT.PlanError) as ctx:
            TPL.load_template("bad2", TMP)
        self.assertEqual(ctx.exception.code, "template_invalid")


class TestExpansion(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        self.d = os.path.join(TMP, "skills")
        os.makedirs(self.d, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def _plan(self, atoms):
        return ACT.plan_from_dict({"schema_version": 1,
                                   "atoms": atoms})

    def test_include_expands_and_keeps_order(self):
        write(self.d, "t1", tpl("t1", [SKILL,
                                       {"op": "use_servant_skill",
                                        "servant": 1, "skill": 2}]))
        plan = self._plan([{"op": "include", "template": "t1"},
                           {"op": "pick", "slots": [{"role": "any"}] * 3}])
        out = TPL.expand(plan, TMP)
        self.assertEqual([a["op"] for a in out.atoms],
                         ["use_servant_skill", "use_servant_skill", "pick"])
        self.assertEqual(out.origins, ["t1", "t1", None])
        self.assertFalse(TPL.has_include(out))

    def test_nested_include(self):
        write(self.d, "inner", tpl("inner", [SKILL]))
        write(self.d, "outer", tpl("outer",
                                   [{"op": "include", "template": "inner"},
                                    {"op": "cancel"}]))
        out = TPL.expand(self._plan([{"op": "include", "template": "outer"}]), TMP)
        self.assertEqual([a["op"] for a in out.atoms],
                         ["use_servant_skill", "cancel"])
        self.assertEqual(out.origins, ["inner", "outer"])

    def test_cycle_detected(self):
        write(self.d, "a", tpl("a", [{"op": "include", "template": "b"}]))
        write(self.d, "b", tpl("b", [{"op": "include", "template": "a"}]))
        with self.assertRaises(ACT.PlanError) as ctx:
            TPL.expand(self._plan([{"op": "include", "template": "a"}]), TMP)
        self.assertEqual(ctx.exception.code, "template_cycle")

    def test_depth_limit(self):
        write(self.d, "d1", tpl("d1", [{"op": "include", "template": "d2"}]))
        write(self.d, "d2", tpl("d2", [{"op": "include", "template": "d3"}]))
        write(self.d, "d3", tpl("d3", [{"op": "include", "template": "d4"}]))
        write(self.d, "d4", tpl("d4", [SKILL]))
        with self.assertRaises(ACT.PlanError) as ctx:
            TPL.expand(self._plan([{"op": "include", "template": "d1"}]), TMP,
                       max_depth=3)
        self.assertEqual(ctx.exception.code, "template_too_deep")

    def test_unexpanded_include_is_flagged(self):
        plan = self._plan([{"op": "include", "template": "t1"}])
        # 没给 root → 不展开；执行器永远不该看到 include
        self.assertTrue(TPL.has_include(plan))


class TestRealPlansHaveNoInclude(unittest.TestCase):
    def test_current_plans_do_not_use_includes_yet(self):
        """现有 9 关还没迁移到模板（S3-3 第二半做），此处只保证不误伤。"""
        import glob
        for p in sorted(glob.glob(os.path.join(ROOT, "quests", "*", "plan.json"))):
            plan = ACT.load_plan(p)
            self.assertFalse(TPL.has_include(plan), p)


if __name__ == "__main__":
    unittest.main(verbosity=2)

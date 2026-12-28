# -*- coding: utf-8 -*-
"""`gui/dsl_model.py` 的单测（**不需要 QApplication**，无头可跑）。

这一层是 GUI 的 DSL 数据层：读写 `battle.dsl.json`、校验、编译、兜底链的
单档/多档互转、给执行器挑计划（DSL 优先、回落 legacy）。把它钉住之后，
明天往 `app2.py` 里接控件时才有一块可靠的地基——控件挂了不会连累数据。

口径注意：`missing`（单档→字符串）与 `on_shortfall`（多档→数组）是**互斥**的，
`dsl._shortfall_chain` 见到两个同时存在会报 `dsl_bad_cards`。这里专门盯这一点。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'quests')
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import dsl_model as M  # noqa: E402
import actions as A    # noqa: E402

QUEST = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")


def _tmp_quest(dsl=None, legacy=None, name="q"):
    """造一个临时关卡目录（只放需要的文件）。"""
    d = tempfile.mkdtemp(prefix="dslmodel_")
    if dsl is not None:
        with open(os.path.join(d, M.DSL_NAME), "w", encoding="utf-8") as f:
            json.dump(dsl, f, ensure_ascii=False, indent=2)
    if legacy is not None:
        with open(os.path.join(d, M.LEGACY_NAME), "w", encoding="utf-8") as f:
            json.dump(legacy, f, ensure_ascii=False, indent=2)
    return d


class TestLoadSave(unittest.TestCase):
    def test_load_shipped_quest(self):
        d = M.load(QUEST)
        self.assertIsNotNone(d)
        self.assertEqual(d["dsl_version"], 1)
        self.assertEqual(len(d["turns"]), 3)
        self.assertTrue(d["_path"].endswith(M.DSL_NAME))

    def test_load_missing_returns_none(self):
        d = tempfile.mkdtemp(prefix="dslmodel_")
        self.assertIsNone(M.load(d))
        self.assertFalse(M.has_dsl(d))

    def test_save_does_not_write_underscore_keys(self):
        """`_path` 之类运行时键不落盘——否则 `_check_keys` 会把文件判非法。"""
        d = M.load(QUEST)
        tmp = _tmp_quest()
        M.save(tmp, d)
        raw = json.load(open(os.path.join(tmp, M.DSL_NAME), encoding="utf-8"))
        self.assertFalse([k for k in raw if k.startswith("_")])
        self.assertEqual(M.validate(M.load(tmp)), [])

    def test_save_then_load_is_equivalent(self):
        d = M.load(QUEST)
        tmp = _tmp_quest()
        M.save(tmp, d)
        back = M.load(tmp)
        for k in ("dsl_version", "quest", "record_store", "loop", "turns"):
            self.assertEqual(back[k], d[k], "键 %s 往返后变了" % k)

    def test_save_is_atomic_no_tmp_left(self):
        d = M.load(QUEST)
        tmp = _tmp_quest()
        M.save(tmp, d)
        self.assertEqual([f for f in os.listdir(tmp) if f.endswith(".tmp")], [])


class TestSkeleton(unittest.TestCase):
    def test_skeleton_compiles(self):
        sk = M.skeleton("测试关")
        self.assertEqual(M.validate(sk), [])
        ir = M.compile_ir(sk)
        self.assertEqual(len(ir["atoms"]), 1)      # 只有 pick
        self.assertEqual(ir["atoms"][0]["op"], "pick")

    def test_skeleton_turns_param(self):
        sk = M.skeleton("测试关", turns=3)
        self.assertEqual([t["turn"] for t in sk["turns"]], [1, 2, 3])

    def test_new_turn_is_runnable_shape(self):
        t = M.new_turn(2)
        self.assertEqual(t["turn"], 2)
        self.assertEqual(t["skills"], [])
        self.assertEqual(len(t["cards"]["slots"]), 3)
        self.assertTrue(t["cards"]["attack"])


class TestValidate(unittest.TestCase):
    def test_shipped_quests_all_valid(self):
        root = os.path.join(ROOT, "quests")
        bad = []
        for name in sorted(os.listdir(root)):
            d = os.path.join(root, name)
            if not os.path.isdir(d) or not M.has_dsl(d):
                continue
            errs = M.validate(M.load(d))
            if errs:
                bad.append("%s: %s" % (name, errs))
        self.assertEqual(bad, [], "有 DSL 的关必须全部通过校验：\n" + "\n".join(bad))

    def test_bad_version_reported_not_raised(self):
        d = M.load(QUEST)
        d["dsl_version"] = 99
        errs = M.validate(d)
        self.assertEqual(len(errs), 1)
        self.assertIn("dsl_bad_version", errs[0])

    def test_unknown_skill_reported(self):
        d = M.load(QUEST)
        d["turns"][0]["skills"] = ["不存在的模板"]
        errs = M.validate(d)
        self.assertEqual(len(errs), 1)
        self.assertIn("dsl_unknown_skill", errs[0])

    def test_both_missing_and_shortfall_is_an_error(self):
        """`missing` 与 `on_shortfall` 同时写必须报错（不是静默取一个）。"""
        d = M.load(QUEST)
        d["turns"][0]["cards"]["slots"][0] = {"role": "np",
                                              "missing": "any",
                                              "on_shortfall": ["any"]}
        errs = M.validate(d)
        self.assertEqual(len(errs), 1)
        self.assertIn("dsl_bad_cards", errs[0])


class TestCompileAndWriteIr(unittest.TestCase):
    def test_write_ir_matches_dsl_compile(self):
        d = M.load(QUEST)
        tmp = _tmp_quest()
        M.save(tmp, d)
        ir, p = M.write_ir(tmp)
        self.assertEqual(os.path.basename(p), M.IR_NAME)
        on_disk = json.load(open(p, encoding="utf-8"))
        self.assertEqual(on_disk["atoms"], ir["atoms"])
        self.assertEqual([a["op"] for a in ir["atoms"]],
                         ["include", "pick", "include", "pick", "include", "pick"])

    def test_write_ir_refuses_when_invalid(self):
        """编译不过时**不写**——磁盘上宁可留着上一次能跑的产物。"""
        d = M.load(QUEST)
        tmp = _tmp_quest()
        M.save(tmp, d)
        M.write_ir(tmp)
        good = open(os.path.join(tmp, M.IR_NAME), encoding="utf-8").read()
        bad = M.load(tmp)
        bad["turns"][0]["skills"] = ["不存在的模板"]
        with self.assertRaises(A.PlanError):
            M.write_ir(tmp, bad)
        self.assertEqual(open(os.path.join(tmp, M.IR_NAME),
                              encoding="utf-8").read(), good)


class TestLoadForRun(unittest.TestCase):
    def test_dsl_wins(self):
        plan, src = M.load_for_run(QUEST)
        self.assertEqual(src, "dsl")
        self.assertEqual(len(plan["atoms"]), 6)
        self.assertTrue(plan["_path"].endswith(M.DSL_NAME))

    def test_legacy_fallback(self):
        legacy = {"plan_version": 1, "quest": "旧关",
                  "record_store": "record_store",
                  "sequence": [{"type": "cards", "turn": 1,
                                "needs_attack": True,
                                "picks": [{"role": "np", "missing": "any"},
                                          {"role": "any", "missing": "any"},
                                          {"role": "any", "missing": "any"}]}],
                  "loop": {"count": 1, "interval_s": 12, "apple": "gold"}}
        tmp = _tmp_quest(legacy=legacy)
        plan, src = M.load_for_run(tmp)
        self.assertEqual(src, "legacy")
        self.assertEqual(plan["quest"], "旧关")
        self.assertTrue(plan["_path"].endswith(M.LEGACY_NAME))

    def test_neither_returns_none(self):
        tmp = tempfile.mkdtemp(prefix="dslmodel_")
        self.assertEqual(M.load_for_run(tmp), (None, None))

    def test_legacy_only_quest_dir_has_no_dsl(self):
        """只有 waves.json 的目录（没有 plan.json / DSL）不该误判。

        2026-11-15：原先指向 `quests/杀冠亚兹拉尔` 这个空壳，它并入 `-借杀狐`
        之后仓库里没有这种目录了，改用临时目录造。
        """
        tmp = tempfile.mkdtemp(prefix="dslmodel_")
        with open(os.path.join(tmp, "waves.json"), "w", encoding="utf-8") as f:
            json.dump({"waves_schema": 1, "quest": "x", "quest_id": 1,
                       "waves": []}, f, ensure_ascii=False)
        self.assertFalse(M.has_dsl(tmp))
        self.assertEqual(M.load_for_run(tmp), (None, None))


class TestTemplates(unittest.TestCase):
    def test_global_and_quest_templates_both_listed(self):
        names = M.template_names(QUEST)
        self.assertIn("t1_luoxi_skill1", names)        # 全局 skills/
        # 大空洞没有自己的 skills/ 目录，所以只有全局那三个
        self.assertEqual(len(names), 3)

    def test_quest_local_templates_listed(self):
        q = os.path.join(ROOT, "quests", "剑冠武藏")
        names = M.template_names(q)
        self.assertIn("wz_jg_s1", names)
        self.assertIn("t1_luoxi_skill1", names)

    def test_template_atoms_readable(self):
        atoms = M.template_atoms("t1_luoxi_skill1", QUEST)
        self.assertEqual(len(atoms), 1)
        self.assertEqual(atoms[0]["op"], "use_servant_skill")

    def test_missing_template_returns_none(self):
        self.assertIsNone(M.template_atoms("不存在的模板", QUEST))


class TestChain(unittest.TestCase):
    def test_single_string(self):
        self.assertEqual(M.slot_chain({"role": "np", "missing": "any"}), ["any"])

    def test_multi_array(self):
        s = {"role": "np", "on_shortfall": ["any_red", "any", "skip"]}
        self.assertEqual(M.slot_chain(s), ["any_red", "any", "skip"])

    def test_neither_is_empty(self):
        self.assertEqual(M.slot_chain({"role": "np"}), [])
        self.assertEqual(M.slot_chain(None), [])

    def test_set_single_writes_missing_string(self):
        s = {}
        M.set_slot_chain(s, ["any"])
        self.assertEqual(s, {"missing": "any"})
        self.assertNotIn("on_shortfall", s)

    def test_set_multi_writes_shortfall_array(self):
        s = {}
        M.set_slot_chain(s, ["any_red", "any"])
        self.assertEqual(s, {"on_shortfall": ["any_red", "any"]})
        self.assertNotIn("missing", s)

    def test_set_is_mutually_exclusive(self):
        """任何情况下**只能有一个**键（两个共存 = `dsl_bad_cards`）。

        注意不断言"一定落 `missing`"：槽位原来写的是 `on_shortfall` 时，单档
        会继续用数组（`["any"]`），这样"打开 → 不改 → 保存"不会凭空产生 diff。
        两种写法编译结果相同，所以这里只钉互斥 + 链能读回来。
        """
        s = {"on_shortfall": ["any_red", "any"]}
        M.set_slot_chain(s, ["any"])
        self.assertNotIn("missing", s)
        self.assertEqual(M.slot_chain(s), ["any"])
        self.assertEqual(len([k for k in ("missing", "on_shortfall")
                              if k in s]), 1)

    def test_set_single_keeps_missing_when_slot_used_missing(self):
        """原来用 `missing` 的槽，单档仍然落 `missing`（保持原写法）。"""
        s = {"missing": "any"}
        M.set_slot_chain(s, ["skip"])
        self.assertEqual(s, {"missing": "skip"})

    def test_set_empty_clears_both(self):
        s = {"missing": "any"}
        M.set_slot_chain(s, [])
        self.assertEqual(s, {})

    def test_roundtrip_through_compile(self):
        """单档 → IR 字符串；多档 → IR 数组。这是 S3-4b 的兼容底线。"""
        d = M.load(QUEST)
        slot = d["turns"][0]["cards"]["slots"][0]
        ir = M.compile_ir(d)
        self.assertEqual(ir["atoms"][1]["slots"][0]["missing"], "any")
        M.set_slot_chain(slot, ["any_red", "any"])
        ir2 = M.compile_ir(d)
        self.assertEqual(ir2["atoms"][1]["slots"][0]["missing"],
                         ["any_red", "any"])

    def test_parse_chain_tolerates_separators(self):
        self.assertEqual(M.parse_chain("any_red, any ，skip、"),
                         ["any_red", "any", "skip"])
        self.assertEqual(M.parse_chain("any_red any"), ["any_red", "any"])
        self.assertEqual(M.parse_chain(""), [])
        self.assertEqual(M.parse_chain(None), [])

    def test_parse_chain_keeps_invalid_tiers(self):
        """非法档位原样保留，交给 validate 报错——不能静默丢成 `any`。"""
        self.assertEqual(M.parse_chain("乱写的, any"), ["乱写的", "any"])

    def test_chain_text(self):
        self.assertEqual(M.chain_text(["any_red", "any"]), "any_red, any")
        self.assertEqual(M.chain_text([]), "")


class TestDescribe(unittest.TestCase):
    def test_describe_slot_single(self):
        self.assertEqual(M.describe_slot({"role": "np", "missing": "any"}), "np")

    def test_describe_slot_multi_shows_arrow(self):
        s = {"role": "np", "on_shortfall": ["any_red", "any", "skip"]}
        self.assertIn("←", M.describe_slot(s))
        self.assertIn("any_red → any → skip", M.describe_slot(s))

    def test_describe_slot_with_np_and_color(self):
        s = {"role": "np", "np": "np3", "missing": "any"}
        self.assertIn("np3", M.describe_slot(s))
        s2 = {"role": "color", "color": "red", "missing": "any"}
        self.assertIn("red", M.describe_slot(s2))

    def test_describe_turn_covers_semantic_actions(self):
        t = {"turn": 1,
             "cancel": True,
             "wait": {"phases": ["command"], "timeout_s": 30},
             "swap": {"from": 1, "to": 4},
             "skills": ["t1"],
             "select_enemy": 3,
             "reread": True,
             "cards": {"attack": True,
                       "slots": [{"role": "any", "missing": "any"}]}}
        s = M.describe_turn(t)
        for kw in ("取消弹窗", "等 command", "换人 1→4", "技能 t1", "选敌 3",
                   "重读手牌", "先点攻击"):
            self.assertIn(kw, s)

    def test_describe_turn_empty(self):
        self.assertEqual(M.describe_turn({"turn": 1}), "（空回合）")

    def test_stats_counts_chains(self):
        d = M.load(QUEST)
        st = M.stats(d)
        self.assertEqual(st["turns"], 3)
        self.assertEqual(st["skills"], 3)
        self.assertEqual(st["slots"], 9)
        self.assertEqual(st["chains"], 0)
        M.set_slot_chain(d["turns"][0]["cards"]["slots"][0], ["any_red", "any"])
        self.assertEqual(M.stats(d)["chains"], 1)

    def test_summary_line_mentions_chain_count(self):
        d = M.load(QUEST)
        self.assertIn("3 回合", M.summary_line(d))
        self.assertIn("多档兜底链", M.summary_line(d))


class TestEveryShippedDslEditable(unittest.TestCase):
    """每个已迁移的关：读 → 存 → 读回，逐字段不变；再改一格链也能编译。

    这是 GUI 编辑器的模拟动作序列。两件事分开验：
    ① **无改动保存必须是空操作**——用户打开一关、什么都不改、点保存，磁盘上
       不该出现莫名其妙的 diff（单档 `missing:"any"` 与 `on_shortfall:["any"]`
       编译结果相同，但写法不同，两种都在已入库的关里出现过）；
    ② 改一格链之后仍然合法、仍能编译。
    """

    def test_save_without_edits_is_a_noop(self):
        root = os.path.join(ROOT, "quests")
        for name in sorted(os.listdir(root)):
            d = os.path.join(root, name)
            if not os.path.isdir(d) or not M.has_dsl(d):
                continue
            with self.subTest(quest=name):
                dsl = M.load(d)
                tmp = _tmp_quest()
                M.save(tmp, dsl)
                back = M.load(tmp)
                for k in ("dsl_version", "quest", "record_store", "loop",
                          "turns"):
                    self.assertEqual(back[k], dsl[k],
                                     "%s 的 %s 存盘后被改写了" % (name, k))
                shutil.rmtree(tmp, ignore_errors=True)

    def test_edit_one_slot_still_compiles(self):
        root = os.path.join(ROOT, "quests")
        for name in sorted(os.listdir(root)):
            d = os.path.join(root, name)
            if not os.path.isdir(d) or not M.has_dsl(d):
                continue
            with self.subTest(quest=name):
                dsl = M.load(d)
                slot = dsl["turns"][0]["cards"]["slots"][0]
                M.set_slot_chain(slot, ["any_red", "any"])
                self.assertEqual(M.validate(dsl), [],
                                 "%s 改成多档链后应当仍然合法" % name)
                ir = M.compile_ir(dsl)
                # 不假定出卡原子固定在下标 1：T1 可能先展开技能模板
                pick_atom = next(a for a in ir["atoms"] if a.get("op") == "pick")
                self.assertEqual(pick_atom["slots"][0]["missing"],
                                 ["any_red", "any"])


if __name__ == "__main__":
    unittest.main()

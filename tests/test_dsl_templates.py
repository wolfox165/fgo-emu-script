# -*- coding: utf-8 -*-
"""`gui/dsl_templates.py` 的单测（**不需要 QApplication**，无头可跑）。

这一层是 HANDOFF_20251114 §5 入口 0 的"可测部分"：模板文件的增删改查、原子
与表格行的互转、以及"这个模板被谁引用"。

**所有写操作都在临时目录里做**（坑表 #18 的同族要求：绝不指向仓库里的
`skills/` 或 `quests/`）。读操作读仓库真数据，用来钉住"现实形态"。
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

import dsl_templates as T      # noqa: E402
import dsl_model as DM         # noqa: E402
import dsl as D                # noqa: E402
import actions as A            # noqa: E402

QUEST = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")
# 2026-12-03：真实关卡从 `quests/` 挪到 `tests/fixtures/quests/` 当夹具，
# 引用扫描的根必须跟着走（`references()` 扫的是 `<root>/quests/*/`）。
FIXTURE_ROOT = os.path.join(ROOT, "tests", "fixtures")


class _TempRoot(object):
    """一棵假的工程树：`<tmp>/skills/` + `<tmp>/quests/<关>/`（含 skills 子目录）。"""

    def __enter__(self):
        self.tmp = tempfile.mkdtemp(prefix="tpl_smoke_")
        self.root = self.tmp
        self.quest = os.path.join(self.tmp, "quests", "试炼")
        os.makedirs(os.path.join(self.root, "skills"))
        os.makedirs(os.path.join(self.quest, "skills"))
        return self

    def __exit__(self, *_a):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def qskills(self, name):
        p = os.path.join(self.quest, "skills", "%s.json" % name)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"schema_version": 1, "name": name,
                                "note": "", "atoms": [
                                    {"op": "use_servant_skill",
                                     "servant": 1, "skill": 1}]},
                               ensure_ascii=False, indent=1) + "\n")
        return p


# ---------------------------------------------------------------- 常量契约
class TestConstants(unittest.TestCase):
    def test_indent_matches_repo_style(self):
        """坑表 #22：GUI 写盘缩进必须与仓库一致（1 空格）。"""
        self.assertEqual(T.INDENT, 1)
        self.assertEqual(T.INDENT, DM.INDENT)

    def test_allowed_ops_is_the_loader_table(self):
        """编辑器的候选 op 必须与加载器的白名单同源（抄一份就会漂）。"""
        self.assertEqual(T.ALLOWED_OPS, T.TPL.ALLOWED_OPS)
        self.assertIn("use_servant_skill", T.ALLOWED_OPS)
        self.assertNotIn("macro", T.ALLOWED_OPS)
        self.assertNotIn("pick", T.ALLOWED_OPS)

    def test_op_order_covers_every_allowed_op(self):
        self.assertEqual(sorted(T.OP_ORDER), sorted(T.ALLOWED_OPS))

    def test_every_op_has_a_chinese_label(self):
        for op in T.OP_ORDER:
            self.assertTrue(T.OP_LABELS.get(op), op)

    def test_default_phase_is_a_valid_phase(self):
        self.assertIn(T.DEFAULT_PHASE, D.VALID_PHASES)

    def test_field_specs_match_action_ranges(self):
        """字段区间必须与 `actions.validate_atom` 的判据一致。"""
        self.assertEqual((T.FIELDS["servant"]["lo"], T.FIELDS["servant"]["hi"]),
                         (1, 3))
        self.assertEqual((T.FIELDS["skill"]["lo"], T.FIELDS["skill"]["hi"]),
                         (1, 3))
        self.assertEqual((T.FIELDS["index"]["lo"], T.FIELDS["index"]["hi"]),
                         (1, 3))
        self.assertEqual((T.FIELDS["from"]["lo"], T.FIELDS["from"]["hi"]),
                         (1, 6))
        self.assertEqual((T.FIELDS["to"]["lo"], T.FIELDS["to"]["hi"]), (1, 6))
        self.assertEqual(T.FIELDS["phases"]["kind"], "phases")

    def test_default_atom_is_valid_for_every_op(self):
        """每一条"新建动作"的默认值本身必须能过校验——否则插一行就红。"""
        for op in T.OP_ORDER:
            a = T.default_atom(op)
            errs = T.validate_atoms([a])
            if op == "include":
                # include 的 template 默认为空，必填字段空着 → 校验必须报
                self.assertTrue(errs, "include 空模板名应该被拦")
                continue
            self.assertEqual(errs, [], "%s 默认值不合法：%s" % (op, errs))

    def test_default_atom_does_not_add_optional_target(self):
        """可选字段不该被默认填上（`target` 是"先发槽位"，语义会变）。"""
        a = T.default_atom("use_servant_skill")
        self.assertNotIn("target", a)
        self.assertEqual(a, {"op": "use_servant_skill", "servant": 1,
                             "skill": 1})


# ---------------------------------------------------------------- 字段联动
class TestFieldWiring(unittest.TestCase):
    def test_fields_follow_actions_ops_table(self):
        """每个 op 显示的字段 = `OPS` 的 required+optional 里认识的那些。"""
        for op in T.OP_ORDER:
            spec = A.OPS[op]
            want = [k for k in (list(spec.get("required") or [])
                                + list(spec.get("optional") or []))
                    if k in T.FIELDS]
            self.assertEqual(T.fields_for(op), want, op)

    def test_required_subset_of_fields(self):
        for op in T.OP_ORDER:
            for k in T.required_for(op):
                self.assertIn(k, T.fields_for(op), op)

    def test_servant_skill_exposes_target_but_not_requires_it(self):
        self.assertEqual(T.fields_for("use_servant_skill"),
                         ["servant", "skill", "target", "note"])
        self.assertEqual(T.required_for("use_servant_skill"),
                         ["servant", "skill"])

    def test_each_op_has_one_row_for_its_declared_fields(self):
        """HANDOFF 清单①的六个参数族都要能找到对应的 op。"""
        self.assertIn("servant", T.fields_for("use_servant_skill"))
        self.assertIn("skill", T.fields_for("use_master_skill"))
        self.assertIn("target", T.fields_for("use_master_skill"))
        self.assertEqual(T.fields_for("order_change"), ["from", "to", "note"])
        self.assertEqual(T.fields_for("select_enemy"), ["index", "note"])
        self.assertEqual(T.fields_for("wait_phase"),
                         ["phases", "timeout_s", "note"])
        self.assertEqual(T.fields_for("cancel"), ["note"])
        self.assertEqual(T.fields_for("reread_hand"), ["note"])
        self.assertEqual(T.fields_for("include"), ["template", "note"])


# ---------------------------------------------------------------- 行 ↔ 原子
class TestRowRoundTrip(unittest.TestCase):
    def test_row_values_drops_empty_strings(self):
        got = T.row_values({"op": "use_servant_skill", "servant": 2,
                            "skill": 3, "note": "  "})
        self.assertEqual(got, {"servant": 2, "skill": 3})

    def test_row_values_keeps_lists_as_lists(self):
        got = T.row_values({"op": "wait_phase", "phases": ("command", "used")})
        self.assertEqual(got["phases"], ["command", "used"])

    def test_atom_from_row_omits_blank_keys(self):
        """空值不写键——手写 JSON 的习惯，也是别制造假 diff。"""
        got = T.atom_from_row("use_servant_skill",
                              {"servant": 1, "skill": 2, "target": None,
                               "note": ""})
        self.assertEqual(got, {"op": "use_servant_skill", "servant": 1,
                               "skill": 2})

    def test_atom_from_row_converts_numeric_strings(self):
        got = T.atom_from_row("use_servant_skill",
                              {"servant": "2", "skill": "3"})
        self.assertEqual(got["servant"], 2)
        self.assertEqual(got["skill"], 3)

    def test_atom_from_row_keeps_bad_numbers_for_the_validator(self):
        """转不成数字时**保留原值**，让校验报"必须是 1–3"，不要静默改默认。"""
        got = T.atom_from_row("use_servant_skill",
                              {"servant": "abc", "skill": 1})
        self.assertEqual(got["servant"], "abc")
        errs = T.validate_atoms([got])
        self.assertTrue(any("servant" in e for e in errs), errs)

    def test_atom_from_row_normalises_single_phase_to_list(self):
        got = T.atom_from_row("wait_phase", {"phases": "command"})
        self.assertEqual(got["phases"], ["command"])

    def test_atom_from_row_drops_empty_phase_list(self):
        got = T.atom_from_row("wait_phase", {"phases": []})
        self.assertNotIn("phases", got)

    def test_round_trip_for_every_op(self):
        """`atom → row → atom` 必须是恒等的（编辑器不会偷偷改值）。"""
        samples = [
            {"op": "use_servant_skill", "servant": 2, "skill": 3},
            {"op": "use_servant_skill", "servant": 1, "skill": 1, "target": 3},
            {"op": "use_master_skill", "skill": 2},
            {"op": "use_master_skill", "skill": 3, "target": 2, "note": "x"},
            {"op": "order_change", "from": 1, "to": 4},
            {"op": "select_enemy", "index": 2},
            {"op": "cancel"},
            {"op": "reread_hand"},
            {"op": "wait_phase", "phases": ["command"]},
            {"op": "wait_phase", "phases": ["card_select", "used"],
             "timeout_s": 2.5},
            {"op": "include", "template": "t1_luoxi_skill1"},
        ]
        for atom in samples:
            row = T.row_values(atom)
            back = T.atom_from_row(atom["op"], row)
            self.assertEqual(back, atom, atom["op"])
            self.assertEqual(T.validate_atoms([back]), [], atom)

    def test_describe_atom_is_one_readable_line(self):
        self.assertEqual(T.describe_atom({"op": "use_servant_skill",
                                          "servant": 3, "skill": 1}),
                         "从者 3 技 1")
        self.assertEqual(T.describe_atom({"op": "use_servant_skill",
                                          "servant": 3, "skill": 1,
                                          "target": 2}),
                         "从者 3 技 1 → 目标 2")
        self.assertEqual(T.describe_atom({"op": "order_change",
                                          "from": 1, "to": 2}), "换人 1 → 2")
        self.assertEqual(T.describe_atom({"op": "wait_phase",
                                          "phases": ["command"]}),
                         "等画面 command")
        self.assertEqual(T.describe_atom({"op": "cancel"}), "取消弹窗")

    def test_describe_atom_never_crashes_on_junk(self):
        """手写 JSON 什么形状都可能；表格得能显示坏行而不是整张表打不开。"""
        for junk in ({}, {"op": "nope"}, {"op": None}, "x", None, [1]):
            self.assertIsInstance(T.describe_atom(junk), str)


# ---------------------------------------------------------------- 校验
class TestValidation(unittest.TestCase):
    def test_empty_atoms_rejected(self):
        self.assertTrue(T.validate_atoms([]))
        self.assertTrue(T.validate_atoms(None))

    def test_escaping_ops_rejected_with_loader_wording(self):
        errs = T.validate_atoms([{"op": "pick", "slots": []}])
        self.assertTrue(any("模板里不允许 op" in e for e in errs), errs)

    def test_wait_phase_name_is_checked_here_not_later(self):
        """比加载器**更严**：相位名要在这里就挡住（加载器只查类型）。"""
        errs = T.validate_atoms([{"op": "wait_phase", "phases": ["cmd"]}])
        self.assertTrue(any("不是合法相位" in e for e in errs), errs)

    def test_wait_phase_valid_names_pass(self):
        for ph in D.VALID_PHASES:
            self.assertEqual(
                T.validate_atoms([{"op": "wait_phase", "phases": [ph]}]), [])

    def test_validate_template_reports_bad_schema_version(self):
        d = {"schema_version": 99, "name": "x",
             "atoms": [{"op": "cancel"}]}
        errs = T.validate_template(d)
        self.assertTrue(any("schema_version" in e for e in errs), errs)

    def test_validate_template_reports_missing_name(self):
        d = {"schema_version": 1, "atoms": [{"op": "cancel"}]}
        errs = T.validate_template(d)
        self.assertTrue(any("name" in e for e in errs), errs)

    def test_validate_template_accepts_shipped_global_templates(self):
        """仓库现存的三个全局模板都必须判为合法（编辑器的现实形态）。"""
        for name in DM.template_names(QUEST):
            p = T.find(name, QUEST)
            if not p:
                continue
            self.assertEqual(T.validate_template(T.load(p)), [], name)


# ---------------------------------------------------------------- 读写
class TestReadWrite(unittest.TestCase):
    def test_save_round_trips_and_strips_underscore_keys(self):
        with _TempRoot() as t:
            p = t.qskills("rt")
            tpl = T.load(p)
            tpl["note"] = "改过的备注"
            T.save(p, tpl)
            back = T.load(p)
            self.assertEqual(back["note"], "改过的备注")
            with open(p, encoding="utf-8") as f:
                raw = json.loads(f.read())
            self.assertNotIn("_path", raw)
            self.assertEqual(set(raw), {"schema_version", "name", "note",
                                        "atoms"})

    def test_save_preserves_crlf_and_trailing_newline(self):
        """按原文件写法写回（仓库里关卡级模板就是 CRLF）。"""
        with _TempRoot() as t:
            p = os.path.join(t.quest, "skills", "crlf.json")
            text = json.dumps({"schema_version": 1, "name": "crlf", "note": "",
                               "atoms": [{"op": "cancel"}]},
                              ensure_ascii=False, indent=1)
            with open(p, "wb") as f:
                f.write((text + "\n").replace("\n", "\r\n").encode("utf-8"))
            T.save(p, T.load(p))
            raw = open(p, "rb").read()
            self.assertIn(b"\r\n", raw)
            self.assertNotIn(b"\r\r\n", raw)
            self.assertTrue(raw.endswith(b"\n"))

    def test_save_preserves_missing_trailing_newline(self):
        """`skills/t1_luoxi_skill1.json` 就没有末尾换行——不能给它加上。"""
        with _TempRoot() as t:
            p = os.path.join(t.root, "skills", "nonl.json")
            text = json.dumps({"schema_version": 1, "name": "nonl", "note": "",
                               "atoms": [{"op": "cancel"}]},
                              ensure_ascii=False, indent=1)
            with open(p, "wb") as f:
                f.write(text.encode("utf-8"))
            T.save(p, T.load(p))
            self.assertFalse(open(p, "rb").read().endswith(b"\n"))

    def test_save_uses_one_space_indent(self):
        with _TempRoot() as t:
            p = t.qskills("ind")
            T.save(p, T.load(p))
            lines = open(p, encoding="utf-8").read().split("\n")
            self.assertTrue(any(x.startswith(' "') for x in lines), lines[:6])

    def test_load_rejects_broken_json(self):
        with _TempRoot() as t:
            p = os.path.join(t.root, "skills", "bad.json")
            open(p, "w", encoding="utf-8").write("{not json")
            with self.assertRaises(T.TemplateError) as cm:
                T.load(p)
            self.assertEqual(cm.exception.code, "template_bad_json")

    def test_load_rejects_non_object_root(self):
        with _TempRoot() as t:
            p = os.path.join(t.root, "skills", "arr.json")
            open(p, "w", encoding="utf-8").write("[1, 2]")
            with self.assertRaises(T.TemplateError):
                T.load(p)

    def test_load_tolerates_utf8_bom(self):
        with _TempRoot() as t:
            p = os.path.join(t.root, "skills", "bom.json")
            body = json.dumps({"schema_version": 1, "name": "bom", "note": "",
                               "atoms": [{"op": "cancel"}]}, indent=1)
            with open(p, "wb") as f:
                f.write(b"\xef\xbb\xbf" + body.encode("utf-8"))
            self.assertEqual(T.load(p)["name"], "bom")

    def test_save_template_refuses_invalid_and_does_not_write(self):
        with _TempRoot() as t:
            p = t.qskills("keep")
            before = open(p, "rb").read()
            saved, problems = T.save_template(
                p, {"schema_version": 1, "name": "keep",
                    "atoms": [{"op": "use_servant_skill", "servant": 9,
                               "skill": 1}]})
            self.assertIsNone(saved)
            self.assertTrue(problems)
            self.assertEqual(open(p, "rb").read(), before)


# ---------------------------------------------------------------- 目录与查找
class TestDirsAndLookup(unittest.TestCase):
    def test_global_dir_comes_before_quest_dir(self):
        with _TempRoot() as t:
            dirs = T.template_dirs(t.quest, t.root)
            self.assertEqual([d["scope"] for d in dirs], ["global", "quest"])

    def test_quest_scope_carries_the_quest_name(self):
        with _TempRoot() as t:
            dirs = T.template_dirs(t.quest, t.root)
            self.assertEqual(dirs[1]["quest"], "试炼")

    def test_no_quest_dir_means_only_global(self):
        with _TempRoot() as t:
            self.assertEqual([d["scope"] for d in T.template_dirs(None, t.root)],
                             ["global"])

    def test_find_prefers_global_like_the_compiler(self):
        """`find` 跟编译走（全局优先），与 `dsl_model.template_atoms` 相反。"""
        with _TempRoot() as t:
            T.create("dup", t.quest, t.root, scope="global")
            t.qskills("dup")
            self.assertEqual(T.scope_of(T.find("dup", t.quest, t.root),
                                        t.quest, t.root), "global")

    def test_shadowed_reports_the_one_that_will_not_be_compiled(self):
        with _TempRoot() as t:
            T.create("dup", t.quest, t.root, scope="global")
            q = t.qskills("dup")
            self.assertEqual(T.shadowed("dup", t.quest, t.root), [q])

    def test_scope_of_returns_none_for_foreign_paths(self):
        with _TempRoot() as t:
            self.assertIsNone(T.scope_of(os.path.join(t.tmp, "x.json"),
                                        t.quest, t.root))

    def test_names_reads_real_repo_quest(self):
        """现实形态（B 级实测）：大空洞看到 3 个全局模板。"""
        names = T.names(QUEST)
        self.assertIn("t1_luoxi_skill1", names)
        self.assertIn("t2_oberon_burst_chain", names)
        self.assertIn("t3_char_lotte_finish", names)


# ---------------------------------------------------------------- CRUD
class TestCrud(unittest.TestCase):
    def test_create_writes_a_loadable_file(self):
        with _TempRoot() as t:
            p, tpl = T.create("new_one", t.quest, t.root)
            self.assertTrue(os.path.exists(p))
            back = T.load(p)
            self.assertEqual(back["name"], "new_one")
            self.assertEqual(back["atoms"], [T.DEFAULT_ATOM])
            self.assertEqual(T.validate_template(back), [])

    def test_create_into_quest_scope_makes_the_dir(self):
        with _TempRoot() as t:
            os.rmdir(os.path.join(t.quest, "skills"))
            p, _tpl = T.create("q1", t.quest, t.root, scope="quest")
            self.assertEqual(os.path.dirname(p),
                             os.path.join(t.quest, "skills"))

    def test_create_rejects_duplicate(self):
        with _TempRoot() as t:
            T.create("dup", t.quest, t.root)
            with self.assertRaises(T.TemplateError) as cm:
                T.create("dup", t.quest, t.root)
            self.assertEqual(cm.exception.code, "template_exists")

    def test_bad_names_rejected(self):
        for bad in ("", "  ", "../evil", ".hidden", "a/b", "a b"):
            with self.assertRaises(T.TemplateError, msg=bad):
                T.create(bad, None, None)

    def test_good_names_accepted(self):
        with _TempRoot() as t:
            for ok in ("t1_luoxi_skill1", "zl_s1b", "qgnoah_s1", "a.b", "x+1"):
                T.create(ok, t.quest, t.root)

    def test_rename_moves_the_file_and_keeps_the_inner_name(self):
        with _TempRoot() as t:
            p = t.qskills("old")
            newp = T.rename(p, "fresh")
            self.assertFalse(os.path.exists(p))
            self.assertTrue(os.path.exists(newp))
            self.assertEqual(T.load(newp)["name"], "old")   # 内容不动
            self.assertTrue(T.check_name_consistency(newp))

    def test_rename_can_fix_the_inner_name_on_request(self):
        """GUI 走这条：改完名不该在界面上留一条「名字不一致」的警告。"""
        with _TempRoot() as t:
            p = t.qskills("old")
            newp = T.rename(p, "fresh", fix_inner=True)
            self.assertEqual(T.load(newp)["name"], "fresh")
            self.assertEqual(T.check_name_consistency(newp), [])
            self.assertEqual(T.load(newp)["atoms"],
                             [{"op": "use_servant_skill", "servant": 1,
                               "skill": 1}])

    def test_rename_fix_inner_keeps_a_broken_file_renamable(self):
        """内容坏掉也要能改名——改名是文件操作，不该被 JSON 解析绑住。"""
        with _TempRoot() as t:
            p = t.qskills("bad")
            with open(p, "w", encoding="utf-8") as f:
                f.write("{ 这不是 json")
            newp = T.rename(p, "renamed_bad", fix_inner=True)
            self.assertTrue(os.path.exists(newp))
            self.assertFalse(os.path.exists(p))

    def test_rename_to_same_name_is_a_noop(self):
        with _TempRoot() as t:
            p = t.qskills("same")
            self.assertEqual(T.rename(p, "same"), p)

    def test_rename_onto_existing_rejected(self):
        with _TempRoot() as t:
            p = t.qskills("a")
            t.qskills("b")
            with self.assertRaises(T.TemplateError) as cm:
                T.rename(p, "b")
            self.assertEqual(cm.exception.code, "template_exists")

    def test_delete_removes_the_file(self):
        with _TempRoot() as t:
            p = t.qskills("gone")
            self.assertEqual(T.delete(p), p)
            self.assertFalse(os.path.exists(p))

    def test_duplicate_copies_atoms_and_renames(self):
        with _TempRoot() as t:
            p = t.qskills("src")
            newp, tpl = T.duplicate(p, "copy", t.quest, t.root)
            self.assertNotEqual(p, newp)
            self.assertEqual(tpl["name"], "copy")
            self.assertEqual(T.load(newp)["atoms"], T.load(p)["atoms"])

    def test_duplicate_follows_source_scope_by_default(self):
        with _TempRoot() as t:
            qp = t.qskills("qsrc")
            newp, _tpl = T.duplicate(qp, "qcopy", t.quest, t.root)
            self.assertEqual(os.path.dirname(newp),
                             os.path.join(t.quest, "skills"))

    def test_duplicate_can_be_forced_to_global(self):
        with _TempRoot() as t:
            qp = t.qskills("qsrc")
            newp, _tpl = T.duplicate(qp, "gcopy", t.quest, t.root,
                                     scope="global")
            self.assertEqual(os.path.dirname(newp),
                             os.path.join(t.root, "skills"))

    def test_duplicate_onto_existing_rejected(self):
        with _TempRoot() as t:
            p = t.qskills("s1")
            t.qskills("s2")
            with self.assertRaises(T.TemplateError) as cm:
                T.duplicate(p, "s2", t.quest, t.root)
            self.assertEqual(cm.exception.code, "template_exists")

    def test_new_dict_has_the_repo_key_order(self):
        d = T.new_dict("x", [{"op": "cancel"}], "备注")
        self.assertEqual(list(d), ["schema_version", "name", "note", "atoms"])
        self.assertEqual(d["schema_version"], A.SCHEMA_VERSION)


# ---------------------------------------------------------------- 引用查询
class TestReferences(unittest.TestCase):
    def test_reference_text_finds_real_quests(self):
        """B 级实测：t1_luoxi_skill1 被大空洞与娄希三宝具两个关卡引用。"""
        txt = T.reference_text("t1_luoxi_skill1", root=FIXTURE_ROOT,
                               quest_dir=QUEST)
        self.assertIn("大空洞", txt)
        self.assertIn("娄希三宝具", txt)

    def test_reference_text_of_unused_template_says_so(self):
        self.assertIn("没有关卡或模板引用",
                      T.reference_text("definitely_not_a_template_xyz"))

    def test_references_returns_quest_kind_with_turn_detail(self):
        # 2026-12-03：真关卡搬进夹具后，扫的根要指到 `tests/fixtures`，
        # 否则这里会退化成"空集也通过"（`kinds == set()` 不算 {"quest"}，
        # 但换成 `assertIn` 就会静默永远通过）。
        refs = T.references("t1_luoxi_skill1", FIXTURE_ROOT, QUEST)
        kinds = {r["kind"] for r in refs}
        self.assertEqual(kinds, {"quest"})
        self.assertTrue(all(r["detail"].startswith("T") for r in refs))

    def test_references_detects_include_atoms(self):
        """include 也是一种引用——改它一样会影响别人。"""
        with _TempRoot() as t:
            T.create("inner", t.quest, t.root, scope="global")
            outer = os.path.join(t.root, "skills", "outer.json")
            T.save(outer, {"schema_version": 1, "name": "outer", "note": "",
                           "atoms": [{"op": "include", "template": "inner"}]})
            refs = T.references("inner", t.root, t.quest)
            self.assertEqual([r["kind"] for r in refs], ["template"])
            self.assertIn("outer", refs[0]["label"])
            self.assertEqual(refs[0]["detail"], "第 1 条")

    def test_references_ignores_itself(self):
        with _TempRoot() as t:
            T.create("solo", t.quest, t.root)
            self.assertEqual(T.references("solo", t.root, t.quest), [])

    def test_references_skips_broken_files(self):
        """一个坏模板不能让"引用查询"整个炸掉（它只是个提示功能）。"""
        with _TempRoot() as t:
            T.create("ok", t.quest, t.root)
            with open(os.path.join(t.root, "skills", "broken.json"),
                      "w", encoding="utf-8") as f:
                f.write("{oops")
            self.assertEqual(T.references("ok", t.root, t.quest), [])

    def test_reference_text_joins_multiple_sources(self):
        with _TempRoot() as t:
            T.create("inner", t.quest, t.root, scope="global")
            for i, nm in enumerate(("oa", "ob"), 1):
                T.save(os.path.join(t.root, "skills", "%s.json" % nm),
                       {"schema_version": 1, "name": nm, "note": "",
                        "atoms": [{"op": "include", "template": "inner"}]})
            txt = T.reference_text("inner", t.root, t.quest)
            self.assertIn("oa", txt)
            self.assertIn("ob", txt)
            self.assertIn("；", txt)


# ---------------------------------------------------------------- 名字一致性
class TestNameConsistency(unittest.TestCase):
    def test_inconsistent_name_reported(self):
        with _TempRoot() as t:
            p = os.path.join(t.root, "skills", "file_name.json")
            T.save(p, {"schema_version": 1, "name": "other_name", "note": "",
                       "atoms": [{"op": "cancel"}]})
            msgs = T.check_name_consistency(p)
            self.assertEqual(len(msgs), 1)
            self.assertIn("other_name", msgs[0])

    def test_consistent_name_is_silent(self):
        with _TempRoot() as t:
            p = t.qskills("match")
            self.assertEqual(T.check_name_consistency(p), [])

    def test_unreadable_file_reports_nothing(self):
        with _TempRoot() as t:
            p = os.path.join(t.root, "skills", "junk.json")
            open(p, "w", encoding="utf-8").write("nope")
            self.assertEqual(T.check_name_consistency(p), [])


# ---------------------------------------------------------------- 与 loader 对齐
class TestLoaderAgreement(unittest.TestCase):
    def test_everything_we_accept_the_loader_accepts(self):
        """我们放行的模板，`templates.load_template` 必须也能加载。"""
        with _TempRoot() as t:
            atoms = [T.default_atom(op) for op in T.OP_ORDER
                     if op != "include"]
            p = os.path.join(t.root, "skills", "agree.json")
            T.save(p, {"schema_version": 1, "name": "agree", "note": "",
                       "atoms": atoms})
            self.assertEqual(T.validate_template(T.load(p)), [])
            # load_template 返回的是**原子列表**（不是模板对象）
            got = T.TPL.load_template("agree", t.root)
            self.assertEqual(got, atoms)

    def test_shipped_templates_expand_same_atoms_after_edit_save(self):
        """编辑后存回，`expand` 看到的原子与编辑器的 atoms 逐条相等。"""
        with _TempRoot() as t:
            p = t.qskills("exp")
            d = T.load(p)
            d["atoms"] = [{"op": "use_master_skill", "skill": 2},
                          {"op": "cancel"}]
            T.save(p, d)
            plan = A.Plan(1, "x", "record_store",
                          [{"op": "include", "template": "exp"}], {},
                          None)
            ir = T.TPL.expand(plan, t.root)
            ops = [a.get("op") for a in ir.atoms]
            self.assertEqual(ops, ["use_master_skill", "cancel"])


if __name__ == "__main__":
    unittest.main()

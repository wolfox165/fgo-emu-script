# -*- coding: utf-8 -*-
"""`gui/dsl_edit.py` 的单测（**不需要 QApplication**，无头可跑）。

这一层是 HANDOFF_20261114 §3.4 六步接线的"可测部分"：把一次点击翻译成对 DSL
dict 的哪几处改动。控件本身仍靠无头冒烟（见 `tests/test_app2_smoke.py`）。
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

import dsl_edit as E            # noqa: E402
import dsl_model as DM         # noqa: E402
import dsl as D                # noqa: E402

QUEST = os.path.join(ROOT, "quests", "月光学姐杀狐2T")
QUEST_KU = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")


def load(qd=QUEST):
    return copy.deepcopy(DM.load(qd))


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class TestAppleMapping(unittest.TestCase):
    """`loop.apple` 两套词表（DSL `none` / GUI `off`）——接错就是 `dsl_bad_loop`。"""

    def test_off_maps_to_none(self):
        self.assertEqual(E.apple_to_dsl("off"), "none")
        self.assertEqual(E.apple_to_gui("none"), "off")

    def test_other_tiers_pass_through(self):
        for k in ("gold", "silver", "bronze", "copper"):
            self.assertEqual(E.apple_to_dsl(k), k)
            self.assertEqual(E.apple_to_gui(k), k)

    def test_empty_defaults_to_gold(self):
        self.assertEqual(E.apple_to_dsl(""), "gold")
        self.assertEqual(E.apple_to_gui(None), "gold")

    def test_apply_loop_writes_dsl_vocabulary(self):
        """GUI 选「不使用（人工）」→ DSL 必须落 `none`，且整份能过校验。"""
        d = load()
        E.apply_loop(d, 9, 12, "off")
        self.assertEqual(d["loop"]["apple"], "none")
        self.assertEqual(DM.validate(d), [])

    def test_apply_loop_roundtrip_keeps_shipped_value(self):
        """打开关卡 → 只改循环次数 → 保存：apple 的 DSL 值不该被 GUI 词表污染。"""
        d = load()
        gui = E.apple_to_gui(d["loop"]["apple"])
        E.apply_loop(d, 9, 12, gui)
        self.assertEqual(d["loop"]["apple"], "copper")   # 该关原本是 copper


class TestTurns(unittest.TestCase):
    def test_renumber_fills_gaps(self):
        d = {"turns": [{"turn": 1}, {"turn": 5}, {"turn": 9}]}
        self.assertTrue(E.renumber_turns(d))
        self.assertEqual([t["turn"] for t in d["turns"]], [1, 2, 3])

    def test_renumber_is_idempotent(self):
        d = load()
        self.assertFalse(E.renumber_turns(d))       # 已入库的都是 1..N
        self.assertFalse(E.renumber_turns(d))

    def test_add_turn_appends_and_renumbers(self):
        d = load()
        n = len(E.turns(d))
        t = E.add_turn(d)
        self.assertEqual(len(E.turns(d)), n + 1)
        self.assertEqual(t["turn"], n + 1)
        self.assertEqual([x["turn"] for x in E.turns(d)],
                         list(range(1, n + 2)))
        self.assertEqual(DM.validate(d), [])

    def test_add_turn_at_position(self):
        d = load()
        E.add_turn(d, at=0)
        self.assertEqual([x["turn"] for x in E.turns(d)], [1, 2, 3])
        self.assertEqual(DM.validate(d), [])

    def test_delete_turn_renumbers(self):
        d = load()
        gone = E.delete_turn(d, 0)
        self.assertIsNotNone(gone)
        self.assertEqual([x["turn"] for x in E.turns(d)], [1])
        self.assertEqual(DM.validate(d), [])

    def test_delete_turn_out_of_range_is_noop(self):
        d = load()
        before = copy.deepcopy(d)
        self.assertIsNone(E.delete_turn(d, 99))
        self.assertEqual(d, before)

    def test_move_turn_swaps_and_renumbers(self):
        """`turn` 字段会被重排，所以只能比**内容**（这里比 skills 顺序）。"""
        d = load()
        first_skills = list(E.turns(d)[0].get("skills") or [])
        self.assertTrue(first_skills)            # 该关每回合都有技能
        self.assertTrue(E.move_turn(d, 0, 1))
        self.assertEqual(E.turns(d)[1].get("skills"), first_skills)
        self.assertEqual([x["turn"] for x in E.turns(d)], [1, 2])

    def test_move_turn_out_of_range_is_noop(self):
        d = load()
        self.assertFalse(E.move_turn(d, 0, -1))
        self.assertFalse(E.move_turn(d, 1, 1))


class TestSlots(unittest.TestCase):
    def test_add_slot_caps_at_three(self):
        d = load()
        t = E.turns(d)[0]
        while len(E.cards_slots(t)) < 3:
            self.assertIsNotNone(E.add_slot(t))
        self.assertIsNone(E.add_slot(t))
        self.assertEqual(len(E.cards_slots(t)), 3)
        self.assertEqual(DM.validate(d), [])

    def test_delete_slot_keeps_one(self):
        d = load()
        t = E.turns(d)[0]
        while len(E.cards_slots(t)) > 1:
            self.assertIsNotNone(E.delete_slot(t, len(E.cards_slots(t)) - 1))
        self.assertIsNone(E.delete_slot(t, 0))
        self.assertEqual(len(E.cards_slots(t)), 1)
        self.assertEqual(DM.validate(d), [])

    def test_role_columns_matrix(self):
        self.assertTrue(E.role_columns("np")["np"])
        self.assertFalse(E.role_columns("np")["token"])
        self.assertTrue(E.role_columns("badge")["token"])
        self.assertTrue(E.role_columns("badge")["color"])
        self.assertFalse(E.role_columns("any")["token"])
        self.assertFalse(E.role_columns("???")["np"])

    def test_role_columns_cover_every_valid_role(self):
        """矩阵漏一个角色 → 该角色的列会按"都不用"处理（改了不生效且不报错）。"""
        for r in E.ROLES:
            self.assertIn(r, E.ROLE_COLUMNS)


class TestChainEditing(unittest.TestCase):
    """§3.4 ③：`缺失时` 从单值下拉改成链输入框。"""

    def test_preview_lists_tiers(self):
        out = E.chain_preview("any_red, any, skip")
        self.assertIn("第 1 档 any_red", out)
        self.assertIn("第 3 档 skip", out)
        self.assertIn("→", out)
        self.assertNotIn("⚠", out)

    def test_preview_flags_invalid_tier(self):
        out = E.chain_preview("any_red, nope")
        self.assertIn("⚠", out)
        self.assertIn("nope", out)

    def test_preview_empty(self):
        self.assertIn("stop", E.chain_preview(""))

    def test_apply_single_writes_missing_string(self):
        slot = {"role": "np"}
        bad = E.apply_chain_text(slot, "any")
        self.assertEqual(bad, [])
        self.assertEqual(slot, {"role": "np", "missing": "any"})

    def test_apply_multi_writes_shortfall_array(self):
        slot = {"role": "np"}
        E.apply_chain_text(slot, "any_red, any, skip")
        self.assertEqual(slot["on_shortfall"], ["any_red", "any", "skip"])
        self.assertNotIn("missing", slot)

    def test_apply_keeps_original_writing_style(self):
        """坑表 #11：原槽写 `on_shortfall: ["skip"]`，改成单档 `skip` 仍要落数组。"""
        slot = {"role": "badge", "on_shortfall": ["skip"]}
        E.apply_chain_text(slot, "skip")
        self.assertEqual(slot, {"role": "badge", "on_shortfall": ["skip"]})

    def test_apply_reports_invalid_but_still_writes(self):
        """非法档位原样写回（让校验去报错），不静默丢弃。"""
        slot = {"role": "any"}
        bad = E.apply_chain_text(slot, "bogus")
        self.assertEqual(bad, ["bogus"])
        self.assertEqual(slot["missing"], "bogus")

    def test_apply_empty_clears_both(self):
        slot = {"role": "any", "missing": "any"}
        E.apply_chain_text(slot, "")
        self.assertEqual(slot, {"role": "any"})

    def test_edit_then_save_compiles(self):
        d = load()
        slot = E.cards_slots(E.turns(d)[0])[0]
        E.apply_chain_text(slot, "any_red, any, skip")
        self.assertEqual(DM.validate(d), [])
        ir = DM.compile_ir(d)
        pick = [a for a in ir["atoms"] if a["op"] == "pick"][0]
        self.assertEqual(pick["slots"][0]["missing"],
                         ["any_red", "any", "skip"])

    def test_slot_row(self):
        row = E.slot_row({"role": "badge", "token": "A", "color": "red",
                          "on_shortfall": ["skip"]})
        self.assertEqual(row["role"], "badge")
        self.assertEqual(row["token"], "A")
        self.assertEqual(row["chain"], "skip")


class TestSkills(unittest.TestCase):
    def test_skill_text_reports_atom_count(self):
        txt = E.skill_text("yg_t1", quest_dir=QUEST)
        self.assertIn("yg_t1", txt)
        self.assertIn("原子", txt)
        self.assertNotIn("缺失", txt)

    def test_skill_text_missing_template(self):
        self.assertIn("模板缺失", E.skill_text("no_such_tpl", quest_dir=QUEST))

    def test_add_skill_dedupes(self):
        d = load()
        self.assertFalse(E.add_skill(d, 0, "yg_t1"))     # 已有
        self.assertTrue(E.add_skill(d, 0, "yg_t2"))
        self.assertEqual(E.turns(d)[0]["skills"], ["yg_t1", "yg_t2"])

    def test_add_skill_unknown_name_is_allowed_by_model_but_rejected_by_validate(self):
        """模型层不拦（用户可能先写名字再建模板），校验层必须报错。"""
        d = load()
        self.assertTrue(E.add_skill(d, 0, "no_such_tpl"))
        problems = DM.validate(d)
        self.assertTrue(any("dsl_unknown_skill" in p for p in problems))

    def test_drop_skill(self):
        d = load()
        self.assertTrue(E.drop_skill(d, 0, "yg_t1"))
        self.assertEqual(E.turns(d)[0]["skills"], [])
        self.assertFalse(E.drop_skill(d, 0, "yg_t1"))

    def test_move_skill_changes_expansion_order(self):
        """`skills` 顺序 = include 原子的展开顺序，必须能调。"""
        d = load()
        E.add_skill(d, 0, "yg_t2")
        self.assertTrue(E.move_skill(d, 0, "yg_t2", -1))
        self.assertEqual(E.turns(d)[0]["skills"], ["yg_t2", "yg_t1"])
        ir = DM.compile_ir(d)
        inc = [a["template"] for a in ir["atoms"] if a["op"] == "include"]
        self.assertEqual(inc[0], "yg_t2")

    def test_set_skills_dedupes_and_strips(self):
        d = load()
        got = E.set_skills(d, 0, [" a ", "a", "", "b"])
        self.assertEqual(got, ["a", "b"])

    def test_set_skills_out_of_range(self):
        self.assertEqual(E.set_skills(load(), 99, ["x"]), [])


class TestTreeAndDetail(unittest.TestCase):
    def test_tree_rows_cover_every_turn(self):
        d = load()
        rows = E.tree_rows(d, quest_dir=QUEST)
        self.assertEqual(len(rows), len(E.turns(d)))
        self.assertEqual(rows[0]["label"], "T1")
        self.assertEqual(rows[0]["index"], 0)

    def test_tree_rows_children_follow_compile_order(self):
        """子项顺序必须与 `dsl.compile_to_ir` 的展开顺序一致（读一眼=实际顺序）。

        展开顺序：cancel → wait → swap → skills → select_enemy → reread → cards，
        所以这个回合（cancel/wait/swap + skills + select_enemy/reread + cards）
        应当是 3 个 verb、1 个 skill、2 个 verb、1 个 slot。
        """
        d = {"turns": [{"turn": 1, "reread": True, "select_enemy": 2,
                        "skills": ["a"], "swap": {"from": 1, "to": 4},
                        "wait": "ready", "cancel": True,
                        "cards": {"attack": True,
                                  "slots": [{"role": "np", "missing": "any"}]}}]}
        kids = E.tree_rows(d)[0]["children"]
        self.assertEqual([k["kind"] for k in kids],
                         ["verb"] * 3 + ["skill"] + ["verb"] * 2 + ["slot"])
        # 再钉一次具体顺序（只比 kind 会漏掉"换了两条 verb 的位置"这类错）
        self.assertEqual([k["label"] for k in kids],
                         ["取消弹窗", "等画面", "换人", "技能", "选敌", "重读手牌",
                          "槽 #1"])

    def test_tree_rows_marks_slot_kind(self):
        d = load()
        kids = E.tree_rows(d, quest_dir=QUEST)[0]["children"]
        slots = [k for k in kids if k["kind"] == "slot"]
        self.assertEqual(len(slots), len(E.cards_slots(E.turns(d)[0])))
        self.assertEqual(slots[0]["slot"], 0)

    def test_detail_text_has_raw_json(self):
        d = load()
        txt = E.detail_text(d, 0, quest_dir=QUEST)
        self.assertIn("第 1 回合", txt)
        self.assertIn("原始 JSON", txt)
        self.assertIn('"role"', txt)

    def test_detail_text_out_of_range(self):
        self.assertEqual(E.detail_text(load(), 99), "")


class TestSave(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dsl_edit_")
        self.qd = os.path.join(self.tmp, "q")
        os.makedirs(self.qd)
        d = load()
        d["quest"] = "q"
        DM.save(self.qd, d)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_save_valid_writes(self):
        d = DM.load(self.qd)
        path, problems = E.save(self.qd, d)
        self.assertEqual(problems, [])
        self.assertTrue(os.path.exists(path))
        self.assertEqual(DM.validate(DM.load(self.qd)), [])

    def test_save_invalid_refuses_without_force(self):
        """§3.4 ⑤：非法先**不写**，把问题交回 GUI 弹确认框。"""
        d = DM.load(self.qd)
        d["dsl_version"] = 99
        before = _read(DM.dsl_path(self.qd))
        path, problems = E.save(self.qd, d)
        self.assertIsNone(path)
        self.assertTrue(any("dsl_bad_version" in p for p in problems))
        after = _read(DM.dsl_path(self.qd))
        self.assertEqual(before, after)          # 原件没被动

    def test_save_invalid_with_force_writes(self):
        """允许保存半成品：用户坚持 → 落盘，且下次打开能看到自己的半成品。"""
        d = DM.load(self.qd)
        d["dsl_version"] = 99
        path, problems = E.save(self.qd, d, force=True)
        self.assertTrue(path)
        self.assertTrue(problems)
        self.assertEqual(DM.load(self.qd)["dsl_version"], 99)

    def test_save_strips_underscore_keys(self):
        d = DM.load(self.qd)
        d["_path"] = "x"
        d["_scratch"] = {"a": 1}
        E.save(self.qd, d)
        on_disk = json.loads(_read(DM.dsl_path(self.qd)))
        self.assertNotIn("_path", on_disk)
        self.assertNotIn("_scratch", on_disk)


class TestIrSyncNote(unittest.TestCase):
    def test_shipped_quests_are_in_sync(self):
        """9 关已入库的 plan.ir.json 都该是同步的（生成物与 DSL 一致）。

        允许 `"同步（仅备注不同…）"`：`note` 是人读备注，改它不会改变任何要执行的
        原子（大空洞就是这种情况——IR 里留着 S3-3 的旧 note）。
        """
        for name in sorted(os.listdir(os.path.join(ROOT, "quests"))):
            qd = os.path.join(ROOT, "quests", name)
            if not DM.has_dsl(qd):
                continue
            with self.subTest(quest=name):
                self.assertTrue(E.ir_sync_note(qd).startswith("同步"),
                                E.ir_sync_note(qd))

    def test_note_only_difference_is_not_stale(self):
        """只差 `note` 不能报"过期"——否则用户为了改一句备注得重新编译 IR。"""
        tmp = tempfile.mkdtemp(prefix="dsl_note_")
        try:
            qd = os.path.join(tmp, "q")
            os.makedirs(qd)
            d = load()
            d["quest"] = "q"
            DM.save(qd, d)
            DM.write_ir(qd, d)
            self.assertEqual(E.ir_sync_note(qd), "同步")
            d2 = DM.load(qd)
            d2["note"] = "改了一句备注"
            DM.save(qd, d2)
            self.assertTrue(E.ir_sync_note(qd).startswith("同步"))
            self.assertIn("备注", E.ir_sync_note(qd))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_stale_detected(self):
        tmp = tempfile.mkdtemp(prefix="dsl_ir_")
        try:
            qd = os.path.join(tmp, "q")
            os.makedirs(qd)
            d = load()
            d["quest"] = "q"
            DM.save(qd, d)
            self.assertIn("缺失", E.ir_sync_note(qd))
            DM.write_ir(qd, d)
            self.assertEqual(E.ir_sync_note(qd), "同步")
            # 改 DSL 但不重编译 → 必须报"过期"
            d2 = DM.load(qd)
            E.apply_chain_text(E.cards_slots(E.turns(d2)[0])[0], "any_red, any")
            DM.save(qd, d2)
            self.assertIn("过期", E.ir_sync_note(qd))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_compile_error_reported_not_raised(self):
        tmp = tempfile.mkdtemp(prefix="dsl_ir_bad_")
        try:
            qd = os.path.join(tmp, "q")
            os.makedirs(qd)
            d = load()
            d["quest"] = "q"
            d["dsl_version"] = 99
            DM.save(qd, d)
            out = E.ir_sync_note(qd)
            self.assertTrue("编译不过" in out or "缺失" in out)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestRunPlan(unittest.TestCase):
    def test_dsl_quest_returns_ir(self):
        plan, source, err = E.run_plan(QUEST_KU)
        self.assertIsNone(err)
        self.assertEqual(source, "dsl")
        self.assertIn("atoms", plan)
        self.assertNotIn("sequence", plan)

    def test_ir_is_runnable_shape(self):
        """GUI 运行拿到的形状必须能被 `battle_loop.is_runnable_plan` 认（坑表 #10）。"""
        import battle_loop as BL
        plan, source, err = E.run_plan(QUEST_KU)
        self.assertIsNone(err)
        self.assertTrue(BL.is_runnable_plan(plan))

    def test_compile_error_returns_err_not_raises(self):
        tmp = tempfile.mkdtemp(prefix="dsl_run_")
        try:
            qd = os.path.join(tmp, "q")
            os.makedirs(qd)
            d = load()
            d["quest"] = "q"
            d["dsl_version"] = 99
            DM.save(qd, d)
            plan, source, err = E.run_plan(qd)
            self.assertIsNone(plan)
            self.assertIn("dsl_bad_version", err)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_empty_dir_reports_none(self):
        tmp = tempfile.mkdtemp(prefix="dsl_empty_")
        try:
            plan, source, err = E.run_plan(tmp)
            self.assertIsNone(plan)
            self.assertIsNone(source)
            self.assertIn("无可运行", err)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestReadiness(unittest.TestCase):
    def test_shipped_quest_ready_except_ir(self):
        """已入库关卡：校验/IR 都该是好的（待办里不该出现这两条）。"""
        d = DM.load(QUEST)
        notes = E.readiness_notes(QUEST, d, registry={"emblems": [1],
                                                      "no_emblem_refs": [1]})
        self.assertEqual(notes, [])

    def test_missing_registry_reported(self):
        d = DM.load(QUEST)
        notes = E.readiness_notes(QUEST, d, registry=None)
        self.assertIn("纹章未标定", notes)

    def test_unreadable_dsl_reported(self):
        notes = E.readiness_notes(QUEST, None, registry={"emblems": [1],
                                                         "no_emblem_refs": [1]})
        self.assertTrue(any("读不出来" in n for n in notes))

    def test_empty_turns_reported(self):
        notes = E.readiness_notes(QUEST, {"turns": []},
                                  registry={"emblems": [1],
                                            "no_emblem_refs": [1]})
        self.assertTrue(any("计划为空" in n for n in notes))


class TestEveryShippedDslStillEditable(unittest.TestCase):
    """9 关逐关走一遍"打开→重排回合号→保存"，产物必须仍能编译（等价性不受编辑层影响）。"""

    def test_all_shipped_quests_roundtrip(self):
        for name in sorted(os.listdir(os.path.join(ROOT, "quests"))):
            qd = os.path.join(ROOT, "quests", name)
            if not DM.has_dsl(qd):
                continue
            with self.subTest(quest=name):
                d = DM.load(qd)
                before = DM.compile_ir(d)
                self.assertFalse(E.renumber_turns(d))
                self.assertEqual(DM.validate(d), [])
                after = DM.compile_ir(d)
                self.assertEqual(before, after)


class TestWriteFormattingIsStable(unittest.TestCase):
    """GUI 落盘的字节格式必须与仓库既有文件一致（缩进 1），否则每次保存都全文件重写。

    真机事故（2026-11-14）：`gui/dsl_model.save()` 用 `indent=2`，而 `runner/dsl.py`
    与 `runner/actions.py` 用 `indent=1`、仓库里 9 关的 DSL 和 IR 也全是 1 空格。
    用户在 GUI 点一次「保存」或「播放」，整份文件因缩进而重写，
    `git diff` 变成几百行纯格式噪声——真改动（`loop.apple`）被埋在中间看不出来。
    """

    def test_save_roundtrip_is_byte_identical(self):
        tmp = tempfile.mkdtemp(prefix="dsl_fmt_")
        try:
            src = os.path.join(QUEST_KU, DM.DSL_NAME)
            dst = os.path.join(tmp, DM.DSL_NAME)
            shutil.copyfile(src, dst)
            d = DM.load(QUEST_KU)
            DM.save(QUEST_KU, d, path=dst)          # 原样再存一遍
            self.assertEqual(_read(src), _read(dst),
                             "GUI 保存出来的字节与仓库里的文件不同（缩进/换行？）")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ir_write_roundtrip_is_byte_identical(self):
        tmp = tempfile.mkdtemp(prefix="ir_fmt_")
        try:
            shutil.copytree(QUEST_KU, os.path.join(tmp, "q"))
            qd = os.path.join(tmp, "q")
            before = _read(os.path.join(qd, DM.IR_NAME))
            DM.write_ir(qd)                          # 重新编译并写盘
            self.assertEqual(before, _read(os.path.join(qd, DM.IR_NAME)),
                             "GUI 编译 IR 写出来的字节与仓库里的文件不同")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""app2 的 **DSL 控件接线**测试（HANDOFF_20261114 §3.4 的 ①–⑥）。

## 这个文件测什么、不测什么

测的是"控件把一次点击翻译成对 DSL 的哪几处改动"这条链路上**会被用户看见**的
那部分：对话框的往返（打开→不改→确定必须逐字节等价）、技能顺序、兜底链预览、
以及"哪个关卡该开哪些按钮"的分流。

**不测** Qt 事件循环/真实点击——那需要人点，仓里一贯没有 GUI 自动化（见
`tests/test_gui_plan_model.py` 文件头）。这里建一个 `QApplication` 只为能
构造控件对象，全程不 `exec()` 任何对话框、不跑事件循环。

没有可用显示时整个模块 `skipUnless` 跳过（服务器/CI 上不该因此变红）。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'quests')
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


def _make_app():
    """建一个 QApplication（已有就复用）。失败返回 None → 整个模块跳过。"""
    try:
        from PySide6.QtWidgets import QApplication
        return QApplication.instance() or QApplication([])
    except Exception:                                   # pragma: no cover
        return None


_APP = _make_app()
if _APP is not None:
    import app2                                          # noqa: E402

DSL_QUEST = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")
NEED_QT = unittest.skipUnless(_APP is not None,
                              "没有可用的 Qt 平台（无法建 QApplication）")


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def _set_fallbacks(dlg, row, *tokens):
    """把某行第2/3/4栏依次设成 tokens（不足的栏清空）；测试用。"""
    cbs = dlg._rows[row]["fallbacks"]
    for k, cb in enumerate(cbs):
        tok = tokens[k] if k < len(tokens) else ""
        idx = cb.findData(tok)
        if idx < 0:
            raise AssertionError("第%d栏没有选项 %r" % (k + 2, tok))
        cb.setCurrentIndex(idx)


class TestRoleColumnMatrixIsShared(unittest.TestCase):
    """矩阵只能有一份：`app2.PICK_ROLE_COLUMNS` 必须是 `dsl_edit.ROLE_COLUMNS`。

    两处各写一套的话，DSL 出卡槽对话框和 legacy 出卡行编辑器会各自灰锁不同的列
    ——用户看到"同一个角色在两个对话框里锁的列不一样"。
    """

    def test_app2_matrix_is_the_edit_layer_one(self):
        import app2
        self.assertIs(app2.PICK_ROLE_COLUMNS, E.ROLE_COLUMNS)

    def test_app2_pick_columns_matches_edit_layer(self):
        import app2
        for role in E.ROLES:
            with self.subTest(role=role):
                self.assertEqual(app2.pick_columns(role), E.role_columns(role))


@NEED_QT
class TestDslCardsDialogRoundtrip(unittest.TestCase):
    """§3.4 ③ 的最要紧一条：打开→不改→确定，**槽必须逐字节不变**。

    坑表 #11：`set_slot_chain` 单档默认落 `missing`，而仓里 75/75 个槽用的是
    `on_shortfall: [x]` 数组写法。不保留原写法的话，用户"点开看一眼再确定"就会
    产生一份假的 diff（每关 3 个槽 × 9 关 = 27 处）。
    """

    def test_every_shipped_slot_survives_a_roundtrip(self):
        reg = app2.QE.load_registry(DSL_QUEST)
        checked = 0
        for name in sorted(os.listdir(os.path.join(ROOT, "quests"))):
            qd = os.path.join(ROOT, "quests", name)
            if not DM.has_dsl(qd):
                continue
            d = DM.load(qd)
            reg = app2.QE.load_registry(qd)
            for i, t in enumerate(E.turns(d)):
                slots = E.cards_slots(t)
                if not slots:
                    continue
                with self.subTest(quest=name, turn=i):
                    dlg = app2.DslCardsDialog(
                        reg, slots,
                        attack=bool((t.get("cards") or {}).get("attack", True)))
                    self.assertEqual(dlg.slots(), slots)
                    checked += 1
        self.assertGreater(checked, 0, "一个槽都没检查到——判据没生效")

    def test_attack_flag_roundtrips(self):
        slots = [{"role": "np", "missing": "any"}]
        self.assertFalse(app2.DslCardsDialog(None, slots, attack=False).attack())
        self.assertTrue(app2.DslCardsDialog(None, slots, attack=True).attack())

    def test_chain_edit_writes_multi_tier(self):
        slot = {"role": "np", "on_shortfall": ["any"]}
        dlg = app2.DslCardsDialog(None, [slot])
        _set_fallbacks(dlg, 0, "any_red", "any", "skip")
        out = dlg.slots()[0]
        self.assertEqual(out["on_shortfall"], ["any_red", "any", "skip"])
        self.assertNotIn("missing", out)

    def test_empty_chain_drops_both_keys(self):
        """清空链 = 不写兜底（执行器按 stop 停），不能留一个空数组。"""
        dlg = app2.DslCardsDialog(None, [{"role": "any",
                                          "on_shortfall": ["any"]}])
        _set_fallbacks(dlg, 0)
        out = dlg.slots()[0]
        self.assertNotIn("missing", out)
        self.assertNotIn("on_shortfall", out)

    def test_preview_marks_illegal_tier(self):
        dlg = app2.DslCardsDialog(None, [{"role": "any", "missing": "bogus"}])
        self.assertIn("bogus", dlg.preview.text())
        self.assertIn("不合法档位", dlg.preview.text())

    def test_three_fallback_columns_offer_the_four_card_types(self):
        """2026-12-16 用户需求：主选之后有三栏（第2/3/4栏），四类卡都能选。"""
        dlg = app2.DslCardsDialog(None, [dict(DM.DEFAULT_SLOT)])
        cbs = dlg._rows[0]["fallbacks"]
        self.assertEqual(len(cbs), 3)
        for cb in cbs:
            vals = [cb.itemData(i) for i in range(cb.count())]
            for tok in ("any_np", "any_red", "any_blue", "any_green"):
                self.assertIn(tok, vals)
            self.assertEqual(cb.itemText(cb.findData("any_np")), "宝具")
            self.assertEqual(cb.itemText(cb.findData("any_red")), "红卡")
            self.assertEqual(cb.itemText(cb.findData("any_blue")), "蓝卡")
            self.assertEqual(cb.itemText(cb.findData("any_green")), "绿卡")

    def test_three_fallback_columns_write_ordered_chain(self):
        dlg = app2.DslCardsDialog(None, [{"role": "np", "missing": "any"}])
        _set_fallbacks(dlg, 0, "any_red", "any_blue", "any_green")
        out = dlg.slots()[0]
        self.assertEqual(out["on_shortfall"],
                         ["any_red", "any_blue", "any_green"])
        self.assertNotIn("missing", out)

    def test_single_fallback_column_keeps_single_style(self):
        """只填第2栏且原来是单档写法 → 仍落 missing 字符串（防假 diff）。"""
        dlg = app2.DslCardsDialog(None, [{"role": "np", "missing": "any"}])
        _set_fallbacks(dlg, 0, "any_np")
        self.assertEqual(dlg.slots()[0], {"role": "np", "missing": "any_np"})

    def test_legacy_unknown_and_extra_tiers_survive_roundtrip(self):
        """旧计划里非法档位 / 超过 3 档的链：不静默丢失。"""
        slot = {"role": "any",
                "on_shortfall": ["any_red", "bogus", "any_green", "any_np"]}
        dlg = app2.DslCardsDialog(None, [slot])
        self.assertEqual(dlg.slots(), [slot])
        self.assertIn("bogus", dlg.preview.text())
        self.assertIn("超过", dlg.preview.text())

    def test_preview_reports_color_coverage(self):
        """实时提示三色卡是否都被主选+三栏覆盖（用户要的"无论什么卡面都不出错"）。"""
        dlg = app2.DslCardsDialog(None, [{"role": "color", "color": "red",
                                          "missing": "any_red"}])
        self.assertIn("未覆盖", dlg.preview.text())
        self.assertIn("蓝卡", dlg.preview.text())
        _set_fallbacks(dlg, 0, "any_blue", "any_green", "any_np")
        self.assertIn("三色卡全覆盖", dlg.preview.text())

    def test_fallback_dialog_is_three_non_editable_dropdowns(self):
        """2026-12-16 用户要求：第2/3/4栏必须是下拉选择，不能手填。"""
        from PySide6.QtWidgets import QComboBox
        dlg = app2.FallbackDialog({"role": "np", "missing": "any"}, 1)
        self.assertEqual(len(dlg._cbs), 3)
        for cb in dlg._cbs:
            self.assertIsInstance(cb, QComboBox)
            self.assertFalse(cb.isEditable(), "兜底栏不能是手填输入框")
            for tok, label in (("any_np", "宝具"), ("any_red", "红卡"),
                               ("any_blue", "蓝卡"), ("any_green", "绿卡")):
                idx = cb.findData(tok)
                self.assertGreaterEqual(idx, 0)
                self.assertEqual(cb.itemText(idx), label)
        self.assertEqual(dlg.chain_text(), "any")
        self.assertIn("三色卡全覆盖", dlg.preview.text())

    def test_fallback_dialog_writes_ordered_chain(self):
        from PySide6.QtWidgets import QDialog
        slot = {"role": "np", "np": "np1", "missing": "any"}
        before = dict(slot)
        dlg = app2.FallbackDialog(slot, 2)
        for k, tok in enumerate(("any_red", "any_blue", "any_green")):
            cb = dlg._cbs[k]
            cb.setCurrentIndex(cb.findData(tok))
        self.assertEqual(slot, before, "对话框不应在确认前改原槽")
        self.assertEqual(dlg.chain_text(), "any_red, any_blue, any_green")
        bad = E.apply_chain_text(slot, dlg.chain_text())
        self.assertEqual(bad, [])
        self.assertEqual(slot["on_shortfall"],
                         ["any_red", "any_blue", "any_green"])

    def test_fallback_dialog_preserves_old_extras_and_warns(self):
        slot = {"role": "color", "color": "red",
                "on_shortfall": ["any_red", "bogus", "any_green", "any_np"]}
        dlg = app2.FallbackDialog(slot, 1)
        self.assertEqual(dlg.chain_text(), "any_red, bogus, any_green, any_np")
        self.assertIn("bogus", dlg.preview.text())
        self.assertIn("超过", dlg.preview.text())
        self.assertIn("未覆盖", dlg.preview.text())
        self.assertIn("蓝卡", dlg.preview.text())

    def test_np_tier_is_preserved_for_np_role(self):
        """role=np 时 `np`（np1/np2/np3）必须原样保留（打开→不改→确定）。"""
        dlg = app2.DslCardsDialog(None, [{"role": "np", "np": "np2",
                                          "missing": "any"}])
        self.assertEqual(dlg.slots()[0].get("np"), "np2")

    def test_np_tier_is_editable_in_the_dialog(self):
        """宝具位这一列必须是真控件：用户能选 np1/np2/np3。

        2026-12-04 用户 m02359：「三位从者 np 都满了，想按 3-2-1 顺序放宝具，
        选项里做不到」——因为旧对话框根本没有这一列。
        """
        dlg = app2.DslCardsDialog(None, [dict(DM.DEFAULT_SLOT)])
        cb = dlg._rows[0]["np"]
        self.assertEqual([cb.itemData(i) for i in range(cb.count())],
                         [None, "np1", "np2", "np3"])
        dlg._rows[0]["role"].setCurrentText("np")
        cb.setCurrentIndex(cb.findData("np3"))
        self.assertEqual(dlg.slots()[0].get("np"), "np3")

    def test_table_widgets_sit_in_their_declared_columns(self):
        """2026-12-16 回归：宝具位必须真的摆在「宝具位」列，不能压住第2栏。

        列序：角色0 / 纹章1 / 颜色2 / 宝具位3 / 第2栏4 / 第3栏5 / 第4栏6。
        此前 np 下拉误放在列4（第2栏的位置）→ 宝具位整列空白，被顶掉的控件
        残影还叠到了首行角色格上。
        """
        slots = [{"role": "np", "np": "np1", "on_shortfall": ["any_red", "any", "skip"]},
                 {"role": "np", "on_shortfall": ["any"]},
                 {"role": "np"}]
        dlg = app2.DslCardsDialog(None, slots)
        for row, c in enumerate(dlg._rows):
            self.assertIs(dlg.table.cellWidget(row, 0), c["role"])
            self.assertIs(dlg.table.cellWidget(row, 1), c["token"])
            self.assertIs(dlg.table.cellWidget(row, 2), c["color"])
            self.assertIs(dlg.table.cellWidget(row, 3), c["np"])
            for k, cb in enumerate(c["fallbacks"]):
                self.assertIs(dlg.table.cellWidget(row, 4 + k), cb)
            self.assertEqual(len(c["fallbacks"]), 3)
        # 宝具位下拉的内容与当前值
        np_cb = dlg._rows[0]["np"]
        self.assertEqual([np_cb.itemData(i) for i in range(np_cb.count())],
                         [None, "np1", "np2", "np3"])
        self.assertEqual(np_cb.currentData(), "np1")
        self.assertEqual([cb.currentData() for cb in dlg._rows[0]["fallbacks"]],
                         ["any_red", "any", "skip"])
        self.assertEqual([cb.currentData() for cb in dlg._rows[1]["fallbacks"]],
                         ["any", "", ""])
        # 不改直接确定：三行原样往返
        self.assertEqual(dlg.slots(), slots)

    def test_three_np_slots_can_be_ordered_321(self):
        """三行全 np、按 3-2-1 排——写回后顺序必须原样保留。"""
        dlg = app2.DslCardsDialog(None, [dict(DM.DEFAULT_SLOT) for _ in range(3)])
        for row, want in zip(dlg._rows, ("np3", "np2", "np1")):
            row["role"].setCurrentText("np")
            row["np"].setCurrentIndex(row["np"].findData(want))
        self.assertEqual([s.get("np") for s in dlg.slots()],
                         ["np3", "np2", "np1"])

    def test_np_column_is_locked_for_non_np_roles(self):
        """别的角色不读 np：列要灰锁（值保留，切回来还在）。"""
        dlg = app2.DslCardsDialog(None, [{"role": "np", "np": "np2",
                                          "missing": "any"}])
        self.assertTrue(dlg._rows[0]["np"].isEnabled())
        dlg._rows[0]["role"].setCurrentText("badge")
        self.assertFalse(dlg._rows[0]["np"].isEnabled())
        dlg._rows[0]["role"].setCurrentText("np")
        self.assertTrue(dlg._rows[0]["np"].isEnabled())
        self.assertEqual(dlg._rows[0]["np"].currentData(), "np2")

    def test_auto_np_writes_no_np_key(self):
        """「自动」= 不写 np 键（旧行为逐字节不变，防假 diff）。"""
        dlg = app2.DslCardsDialog(None, [{"role": "np", "missing": "any"}])
        self.assertNotIn("np", dlg.slots()[0])

    def test_switching_away_from_np_drops_np(self):
        dlg = app2.DslCardsDialog(None, [{"role": "np", "np": "np2",
                                          "missing": "any"}])
        dlg._rows[0]["role"].setCurrentText("color")
        self.assertNotIn("np", dlg.slots()[0])


@NEED_QT
class TestSkillsDialog(unittest.TestCase):
    """§3.4 ④：技能顺序即执行顺序，必须能调；同一模板不能加两次。"""

    def setUp(self):
        self.d = DM.load(DSL_QUEST)

    def test_chosen_starts_as_turn_skills(self):
        t = E.turns(self.d)[0]
        dlg = app2.SkillsDialog(self.d, 0, quest_dir=DSL_QUEST)
        self.assertEqual(dlg.names(), t.get("skills") or [])

    def test_add_appends_in_order(self):
        dlg = app2.SkillsDialog(self.d, 0, quest_dir=DSL_QUEST)
        before = list(dlg.names())
        # 找一个还没选的候选
        have = set(before)
        pick = None
        for i in range(dlg.avail.count()):
            n = dlg.avail.item(i).data(app2.Qt.UserRole)
            if n not in have:
                pick = i
                break
        if pick is None:                                # 模板太少，跳过
            self.skipTest("没有未选的候选模板")
        dlg.avail.setCurrentRow(pick)
        dlg._add()
        self.assertEqual(dlg.names(), before
                         + [dlg.avail.item(pick).data(app2.Qt.UserRole)])

    def test_add_is_idempotent(self):
        dlg = app2.SkillsDialog(self.d, 0, quest_dir=DSL_QUEST)
        name = dlg.names()[0]
        n = len(dlg.names())
        for i in range(dlg.avail.count()):
            if dlg.avail.item(i).data(app2.Qt.UserRole) == name:
                dlg.avail.setCurrentRow(i)
                break
        dlg._add()
        self.assertEqual(len(dlg.names()), n, "同一模板被加了两次")

    def test_move_changes_order(self):
        # 用一个技能列表为空的回合，免得被本关已有模板干扰顺序断言
        d = {"turns": [{"turn": 1, "skills": [],
                        "cards": {"attack": True,
                                  "slots": [{"role": "any", "missing": "any"}]}}]}
        dlg = app2.SkillsDialog(d, 0, quest_dir=DSL_QUEST)
        for name in ("a", "b", "c"):
            dlg.chosen.addItem(name)
            dlg.chosen.item(dlg.chosen.count() - 1).setData(app2.Qt.UserRole,
                                                            name)
        self.assertEqual(dlg.names(), ["a", "b", "c"])
        dlg.chosen.setCurrentRow(1)
        dlg._move(-1)
        self.assertEqual(dlg.names(), ["b", "a", "c"])
        dlg.chosen.setCurrentRow(1)          # 现在是 "a"
        dlg._move(1)
        self.assertEqual(dlg.names(), ["b", "c", "a"])

    def test_move_at_edge_is_noop(self):
        dlg = app2.SkillsDialog(self.d, 0, quest_dir=DSL_QUEST)
        before = dlg.names()
        dlg.chosen.setCurrentRow(0)
        dlg._move(-1)
        self.assertEqual(dlg.names(), before)

    def test_missing_template_is_reported(self):
        """回合里写了一个找不到的模板 → 必须显式告警，不能静默当 0 原子。"""
        d = {"turns": [{"turn": 1, "skills": ["不存在的模板"],
                        "cards": {"attack": True,
                                  "slots": [{"role": "any", "missing": "any"}]}}]}
        dlg = app2.SkillsDialog(d, 0, quest_dir=DSL_QUEST)
        self.assertIn("不存在的模板", dlg.hint.text())
        self.assertIn("模板缺失", dlg.hint.text())


@NEED_QT
class TestWindowDispatch(unittest.TestCase):
    """`MainWindow` 的 DSL/legacy 分流（不建整窗，只测按钮收敛那一处）。"""

    def test_dsl_quest_opens_dsl_buttons_only(self):
        w = app2.MainWindow.__new__(app2.MainWindow)
        # 只塞 _sync_dsl_buttons 会用到的控件（都是真控件，但不加进任何窗口）
        from PySide6.QtWidgets import QPushButton
        for attr in ("dsl_check_btn", "dsl_ir_btn", "turn_add_btn",
                     "skill_btn", "slot_btn", "chain_btn", "verb_btn",
                     "action_btn", "tpl_btn", "imp_btn",
                     "card_btn", "edit_btn", "validate_btn"):
            setattr(w, attr, QPushButton(attr))
        w.dsl_mode = True
        w._sync_dsl_buttons()
        for attr in ("dsl_check_btn", "dsl_ir_btn", "turn_add_btn",
                     "skill_btn", "slot_btn", "chain_btn", "verb_btn",
                     "action_btn", "tpl_btn"):
            self.assertTrue(getattr(w, attr).isEnabled(), attr)
        for attr in ("imp_btn", "card_btn", "edit_btn"):
            self.assertFalse(getattr(w, attr).isEnabled(), attr)

    def test_legacy_quest_opens_legacy_buttons_only(self):
        w = app2.MainWindow.__new__(app2.MainWindow)
        from PySide6.QtWidgets import QPushButton
        for attr in ("dsl_check_btn", "dsl_ir_btn", "turn_add_btn",
                     "skill_btn", "slot_btn", "chain_btn", "verb_btn",
                     "action_btn", "tpl_btn", "imp_btn",
                     "card_btn", "edit_btn", "validate_btn"):
            setattr(w, attr, QPushButton(attr))
        w.dsl_mode = False
        w._sync_dsl_buttons()
        for attr in ("dsl_check_btn", "dsl_ir_btn", "turn_add_btn",
                     "skill_btn", "slot_btn", "chain_btn", "verb_btn",
                     "action_btn", "tpl_btn"):
            self.assertFalse(getattr(w, attr).isEnabled(), attr)
        for attr in ("imp_btn", "card_btn", "edit_btn"):
            self.assertTrue(getattr(w, attr).isEnabled(), attr)


@NEED_QT
class TestNewQuestOpensDslEditors(unittest.TestCase):
    """**新建关卡必须直接进 DSL 模式**（2026-12-04，用户报的坑）。

    旧行为：`create_quest()` 只写 legacy `plan.json` → `dsl_mode=False` →
    「技能…/出卡槽…/回合动作…/模板…」全是灰的，用户只能"导入 record"，
    而 legacy 的 `sequence` 里根本没有放从者技能/御主技能的位置。
    """

    def test_new_quest_yields_dsl_mode_and_live_buttons(self):
        import quest_config as QC
        tmp = tempfile.mkdtemp(prefix="gui_newquest_")
        self.addCleanup(shutil.rmtree, tmp, True)
        qd = QC.create_quest("新关按钮", root=os.path.join(tmp, "quests"))
        # ① 数据层：新关就是 DSL 关
        self.assertTrue(DM.has_dsl(qd))
        self.assertFalse(DM.has_legacy(qd))
        # ② 按钮层：与 `on_quest_selected` 同一判据
        w = app2.MainWindow.__new__(app2.MainWindow)
        from PySide6.QtWidgets import QPushButton
        for attr in ("dsl_check_btn", "dsl_ir_btn", "turn_add_btn",
                     "skill_btn", "slot_btn", "chain_btn", "verb_btn",
                     "action_btn", "tpl_btn", "imp_btn",
                     "card_btn", "edit_btn", "validate_btn"):
            setattr(w, attr, QPushButton(attr))
        w.dsl_mode = bool(qd) and DM.has_dsl(qd)
        w._sync_dsl_buttons()
        for attr in ("skill_btn", "action_btn", "tpl_btn", "verb_btn",
                     "turn_add_btn", "slot_btn", "chain_btn"):
            self.assertTrue(getattr(w, attr).isEnabled(),
                            "%s 没开——新关又只能靠导入 record 了" % attr)
        self.assertFalse(w.imp_btn.isEnabled(), "legacy 导入按钮该让位")

    def test_new_quest_can_host_skills_and_master_skills(self):
        """技能的落点是 `skills/` 模板；御主技能是模板里的
        `use_master_skill` 原子。这条断言把"能建能编"钉在数据层。"""
        import dsl_templates as DT
        import dsl_edit as E
        import quest_config as QC
        tmp = tempfile.mkdtemp(prefix="gui_newquest_skills_")
        self.addCleanup(shutil.rmtree, tmp, True)
        qd = QC.create_quest("技能关", root=os.path.join(tmp, "quests"))
        # 新建模板（默认 1 个 use_servant_skill 原子）
        p, tpl = DT.create("nq_s1", qd, ROOT, scope="quest")
        self.assertTrue(os.path.exists(p))
        self.assertEqual(tpl["atoms"][0]["op"], "use_servant_skill")
        # 换成御主技能并保存 → 模板可读回
        tpl["atoms"] = [{"op": "use_master_skill", "skill": 1}]
        DT.save(p, tpl)
        self.assertEqual(DT.load(p)["atoms"][0]["op"], "use_master_skill")
        # 挂到回合上 → 能编译出 include
        # （模板根要用"包含本关 quests/ 的那一级"，真机上就是工程根）
        d = DM.load(qd)
        E.set_skills(d, 0, ["nq_s1"])
        DM.save(qd, d)
        ir = DM.compile_ir(DM.load(qd), tmp)
        self.assertIn({"op": "include", "template": "nq_s1"}, ir["atoms"])


class TestSaveFlowWithoutQt(unittest.TestCase):
    """§3.4 ⑤ 的落盘语义（`dsl_edit.save` 的 force 行为，不涉及控件）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gui_dsl_save_")
        self.qd = os.path.join(self.tmp, "q")
        os.makedirs(self.qd)
        self.d = DM.skeleton("q")
        DM.save(self.qd, self.d)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_invalid_save_does_not_touch_the_file(self):
        before = _read(DM.dsl_path(self.qd))
        bad = DM.load(self.qd)
        bad["dsl_version"] = 99
        p, problems = E.save(self.qd, bad)
        self.assertIsNone(p)
        self.assertTrue(problems)
        self.assertEqual(_read(DM.dsl_path(self.qd)), before,
                         "校验不过却写了盘——原件必须逐字节不变")

    def test_force_writes_invalid_file(self):
        bad = DM.load(self.qd)
        bad["dsl_version"] = 99
        p, problems = E.save(self.qd, bad, force=True)
        self.assertIsNotNone(p)
        self.assertTrue(problems)
        self.assertEqual(json.loads(_read(p))["dsl_version"], 99)

    def test_apple_off_maps_to_none_on_disk(self):
        d = DM.load(self.qd)
        E.apply_loop(d, 4, 15, "off")
        p, problems = E.save(self.qd, d)
        self.assertEqual(problems, [])
        self.assertEqual(json.loads(_read(p))["loop"],
                         {"count": 4, "interval_s": 15, "apple": "none"})

    def test_apple_none_reads_back_as_off(self):
        d = DM.load(self.qd)
        d["loop"] = {"count": 1, "interval_s": 12, "apple": "none"}
        DM.save(self.qd, d)
        self.assertEqual(E.apple_to_gui(DM.load(self.qd)["loop"]["apple"]),
                         "off")


if __name__ == "__main__":
    unittest.main()

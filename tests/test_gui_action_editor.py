# -*- coding: utf-8 -*-
"""§5 入口 0 的 GUI 冒烟：回合语义动作 / 动作编辑 / 模板管理。

## 这一层测什么

`tests/test_dsl_edit.py` 与 `tests/test_dsl_templates.py` 已经把"纯逻辑算得对
不对"钉住了。这里多覆盖一层**信号到数据**：

- 按钮按下 → 对话框 → 写回 `turns[i]` / 模板文件 → 树和状态行跟着变；
- 每个 op 走一趟"填表 → 保存 → 读回 JSON 逐键相等"；
- 非法组合当场被拦（对话框不关、文件不被写）。

它仍然**不跑事件循环**：`exec()` 用桩替掉（照 `test_gui_dsl_buttons.py`
的 `_patch` 做法），`click()` 是同步直调槽函数的。

## 绝不写仓库（坑表 #18）

`_QuestCopy` 把 `大空洞` 复制到临时目录，并且**在临时目录里造一个假的工程
根**（`<tmp>/skills/` 放全局模板副本）；`MainWindow.tpl_root` 指到那里。
一次没指向临时目录的探测，曾经把 `quests/大空洞/battle.dsl.json` 写成
`dsl_version=99`——模板侧同理，指向仓库就会改写 `skills/*.json`。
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
import dsl_templates as T      # noqa: E402

SRC_QUEST = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")


def _make_app():
    try:
        from PySide6.QtWidgets import QApplication
        return QApplication.instance() or QApplication([])
    except Exception:                                   # pragma: no cover
        return None


_APP = _make_app()
if _APP is not None:
    import app2                                          # noqa: E402

NEED_QT = unittest.skipUnless(_APP is not None,
                              "没有可用的 Qt 平台（无法建 QApplication）")


class _QuestCopy(object):
    """临时工程根：`<tmp>/quests/大空洞` + `<tmp>/skills/`（全局模板副本）。

    关卡**必须**建在 `<tmp>/quests/` 下面——`T.references()` 扫的是
    `<root>/quests/*/battle.dsl.json`，放在根上会让"被哪些关卡引用"
    永远显示「没有引用」，而重命名/删除的保护就形同虚设（测试也测不出来）。
    """

    def __enter__(self):
        self.tmp = tempfile.mkdtemp(prefix="act_smoke_")
        self.dir = os.path.join(self.tmp, "quests", "大空洞")
        os.makedirs(os.path.dirname(self.dir))
        shutil.copytree(SRC_QUEST, self.dir)
        src = os.path.join(ROOT, "skills")
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(self.tmp, "skills"))
        return self.dir

    def __exit__(self, *a):
        shutil.rmtree(self.tmp, ignore_errors=True)
        return False


class _WindowMixin(object):
    """只装配 DSL 相关控件的 MainWindow（不建整窗、不起 StatePoller）。

    是 **mixin 不是 TestCase 子类**：`tests/test_test_integrity.py` 要求每个
    TestCase 子类至少有一个 `test_` 方法。实际类写
    `class X(_WindowMixin, unittest.TestCase)`。
    """

    def setUp(self):
        self._q = _QuestCopy()
        self.qdir = self._q.__enter__()
        self.w = self._make_window(self.qdir)
        # 模板操作全部落在临时工程根里（绝不碰仓库的 skills/）
        self.w.tpl_root = self._q.tmp
        self.logs = []
        self.w.log = self.logs.append

    def tearDown(self):
        self._q.__exit__(None, None, None)

    def _make_window(self, qdir):
        from PySide6.QtWidgets import (QComboBox, QLabel, QMainWindow,
                                       QPlainTextEdit, QPushButton, QSpinBox,
                                       QTreeWidget)
        w = app2.MainWindow.__new__(app2.MainWindow)
        # 必须真的初始化 QMainWindow 基类（坑 17）：`__new__` 跳过
        # MainWindow.__init__（它起 StatePoller）可以，但子 QDialog 需要
        # 基类已初始化，否则抛 libshiboken 基类未初始化。
        QMainWindow.__init__(w)
        self.addCleanup(w.deleteLater)
        w.quest_dir = qdir
        w.dsl_mode = True
        w.dsl = DM.load(qdir)
        w.plan = None
        w.reg = None
        w.tree = QTreeWidget()
        w.tree.setColumnCount(2)
        w.detail = QPlainTextEdit()
        w.log_view = QPlainTextEdit()
        w.dsl_note = QLabel()
        w.quest_cb = QComboBox()
        w.loops_sp = QSpinBox()
        w.loops_sp.setValue(int((w.dsl.get("loop") or {}).get("count", 1)))
        w.interval_sp = QSpinBox()
        w.interval_sp.setValue(int((w.dsl.get("loop") or {}).get("interval_s",
                                                                12)))
        w.apple_cb = QComboBox()
        for k in app2.BL.AP_APPLES:
            w.apple_cb.addItem(app2.BL.AP_APPLE_LABELS.get(k, k), k)
        idx = w.apple_cb.findData(E.apple_to_gui(
            (w.dsl.get("loop") or {}).get("apple", "gold")))
        if idx >= 0:
            w.apple_cb.setCurrentIndex(idx)
        for attr in ("dsl_check_btn", "dsl_ir_btn", "turn_add_btn",
                     "skill_btn", "slot_btn", "chain_btn", "verb_btn",
                     "action_btn", "tpl_btn", "imp_btn", "card_btn",
                     "edit_btn", "validate_btn", "save_btn", "seq_del_btn",
                     "up_btn", "down_btn"):
            setattr(w, attr, QPushButton(attr))
        # 真接线（与 app2._build() 里保持一致）
        w.turn_add_btn.clicked.connect(w.on_turn_add)
        w.skill_btn.clicked.connect(w.on_edit_skills)
        w.slot_btn.clicked.connect(w.on_edit_slots)
        w.chain_btn.clicked.connect(w.on_edit_chain)
        w.verb_btn.clicked.connect(w.on_edit_verbs)
        w.action_btn.clicked.connect(w.on_edit_template)
        w.tpl_btn.clicked.connect(w.on_manage_templates)
        w.dsl_check_btn.clicked.connect(w.on_dsl_check)
        w.dsl_ir_btn.clicked.connect(w.on_dsl_write_ir)
        w.save_btn.clicked.connect(w.on_save_plan)
        w.seq_del_btn.clicked.connect(w.on_delete)
        w.up_btn.clicked.connect(lambda: w.on_move(-1))
        w.down_btn.clicked.connect(lambda: w.on_move(1))
        w.tree.currentItemChanged.connect(w.on_select_step)
        w._sync_dsl_buttons()
        w.render_sequence()
        return w

    # ---- 小工具 ----
    def select_turn(self, i):
        self.w.tree.setCurrentItem(self.w.tree.topLevelItem(i))
        _APP.processEvents()

    def patch_exec(self, cls, verdict, mutate=None):
        """把 `cls.exec` 换成桩（`mutate(dialog)` 里可以填表/点按钮）。"""
        orig = cls.exec

        def fake(inner):
            if mutate:
                mutate(inner)
            return verdict

        cls.exec = fake
        self.addCleanup(lambda: setattr(cls, "exec", orig))

    def patch_get_item(self, value):
        """换掉 `QInputDialog.getItem`（返回 (value, ok)）。"""
        from PySide6.QtWidgets import QInputDialog
        orig = QInputDialog.getItem
        QInputDialog.getItem = staticmethod(lambda *a, **k: (value, True))
        self.addCleanup(lambda: setattr(QInputDialog, "getItem", orig))

    def patch_get_text(self, value):
        from PySide6.QtWidgets import QInputDialog
        orig = QInputDialog.getText
        QInputDialog.getText = staticmethod(lambda *a, **k: (value, True))
        self.addCleanup(lambda: setattr(QInputDialog, "getText", orig))

    def template_path(self, name):
        return os.path.join(self._q.tmp, "skills", "%s.json" % name)

    def read_template(self, name):
        with open(self.template_path(name), encoding="utf-8-sig") as f:
            return json.load(f)

    def read_bytes(self, name="t1_luoxi_skill1"):
        """模板文件的原始字节（用来断言"一个字节都没动"）。"""
        with open(self.template_path(name), "rb") as f:
            return f.read()

    def quest_template_path(self, name):
        """本关 `skills/` 下的模板路径（不是全局那份）。"""
        return os.path.join(self.qdir, "skills", "%s.json" % name)


# ==================================================== ③ 回合语义动作
@NEED_QT
class TestTurnActionsDialog(_WindowMixin, unittest.TestCase):
    """`TurnActionsDialog` 的五个字段 → `turns[i]` 的同名字段。"""

    def test_cancel_and_reread_become_true(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)

        def fill(d):
            d.cancel_cb.setChecked(True)
            d.reread_cb.setChecked(True)

        self.patch_exec(app2.TurnActionsDialog, QDialog.Accepted, fill)
        self.w.verb_btn.click()
        t = E.turns(self.w.dsl)[0]
        self.assertIs(t.get("cancel"), True)
        self.assertIs(t.get("reread"), True)

    def test_unchecking_removes_the_key_not_writes_false(self):
        """防假 diff（坑 #11 同族）：不要给 JSON 留 `cancel: false`。"""
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        self.patch_exec(app2.TurnActionsDialog, QDialog.Accepted,
                        lambda d: d.cancel_cb.setChecked(True))
        self.w.verb_btn.click()
        self.assertIn("cancel", E.turns(self.w.dsl)[0])
        self.patch_exec(app2.TurnActionsDialog, QDialog.Accepted,
                        lambda d: d.cancel_cb.setChecked(False))
        self.w.verb_btn.click()
        self.assertNotIn("cancel", E.turns(self.w.dsl)[0])

    def test_cancel_button_changes_nothing(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        before = dict(E.turns(self.w.dsl)[0])
        self.patch_exec(app2.TurnActionsDialog, QDialog.Rejected,
                        lambda d: d.cancel_cb.setChecked(True))
        self.w.verb_btn.click()
        self.assertEqual(E.turns(self.w.dsl)[0], before, "点取消却改了数据")

    def test_single_phase_keeps_the_string_form(self):
        """`wait` 单相位写字符串是仓库既有写法，不能因为过一遍 UI 就变数组。"""
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        self.patch_exec(app2.TurnActionsDialog, QDialog.Accepted,
                        lambda d: d.check_phases(["command"]))
        self.w.verb_btn.click()
        self.assertEqual(E.turns(self.w.dsl)[0].get("wait"), "command")

    def test_multi_phase_becomes_a_list(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        self.patch_exec(app2.TurnActionsDialog, QDialog.Accepted,
                        lambda d: d.check_phases(["command", "used"]))
        self.w.verb_btn.click()
        self.assertEqual(E.turns(self.w.dsl)[0].get("wait"),
                         ["command", "used"])

    def test_swap_writes_from_and_to_ints(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)

        def fill(d):
            d.swap_cb.setChecked(True)
            d.swap_from.setValue(1)
            d.swap_to.setValue(4)

        self.patch_exec(app2.TurnActionsDialog, QDialog.Accepted, fill)
        self.w.verb_btn.click()
        self.assertEqual(E.turns(self.w.dsl)[0].get("swap"),
                         {"from": 1, "to": 4})

    def test_swap_rejects_same_slot(self):
        """`dsl.validate` 会报 from==to；对话框必须**当场**拦下、不关窗。"""
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        seen = {}

        def fill(d):
            d.swap_cb.setChecked(True)
            d.swap_from.setValue(3)
            d.swap_to.setValue(3)
            d.accept()
            seen["open"] = d.result() != QDialog.Accepted
            seen["hint"] = d.hint.text()

        self.patch_exec(app2.TurnActionsDialog, QDialog.Accepted, fill)
        self.w._dsl_edited = lambda *a, **k: None       # 只关心对话框
        self.w.verb_btn.click()
        self.assertTrue(seen.get("open"), "from==to 竟然让它提交了")
        self.assertIn("不能相同", seen.get("hint") or "")

    def test_select_enemy_writes_index(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(1)

        def fill(d):
            d.enemy_cb.setChecked(True)
            d.enemy_sp.setValue(3)

        self.patch_exec(app2.TurnActionsDialog, QDialog.Accepted, fill)
        self.w.verb_btn.click()
        self.assertEqual(E.turns(self.w.dsl)[1].get("select_enemy"), 3)

    def test_dialog_prefills_from_the_turn(self):
        """打开时必须带出回合现有值，否则"看一眼就保存"会清空已有动作。"""
        from PySide6.QtWidgets import QDialog
        t = E.turns(self.w.dsl)[0]
        t["cancel"] = True
        t["wait"] = ["ready", "command"]
        t["swap"] = {"from": 2, "to": 5}
        t["select_enemy"] = 2
        self.select_turn(0)
        got = {}

        def fill(d):
            got["cancel"] = d.cancel_cb.isChecked()
            got["wait"] = d.phases()
            got["swap"] = (d.swap_from.value(), d.swap_to.value())
            got["enemy"] = d.enemy_sp.value()

        self.patch_exec(app2.TurnActionsDialog, QDialog.Rejected, fill)
        self.w.verb_btn.click()
        self.assertTrue(got["cancel"])
        # `phases()` 返回的是**勾选顺序之外的列表顺序**（就是 `E.PHASES` 的
        # 显示顺序，故意不让界面顺序影响落盘的语义）；这里只关心"勾上了哪两个"。
        self.assertEqual(sorted(got["wait"]), ["command", "ready"])
        self.assertEqual(got["swap"], (2, 5))
        self.assertEqual(got["enemy"], 2)

    def test_no_change_logs_and_leaves_json_alone(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        before = json.dumps(E.turns(self.w.dsl)[0], sort_keys=True)
        self.patch_exec(app2.TurnActionsDialog, QDialog.Accepted)
        self.w.verb_btn.click()
        self.assertEqual(json.dumps(E.turns(self.w.dsl)[0], sort_keys=True),
                         before)
        self.assertTrue(any("没有变化" in m for m in self.logs),
                        "实际日志：%r" % (self.logs,))

    def test_empty_turn_warns_immediately(self):
        """清空所有动作后立刻提示「校验会报空回合」，别等保存才炸。"""
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        turn = E.turns(self.w.dsl)[0]
        turn.pop("skills", None)
        turn.pop("cards", None)
        turn["cancel"] = True

        def clear_all(d):
            d.cancel_cb.setChecked(False)
            d.reread_cb.setChecked(False)
            d.check_phases([])
            d.swap_cb.setChecked(False)
            d.enemy_cb.setChecked(False)

        self.patch_exec(app2.TurnActionsDialog, QDialog.Accepted, clear_all)
        self.w.verb_btn.click()
        self.assertTrue(any("空回合" in m for m in self.logs),
                        "实际日志：%r" % (self.logs,))

    def test_status_line_shows_action_count(self):
        self.select_turn(0)
        txt = self.w.dsl_note.text()
        self.assertIn("个动作", txt, "状态行没有「本回合 N 个动作」：%r" % txt)
        self.assertIn("T1", txt)


# ==================================================== ① 动作编辑（每个 op 一条）
@NEED_QT
class TestActionDialogPerOp(_WindowMixin, unittest.TestCase):
    """HANDOFF 清单①：七个 op 各走一趟"填表 → 保存 → 读回 JSON 逐键相等"。"""

    def _edit(self, name, atoms):
        """把模板 name 的 atoms 整体设成 atoms 并保存（走按钮 → 对话框链路）。"""
        self.patch_get_item(name)

        def fill(d):
            d.set_atoms(atoms)
            d.accept()

        self.patch_exec(app2.ActionDialog, 1, fill)   # 1 == QDialog.Accepted
        self.w.action_btn.click()
        return self.read_template(name)

    def test_op_use_servant_skill(self):
        got = self._edit("t1_luoxi_skill1",
                         [{"op": "use_servant_skill", "servant": 2, "skill": 3}])
        self.assertEqual(got["atoms"], [{"op": "use_servant_skill",
                                         "servant": 2, "skill": 3}])

    def test_op_use_servant_skill_with_target(self):
        got = self._edit("t1_luoxi_skill1",
                         [{"op": "use_servant_skill", "servant": 3, "skill": 1,
                           "target": 2}])
        self.assertEqual(got["atoms"][0]["target"], 2)

    def test_op_use_master_skill(self):
        got = self._edit("t1_luoxi_skill1",
                         [{"op": "use_master_skill", "skill": 2}])
        self.assertEqual(got["atoms"], [{"op": "use_master_skill", "skill": 2}])

    def test_op_order_change(self):
        got = self._edit("t1_luoxi_skill1",
                         [{"op": "order_change", "from": 1, "to": 5}])
        self.assertEqual(got["atoms"], [{"op": "order_change", "from": 1,
                                         "to": 5}])

    def test_op_select_enemy(self):
        got = self._edit("t1_luoxi_skill1", [{"op": "select_enemy",
                                              "index": 3}])
        self.assertEqual(got["atoms"], [{"op": "select_enemy", "index": 3}])

    def test_op_cancel(self):
        got = self._edit("t1_luoxi_skill1", [{"op": "cancel"}])
        self.assertEqual(got["atoms"], [{"op": "cancel"}])

    def test_op_wait_phase(self):
        got = self._edit("t1_luoxi_skill1",
                         [{"op": "wait_phase", "phases": ["card_select",
                                                          "target_select"]}])
        self.assertEqual(got["atoms"], [{"op": "wait_phase",
                                         "phases": ["card_select",
                                                    "target_select"]}])

    def test_op_reread_hand(self):
        got = self._edit("t1_luoxi_skill1", [{"op": "reread_hand"}])
        self.assertEqual(got["atoms"], [{"op": "reread_hand"}])

    def test_op_include(self):
        got = self._edit("t1_luoxi_skill1",
                         [{"op": "include", "template": "t2_oberon_burst_chain"}])
        self.assertEqual(got["atoms"], [{"op": "include",
                                         "template": "t2_oberon_burst_chain"}])

    def test_mixed_sequence_keeps_order(self):
        want = [{"op": "cancel"},
                {"op": "use_servant_skill", "servant": 2, "skill": 1},
                {"op": "wait_phase", "phases": ["command"]},
                {"op": "select_enemy", "index": 2},
                {"op": "reread_hand"}]
        self.assertEqual(self._edit("t1_luoxi_skill1", want)["atoms"], want)

    def test_notes_are_preserved(self):
        want = [{"op": "cancel", "note": "遇到弹窗先关"}]
        self.assertEqual(self._edit("t1_luoxi_skill1", want)["atoms"], want)


@NEED_QT
class TestActionDialogRejectsBadInput(_WindowMixin, unittest.TestCase):
    """非法组合必须当场拦：对话框不关、文件一个字节都不动。"""

    def _try(self, atoms):
        self.patch_get_item("t1_luoxi_skill1")
        before = self.read_bytes()
        seen = {}

        def fill(d):
            d.set_atoms(atoms)
            from PySide6.QtWidgets import QDialog
            d.accept()
            seen["open"] = d.result() != QDialog.Accepted
            seen["hint"] = d.hint.text()

        self.patch_exec(app2.ActionDialog, 1, fill)
        self.w.action_btn.click()
        after = self.read_bytes()
        return seen, before, after

    def test_missing_required_field_is_rejected(self):
        """`use_servant_skill` 缺 `skill` → 不许提交。"""
        seen, before, after = self._try([{"op": "use_servant_skill",
                                          "servant": 1}])
        self.assertTrue(seen.get("open"), "缺必填字段竟然提交了")
        self.assertIn("skill", seen.get("hint") or "")
        self.assertEqual(before, after, "校验不过却写了盘")

    def test_out_of_range_servant_is_rejected(self):
        seen, before, after = self._try([{"op": "use_servant_skill",
                                          "servant": 9, "skill": 1}])
        self.assertTrue(seen.get("open"))
        self.assertIn("servant", seen.get("hint") or "")
        self.assertEqual(before, after)

    def test_pick_is_not_allowed_in_a_template(self):
        """`pick`/`macro` 只在计划里；模板里写它就是逃生口，必须拦。"""
        seen, before, after = self._try([{"op": "pick", "slots": []}])
        self.assertTrue(seen.get("open"))
        self.assertIn("不允许", seen.get("hint") or "")
        self.assertEqual(before, after)

    def test_bad_phase_name_is_rejected_here(self):
        """相位名写错不该等到真机 `wait_phase_timeout` 才发现。"""
        seen, before, after = self._try([{"op": "wait_phase",
                                          "phases": ["cmd"]}])
        self.assertTrue(seen.get("open"))
        self.assertIn("合法相位", seen.get("hint") or "")
        self.assertEqual(before, after)

    def test_empty_atom_list_is_rejected(self):
        """模板至少要有一个动作（`templates.load_template` 要求非空 atoms）。"""
        seen, before, after = self._try([])
        self.assertTrue(seen.get("open"))
        self.assertIn("atoms", seen.get("hint") or "")
        self.assertEqual(before, after)


@NEED_QT
class TestActionDialogWidgets(_WindowMixin, unittest.TestCase):
    """对话框自身的联动：换 op 换字段、插入/删除/上移下移。"""

    def _dialog(self, name="t1_luoxi_skill1"):
        return app2.ActionDialog(self.template_path(name),
                                 quest_dir=self.qdir, parent=self.w)

    def test_fields_follow_the_op(self):
        d = self._dialog()
        d.select_row(0)
        for op in T.OP_ORDER:
            idx = d.op_cb.findData(op)
            d.op_cb.setCurrentIndex(idx)
            _APP.processEvents()
            self.assertEqual(sorted(d.field_keys()),
                             sorted(T.fields_for(op)), op)
        d.deleteLater()

    def test_optional_int_uses_zero_for_absent(self):
        """可选字段（target）最低是 0 且显示「（不写）」，不是 1。"""
        d = self._dialog()
        d.select_row(0)
        w = d._widgets["target"]
        self.assertEqual(w.minimum(), 0)
        self.assertEqual(w.value(), 0)
        d.deleteLater()

    def test_required_int_starts_at_one(self):
        d = self._dialog()
        d.select_row(0)
        self.assertEqual(d._widgets["servant"].minimum(), 1)
        d.deleteLater()

    def test_insert_appends_a_valid_default(self):
        d = self._dialog()
        n = len(d.atoms())
        d.on_insert()
        atoms = d.atoms()
        self.assertEqual(len(atoms), n + 1)
        self.assertEqual(T.validate_atoms(atoms), [])
        d.deleteLater()

    def test_delete_removes_the_selected_row(self):
        d = self._dialog("t2_oberon_burst_chain")
        n = len(d.atoms())
        d.select_row(1)
        d.on_delete()
        self.assertEqual(len(d.atoms()), n - 1)
        d.deleteLater()

    def test_move_row_reorders(self):
        d = self._dialog("t2_oberon_burst_chain")
        before = d.atoms()
        d.select_row(0)
        d.move_row(1)
        after = d.atoms()
        self.assertEqual(after[0], before[1])
        self.assertEqual(after[1], before[0])
        d.deleteLater()

    def test_move_row_at_the_edge_is_a_noop(self):
        d = self._dialog("t2_oberon_burst_chain")
        before = d.atoms()
        d.select_row(0)
        d.move_row(-1)
        self.assertEqual(d.atoms(), before)
        d.deleteLater()

    def test_changing_op_keeps_shared_fields(self):
        """技能 → 御主技能：`skill` 同名字段要留着（别让用户重填）。"""
        d = self._dialog("t2_oberon_burst_chain")
        d.set_atoms([{"op": "use_servant_skill", "servant": 2, "skill": 3}])
        d.select_row(0)
        d.op_cb.setCurrentIndex(d.op_cb.findData("use_master_skill"))
        _APP.processEvents()
        self.assertEqual(d.atoms()[0].get("skill"), 3,
                         "换 op 把同名字段丢了")
        d.deleteLater()

    def test_describe_column_is_readable(self):
        d = self._dialog("t2_oberon_burst_chain")
        for i in range(d.table.rowCount()):
            self.assertTrue(d.table.item(i, 1).text(), "动作列空着")
            self.assertTrue(d.table.item(i, 2).text(), "说明列空着")
        d.deleteLater()

    # ---- 说明列即时刷新（2026-12-04 用户报障） ----
    def test_editing_params_updates_the_description_live(self):
        """改右边的参数，左边的「说明」要立刻跟着变（不用等切行/点 OK）。

        用户原话：「修改右边的键参数值，左边的说明不会即时更新，就导致如果
        一次新增若干技能动作，在保存之前，它显示都是从者1动作1」。
        """
        d = self._dialog()
        d.set_atoms([{"op": "use_servant_skill", "servant": 1, "skill": 1}])
        d.select_row(0)
        self.assertEqual(d.table.item(0, 2).text(), "从者 1 技 1")
        d.set_field("servant", 3)
        d.set_field("skill", 2)
        _APP.processEvents()
        self.assertEqual(d.table.item(0, 2).text(), "从者 3 技 2")
        self.assertEqual(d.atoms()[0],
                         {"op": "use_servant_skill", "servant": 3, "skill": 2})
        d.deleteLater()

    def test_editing_params_updates_the_action_column_live(self):
        d = self._dialog()
        d.set_atoms([{"op": "use_servant_skill", "servant": 2, "skill": 2}])
        d.select_row(0)
        d.op_cb.setCurrentIndex(d.op_cb.findData("use_master_skill"))
        _APP.processEvents()
        # 换 op 本身走 `_on_op_changed`（重载表格），这里验的是"表格里的文字
        # 跟 atoms 一致"，避免 `_reload()` 之后又用旧值刷新的回退。
        self.assertEqual(d.table.item(0, 1).text(), "御主技能")
        d.set_field("skill", 3)
        _APP.processEvents()
        self.assertEqual(d.table.item(0, 2).text(), "御主技 3")
        d.deleteLater()

    def test_live_update_does_not_move_the_selection(self):
        """即时刷新不能重建表格：选中行和正在编辑的控件都要留在原地。"""
        d = self._dialog("t2_oberon_burst_chain")
        d.select_row(1)
        self.assertEqual(d.table.currentRow(), 1)
        d.set_field("servant", 3)
        _APP.processEvents()
        self.assertEqual(d.table.currentRow(), 1)
        self.assertEqual(d.table.rowCount(), len(d.atoms()))
        d.deleteLater()

    def test_adding_several_rows_each_keeps_its_own_text(self):
        """连插几条后分别改参数，每行的说明各是各的（不会全是「从者 1 技 1」）。"""
        d = self._dialog()
        d.set_atoms([{"op": "use_servant_skill", "servant": 1, "skill": 1}])
        for _ in range(3):
            d.on_insert()
        for row, (sv, sk) in enumerate(((1, 1), (2, 1), (3, 2), (1, 3))):
            d.select_row(row)
            d.set_field("servant", sv)
            d.set_field("skill", sk)
        _APP.processEvents()
        got = [d.table.item(i, 2).text() for i in range(4)]
        self.assertEqual(got, ["从者 1 技 1", "从者 2 技 1",
                               "从者 3 技 2", "从者 1 技 3"])
        d.deleteLater()

    def test_text_field_edits_are_committed_immediately(self):
        """备注是单行文本（另一个信号分支）：改了就要立刻进 atoms。

        `describe_atom` 不渲染备注，所以这里验的是"值已经落到 atoms 里"——
        以前要等切行/点 OK 才写，用户中途看表格看不出改了没有。
        """
        d = self._dialog()
        d.set_atoms([{"op": "cancel", "note": "旧备注"}])
        d.select_row(0)
        w = d._widgets.get("note")
        if w is None:
            self.skipTest("cancel 没有 note 字段")
        w.setText("新备注")
        _APP.processEvents()
        self.assertEqual(d.atoms()[0].get("note"), "新备注")
        d.deleteLater()

    def test_phase_checkbox_refreshes_the_description(self):
        """相位多选走 `itemChanged`，不是 `currentTextChanged`。

        ★ 这条是回归守卫：`QListWidget` **同时**有 `currentTextChanged`（选中项
        变化）与 `itemChanged`（勾选状态变化）。早先按"先看哪个属性存在"的顺序
        探测信号，会先撞上 `currentTextChanged`，于是勾相位时 atoms 变了、说明
        列却不动（2026-12-04 实测抓到）。必须按控件类型显式分派。
        """
        from PySide6.QtCore import Qt
        d = self._dialog()
        d.set_atoms([{"op": "wait_phase", "phases": ["command"]}])
        d.select_row(0)
        w = d._widgets["phases"]
        self.assertEqual(d.table.item(0, 2).text(), "等画面 command")
        for i in range(w.count()):
            if w.item(i).text() == "card_select":
                w.item(i).setCheckState(Qt.Checked)
        _APP.processEvents()
        self.assertEqual(d.table.item(0, 2).text(),
                         "等画面 card_select/command")
        # 取消勾选同样要立刻反映（别只加不减）
        for i in range(w.count()):
            if w.item(i).text() == "card_select":
                w.item(i).setCheckState(Qt.Unchecked)
        _APP.processEvents()
        self.assertEqual(d.table.item(0, 2).text(), "等画面 command")
        self.assertEqual(d.atoms()[0].get("phases"), ["command"])
        d.deleteLater()


# ==================================================== ② 模板管理
@NEED_QT
class TestTemplateDialog(_WindowMixin, unittest.TestCase):
    """模板管理：引用显示 + 新建/另存为/重命名/删除的安全闸。"""

    def _dialog(self):
        return app2.TemplateDialog(self.qdir, parent=self.w,
                                   root=self._q.tmp)

    def test_lists_global_and_quest_templates(self):
        d = self._dialog()
        labels = [d.list.item(i).text() for i in range(d.list.count())]
        self.assertTrue(any("t1_luoxi_skill1" in x for x in labels), labels)
        self.assertTrue(any("全局" in x for x in labels), labels)
        d.deleteLater()

    def test_reference_panel_names_the_quests(self):
        """HANDOFF 的必备项：选中模板要显示「被哪些关卡引用」。"""
        d = self._dialog()
        for i in range(d.list.count()):
            if "t1_luoxi_skill1" in d.list.item(i).text():
                d.list.setCurrentRow(i)
                break
        _APP.processEvents()
        self.assertIn("大空洞", d.ref.text(), "引用面板没显示引用方")
        d.deleteLater()

    def test_delete_refuses_a_referenced_template(self):
        d = self._dialog()
        for i in range(d.list.count()):
            if "t1_luoxi_skill1" in d.list.item(i).text():
                d.list.setCurrentRow(i)
                break
        ok = d.delete_selected()
        self.assertFalse(ok, "被引用的模板竟然删掉了")
        self.assertTrue(os.path.exists(self.template_path("t1_luoxi_skill1")))
        self.assertIn("拒绝删除", d.hint.text())
        d.deleteLater()

    def test_rename_refuses_a_referenced_template(self):
        d = self._dialog()
        for i in range(d.list.count()):
            if "t1_luoxi_skill1" in d.list.item(i).text():
                d.list.setCurrentRow(i)
                break
        got = d.rename_to("renamed_x")
        self.assertIsNone(got)
        self.assertTrue(os.path.exists(self.template_path("t1_luoxi_skill1")))
        self.assertIn("拒绝重命名", d.hint.text())
        d.deleteLater()

    def test_delete_works_for_an_unreferenced_template(self):
        d = self._dialog()
        d.new_template("orphan_tpl")
        _APP.processEvents()
        for i in range(d.list.count()):
            if "orphan_tpl" in d.list.item(i).text():
                d.list.setCurrentRow(i)
                break
        self.assertTrue(d.delete_selected())
        self.assertFalse(os.path.exists(self.template_path("orphan_tpl")))
        d.deleteLater()

    def test_new_template_can_go_straight_into_the_editor(self):
        """「新建 → 立刻编辑」是主路径：新建出来只有一个占位原子。

        不接这一步，用户点「新建…」只得到一个空壳，还得回主窗口再找它一次。
        """
        d = self._dialog()
        seen = []
        orig = app2.ActionDialog.exec

        def fake(inner):
            seen.append([a.get("op") for a in inner.atoms()])
            inner.set_atoms([{"op": "use_master_skill", "skill": 2},
                             {"op": "cancel"}])
            return 1

        app2.ActionDialog.exec = fake
        self.addCleanup(lambda: setattr(app2.ActionDialog, "exec", orig))
        p = d.new_template("straight_in", edit=True)
        self.assertEqual(seen, [["use_servant_skill"]])   # 占位原子先给出来
        self.assertEqual(T.load(p)["atoms"],
                         [{"op": "use_master_skill", "skill": 2},
                          {"op": "cancel"}])
        self.assertTrue(os.path.exists(p))
        d.deleteLater()

    def test_new_template_writes_a_file(self):
        d = self._dialog()
        p = d.new_template("brand_new")
        self.assertTrue(p and os.path.exists(p))
        self.assertEqual(T.validate_template(T.load(p)), [])
        self.assertTrue(d.changed)
        d.deleteLater()

    # ---- 新建时选"存到哪一层"（2026-12-04 用户 m02359） ----
    def test_on_new_can_create_a_quest_scoped_template(self):
        """「新建…」必须能建到**本关** `skills/`，不能只认全局。

        旧实现 `scope="global"` 写死 + 只弹一个输入框，用户建不出关卡级模板；
        底层 `T.create(scope="quest")` 一直支持，纯属 GUI 漏了入口。
        """
        d = self._dialog()
        seen = []
        orig_new = d.new_template
        d.new_template = lambda n, s="global", edit=False: (
            seen.append((n, s)), orig_new(n, s, edit))[1]
        self.patch_get_item("本关 skills/（只给「大空洞」用）")
        self.patch_get_text("scoped_here")
        self.patch_exec(app2.ActionDialog, 0)      # 建完会直接进动作编辑器
        d.on_new()
        self.assertEqual(seen, [("scoped_here", "quest")])
        self.assertTrue(os.path.exists(self.quest_template_path("scoped_here")),
                        "模板没建到本关 skills/")
        self.assertFalse(os.path.exists(self.template_path("scoped_here")),
                         "竟然建到全局 skills/ 去了")
        d.deleteLater()

    def test_on_new_still_supports_the_global_scope(self):
        """默认选项仍是全局（老用户肌肉记忆 + 大多数模板本来就该共用）。"""
        d = self._dialog()
        seen = []
        orig_new = d.new_template
        d.new_template = lambda n, s="global", edit=False: (
            seen.append((n, s)), orig_new(n, s, edit))[1]
        self.patch_get_item("全局 skills/（所有关卡可用）")
        self.patch_get_text("global_still")
        self.patch_exec(app2.ActionDialog, 0)
        d.on_new()
        self.assertEqual(seen, [("global_still", "global")])
        self.assertTrue(os.path.exists(self.template_path("global_still")))
        d.deleteLater()

    def test_on_new_cancelling_the_scope_prompt_does_nothing(self):
        """在第一问就取消 → 不该弹第二问、不该建文件。"""
        from PySide6.QtWidgets import QInputDialog
        d = self._dialog()
        orig_item = QInputDialog.getItem
        QInputDialog.getItem = staticmethod(lambda *a, **k: ("", False))
        self.addCleanup(lambda: setattr(QInputDialog, "getItem", orig_item))
        asked = []
        orig_text = QInputDialog.getText
        QInputDialog.getText = staticmethod(
            lambda *a, **k: (asked.append(1), ("", False))[1])
        self.addCleanup(lambda: setattr(QInputDialog, "getText", orig_text))
        d.on_new()
        self.assertEqual(asked, [], "第一问取消了还弹第二问")
        self.assertFalse(os.path.exists(self.quest_template_path("x")))
        d.deleteLater()

    def test_on_new_without_a_quest_falls_back_to_global(self):
        """没选中关卡时只能建全局——不能崩，也不能建到空路径上。"""
        d = app2.TemplateDialog(None, parent=self.w, root=self._q.tmp)
        self.patch_get_text("no_quest_global")
        self.patch_exec(app2.ActionDialog, 0)
        d.on_new()
        self.assertTrue(os.path.exists(self.template_path("no_quest_global")))
        d.deleteLater()

    def test_rename_fixes_the_inner_name_too(self):
        """GUI 改名走 `fix_inner=True`：改完不该在面板上留一条「名字不一致」。"""
        d = self._dialog()
        d.new_template("was_here")
        _APP.processEvents()
        for i in range(d.list.count()):
            if "was_here" in d.list.item(i).text():
                d.list.setCurrentRow(i)
                break
        newp = d.rename_to("moved_here")
        self.assertTrue(newp and os.path.exists(newp))
        self.assertEqual(T.load(newp)["name"], "moved_here")
        self.assertEqual(T.check_name_consistency(newp), [])
        self.assertNotIn("不一致", d.ref.text())
        d.deleteLater()

    def test_duplicate_is_the_escape_hatch_for_rename(self):
        """改名被拒时的正路：另存为新模板 → 再删旧的。"""
        d = self._dialog()
        for i in range(d.list.count()):
            if "t1_luoxi_skill1" in d.list.item(i).text():
                d.list.setCurrentRow(i)
                break
        newp = d.duplicate("t1_copy")
        self.assertTrue(newp and os.path.exists(newp))
        self.assertEqual(T.load(newp)["atoms"],
                         T.load(self.template_path("t1_luoxi_skill1"))["atoms"])
        d.deleteLater()

    def test_new_template_rejects_bad_name(self):
        d = self._dialog()
        self.assertIsNone(d.new_template("../evil"))
        self.assertIn("失败", d.hint.text())
        d.deleteLater()

    def test_name_consistency_warning_is_shown(self):
        d = self._dialog()
        p = os.path.join(self._q.tmp, "skills", "file_a.json")
        T.save(p, {"schema_version": 1, "name": "different_b", "note": "",
                   "atoms": [{"op": "cancel"}]})
        d._reload(keep="file_a")
        _APP.processEvents()
        self.assertIn("different_b", d.ref.text())
        d.deleteLater()

    def test_edit_selected_saves_through_action_dialog(self):
        d = self._dialog()
        for i in range(d.list.count()):
            if "t1_luoxi_skill1" in d.list.item(i).text():
                d.list.setCurrentRow(i)
                break
        self.patch_exec(app2.ActionDialog, 1, lambda inner: inner.set_atoms(
            [{"op": "reread_hand"}]))
        self.assertTrue(d.edit_selected())
        self.assertEqual(self.read_template("t1_luoxi_skill1")["atoms"],
                         [{"op": "reread_hand"}])
        d.deleteLater()


# ==================================================== 按钮接线的整体行为
@NEED_QT
class TestButtonsWireUp(_WindowMixin, unittest.TestCase):
    def test_all_three_new_buttons_exist_and_are_enabled(self):
        for n in ("verb_btn", "action_btn", "tpl_btn"):
            self.assertTrue(getattr(self.w, n).isEnabled(), n)

    def test_legacy_mode_disables_them(self):
        self.w.dsl_mode = False
        self.w._sync_dsl_buttons()
        for n in ("verb_btn", "action_btn", "tpl_btn"):
            self.assertFalse(getattr(self.w, n).isEnabled(), n)

    def test_action_button_without_templates_opens_the_manager(self):
        """一个模板都没有时，「动作编辑…」要给出能走通的下一步。

        只喊一句「skills/ 下没有模板」等于把用户丢在原地：编辑器只能编辑
        已有模板，新建入口在「模板…」里。所以这里直接把他送过去——并且
        建完新模板会**接着进动作编辑器**（`new_template(..., edit=True)`），
        不是造一个空壳再让他自己回来找。
        """
        shutil.rmtree(os.path.join(self._q.tmp, "skills"), ignore_errors=True)
        opened = []
        orig = app2.TemplateDialog.exec

        def fake(inner):
            opened.append(True)
            inner.new_template("made_on_the_spot")
            return 0

        app2.TemplateDialog.exec = fake
        self.addCleanup(lambda: setattr(app2.TemplateDialog, "exec", orig))
        self.w.action_btn.click()
        self.assertEqual(len(opened), 1, "实际日志：%r" % (self.logs,))
        self.assertTrue(any("还没有模板" in m for m in self.logs),
                        "实际日志：%r" % (self.logs,))
        self.assertTrue(os.path.exists(
            os.path.join(self._q.tmp, "skills", "made_on_the_spot.json")))

    def test_action_button_reports_saved_template_in_the_log(self):
        self.patch_get_item("t1_luoxi_skill1")
        self.patch_exec(app2.ActionDialog, 1, lambda d: d.set_atoms(
            [{"op": "cancel"}]))
        self.w.action_btn.click()
        self.assertTrue(any("已保存模板" in m for m in self.logs),
                        "实际日志：%r" % (self.logs,))

    def test_action_button_cancel_changes_nothing(self):
        before = self.read_bytes()
        self.patch_get_item("t1_luoxi_skill1")
        self.patch_exec(app2.ActionDialog, 0, lambda d: d.set_atoms(
            [{"op": "cancel"}]))
        self.w.action_btn.click()
        self.assertEqual(self.read_bytes(), before)

    def test_template_button_tells_us_something_changed(self):
        def mutate(d):
            d.new_template("from_button")

        self.patch_exec(app2.TemplateDialog, 0, mutate)
        self.w.tpl_btn.click()
        self.assertTrue(any("模板有改动" in m for m in self.logs),
                        "实际日志：%r" % (self.logs,))

    def _skill_row_detail(self, turn=0):
        """T1 里那个技能子项的 detail 文本（形如 `t1_luoxi_skill1（1 原子）`）。"""
        item = self.w.tree.topLevelItem(turn)
        for j in range(item.childCount()):
            child = item.child(j)
            if child.text(0) == "技能":
                return child.text(1)
        return None

    def test_saving_an_edited_template_keeps_the_dsl_consistent(self):
        """改完模板后树要重刷：技能行的「N 原子」跟着变。

        注意断言的是**技能行的 detail 文本**，不是子项数——`tree_rows()` 里
        一个技能模板只占**一个** `kind:"skill"` 子项，原子数写在 detail 里，
        所以"原子数 1→3"不改变子项数。用子项数当判据会永远等不到变化。
        """
        before = self._skill_row_detail()
        self.assertIn("1 原子", before or "",
                      "大空洞 T1 应引用 1 原子的 t1_luoxi_skill1，实际：%r"
                      % (before,))
        self.patch_get_item("t1_luoxi_skill1")
        self.patch_exec(app2.ActionDialog, 1, lambda d: d.set_atoms(
            [{"op": "cancel"}, {"op": "reread_hand"}, {"op": "cancel"}]))
        self.w.action_btn.click()
        after = self._skill_row_detail()
        self.assertIn("3 原子", after or "",
                      "树没跟着重画（模板改成 3 原子，技能行还是旧的）：%r"
                      % (after,))

    def test_status_line_counts_follow_the_edited_template(self):
        """状态行的「技能原子 N」也要跟着改（同一个 root 才数得对）。"""
        self.select_turn(0)
        before = self.w.dsl_note.text()
        self.patch_get_item("t1_luoxi_skill1")
        self.patch_exec(app2.ActionDialog, 1, lambda d: d.set_atoms(
            [{"op": "cancel"}, {"op": "reread_hand"}, {"op": "cancel"}]))
        self.w.action_btn.click()
        self.select_turn(0)
        after = self.w.dsl_note.text()
        self.assertNotEqual(before, after,
                            "状态行没跟着重画：%r" % (after,))
        self.assertIn("技能原子 3", after,
                      "状态行仍按旧模板计数：%r" % (after,))


if __name__ == "__main__":
    unittest.main()

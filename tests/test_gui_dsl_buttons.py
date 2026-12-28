# -*- coding: utf-8 -*-
"""**真点按钮**的 DSL 冒烟：比方法级测试多覆盖一层（信号连接 + 对话框分支）。

## 与 `test_gui_dsl_wiring.py` 的分工

那个文件测"控件的**方法**做对了什么"（构造、往返、`names()`、`slots()`）。
这个文件测"**信号接对了没有**"：

- `QPushButton.click()` 真的会走到对应的槽函数吗（`connect` 写错/漏写就断）；
- 对话框点「确定」与点「取消」两条分支，分别有没有改动 `self.dsl`；
- 按钮之间的联动（加回合后树重画、删回合后选中项归位、校验后日志有内容）。

它仍然**不跑事件循环**（不 `app.exec()`）：`click()` 是同步直调槽函数的，
`processEvents()` 只用来让 `QTreeWidget` 重建后的 `currentItem` 稳定下来。
所以这里能测的边界是"信号 → 槽函数 → 数据"这一整段，测不到"鼠标真的落在
按钮上"——那需要人点，见 HANDOFF §5 入口 A。

## 为什么不直接 `w = MainWindow()`

`MainWindow.__init__` 会起 `StatePoller`（QThread，连 adb 轮询）。测试里起它
既慢又要收尾。这里用 `__new__` + 手工装配**只**测 DSL 需要的那些属性，
跟 `tests/test_gui_plan_model.py` 的做法一致。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'quests')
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


def _read(path):
    """读原始字节（`open().read()` 不收句柄会触发 ResourceWarning）。"""
    with open(path, "rb") as f:
        return f.read()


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

SRC_QUEST = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")


class _QuestCopy(object):
    """把 `大空洞` 复制到临时目录（测试绝不写仓库里的数据）。

    `root` 是临时的**工程根**：`<tmp>/大空洞` + `<tmp>/skills/`（全局模板副本）。
    `MainWindow._tpl_root()` 默认返回工程根，测试必须把它指到这里来，否则
    模板相关的按钮会往仓库的 `skills/` 里写文件（坑表 #18 同族）。
    """

    def __enter__(self):
        self.tmp = tempfile.mkdtemp(prefix="btn_smoke_")
        self.dir = os.path.join(self.tmp, "大空洞")
        shutil.copytree(SRC_QUEST, self.dir)
        src_skills = os.path.join(ROOT, "skills")
        if os.path.isdir(src_skills):
            shutil.copytree(src_skills, os.path.join(self.tmp, "skills"))
        return self.dir

    def __exit__(self, *a):
        shutil.rmtree(self.tmp, ignore_errors=True)
        return False


class _WindowMixin(object):
    """装配一个只含 DSL 相关控件的 MainWindow（不建整窗、不起 poller）。

    是 **mixin 不是 TestCase 子类**：`tests/test_test_integrity.py` 要求每个
    TestCase 子类至少有一个 `test_` 方法（防"测试被截断"），共享基类不满足。
    实际测试类写成 `class X(_WindowMixin, unittest.TestCase)`。
    """

    def setUp(self):
        self._q = _QuestCopy()
        self.qdir = self._q.__enter__()
        self.w = self._make_window(self.qdir)
        # 模板根指到临时工程根：绝不能让模板按钮写到仓库的 skills/ 里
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
        # 必须真的初始化 QMainWindow 基类：`__new__` 跳过 `__init__` 后
        # `super().__init__(parent)` 在子对象（QDialog）里会抛
        # "libshiboken: '__init__' method of object's base class (MainWindow)
        #  not called"。跳过的是 MainWindow.__init__（它会起 StatePoller），
        # 不是基类的。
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
        # 九个 DSL 按钮 + 五个 legacy 按钮（`_sync_dsl_buttons` 要摸到它们）
        for attr in ("dsl_check_btn", "dsl_ir_btn", "turn_add_btn",
                     "skill_btn", "slot_btn", "chain_btn", "verb_btn",
                     "action_btn", "tpl_btn", "imp_btn",
                     "card_btn", "edit_btn", "validate_btn",
                     "save_btn", "seq_del_btn", "up_btn", "down_btn"):
            setattr(w, attr, QPushButton(attr))
        # 真接线（与被测代码里 _build() 的 connect 保持一致）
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

    def select_turn(self, i):
        self.w.tree.setCurrentItem(self.w.tree.topLevelItem(i))
        _APP.processEvents()


@NEED_QT
class TestButtonsAreActuallyConnected(_WindowMixin, unittest.TestCase):
    """每个 DSL 按钮点下去都必须真的改到东西（connect 漏写就会静默无效）。"""

    def test_turn_add_button_click_inserts_a_turn(self):
        before = len(E.turns(self.w.dsl))
        self.w.turn_add_btn.click()
        self.assertEqual(len(E.turns(self.w.dsl)), before + 1)
        self.assertEqual(self.w.tree.topLevelItemCount(), before + 1,
                         "树没跟着重画")

    def test_turn_add_inserts_after_selection(self):
        self.select_turn(0)
        self.w.turn_add_btn.click()
        turns = [t["turn"] for t in E.turns(self.w.dsl)]
        self.assertEqual(turns, [1, 2, 3, 4], "应当插在选中项之后")

    def test_delete_button_click_removes_a_turn(self):
        before = len(E.turns(self.w.dsl))
        self.select_turn(1)
        self.w.seq_del_btn.click()
        self.assertEqual(len(E.turns(self.w.dsl)), before - 1)
        self.assertEqual([t["turn"] for t in E.turns(self.w.dsl)], [1, 2])

    def test_delete_refuses_last_turn(self):
        while len(E.turns(self.w.dsl)) > 1:
            self.select_turn(0)
            self.w.seq_del_btn.click()
        self.select_turn(0)
        self.w.seq_del_btn.click()          # 最后一个，必须拒绝
        self.assertEqual(len(E.turns(self.w.dsl)), 1)
        self.assertTrue(any("至少保留一个回合" in m for m in self.logs),
                        "应当有明确日志，实际：%r" % (self.logs,))

    def test_check_button_logs_a_verdict(self):
        self.w.dsl_check_btn.click()
        self.assertTrue(any("校验通过" in m for m in self.logs),
                        "实际日志：%r" % (self.logs,))

    def test_check_button_reports_errors(self):
        self.w.dsl["dsl_version"] = 99
        self.w.dsl_check_btn.click()
        self.assertTrue(any("[错误]" in m for m in self.logs),
                        "实际日志：%r" % (self.logs,))

    def test_ir_button_writes_the_file(self):
        ir_p = os.path.join(self.qdir, DM.IR_NAME)
        if os.path.exists(ir_p):
            os.remove(ir_p)
        self.w.dsl_ir_btn.click()
        self.assertTrue(os.path.exists(ir_p), "编译 IR 按钮没有写盘")
        self.assertTrue(any("已编译" in m for m in self.logs))

    def test_ir_button_refuses_invalid_dsl(self):
        ir_p = os.path.join(self.qdir, DM.IR_NAME)
        if os.path.exists(ir_p):
            os.remove(ir_p)
        self.w.dsl["dsl_version"] = 99
        self.w.dsl_ir_btn.click()
        self.assertFalse(os.path.exists(ir_p),
                         "校验不过却写了 IR——必须保留上一份能跑的产物")
        self.assertTrue(any("编译失败" in m for m in self.logs))


@NEED_QT
class TestDialogBranches(_WindowMixin, unittest.TestCase):
    """对话框的「确定」与「取消」两条分支（`exec()` 用桩替掉，不弹窗）。"""

    def _patch(self, cls, verdict, mutate=None):
        from PySide6.QtWidgets import QDialog
        orig = cls.exec

        def fake(inner):
            if mutate:
                mutate(inner)
            return verdict

        cls.exec = fake
        self.addCleanup(lambda: setattr(cls, "exec", orig))

    def test_slot_dialog_accept_writes_the_chain(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        before = E.cards_slots(E.turns(self.w.dsl)[0])[0].copy()

        def fill(d):
            cbs = d._rows[0]["fallbacks"]
            cbs[0].setCurrentIndex(cbs[0].findData("any_red"))
            cbs[1].setCurrentIndex(cbs[1].findData("any"))

        self._patch(app2.DslCardsDialog, QDialog.Accepted, fill)
        self.w.slot_btn.click()
        after = E.cards_slots(E.turns(self.w.dsl)[0])[0]
        self.assertNotEqual(after, before, "点了确定却没改数据")
        self.assertEqual(DM.slot_chain(after), ["any_red", "any"])

    def test_slot_dialog_cancel_changes_nothing(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        before = [dict(s) for s in E.cards_slots(E.turns(self.w.dsl)[0])]
        self._patch(app2.DslCardsDialog, QDialog.Rejected)
        self.w.slot_btn.click()
        after = E.cards_slots(E.turns(self.w.dsl)[0])
        self.assertEqual(after, before, "点了取消却改了数据")

    def test_skills_dialog_accept_sets_order(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        want = ["t2_oberon_burst_chain", "t1_luoxi_skill1"]

        def fill(d):
            """对话框已用本回合现有技能预填了右侧，这里清空后按 want 重排。"""
            d.chosen.clear()
            for n in want:
                d.chosen.addItem(E.skill_text(n, self.qdir))
                d.chosen.item(d.chosen.count() - 1).setData(app2.Qt.UserRole, n)

        self._patch(app2.SkillsDialog, QDialog.Accepted, fill)
        self.w.skill_btn.click()
        self.assertEqual(E.turns(self.w.dsl)[0]["skills"], want,
                         "技能顺序没按对话框里排的写回去")

    def test_skills_dialog_cancel_changes_nothing(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        before = list(E.turns(self.w.dsl)[0].get("skills") or [])
        self._patch(app2.SkillsDialog, QDialog.Rejected)
        self.w.skill_btn.click()
        self.assertEqual(E.turns(self.w.dsl)[0]["skills"], before)

    def test_chain_dialog_accept_sets_the_selected_slot(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        # 选中第 1 回合下的第 2 个槽（树里的子项）
        turn_item = self.w.tree.topLevelItem(0)
        slot_items = [turn_item.child(k) for k in range(turn_item.childCount())
                      if turn_item.child(k).data(1, app2.Qt.UserRole)
                      is not None]
        self.assertTrue(slot_items, "树里没有槽子项")
        self.w.tree.setCurrentItem(slot_items[1])
        _APP.processEvents()

        def fill(d):
            cbs = d._cbs
            cbs[0].setCurrentIndex(cbs[0].findData("skip"))
            cbs[1].setCurrentIndex(cbs[1].findData("any"))

        self._patch(app2.FallbackDialog, QDialog.Accepted, fill)
        self.w.chain_btn.click()
        got = DM.slot_chain(E.cards_slots(E.turns(self.w.dsl)[0])[1])
        self.assertEqual(got, ["skip", "any"],
                         "改的不是选中的那个槽（应改第 2 槽）")

    def test_chain_dialog_cancel_changes_nothing(self):
        from PySide6.QtWidgets import QDialog
        self.select_turn(0)
        before = [dict(s) for s in E.cards_slots(E.turns(self.w.dsl)[0])]
        self._patch(app2.FallbackDialog, QDialog.Rejected)
        self.w.chain_btn.click()
        self.assertEqual(E.cards_slots(E.turns(self.w.dsl)[0]), before)


@NEED_QT
class TestSaveButton(_WindowMixin, unittest.TestCase):
    """保存按钮：控件值必须落到磁盘，且非法时默认不写。"""

    def test_save_writes_loop_from_widgets(self):
        self.w.loops_sp.setValue(7)
        self.w.interval_sp.setValue(33)
        self.w.apple_cb.setCurrentIndex(self.w.apple_cb.findData("off"))
        self.w.save_btn.click()
        import json
        with open(DM.dsl_path(self.qdir), encoding="utf-8") as f:
            on_disk = json.load(f)
        self.assertEqual(on_disk["loop"],
                         {"count": 7, "interval_s": 33, "apple": "none"},
                         "控件值没写进磁盘（apple 的 off↔none 映射也要对）")

    def test_save_refuses_invalid_without_confirmation(self):
        """校验不过时默认「不保存」——`save()` 返回 (None, problems) 就不写。"""
        from PySide6.QtWidgets import QMessageBox
        before = _read(DM.dsl_path(self.qdir))
        self.w.dsl["dsl_version"] = 99
        orig = QMessageBox.question
        QMessageBox.question = staticmethod(
            lambda *a, **k: QMessageBox.No)
        self.addCleanup(lambda: setattr(QMessageBox, "question", orig))
        self.w.save_btn.click()
        self.assertEqual(_read(DM.dsl_path(self.qdir)), before,
                         "用户选了「否」却仍然写了盘")

    def test_save_force_when_user_confirms(self):
        from PySide6.QtWidgets import QMessageBox
        self.w.dsl["dsl_version"] = 99
        orig = QMessageBox.question
        QMessageBox.question = staticmethod(
            lambda *a, **k: QMessageBox.Yes)
        self.addCleanup(lambda: setattr(QMessageBox, "question", orig))
        self.w.save_btn.click()
        import json
        with open(DM.dsl_path(self.qdir), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["dsl_version"], 99,
                             "用户选了「是」却仍然没写盘")


@NEED_QT
class TestRunPath(_WindowMixin, unittest.TestCase):
    """§3.4 ⑥ 运行：交给 `LoopThread` 的必须是**刚编译的 IR**，且形状可跑。

    用桩替掉 `LoopThread`（它真跑起来会连 adb 注入点击，测试里绝不能发生）。
    """

    def setUp(self):
        super(TestRunPath, self).setUp()
        self.captured = {}

    def _stub_loop(self):
        captured = self.captured

        class _Sig(object):
            def connect(self, *a):
                pass

        class FakeLoop(object):
            def __init__(self, plan, loops, interval, live, outdir,
                         quest_dir=None, apple=None):
                captured.update(plan=plan, loops=loops, interval=interval,
                                live=live, outdir=outdir,
                                quest_dir=quest_dir, apple=apple)
                self.log_line = _Sig()
                self.turn_changed = _Sig()
                self.done = _Sig()

            def start(self):
                captured["started"] = True

            def stop(self):
                pass

        orig = app2.BL.LoopThread
        app2.BL.LoopThread = FakeLoop
        self.addCleanup(lambda: setattr(app2.BL, "LoopThread", orig))

    def _stub_confirm(self, yes=True):
        from PySide6.QtWidgets import QMessageBox
        orig = QMessageBox.question
        QMessageBox.question = staticmethod(
            lambda *a, **k: QMessageBox.Yes if yes else QMessageBox.No)
        self.addCleanup(lambda: setattr(QMessageBox, "question", orig))

    def _window_with_loop_widgets(self):
        """`on_run` 还会摸 status/play/dry/stop 等控件，一并补上。"""
        from PySide6.QtWidgets import QLabel, QPushButton
        w = self.w
        for attr in ("status", "stop_btn", "play_btn", "dry_btn", "supp_btn",
                     "cal_btn", "new_btn", "dup_btn", "ren_btn",
                     "quest_del_btn", "quest_rest_btn", "refresh_btn"):
            setattr(w, attr, QPushButton(attr))
        w.status = QLabel("")
        w.loop_thread = None
        w.poller = None
        return w

    def test_run_hands_a_compiled_ir_to_the_thread(self):
        self._stub_loop()
        w = self._window_with_loop_widgets()
        w.on_run(live=False)
        p = self.captured["plan"]
        self.assertIn("atoms", p, "交给线程的不是 IR（没有 atoms）")
        self.assertNotIn("sequence", p, "DSL 关卡不该再产出 legacy sequence")
        self.assertEqual(len(p["atoms"]), len(DM.compile_ir(w.dsl)["atoms"]),
                         "交给线程的原子数与内存里这份 DSL 的编译结果不一致")
        self.assertTrue(self.captured.get("started"), "线程没被启动")

    def test_run_hands_something_the_loop_can_actually_run(self):
        """坑表 #10 的回归位：形状判据必须认 IR，否则点运行会报「已退役」。"""
        self._stub_loop()
        w = self._window_with_loop_widgets()
        w.on_run(live=False)
        self.assertTrue(app2.BL.is_runnable_plan(self.captured["plan"]),
                        "`is_runnable_plan` 不认 IR —— 真跑会直接报已退役")

    def test_run_passes_gui_apple_verbatim(self):
        """GUI 词表是 `off`，DSL 是 `none`：传给线程的必须是 GUI 的 `off`。"""
        self._stub_loop()
        w = self._window_with_loop_widgets()
        w.apple_cb.setCurrentIndex(w.apple_cb.findData("off"))
        w.on_run(live=False)
        self.assertEqual(self.captured["apple"], "off")
        self.assertIn(self.captured["apple"], app2.BL.AP_APPLES,
                      "传给 LoopThread 的 apple 不在 AP_APPLES 里（会静默回落 gold）")

    def test_run_saves_before_starting(self):
        """改了 DSL 再点运行：磁盘必须已经是改后的（线程读的是编译结果，
        但用户以为「点运行 = 存了」——不能留一个静默不一致）。"""
        import json
        self._stub_loop()
        w = self._window_with_loop_widgets()
        w.loops_sp.setValue(4)
        w.on_run(live=False)
        with open(DM.dsl_path(self.qdir), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["loop"]["count"], 4,
                             "点运行时没有把控件值保存下去")

    def test_live_run_asks_and_aborts_on_no(self):
        self._stub_loop()
        self._stub_confirm(yes=False)
        w = self._window_with_loop_widgets()
        w.on_run(live=True)
        self.assertNotIn("started", self.captured, "用户点了「否」却仍然开跑")

    def test_run_disables_the_dsl_buttons(self):
        self._stub_loop()
        w = self._window_with_loop_widgets()
        w.on_run(live=False)
        for n in ("dsl_check_btn", "dsl_ir_btn", "turn_add_btn", "skill_btn",
                  "slot_btn", "chain_btn", "verb_btn", "action_btn",
                  "tpl_btn"):
            self.assertFalse(getattr(w, n).isEnabled(),
                             "%s 在运行期没被禁用（会和后台线程抢着改 self.dsl）"
                             % n)
        self.assertTrue(w.stop_btn.isEnabled())
        self.assertFalse(w.play_btn.isEnabled())

    def test_run_aborts_when_user_declines_to_save_invalid_dsl(self):
        """内存里的 DSL 编译不过 → `_save_dsl` 弹确认 → 选「否」就不许开跑。

        `on_run` 现在编译的是**内存里的** `self.dsl`（不再 `E.run_plan()` 读
        磁盘，理由见 `gui/app2.py:1777` 那段注释），所以"编译不过"这条分支
        就是本用例覆盖的这条。磁盘坏 DSL 的路径另有
        `test_run_reports_uncompilable_dsl_from_disk` 覆盖。
        """
        self._stub_loop()
        self._stub_confirm(yes=False)      # 复用同一个桩：question → No
        w = self._window_with_loop_widgets()
        w.dsl["dsl_version"] = 99
        w.on_run(live=False)
        self.assertNotIn("started", self.captured, "DSL 没存下去却仍然开跑了")
        self.assertTrue(any("已取消运行" in m for m in self.logs),
                        "实际日志：%r" % (self.logs,))

    def test_force_save_then_run_uses_the_in_memory_plan(self):
        """用户选「仍要保存」（半成品）后点运行：跑的是**内存里那份**。

        回归位：旧实现先 `run_plan()`（读磁盘）再 `_save_dsl()`（写磁盘），
        用户刚点了「是」把坏 DSL 存下去，转头就撞上"无法运行"——
        而且日志顺序会让人以为是别的问题。
        """
        self._stub_loop()
        self._stub_confirm(yes=True)
        w = self._window_with_loop_widgets()
        w.dsl["dsl_version"] = 99          # 内存里就是坏的
        w.on_run(live=False)
        # 磁盘确实写下去了（用户点了「是」）
        import json
        with open(DM.dsl_path(self.qdir), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["dsl_version"], 99)
        # 但**没有**开跑：内存里这份编译不过，必须拒绝
        self.assertNotIn("started", self.captured,
                         "内存里的 DSL 编译不过却仍然开跑了")
        self.assertTrue(any("无法运行" in m for m in self.logs),
                        "实际日志：%r" % (self.logs,))

    def test_run_reports_uncompilable_dsl_from_disk(self):
        """磁盘上的 DSL 编译不过 → `run_plan` 返回 err → 明确报「无法运行」。"""
        import json
        self._stub_loop()
        self._stub_confirm(yes=True)
        w = self._window_with_loop_widgets()
        bad = DM.load(self.qdir)
        bad["dsl_version"] = 99
        with open(DM.dsl_path(self.qdir), "w", encoding="utf-8") as f:
            json.dump(bad, f, ensure_ascii=False, indent=2)
        w.dsl = DM.load(self.qdir)
        w.on_run(live=False)
        self.assertNotIn("started", self.captured, "编译不过却仍然开跑了")
        self.assertTrue(any("无法运行" in m for m in self.logs),
                        "实际日志：%r" % (self.logs,))


if __name__ == "__main__":
    unittest.main()

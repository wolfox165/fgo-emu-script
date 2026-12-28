# -*- coding: utf-8 -*-
"""端到端 dry 演练（package/dry_gui_test.py）——验证发行版里"真正把 GUI 跑起来"：
载入关卡列表 → 选中一关 → 计划校验 → **dry 演练**（不注入任何点击）→ 自动退出。

用法：py -3.10 package/dry_gui_test.py <home目录> [关卡名] [超时秒]
"""
import os
import sys
import time

HOME = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.getcwd()
QUEST = sys.argv[2] if len(sys.argv) > 2 else "狂冠海叔"
TIMEOUT = float(sys.argv[3]) if len(sys.argv) > 3 else 75.0

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
os.chdir(HOME)
import app2                                   # noqa: E402
from PySide6.QtCore import QTimer             # noqa: E402

report = {"quest": QUEST, "steps": []}


def note(s):
    report["steps"].append(s)
    print("[dry_gui] " + s, flush=True)


def main():
    app = app2.QApplication(sys.argv)
    win = app2.MainWindow()
    win.show()
    note("MainWindow 构造/显示 OK")

    def pick():
        try:
            win.refresh_quests()                      # GUI 自己的关卡加载路径
            cb = win.quest_cb                         # 关卡选择是 QComboBox
            names = [cb.itemText(i) for i in range(cb.count())]
            note("关卡列表 = %s" % names)
            if QUEST not in names:
                note("FAIL: 关卡 %s 不在列表" % QUEST)
                app.quit()
                return
            cb.setCurrentIndex(cb.findText(QUEST))
            note("已选中关卡 %s" % QUEST)
            QTimer.singleShot(2500, validate)
        except Exception as e:
            import traceback
            note("FAIL: 选关异常 %r | %s" % (e, traceback.format_exc()))
            app.quit()

    def validate():
        try:
            errs = win.plan is not None and win.plan.get("sequence")
            note("计划已载入=%s 步骤数=%s" % (bool(errs), len(win.plan.get("sequence") or [])))
            if hasattr(win, "on_validate"):
                win.on_validate()
                note("计划校验已执行")
        except Exception as e:
            note("校验异常（不致命）: %r" % e)
        try:
            note("启动 dry 演练…")
            win.on_run(live=False)
        except Exception as e:
            note("FAIL: dry 启动异常 %r" % e)
            app.quit()
            return
        QTimer.singleShot(int(TIMEOUT * 1000), finish)

    def finish():
        try:
            th = getattr(win, "loop_thread", None)
            note("dry 退出：loop_thread=%s" % (type(th).__name__ if th else None))
            logv = getattr(win, "log_view", None)
            txt = logv.toPlainText() if logv is not None else ""
            report["log_tail"] = txt[-1500:]
            report["dry_marked"] = "[DRY]" in txt
            note("日志含 [DRY] = %s" % report["dry_marked"])
        except Exception as e:
            note("收尾异常 %r" % e)
        try:
            win.close()
        except Exception:
            pass
        app.quit()

    QTimer.singleShot(2000, pick)
    app.exec()
    print("RESULT_JSON " + repr(report), flush=True)
    return 0 if report.get("dry_marked") else 1


if __name__ == "__main__":
    sys.exit(main())

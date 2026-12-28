# -*- coding: utf-8 -*-
"""PyInstaller runtime hook：抑制**所有子进程的控制台窗口**（package/rthook_subprocess.py）。

★解决的现场问题（用户 2026-09-19 报告）：
  打包版是 **GUI 子系统**（`console=False`，无控制台），而 `runner/adbwrap.py` 用
  `subprocess.call([adb.exe, ...])` 做截图——**adb.exe 是控制台程序**。Windows 对
  "无控制台的父进程 + 控制台子进程"会给子进程**新建一个控制台窗口**；每帧截图
  都新起一个 adb 进程 → 控制台窗口不断弹出并被系统置前 → **抢走前台焦点**，
  用户无法操作其它窗口（表现为"独占了整个 Windows"）。
  开发版没有该现象，因为 `python.exe` 本身是控制台程序，子进程**附着**到已有控制台，
  不会新建窗口。

★修法：给子进程加 `CREATE_NO_WINDOW`（0x08000000）——这是 Windows 提供的标准方式，
  比自己枚举/隐藏窗口可靠。做法是包装 `subprocess.Popen`（`run`/`call`/`check_output`
  都经由它），因此**不需要改动工程源码**；且只在父进程真的没有控制台时才生效
  （见下），开发版行为不变。

可用环境变量 `EMU_SUBPROCESS_HIDE_WINDOW=0` 关闭本行为（排障用）。
"""
import os
import subprocess
import sys

_FLAG = 0x08000000            # CREATE_NO_WINDOW
_STATE = {}


def _log(msg):
    try:
        if getattr(sys, "frozen", False):
            import time
            base = os.path.dirname(os.path.abspath(sys.executable))
            outdir = os.path.join(base, "runner", "out")
            os.makedirs(outdir, exist_ok=True)
            with open(os.path.join(outdir, "rthook.log"), "a",
                      encoding="utf-8") as f:
                f.write("[%s] [subprocess] %s\n"
                        % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


def _patch():
    if os.environ.get("EMU_SUBPROCESS_HIDE_WINDOW") == "0":
        return "disabled by env"
    if not getattr(sys, "frozen", False):
        return "skip: not frozen"
    try:
        import ctypes
        k = ctypes.windll.kernel32
        # 仅当**本进程没有控制台**时才需要抑制：有控制台时子进程会附着，不会弹窗；
        # 而一旦给子进程加 CREATE_NO_WINDOW，它会另起一个隐藏控制台（功能无害但多余），
        # 故这里按需启用，保证"开发态行为零变化"。
        has_console = bool(k.GetConsoleWindow())
    except Exception:
        has_console = False
    if has_console:
        return "skip: parent has console"
    orig = subprocess.Popen

    class _Popen(orig):
        def __init__(self, *a, **kw):
            try:
                kw["creationflags"] = int(kw.get("creationflags") or 0) | _FLAG
                # 子进程不继承父进程（无）控制台；抑制窗口创建
                si = kw.get("startupinfo")
                if si is None:
                    si = subprocess.STARTUPINFO()
                    kw["startupinfo"] = si
                si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = 0          # SW_HIDE
            except Exception:
                pass
            super().__init__(*a, **kw)

    subprocess.Popen = _Popen
    return "patched (CREATE_NO_WINDOW on all child processes)"


try:
    _STATE["result"] = _patch()
    _log(_STATE["result"])
except BaseException as e:                       # noqa: BLE001
    _log("hook raised: %r" % (e,))

# -*- coding: utf-8 -*-
"""PyInstaller runtime hook（package/rthook.py）——在入口脚本执行**之前**运行。

只做"必须最早做"的三件事（其余全部由 entry.py 负责）：
  1. 强制 Python UTF-8 模式：等价于开发态一直使用的 `-X utf8`。
     工程所有 open() 都显式带 encoding，但标定脚本的 print() 走 stdout，
     若用系统 GBK 编码打中文会 UnicodeEncodeError/乱码 → 这里统一为 UTF-8。
  2. 让 adb 路径可配置（保持工程源码零改动）：
     `<exe目录>\adb_path.txt` 内容为 adb 路径与可选 serial（每行一个），
     写进 LDPLAYER_ADB / LDPLAYER_SERIAL（adbwrap.py 本来就支持这两个环境变量）。
  3. 异常兜底：runtime hook 阶段崩溃时，尽量把 traceback 落到 exe 旁的
     runner/out/bootstrap_error_*.log（此时 entry.py 还没跑起来）。
"""
import os
import sys
import time


def _exe_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _force_utf8():
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        try:
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _apply_adb_config():
    cfg = os.path.join(_exe_dir(), "adb_path.txt")
    try:
        if not os.path.isfile(cfg):
            return
        with open(cfg, "r", encoding="utf-8-sig", errors="replace") as f:
            lines = [ln.strip() for ln in f.read().splitlines()]
        vals = [ln for ln in lines if ln and not ln.startswith("#")]
        if vals and not os.environ.get("LDPLAYER_ADB"):
            os.environ["LDPLAYER_ADB"] = vals[0]
        if len(vals) > 1 and not os.environ.get("LDPLAYER_SERIAL"):
            os.environ["LDPLAYER_SERIAL"] = vals[1]
    except Exception:
        pass


def _dump_failure():
    try:
        outdir = os.path.join(_exe_dir(), "runner", "out")
        os.makedirs(outdir, exist_ok=True)
        p = os.path.join(outdir, "bootstrap_error_%s.log"
                         % time.strftime("%Y%m%d_%H%M%S"))
        import traceback
        with open(p, "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
    except Exception:
        pass


_force_utf8()
_apply_adb_config()

try:
    import sys as _sys
    if _sys.stderr is None:
        # --noconsole 下 stderr 可能为 None：print() 会抛 AttributeError
        _sys.stderr = open(os.devnull, "w", encoding="utf-8")
except Exception:
    pass

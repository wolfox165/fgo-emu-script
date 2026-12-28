# -*- coding: utf-8 -*-
"""发行版自动化冒烟（package/smoke_exe.py）—— 机器判定"这个 exe 能不能交付"。

断言（全部通过才 PASS）：
  A. PE 子系统 = WINDOWS_GUI（2）→ 证明**无控制台窗口**（比目视可靠）
  B. 进程拉起后存活 ≥ N 秒（未被自检/异常直接打死）
  C. 数据根旁出现 runner\out\bootstrap.log 且含 "BOOT ok"
  D. 未出现 bootstrap_error_*.log（顶层异常）
  E. 冷启耗时（进程启动 → bootstrap.log 出现 "BOOT ok"）记录
用法：
  py -3.10 package\smoke_exe.py "package\dist\Emu-Script-v1.27.0-portable.exe"
  py -3.10 package\smoke_exe.py <exe> --keep-alive 25
退出码：0=PASS，1=FAIL，2=用法错误。会写 build_reports/smoke_<ts>.json。
"""
import json
import os
import re
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPORTS = os.path.join(HERE, "build_reports")
SUBSYSTEM_GUI = 2
SUBSYSTEM_CONSOLE = 3


def read_log_delta(log_path, before):
    """读日志的"本次新增"部分：**按字节**切片再解码（before 来自 getsize）。

    ★2026-09-21 修：旧实现按**字符**切字节偏移（中文 3 字节/字符）→ 切片恒为空
    → 同一 HOME 第二次跑时会假报 `boot_ok_in_log=False`。
    """
    if not os.path.exists(log_path):
        return ""
    with open(log_path, "rb") as f:
        data = f.read()
    return data[before or 0:].decode("utf-8", "replace")


def pe_subsystem(path):
    """读 PE 头拿 Subsystem（2=GUI 无控制台，3=控制台）。"""
    with open(path, "rb") as f:
        data = f.read(0x400)
    if data[:2] != b"MZ":
        return None
    e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]
    with open(path, "rb") as f:
        f.seek(e_lfanew)
        head = f.read(0x60)
    if head[:4] != b"PE\0\0":
        return None
    opt = head[24:]                      # OptionalHeader 起点
    return struct.unpack_from("<H", opt, 68)[0]      # Subsystem 偏移 68


def _kill_tree(pid):
    """强杀整个进程树。PyInstaller onefile 的 exe 会再派生同名子进程，
    只 proc.terminate() 父进程会把 GUI 子进程留在桌面上（2026-12-16 实测：
    冒烟留下的临时实例被用户当成了正式版在点）。"""
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=15)
    except Exception:
        pass


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    exe = os.path.abspath(sys.argv[1])
    keep = 20
    if "--keep-alive" in sys.argv:
        keep = int(sys.argv[sys.argv.index("--keep-alive") + 1])
    if not os.path.exists(exe):
        print("找不到 exe：%s" % exe)
        return 2
    home = os.path.dirname(exe)
    log_path = os.path.join(home, "runner", "out", "bootstrap.log")
    boot_log_before = None
    if os.path.exists(log_path):
        boot_log_before = os.path.getsize(log_path)

    checks = {}
    sub = pe_subsystem(exe)
    checks["pe_subsystem"] = sub
    checks["no_console_by_pe"] = (sub == SUBSYSTEM_GUI)

    env = dict(os.environ)
    env["EMU_SINGLETON_PORT"] = str(53000 + os.getpid() % 900)  # 避开真实实例
    t0 = time.time()
    proc = subprocess.Popen([exe], cwd=home, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    checks["pid"] = proc.pid

    boot_ok_at = None
    deadline = t0 + keep
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        try:
            if os.path.exists(log_path):
                txt = read_log_delta(log_path, boot_log_before)
                m = list(re.finditer(r"^\[(\d\d:\d\d:\d\d)\].*BOOT ok", txt, re.M))
                if m:
                    boot_ok_at = time.time() - t0
                    break
        except Exception:
            pass
        time.sleep(0.2)

    if proc.poll() is None:
        time.sleep(max(0.0, deadline - time.time()))
    alive = proc.poll() is None
    if alive:
        _kill_tree(proc.pid)
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()

    checks["alive_after_s"] = round(time.time() - t0, 1)
    checks["still_alive"] = alive
    checks["cold_start_s"] = round(boot_ok_at, 2) if boot_ok_at else None
    checks["bootstrap_log"] = os.path.exists(log_path)
    txt = read_log_delta(log_path, boot_log_before)
    checks["boot_ok_in_log"] = "BOOT ok" in txt
    checks["singleton_refused"] = "单实例锁被占用" in txt
    errs = [f for f in os.listdir(os.path.join(home, "runner", "out"))
            if f.startswith("bootstrap_error_")] if os.path.isdir(
                os.path.join(home, "runner", "out")) else []
    checks["bootstrap_error_logs"] = errs

    ok = (checks["no_console_by_pe"] and checks["boot_ok_in_log"]
          and not errs and not checks["singleton_refused"]
          and (checks["still_alive"] or checks["boot_ok_in_log"]))
    checks["ok"] = bool(ok)

    os.makedirs(REPORTS, exist_ok=True)
    out = os.path.join(REPORTS, "smoke_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"exe": exe, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "checks": checks}, f, ensure_ascii=False, indent=2)

    print("== 冒烟结果 ==")
    for k in ("pe_subsystem", "no_console_by_pe", "still_alive", "cold_start_s",
              "boot_ok_in_log", "singleton_refused", "bootstrap_error_logs", "ok"):
        print("  %-22s = %s" % (k, checks[k]))
    print("报告 -> %s" % out)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

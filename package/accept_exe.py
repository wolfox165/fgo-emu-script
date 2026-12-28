# -*- coding: utf-8 -*-
"""发行版离线验收（package/accept_exe.py）—— 覆盖 L10–L14（机器判定）。

L10 禁止区退化拦截：把 anchors/friend_request_title.png 改名 → exe 必须**拒绝启动**
    并留下问题清单（否则会静默退化成"通用兜底误点『申请好友』"）。
L11 seed 不覆盖用户数据：改 quests/骑冠诺亚/plan.json → 重启 → 改动仍在。
L12 指纹补种：删 anchors/attack_disc.png → 重启 → 自动补齐。
L13 无控制台：PE Subsystem == 2（GUI）。
L14 零源码改动：打包前后安全相关文件 SHA256 与 baseline 一致。

用法：py -3.10 package\accept_exe.py <exe> [--home <测试数据目录>]
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPORTS = os.path.join(HERE, "build_reports")
RESULTS = []


def rec(name, ok, detail=""):
    RESULTS.append({"check": name, "ok": bool(ok), "detail": detail})
    print("  [%s] %-28s %s" % ("PASS" if ok else "FAIL", name, detail))


def read_log_delta(log, before):
    """读日志的"本次新增"部分：**按字节**切片再解码。

    ★2026-09-21 修：旧实现 `txt = f.read()`（文本模式，按**字符**）+
    `txt[before:]`（before 来自 os.path.getsize = **字节数**）。中文在 UTF-8 下
    占 3 字节，字符索引远小于字节偏移 → 切片恒为空 → "BOOT ok" 永远找不到 →
    `baseline_start` 报 `cold_start=None` 假 FAIL。
    触发条件：**同一 HOME 第二次**跑本脚本（日志已累积）；全新 HOME 首跑
    （before≈0）看不出来，故此前一直没暴露。
    """
    if not os.path.exists(log):
        return ""
    with open(log, "rb") as f:
        data = f.read()
    return data[before or 0:].decode("utf-8", "replace")


def kill_all_exe(name, wait_rounds=6):
    """清掉同名残留实例。

    ★踩坑（2026-09-18）：`--noconsole` 程序被 terminate() 后可能没立刻退出，
    会让**下一次启动撞上单实例锁** → 验收出现假失败（表现为 cold_start=0.0s、
    或 selfcheck 仍读到上一轮结果）。故每次启动前后都强制清场。
    """
    import re
    for _ in range(wait_rounds):
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq " + name, "/FO",
                            "CSV", "/NH"], capture_output=True, text=True,
                           errors="replace")
        pids = re.findall(r'"[^"]+","(\d+)"', r.stdout)
        if not pids:
            return True
        for p in pids:
            subprocess.run(["taskkill", "/F", "/PID", p], capture_output=True)
        time.sleep(1.5)
    return False


def run_exe(exe, home, seconds=22, env_extra=None):
    exe_name = os.path.basename(exe)
    kill_all_exe(exe_name)
    log = os.path.join(home, "runner", "out", "bootstrap.log")
    before = os.path.getsize(log) if os.path.exists(log) else None
    env = dict(os.environ)
    env["EMU_SINGLETON_PORT"] = str(52000 + (os.getpid() + int(time.time())) % 900)
    if env_extra:
        env.update(env_extra)
    p = subprocess.Popen([exe], cwd=home, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    boot = None
    while time.time() - t0 < seconds:
        if p.poll() is not None:
            break
        try:
            if os.path.exists(log):
                txt = read_log_delta(log, before)     # ★按字节切片，见该函数 docstring
                if "BOOT ok" in txt:
                    boot = round(time.time() - t0, 2)
                    break
        except Exception:
            pass
        time.sleep(0.2)
    alive = p.poll() is None
    if alive:
        p.terminate()
        try:
            p.wait(timeout=8)
        except Exception:
            p.kill()
    kill_all_exe(exe_name)                      # 彻底退出以释放单实例锁
    return alive, boot


def pe_subsystem(path):
    with open(path, "rb") as f:
        d = f.read(0x400)
    off = struct.unpack_from("<I", d, 0x3C)[0]
    with open(path, "rb") as f:
        f.seek(off)
        h = f.read(0x60)
    return struct.unpack_from("<H", h, 24 + 68)[0]


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def latest_selfcheck(home):
    d = os.path.join(home, "runner", "out")
    fs = sorted([f for f in os.listdir(d) if f.startswith("selfcheck_")]) \
        if os.path.isdir(d) else []
    if not fs:
        return None
    return json.load(open(os.path.join(d, fs[-1]), encoding="utf-8"))


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    exe = os.path.abspath(sys.argv[1])
    home = None
    if "--home" in sys.argv:
        home = os.path.abspath(sys.argv[sys.argv.index("--home") + 1])
    else:
        home = os.path.dirname(exe)
    print("exe  = %s" % exe)
    print("home = %s" % home)

    # L13 无控制台
    sub = pe_subsystem(exe)
    rec("L13_no_console(subsystem=2)", sub == 2, "subsystem=%s" % sub)

    q_plan = os.path.join(home, "quests", "骑冠诺亚", "plan.json")
    a_disc = os.path.join(home, "anchors", "attack_disc.png")
    a_fr = os.path.join(home, "anchors", "friend_request_title.png")

    # 基线：正常启动
    alive, boot = run_exe(exe, home, 25)
    rec("baseline_start", alive and boot is not None,
        "alive=%s cold_start=%ss" % (alive, boot))

    # L11：改用户数据 → 重启 → 改动保留
    marker = '{"USER_EDIT_MARKER": "KEEP_ME"}'
    if os.path.exists(q_plan):
        orig = open(q_plan, "rb").read()
        open(q_plan, "w", encoding="utf-8").write(marker)
        alive2, _ = run_exe(exe, home, 18)
        kept = open(q_plan, "rb").read().decode("utf-8") == marker
        rec("L11_seed_keeps_user_data", kept,
            "用户改动的 plan.json %s" % ("保留" if kept else "被覆盖！"))
        open(q_plan, "wb").write(orig)          # 还原
    else:
        rec("L11_seed_keeps_user_data", False, "找不到 %s" % q_plan)

    # L12：删模板 → 重启 → 自动补齐
    if os.path.exists(a_disc):
        os.remove(a_disc)
        alive3, _ = run_exe(exe, home, 18)
        rec("L12_seed_repairs_missing", os.path.exists(a_disc),
            "attack_disc.png %s" % ("已补齐" if os.path.exists(a_disc) else "未补齐！"))
    else:
        rec("L12_seed_repairs_missing", False, "找不到 %s" % a_disc)

    # L10：禁止区退化拦截。
    #  注意（2026-09-18 实测）：**seed 会自动补齐被删的模板**，所以"单纯删文件"
    #  测不出拒绝启动 —— 那本身是更好的行为（自愈）。为验证"自检确实会把
    #  『禁止区模板缺失』拦下来"，用文档化逃生阀 EMU_SKIP_SEED=1 跳过补齐，
    #  删掉 anchors/friend_request_title.png 后启动。
    #  判据 = **没有进入 GUI**（日志不出现 "BOOT ok"）+ 自检报告 ok=False 且命中缺项。
    #  （不要求进程退出：拒绝启动时会弹模态错误框等人工确认，这是设计行为。）
    fr_bak = a_fr + ".bak"
    if os.path.exists(a_fr):
        shutil.move(a_fr, fr_bak)
        log = os.path.join(home, "runner", "out", "bootstrap.log")
        before = os.path.getsize(log) if os.path.exists(log) else None
        run_exe(exe, home, 18, env_extra={"EMU_SKIP_SEED": "1"})
        new_txt = read_log_delta(log, before)      # ★按字节切片（同上）
        entered_gui = "BOOT ok" in new_txt
        sc = latest_selfcheck(home)
        rejected = bool(sc) and not sc.get("ok")
        probs = (sc or {}).get("problems") or []
        hit = any("friend_request_title" in p for p in probs)
        rec("L10_refuse_start_on_missing", (not entered_gui) and rejected and hit,
            "进入GUI=%s 自检ok=%s 命中缺项=%s" % (entered_gui,
                                                 (sc or {}).get("ok"), hit))
        shutil.move(fr_bak, a_fr)
        run_exe(exe, home, 15)                   # 还原（顺带补齐）
    else:
        rec("L10_refuse_start_on_missing", False, "找不到 %s" % a_fr)

    # L14：安全相关文件哈希与 baseline 一致（工程侧比对，由调用方提供 ROOT）
    root = os.path.dirname(HERE)
    base_files = sorted([f for f in os.listdir(REPORTS)
                         if f.startswith("baseline_")])
    if base_files:
        base = json.load(open(os.path.join(REPORTS, base_files[-1]),
                              encoding="utf-8"))
        bad = []
        for rel, want in (base.get("safety_hashes_sha256") or {}).items():
            p = os.path.join(root, rel)
            got = sha256(p) if os.path.exists(p) else "MISSING"
            if got != want:
                bad.append(rel)
        rec("L14_no_source_change", not bad, "不一致=%s" % (bad or "无"))
    else:
        rec("L14_no_source_change", False, "缺 baseline 报告")

    ok = all(r["ok"] for r in RESULTS)
    os.makedirs(REPORTS, exist_ok=True)
    out = os.path.join(REPORTS, "accept_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"exe": exe, "home": home, "ok": ok,
                   "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "results": RESULTS}, f, ensure_ascii=False, indent=2)
    print("\n合计：%s（报告 %s）" % ("PASS" if ok else "FAIL", out))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

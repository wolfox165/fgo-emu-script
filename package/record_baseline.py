# -*- coding: utf-8 -*-
"""在**构建前**记录基线（package/record_baseline.py）——供 L14（零源码改动）核对。

为什么要单独一步：L14 的语义是"**打包过程**没有改动工程源码"。若基线是很久以前
记的，则期间任何正常的源码改动都会让 L14 报"不一致"（假 FAIL，2026-09-19 实测）。
故正确流程 = ① 本脚本记基线 → ② 构建 → ③ accept_exe.py 复核（哈希一致即证明
构建本身没动源码）。

用法：py -3.10 package\\record_baseline.py
"""
import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REPORTS = os.path.join(HERE, "build_reports")
SAFETY_FILES = ("gui/strategy.py", "runner/plan_runner.py", "gui/battle_loop.py",
                "gui/quest_config.py", "runner/phase_detect.py", "runner/adbwrap.py")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def git(*a):
    try:
        return subprocess.run(["git"] + list(a), cwd=ROOT, capture_output=True,
                              text=True, timeout=20).stdout.strip()
    except Exception:
        return ""


def main():
    sys.path.insert(0, os.path.join(ROOT, "runner"))
    import version
    data = {
        "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "git": {"head": git("rev-parse", "HEAD"),
                "subject": git("log", "-1", "--format=%s"),
                "status_short": git("status", "--short").splitlines()},
        "version": {"VERSION": version.VERSION,
                    "NAME": version.VERSION_NAME,
                    "DATE": version.VERSION_DATE,
                    "RESOLUTION": getattr(version, "RESOLUTION", "")},
        "python": sys.version.split()[0],
        "safety_hashes_sha256": {rel: sha256(os.path.join(ROOT, rel))
                                 for rel in SAFETY_FILES
                                 if os.path.exists(os.path.join(ROOT, rel))},
        "packaging_decision": {"mode": "onefile", "console": False},
    }
    os.makedirs(REPORTS, exist_ok=True)
    out = os.path.join(REPORTS, "baseline_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("baseline -> %s" % out)
    print("  HEAD     = %s" % data["git"]["head"][:8])
    print("  VERSION  = %s (%s)" % (data["version"]["VERSION"],
                                    data["version"]["RESOLUTION"]))
    print("  安全文件 = %d 个已记哈希" % len(data["safety_hashes_sha256"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())

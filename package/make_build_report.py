# -*- coding: utf-8 -*-
"""出包后处理：写 SHA256.txt + build_reports/build_<ts>.json（package/make_build_report.py）。

用法：py -3.10 package\make_build_report.py <exe路径> <版本>
记录：HEAD、版本、依赖关键版本、exe 体积、SHA256、冷启耗时（若已由 smoke 测得）。
"""
import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args):
    try:
        return subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True,
                              text=True, timeout=20).stdout.strip()
    except Exception:
        return ""


def deps():
    out = {}
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "freeze"],
                           capture_output=True, text=True, timeout=60).stdout
        for line in r.splitlines():
            name = line.split("==")[0].strip().lower()
            if name in ("pyinstaller", "pyinstaller-hooks-contrib", "pyside6",
                        "shiboken6", "opencv-python", "numpy", "pillow"):
                out[line.split("==")[0]] = line.split("==")[1]
    except Exception:
        pass
    return out


def main():
    exe = os.path.abspath(sys.argv[1])
    ver = sys.argv[2] if len(sys.argv) > 2 else "?"
    if not os.path.exists(exe):
        print("找不到产物：%s" % exe)
        return 1
    digest = sha256(exe)
    size = os.path.getsize(exe)
    ts = time.strftime("%Y%m%d_%H%M%S")

    dist = os.path.dirname(exe)
    with open(os.path.join(dist, "SHA256.txt"), "w", encoding="utf-8") as f:
        f.write("%s  %s\n" % (digest, os.path.basename(exe)))

    # 冷启耗时：若 smoke 已留报告则带过来（Phase 4 产生）
    cold = None
    rep_dir = os.path.join(HERE, "build_reports")
    for fn in sorted(os.listdir(rep_dir)) if os.path.isdir(rep_dir) else []:
        if fn.startswith("smoke_") and fn.endswith(".json"):
            try:
                with open(os.path.join(rep_dir, fn), "r", encoding="utf-8") as f:
                    cold = json.load(f).get("cold_start_s")
            except Exception:
                pass

    data = {
        "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "artifact": os.path.basename(exe),
        "version": ver,
        "size_bytes": size,
        "size_mb": round(size / 1048576.0, 1),
        "sha256": digest,
        "git_head": git("rev-parse", "HEAD"),
        "git_subject": git("log", "-1", "--format=%s"),
        "git_status_short": git("status", "--short").splitlines(),
        "python": sys.version.split()[0],
        "deps": deps(),
        "cold_start_s": cold,
        "mode": "onefile",
        "console": False,
    }
    out = os.path.join(rep_dir, "build_%s.json" % ts)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("体积 = %.1f MB" % data["size_mb"])
    print("SHA256 = %s" % digest)
    print("报告 -> %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

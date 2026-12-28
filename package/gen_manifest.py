# -*- coding: utf-8 -*-
"""生成 bundle 数据清单（package/gen_manifest.py，构建期调用）。

目的：`package/entry.py` 的首启 seed 需要"包内每个数据文件的 SHA256"来判断
用户是否改过。若每次启动都在 `_MEIPASS` 上重算（约 27MB / 数百文件），
首启会白等数秒。故在**构建期**算一次，随包发布为 `assets_manifest.json`。

清单内容：{"generated_by":…, "version":…, "files": {"相对路径": "sha256"}}
路径口径与 entry.py 的 BUNDLE 相对路径一致（正斜杠分隔）。
"""
import hashlib
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "assets_manifest.json")

# 与 emu_portable.spec 的 DATA_DIRS 保持一致（数据白名单）
# ★2026-11-14：这两份清单是**手工重复**的，漏一边就出"包里没数据/清单里没条目"。
#   `skills` 曾只加在 spec 上 → manifest 里没有它 → seed 只认 manifest → exe 旁
#   永远不出现 skills/ → 任何带模板的 DSL 都 dsl_unknown_skill。现补上，并由
#   `tests/test_package_lists.py` 断言两边完全相等。
DATA_DIRS = ["gui/card_refs", "gui/support_templates", "gui/enemy_refs",
             "anchors", "quests", "skills", "example"]
DATA_FILES = ["gui/keymap.json", "gui/loop_support.json", "gui/device.json",
              "cv.json"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_files():
    for rel in DATA_DIRS:
        src = os.path.join(ROOT, rel)
        if not os.path.isdir(src):
            continue
        for dirpath, dirnames, filenames in os.walk(src):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for fn in filenames:
                if fn.endswith(".pyc"):
                    continue
                p = os.path.join(dirpath, fn)
                yield os.path.relpath(p, ROOT).replace("\\", "/"), p
    for rel in DATA_FILES:
        p = os.path.join(ROOT, rel)
        if os.path.isfile(p):
            yield rel, p


def main():
    _ns = {}
    with open(os.path.join(ROOT, "runner", "version.py"), "r", encoding="utf-8") as f:
        exec(compile(f.read(), "version.py", "exec"), _ns)       # noqa: S102
    files = {}
    total = 0
    for rel, p in iter_files():
        files[rel] = sha256(p)
        total += os.path.getsize(p)
    # ★模块 → 源码子目录映射：包内 .py 在 PYZ 归档里不是磁盘文件，运行时无法用
    #   exists() 判断某模块到底属于 gui/ 还是 runner/，故构建期固化（供
    #   rthook_filepaths.py 还原模块 __file__ 的源码目录布局）。
    mods = {}
    for sub in ("gui", "runner"):
        d = os.path.join(ROOT, sub)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".py") and fn not in ("__init__.py", "float_probe.py"):
                mods[fn[:-3]] = sub
    mods_path = os.path.join(HERE, "modules.json")
    with open(mods_path, "w", encoding="utf-8") as f:
        json.dump({"version": _ns["VERSION"], "modules": mods}, f,
                  ensure_ascii=False, indent=1)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"generated_by": "package/gen_manifest.py",
                   "version": _ns["VERSION"],
                   "count": len(files),
                   "total_bytes": total,
                   "files": files}, f, ensure_ascii=False, indent=1)
    print("manifest -> %s（%d 个文件 / %.1f MB）" % (OUT, len(files),
                                                    total / 1048576.0))
    print("modules  -> %s（%d 个模块）" % (mods_path, len(mods)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

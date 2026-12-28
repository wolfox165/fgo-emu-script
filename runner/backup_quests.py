# -*- coding: utf-8 -*-
"""关卡 / 模板快照备份（打包为 zip 归档）。

为什么要有它
------------
发行包不再负责"数据保管"这件事——包里那份 `quests/` 只是**某次打包时的快照**，
而真正的活数据长在 exe 旁（HOME）。其中**最贵的是真机标定产物**：

    support_ref.json     助战参照（名字条 / 头像 / 礼装模板）—— 丢了要重新排到那一行
    team_profile.json +  team_slot_*.png   队伍确认页截图 —— 丢了要重新截
    <关>/quest.json      的 np_template     实机调出来的兜底模板
    record_store/*.json  录像段库           丢了要重新导入

这些**没有独立的备份机制**，而仓库里那份和 HOME 那份早已不是同一份。
所以这里做一件很朴素的事：把两边整棵 `quests/` 连同全局模板打成一个 zip，
按时间戳落到 `--dest` 指定的目录（或环境变量 EMU_BACKUP_DEST），
可以随时回滚某一个关卡目录。

用法
----
    py -3.10 -X utf8 runner/backup_quests.py --dest "Z:/emu"   # 指定备份目录
    py -3.10 -X utf8 runner/backup_quests.py --dry-run          # 只报计划，不写盘
    py -3.10 -X utf8 runner/backup_quests.py --keep 10          # 只留最近 10 份

环境变量：EMU_BACKUP_DEST（默认目标目录）、EMU_HOME（运行目录，exe 旁）。
未提供 EMU_BACKUP_DEST 时，必须显式传 `--dest`。

安全约束（刻意如此）
--------------------
- **只读源、只写目标**：从不删除、从不改写 `quests/` 里的任何文件。
- 目标不可写时**失败退出**（返回码 2），不悄悄跳过——"以为备了其实没备"最坏。
- 备份文件先写成 `.part` 再改名，断电不会留下半个 zip 冒充成品。
"""
import argparse
import io
import os
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _default_home():
    """默认运行目录：EMU_HOME 环境变量 > 源码仓库根（或打包后 exe 所在目录）。"""
    env = os.environ.get("EMU_HOME")
    if env:
        return env
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return ROOT


#: 默认备份目标目录（未设置时需用 --dest 显式指定）
DEFAULT_DEST = os.environ.get("EMU_BACKUP_DEST", "")
#: 默认运行目录（exe 旁 / 源码仓库根）
DEFAULT_HOME = _default_home()
#: 备份文件名前缀
PREFIX = "Emu-Script-quests-"
#: 仓库侧要一并带上的配置（标定类数据，体积很小）
CONFIG_FILES = ("gui/keymap.json", "gui/loop_support.json", "gui/device.json",
                "cv.json")


def _ts():
    return time.strftime("%Y%m%d-%H%M%S")


def _iter_tree(src, prefix, skip_dirs=("__pycache__", ".git")):
    """遍历 src，产出 (绝对路径, zip 内路径)。src 不存在时什么都不产。"""
    if not os.path.isdir(src):
        return
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs)
        for fn in sorted(filenames):
            if fn.endswith(".pyc"):
                continue
            ap = os.path.join(dirpath, fn)
            rel = os.path.relpath(ap, src).replace("\\", "/")
            yield ap, "%s/%s" % (prefix, rel)


def collect(repo_root=ROOT, home=DEFAULT_HOME):
    """列出这次要备的东西：[(绝对路径, zip 内路径)]，以及缺失的源。"""
    entries, missing = [], []
    srcs = [
        (os.path.join(repo_root, "quests"), "repo/quests"),
        (os.path.join(home, "quests"), "home/quests"),
        (os.path.join(repo_root, "skills"), "repo/skills"),
        (os.path.join(home, "skills"), "home/skills"),
    ]
    for src, prefix in srcs:
        if not os.path.isdir(src):
            missing.append(src)
            continue
        entries.extend(_iter_tree(src, prefix))
    for rel in CONFIG_FILES:
        ap = os.path.join(repo_root, rel.replace("/", os.sep))
        if os.path.isfile(ap):
            entries.append((ap, "repo/%s" % rel))
        else:
            missing.append(ap)
    return entries, missing


def _manifest_text(entries, repo_root, home, stamp):
    total = 0
    per_q = {}
    for ap, name in entries:
        try:
            total += os.path.getsize(ap)
        except OSError:
            pass
        parts = name.split("/")
        if len(parts) >= 3 and parts[1] == "quests":
            key = "%s/%s/%s" % (parts[0], parts[1], parts[2])
            per_q[key] = per_q.get(key, 0) + 1
    lines = [
        "Emu-Script 关卡快照",
        "生成时间：%s" % stamp,
        "仓库：%s" % repo_root,
        "运行目录：%s" % home,
        "文件数：%d" % len(entries),
        "总大小：%d 字节（%.1f MB）" % (total, total / 1048576.0),
        "",
        "各来源文件数：",
    ]
    for k in sorted(per_q):
        lines.append("  %-28s %d" % (k, per_q[k]))
    return "\n".join(lines) + "\n"


def backup(dest=DEFAULT_DEST, repo_root=ROOT, home=DEFAULT_HOME,
           dry_run=False, keep=0):
    """打一份快照。返回 (zip 路径, 文件数, 字节数)；dry_run 时返回 None 路径。"""
    if not dest:
        raise SystemExit("未指定备份目标目录：请用 --dest 指定，或设置环境变量 "
                         "EMU_BACKUP_DEST")
    entries, missing = collect(repo_root, home)
    if not entries:
        raise SystemExit("没有可备份的文件（仓库/运行目录都不是关卡目录？）")
    stamp = _ts()
    name = "%s%s.zip" % (PREFIX, stamp)
    path = os.path.join(dest, name)
    if dry_run:
        print("将要备份 %d 个文件 → %s" % (len(entries), path))
        for src in missing:
            print("  跳过（不存在）：%s" % src)
        return None, len(entries), 0

    try:
        os.makedirs(dest, exist_ok=True)
    except OSError as e:
        raise SystemExit("目标目录不可写：%s（%r）" % (dest, e))

    tmp = path + ".part"
    total = 0
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED,
                             compresslevel=6) as zf:
            for ap, arc in entries:
                zf.write(ap, arc)
                try:
                    total += os.path.getsize(ap)
                except OSError:
                    pass
            zf.writestr("MANIFEST.txt",
                        _manifest_text(entries, repo_root, home, stamp))
        with zipfile.ZipFile(tmp, "r") as zf:
            bad = zf.testzip()
            if bad:
                raise SystemExit("备份校验失败（损坏条目：%s）" % bad)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise

    pruned = 0
    if keep and keep > 0:
        olds = sorted(x for x in os.listdir(dest)
                      if x.startswith(PREFIX) and x.endswith(".zip"))
        for x in olds[:-keep]:
            try:
                os.remove(os.path.join(dest, x))
                pruned += 1
            except OSError:
                pass
    print("已备份 %d 个文件（%.1f MB）→ %s%s"
          % (len(entries), total / 1048576.0, path,
             ("；清理旧快照 %d 份" % pruned) if pruned else ""))
    return path, len(entries), total


def main(argv=None):
    ap = argparse.ArgumentParser(description="把关卡/模板快照备份到 NAS")
    ap.add_argument("--dest", default=DEFAULT_DEST, help="目标目录")
    ap.add_argument("--home", default=DEFAULT_HOME, help="运行目录（exe 旁）")
    ap.add_argument("--repo", default=ROOT, help="源码仓库根")
    ap.add_argument("--keep", type=int, default=0,
                    help="只保留最近 N 份（0=不清理）")
    ap.add_argument("--dry-run", action="store_true", help="只报计划，不写盘")
    a = ap.parse_args(argv)
    try:
        backup(a.dest, a.repo, a.home, a.dry_run, a.keep)
    except SystemExit:
        raise
    except Exception as e:
        print("备份失败：%r" % (e,))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

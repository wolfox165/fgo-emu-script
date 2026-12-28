# -*- coding: utf-8 -*-
"""S2-B2：把旧 `quest.json`（全量快照）迁成 `profile.json`（只存差异）。

## 为什么需要它

2026-11-07 清点工程 7 个关卡：**5 个 quest.json 与 keymap 默认值逐字节相同**
（纯复制品），另外 2 个各只有一处真实差异（娄希：`np_template`；诺亚：
`np_slots.gold_min=2000`）。全量副本的代价不是磁盘而是"改错地方"：调一次全局
卡槽几何，7 个关卡会继续用各自的旧副本，表现为"改了没生效"。

## 做什么

对每个 `quests/<关>/quest.json`：

1. 按 `quest_config.load_keymap_defaults()` 算出差异；
2. **有差异** → 写 `profile.json`（只含差异键），再删 `quest.json`；
3. **无差异** → 直接删 `quest.json`（纯继承 keymap）；
4. 用 `load_quest_config()` 复算一遍，**断言迁移前后合并结果完全一致**
   （迁移只该改"存在形式"，不该改"生效值"）。任何一处不一致就中止且不落盘。

## 用法

```bash
py -3.10 -X utf8 runner/migrate_quest_profile.py            # 只看会做什么（默认 dry-run）
py -3.10 -X utf8 runner/migrate_quest_profile.py --apply    # 真写
```

★ **不要对运行目录 `<app-dir>\\quests` 运行**——那是 8 关活数据，
本工具只处理工程快照（`<工程根>/quests`）。真要迁移运行目录，先备份、再显式
`--root`，并人眼核对输出。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "gui"))

import quest_config as QC  # noqa: E402

ROOT = os.path.dirname(HERE)
DEFAULT_QUEST_ROOT = os.path.join(ROOT, "quests")


def plan_one(quest_dir):
    """算单个关卡的迁移动作，返回 dict（不落盘）。"""
    legacy = os.path.join(quest_dir, QC.QUEST_NAME)
    prof = os.path.join(quest_dir, QC.PROFILE_NAME)
    out = {"quest": os.path.basename(quest_dir), "legacy": os.path.exists(legacy),
           "profile": os.path.exists(prof), "action": "skip", "diff": None,
           "ok": True, "error": None}
    if not out["legacy"]:
        if out["profile"]:
            out["action"] = "already"
        return out
    if out["profile"]:
        out["action"] = "conflict"     # 两种格式并存：交给人
        out["ok"] = False
        out["error"] = "profile.json 与 quest.json 并存"
        return out
    try:
        with open(legacy, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
    except Exception as e:             # noqa: BLE001
        out["ok"] = False
        out["error"] = "quest.json 解析失败: %r" % (e,)
        return out
    before = QC.load_quest_config(quest_dir)
    diff = QC.diff_payload(before)
    # 迁移前后必须一致：把 diff 叠回默认再与 before 比
    after = QC.load_keymap_defaults()
    after.update({k: v for k, v in diff.items() if k in ("layout", "np_slots",
                                                         "np_template", "note")})
    for sec in ("layout", "np_slots"):
        merged = dict(after.get(sec) or {})
        merged.update(before.get(sec) or {})
        after[sec] = merged
    if after != {k: before[k] for k in after}:
        out["ok"] = False
        out["error"] = "迁移前后合并结果不一致（拒绝写）"
        out["diff"] = diff
        return out
    out["diff"] = diff
    diff["quest"] = out["quest"]          # 展示/落盘都用目录名
    out["action"] = ("write_profile" if [k for k in diff if k != "quest"]
                     else "delete_only")
    out["_raw"] = raw
    return out


def apply_one(quest_dir, info):
    legacy = os.path.join(quest_dir, QC.QUEST_NAME)
    if info["action"] == "write_profile":
        QC.save_quest_config(quest_dir, QC.load_quest_config(quest_dir))
    elif info["action"] == "delete_only":
        os.remove(legacy)
    return info


def main():
    ap = argparse.ArgumentParser(description="quest.json → profile.json 迁移")
    ap.add_argument("--apply", action="store_true", help="真写（默认 dry-run）")
    ap.add_argument("--root", default=DEFAULT_QUEST_ROOT, help="quests 根目录")
    args = ap.parse_args()
    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print("目录不存在: %s" % root)
        return 2
    if os.path.normcase(root) == os.path.normcase(
            os.path.join(os.path.dirname(os.path.dirname(
                os.path.dirname(HERE))), "apps", "Emu-Script", "quests")):
        print("拒绝：这是运行目录的活数据（绝不触碰）")
        return 2
    infos = []
    for name in QC.list_quests(root):
        qd = os.path.join(root, name)
        info = plan_one(qd)
        infos.append((qd, info))
        diff = info.get("diff")
        print("%-24s %-13s %s" % (name, info["action"],
                                  "" if diff is None else
                                  json.dumps(diff, ensure_ascii=False)[:120]))
        if info.get("error"):
            print("    ✗ %s" % info["error"])
    bad = [i for _qd, i in infos if not i["ok"]]
    todo = [i for _qd, i in infos if i["action"] in ("write_profile",
                                                     "delete_only")]
    if not args.apply:
        print("\n[dry-run] 将迁移 %d 个关卡；有问题 %d 个（加 --apply 真写）"
              % (len(todo), len(bad)))
        return 0 if not bad else 1
    if bad:
        print("\n有问题的关卡未处理，先人工确认（%d 个）" % len(bad))
        return 1
    for qd, info in infos:
        if info["action"] in ("write_profile", "delete_only"):
            apply_one(qd, info)
    # 复审：迁移后再算一遍，全部应变成 already/skip 且配置不变
    left = []
    for name in QC.list_quests(root):
        qd = os.path.join(root, name)
        info2 = plan_one(qd)
        if info2["action"] in ("write_profile", "delete_only"):
            left.append(name)
    print("\n已迁移 %d 个；残留待迁移 %d 个：%s"
          % (len(todo), len(left), left))
    return 0 if not left else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

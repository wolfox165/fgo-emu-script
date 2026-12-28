# -*- coding: utf-8 -*-
"""**关卡静态数据（wave/面）**：离线快照 + 开跑前的计划体检。

## 为什么

计划是"按回合"写的，但关卡是"按面"的。两者的对不上是真金白银的：
计划少写一回合 ⇒ 最后一面没人清，包在打不动的敌人身上，白烧一管 AP（7 AP 一次）。
以前这个错只能靠真机发现；有了关卡的**面数**，加载期就能红。

## 数据从哪来（不读内存、不联网）

`quests/<关>/waves.json` 是**仓内快照**，由本模块的 `--from-chaldea` 从本机
Chaldea 的数据包生成（`userdata/game/questPhases.*.json`，来源是 Atlas Academy）。
生成时会把数据版本一起写进 `source`，运行时**只读快照**：Chaldea 升不升级与我们无关。

已知边界（`docs/DSL_V1_SCHEMA.md` §9 有完整查证）：

- Chaldea 的数据包**只收免费关卡**（341 free + 2 event），所以活动/冠位关卡没有 HP；
- 那种关卡要 HP，只能单关向 Atlas 取（`/nice/JP/quest/<id>/1`，约 50 KB/关）；
  全量包 24.7 MB，本机网速 17 KB/s，不现实。
- **面数取 `stages` 的条数**，不要用 `phases`（月光採掘場 `phases` 是 `[1]`、`stages` 有 2 面）。

## 用法

```bash
py -3.10 -X utf8 runner/quest_data.py quests/大空洞                    # 打印面数 + 体检计划
py -3.10 -X utf8 runner/quest_data.py quests/大空洞 --plan <计划路径>
py -3.10 -X utf8 runner/quest_data.py --from-chaldea --quest-id 93000008 \
        --quest 大空洞 --write quests/大空洞/waves.json                 # 免费关卡
py -3.10 -X utf8 runner/quest_data.py --from-atlas-quest q/94145407.json \
        --quest 剑冠武藏 --write quests/剑冠武藏/waves.json            # 活动/冠位关卡
```

退出码：0 = 体检通过；3 = 计划与关卡面数对不上；6 = 参数/文件问题。

## 体检规则（有意保守）

只把"**出卡回合数 < 面数**"判为错误：那是必然打不完。
"回合数 > 面数"是合法的（一面打两回合很正常），只作为提示打印，不拦。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import actions as A      # noqa: E402
import templates as TPL  # noqa: E402

WAVES_SCHEMA = 1
WAVES_FILE = "waves.json"

#: 职阶 id → 名（FGO 的 svt classId；只收录有把握的，其余原样打印 `class_<id>`）。
#: 没有 `className` 字段可用（Chaldea 只存 id，Atlas 才给名字），所以这张表是必需件。
CLASS_NAMES = {
    1: "saber", 2: "archer", 3: "lancer", 4: "rider", 5: "caster",
    6: "assassin", 7: "berserker", 8: "shielder", 9: "ruler",
    10: "alterego", 11: "avenger", 12: "demon_god_pillar",
    13: "mooncancer", 14: "foreigner",
}


class QuestDataError(A.PlanError):
    """关卡数据缺失/非法。`code` 与动作层同一套命名。"""


def _err(code, msg):
    raise QuestDataError(msg, code=code)


def _is_int(v):
    return A._is_int(v)


def class_name(class_id):
    if class_id is None:
        return None
    return CLASS_NAMES.get(int(class_id), "class_%d" % int(class_id))


def path_for(quest_dir):
    return os.path.join(quest_dir, WAVES_FILE)


# ---------------------------------------------------------------- 读 / 写 / 校验
def load(quest_dir):
    """读 `<quest_dir>/waves.json`。没有这个文件返回 None（离线数据是可选的）。"""
    p = path_for(quest_dir)
    if not os.path.exists(p):
        return None
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
    except OSError as e:
        _err("waves_unreadable", "读不到 %s（%s）" % (p, e))
    except ValueError as e:
        _err("waves_bad_json", "%s 不是合法 JSON（%s）" % (p, e))
    validate(d, p)
    return d


def validate(d, path="waves.json"):
    """结构校验：坏数据宁可拒绝，也不要拿它去判计划的好坏。"""
    if not isinstance(d, dict):
        _err("waves_bad_root", "%s 根必须是对象" % path)
    ver = d.get("waves_schema")
    if not _is_int(ver) or int(ver) != WAVES_SCHEMA:
        _err("waves_bad_version", "%s.waves_schema 必须是 %d（拿到 %r）；"
             "版本不对宁可拒绝，不要猜" % (path, WAVES_SCHEMA, ver))
    if not isinstance(d.get("quest"), str) or not d.get("quest", "").strip():
        _err("waves_bad_quest", "%s.quest 必须是非空字符串" % path)
    waves = d.get("waves")
    if not isinstance(waves, list) or not waves:
        _err("waves_bad_waves", "%s.waves 必须是非空数组" % path)
    for i, w in enumerate(waves, 1):
        if not isinstance(w, dict):
            _err("waves_bad_waves", "%s.waves[%d] 必须是对象" % (path, i))
        if not _is_int(w.get("wave")):
            _err("waves_bad_waves", "%s.waves[%d].wave 必须是整数" % (path, i))
        enemies = w.get("enemies")
        if not isinstance(enemies, list) or not enemies:
            _err("waves_bad_waves",
                 "%s.waves[%d].enemies 必须是非空数组（没有敌人的面写它干什么）"
                 % (path, i))
        for j, e in enumerate(enemies, 1):
            if not isinstance(e, dict) or not _is_int(e.get("hp")):
                _err("waves_bad_waves",
                     "%s.waves[%d].enemies[%d] 必须带整数 hp" % (path, i, j))
    src = d.get("source")
    if src is not None:
        if not isinstance(src, dict):
            _err("waves_bad_source", "%s.source 必须是对象" % path)
        # 出处必须能追溯：既没有数据版本、也没有抓取时间的快照等于来路不明。
        # Chaldea 那份有 data_utc（数据包自带版本）；Atlas 单关接口是实时数据、
        # 没有版本号，所以记 fetched_utc（抓取时刻）。
        if not (src.get("data_utc") or src.get("fetched_utc")):
            _err("waves_bad_source",
                 "%s.source 缺 data_utc / fetched_utc——快照必须记下数据来路"
                 "（不然数值对不上时无法判断是数据旧了还是计划错了）" % path)


def save(quest_dir, data, path=None):
    p = path or path_for(quest_dir)
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return p


# ---------------------------------------------------------------- 体检
def count_picks(plan):
    """计划里"出卡回合"的数量（模板展开后数 pick 原子）。"""
    return sum(1 for a in plan.atoms if a.get("op") == "pick")


def check_plan(waves, plan, name="计划"):
    """计划 vs 关卡面数。返回 (errors, infos)。

    `waves` 为 None（没快照）时直接放行：离线数据是可选的，不能因为没数据就不让跑。
    """
    errors, infos = [], []
    if not waves:
        return errors, ["没有关卡快照（%s），跳过面数体检" % WAVES_FILE]
    n_waves = len(waves["waves"])
    n_picks = count_picks(plan)
    if n_picks < n_waves:
        errors.append(
            "%s 只有 %d 个出卡回合，但关卡有 %d 面 ⇒ 最后 %d 面没人清"
            "（这不是警告，是必然打不完；请补回合或确认关卡快照是否正确）"
            % (name, n_picks, n_waves, n_waves - n_picks))
    elif n_picks > n_waves:
        infos.append("%s 有 %d 个出卡回合，关卡 %d 面（多出的回合要有一面打两回合的理由）"
                     % (name, n_picks, n_waves))
    else:
        infos.append("%s 出卡回合 = %d = 关卡面数" % (name, n_picks))
    return errors, infos


# ---------------------------------------------------------------- 从 Chaldea 生成
def build_from_chaldea(quest_id, chaldea_game_dir, quest_name=None):
    """从本机 Chaldea 的 `userdata/game/` 生成快照 dict。

    只读 `questPhases.*.json`（每面敌人/血量）与 `entities.json`（敌人职阶），
    外加 `version.json`（数据版本，写进 `source`）。
    """
    game = chaldea_game_dir
    if not os.path.isdir(game):
        _err("waves_no_chaldea", "Chaldea 数据目录不存在：%s" % game)

    entries = []
    for fn in sorted(os.listdir(game)):
        if fn.startswith("questPhases.") and fn.endswith(".json"):
            with open(os.path.join(game, fn), encoding="utf-8-sig") as f:
                entries.extend(json.load(f))
    hit = [q for q in entries if q.get("id") == int(quest_id)]
    if not hit:
        _err("waves_quest_missing",
             "Chaldea 数据里没有关卡 %s（这份数据包只收免费关卡，活动/冠位关卡不在里面）"
             % quest_id)
    q = hit[0]

    classes = {}
    ents_path = os.path.join(game, "entities.json")
    if os.path.exists(ents_path):
        with open(ents_path, encoding="utf-8-sig") as f:
            for e in json.load(f):
                if isinstance(e, dict) and e.get("id") is not None:
                    classes[e["id"]] = e.get("classId")

    meta = {}
    ver_path = os.path.join(game, "version.json")
    if os.path.exists(ver_path):
        with open(ver_path, encoding="utf-8-sig") as f:
            v = json.load(f)
        meta = {"data_utc": v.get("utc"), "min_app": v.get("minimalApp")}

    waves = []
    for st in q.get("stages") or []:
        enemies = []
        for e in st.get("enemies") or []:
            svt = (e.get("svt") or {}).get("id")
            cid = classes.get(svt)
            enemies.append({
                "name": e.get("name"),
                "hp": e.get("hp"),
                "lv": e.get("lv"),
                "svt_id": svt,
                "class_id": cid,
                "class": class_name(cid),
            })
        waves.append({"wave": st.get("wave"), "enemies": enemies})

    return {
        "waves_schema": WAVES_SCHEMA,
        "quest": quest_name or q.get("name"),
        "quest_id": q.get("id"),
        "consume_ap": q.get("consume"),
        "source": dict({"kind": "chaldea", "dir": game,
                        "file": "questPhases.*.json", "quest_type": q.get("type")},
                       **meta),
        "note": "离线快照：面数取 stages 的条数（不要用 phases）。生成命令见 "
                "runner/quest_data.py 顶部用法。",
        "waves": waves,
    }


def build_from_atlas_quest(quest_json, quest_name=None, origin=None):
    """从 Atlas 单关数据（`/nice/JP/quest/<id>/1` 的响应）生成快照 dict。

    为什么需要这条路：Chaldea 的数据包**只收免费关卡**，冠位/活动关卡的 HP 只有
    Atlas 单关接口有（约 50 KB/关）。调用方负责先把 JSON 落盘，本函数只做解析，
    不做网络请求（离线可重跑、可测）。
    """
    if isinstance(quest_json, str):
        with open(quest_json, encoding="utf-8-sig") as f:
            d = json.load(f)
    else:
        d = quest_json
    if not isinstance(d, dict) or not d.get("id"):
        _err("waves_bad_atlas", "不是 Atlas 的关卡 JSON（缺 id）")
    stages = d.get("stages")
    if not stages:
        _err("waves_bad_atlas",
             "关卡 %s 的单关数据里没有 stages——检查是不是漏了 URL 末尾的 `/1`"
             % d.get("id"))

    waves = []
    for st in stages:
        enemies = []
        for e in st.get("enemies") or []:
            svt = e.get("svt") or {}
            cid = svt.get("classId")
            enemies.append({
                "name": e.get("name"),
                "hp": e.get("hp"),
                "lv": e.get("lv"),
                "svt_id": svt.get("id"),
                "class_id": cid,
                # Atlas 直接给 className（字符串），比本地表可靠
                "class": svt.get("className") or class_name(cid),
            })
        waves.append({"wave": st.get("wave"), "enemies": enemies})

    import datetime
    src = {"kind": "atlas", "api": "nice/JP/quest/%s/1" % d.get("id"),
           "fetched_utc": datetime.datetime.now(datetime.timezone.utc)
                          .strftime("%Y-%m-%dT%H:%M:%SZ")}
    if origin:
        src["origin"] = origin
    return {
        "waves_schema": WAVES_SCHEMA,
        "quest": quest_name or d.get("name"),
        "quest_id": d.get("id"),
        "consume_ap": d.get("consume"),
        "source": src,
        "note": "离线快照（Atlas 单关接口）：面数取 stages 的条数。生成命令见 "
                "runner/quest_data.py 顶部用法。",
        "waves": waves,
    }


def summarize(waves):
    """给人看的面数/血量表。"""
    import collections
    lines = []
    total = 0
    for w in waves["waves"]:
        hp = sum(int(e["hp"]) for e in w["enemies"])
        total += hp
        cnt = collections.Counter(e.get("class") or "?" for e in w["enemies"])
        kinds = " + ".join("%s×%d" % (k, v) for k, v in sorted(cnt.items()))
        lines.append("  第%s面：%d 只，合计 %d HP  [%s]"
                     % (w["wave"], len(w["enemies"]), hp, kinds))
    lines.append("  合计 %d HP / %d 面 / %s AP"
                 % (total, len(waves["waves"]), waves.get("consume_ap")))
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI
def _load_plan_like(path):
    """接受 DSL（battle.dsl.json）或 IR（plan.ir.json / plan.json）。"""
    with open(path, "r", encoding="utf-8-sig") as f:
        d = json.load(f)
    if isinstance(d, dict) and "dsl_version" in d:
        import dsl as D
        return D.compile_to_ir(d)
    return d


def main(argv=None):
    ap = argparse.ArgumentParser(description="关卡快照（wave）+ 计划面数体检")
    ap.add_argument("quest_dir", nargs="?", default=None, help="quests/<关>")
    ap.add_argument("--plan", default=None, help="计划文件（默认自动找 battle.dsl.json / plan.ir.json）")
    ap.add_argument("--from-chaldea", action="store_true", help="从本机 Chaldea 生成快照")
    ap.add_argument("--from-atlas-quest", default=None, metavar="JSON",
                    help="从 Atlas 单关 JSON（/nice/JP/quest/<id>/1 的响应）生成快照")
    ap.add_argument("--quest-id", type=int, default=None, help="关卡 id（配合 --from-chaldea）")
    ap.add_argument("--quest", default=None, help="关卡名（配合 --from-chaldea）")
    ap.add_argument("--chaldea-dir", default=None, help="Chaldea 的 userdata/game 目录")
    ap.add_argument("--write", default=None, metavar="OUT", help="把快照写到 OUT")
    args = ap.parse_args(argv)

    if args.from_atlas_quest:
        try:
            data = build_from_atlas_quest(args.from_atlas_quest, args.quest)
        except A.PlanError as e:
            print("生成失败 [%s]：%s" % (getattr(e, "code", "?"), e))
            return 2
        if args.write:
            print("→ 写入 %s" % args.write)
            save(os.path.dirname(os.path.abspath(args.write)), data,
                 path=args.write)
        print("✓ %s（id=%s）：%d 面" % (data["quest"], data["quest_id"],
                                      len(data["waves"])))
        print(summarize(data))
        return 0

    if args.from_chaldea:
        if args.quest_id is None:
            print("--from-chaldea 需要 --quest-id")
            return 6
        game = args.chaldea_dir or os.environ.get("CHALDEA_GAME_DIR") or ""
        if not game:
            print("--from-chaldea 需要 --chaldea-dir（或环境变量 CHALDEA_GAME_DIR）")
            print("  典型：C:/Tools/chaldea-2.5.23-windows/userdata/game")
            return 6
        try:
            data = build_from_chaldea(args.quest_id, game, args.quest)
        except A.PlanError as e:
            print("生成失败 [%s]：%s" % (getattr(e, "code", "?"), e))
            return 2
        out = args.write or (os.path.join(args.quest_dir, WAVES_FILE)
                             if args.quest_dir else None)
        if out:
            print("→ 写入 %s" % out)
            save(os.path.dirname(os.path.abspath(out)), data, path=out)
        print("✓ %s（id=%s）：%d 面" % (data["quest"], data["quest_id"],
                                      len(data["waves"])))
        print(summarize(data))
        return 0

    if not args.quest_dir:
        ap.error("需要 quests/<关> 目录（或 --from-chaldea）")
    quest_dir = args.quest_dir if os.path.isabs(args.quest_dir) else os.path.join(ROOT, args.quest_dir)
    try:
        waves = load(quest_dir)
    except A.PlanError as e:
        print("快照非法 [%s]：%s" % (getattr(e, "code", "?"), e))
        return 2
    if waves is None:
        print("没有 %s（离线数据是可选的；要生成见 --from-chaldea）" % WAVES_FILE)
        return 0
    print("✓ %s（id=%s）" % (waves["quest"], waves.get("quest_id")))
    print(summarize(waves))

    plan_path = args.plan
    if not plan_path:
        for cand in ("battle.dsl.json", "plan.ir.json", "plan.json"):
            p = os.path.join(quest_dir, cand)
            if os.path.exists(p):
                plan_path = p
                break
    if not plan_path:
        print("（没有计划文件，只打印关卡数据）")
        return 0
    try:
        plan = A.plan_from_dict(_load_plan_like(plan_path))
        plan = TPL.expand(plan, ROOT)
    except A.PlanError as e:
        print("计划非法 [%s]：%s" % (getattr(e, "code", "?"), e))
        return 2
    errors, infos = check_plan(waves, plan, os.path.basename(plan_path))
    for i in infos:
        print("  · %s" % i)
    for e in errors:
        print("  ✗ %s" % e)
    return 3 if errors else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())

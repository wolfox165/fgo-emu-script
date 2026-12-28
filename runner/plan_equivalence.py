# -*- coding: utf-8 -*-
"""**迁移尺子**：判断一份 `battle.dsl.json` 与同关的 legacy `plan.json` 是否等价。

## 为什么要有它

S3-4b 之后的工作是「8 关从 `plan.json` 迁到 `battle.dsl.json`」。迁移最容易出的错不是
编译报错（那些 `runner/dsl.py` 自己会拦），而是**悄悄改掉行为**：少写一个回合、把
`missing: "skip"` 写成 `"any"`、把 `any_red` 降级成 `any`、漏掉 `np`/`color`/`token`。
这类错编译得过、跑起来也"能跑"，只是打法和录像不一样了。

所以迁移前先造尺子：**同一关的两份计划，逐项比一遍**。

## 口径（不这么做就没有可比的基准）

最初的设想是「`dsl.compile_to_ir()` 的产物 == `actions.load_plan(legacy)` 再
`templates.expand` 的结果」。**这个口径在字面上永远不成立**，实测（2026-11-13）：

- legacy 是 6 个原子：3 个 `macro`（引用整段录像）+ 3 个 `pick`；
- DSL 编译出来也是 6 个：3 个 `include`（引用技能模板）+ 3 个 `pick`；
- `templates.expand` **不展开 `macro`**（不在 `ALLOWED_OPS` 里），而 `include` 展开成
  模板里的**显式技能原子**（大空洞 t1=1 / t2=4 / t3=4，合计 12 个）。

于是尺子分两层：

**第一层（结构，一定可比）**
1. 回合数相同；
2. 每个回合的 `pick` 逐项相同（`turn` / `attack` / `slots`，槽按
   `role`+`missing`+`color`+`token`+`id`+`np` 比）；
3. `loop` 三个键相同、`quest` 名相同、`record_store` 相同；
4. 有 `macro` 的回合，DSL 那侧必须有 `skills`（反之亦然）。

**第二层（语义，能算才算）**
把 legacy 的 `macro` 段用 `record_to_atoms.extract_segment()` 翻成原子，
和 DSL 模板展开后的原子**按顺序比**：
- **允许** DSL 侧多 `target` / `note`——那是人工补的语义修正
  （大空洞 t2 的御主技3、t3 的三条都是这样来的，2026-11-08 真机确认过）；
- **不允许**少原子、换顺序、改 `servant` / `skill`。

⚠️ 第二层只在「这一段录像里没有 unmapped 手势」时可用。有 unmapped 说明录像里
有 `record_to_atoms` 认不出的动作，此时**不能说两边不等价，只能说这一项没验**——
按「未知 ≠ 否定」，报 `unverified` 而不是 `problem`。

2026-11-13 之前 7 关的第二层全都停在 unverified，因为录像里的「请选择对象」点击
与换人面板两击提取器认不出（32 个 unmapped）。那一天给 `record_to_atoms` 加了
`fold=True`（消费手势上的 `promo`：目标点击折成上一个技能的 `target`、换人两击
折成 `order_change`），所以**尺子这里也跟着开 fold**——否则尺子会用一套比今天
弱的口径去判今天的迁移。开了之后 7 关每一段都 unmapped=0，第二层真能比了。

### ⚠️ 第二层对「新迁的 7 关」是**弱证明**（必须说清楚，别把它当强证明）

那 7 关的技能模板是用 `record_to_atoms --fold` **从同一段录像、用同一个 `fold=True`
生成**的（见 `quests/<关>/skills/*.json` 的 note）。也就是说：

- 它证明的是「**DSL 里的技能序列 = 录像里折出来的技能序列**」——这挡得住手抄错误
  （少一个技能、换顺序、改 servant/skill、漏 target），这是迁移最容易犯的错；
- 它**不能**证明「fold 本身折对了」——如果 `promo` 折叠规则把某一下归错了槽位，
  模板会跟着一起错，第二层照样判等价（自证）。

对 `大空洞` / `娄希三宝具` 这两个先迁的关，第二层**不是**自证：那两份模板是
2026-11-08 真机跑通过之后手工定稿的（`t2`/`t3` 里的 `target` 是现场发现的，
录像里没有）。所以「10 关 0 不一致」里，强的是这 2 关 + 第一层的结构比对；
7 关的技能序列是「一致于提取结果」，提取结果本身对不对要靠真机首跑来验。

## 用法

```bash
py -3.10 -X utf8 runner/plan_equivalence.py quests/大空洞        # 报告
py -3.10 -X utf8 runner/plan_equivalence.py quests/*             # 批量
```

退出码：0 = 全部等价（或只有 unverified）；2 = 有不一致；6 = 参数/文件缺失。
"""

import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import actions as A            # noqa: E402
import dsl as D               # noqa: E402
import record_to_atoms as R   # noqa: E402
import templates as TPL       # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------- 归一化

def norm_missing(v):
    """`missing` 归一：单元素数组 → 元素（IR 的既有写法），其余原样。"""
    if isinstance(v, list) and len(v) == 1:
        return v[0]
    return v


def norm_slot(s):
    """槽归一：去掉 `note`，`missing` 归一，键排序。"""
    out = {}
    for k in ("role", "missing", "color", "token", "id", "np"):
        if k in s:
            out[k] = norm_missing(s[k]) if k == "missing" else s[k]
    return out


def norm_slots(slots):
    return [norm_slot(s) for s in (slots or [])]


def norm_atom(a):
    """原子归一：去掉 `note`，`target` 单独留着由调用方决定要不要比。"""
    return {k: v for k, v in a.items() if k != "note"}


# ---------------------------------------------------------------- 分块

def blocks(atoms, skill_ops):
    """把原子序列切成「技能块 + 出卡」的回合块。

    `skill_ops` 决定哪些 op 算"技能"（legacy 是 `("macro",)`，
    DSL 的 IR 是 `("include", "use_servant_skill", "use_master_skill",
    "order_change", "select_enemy", "cancel", "wait_phase", "reread_hand")`）。

    返回 `[{"skills": [...原子...], "pick": 原子或 None}]`。没有 `pick` 收尾的
    尾巴也算一块（迁移写漏了 `cards` 时要能看出来）。
    """
    out, cur = [], []
    for a in atoms:
        op = a.get("op")
        if op == "pick":
            out.append({"skills": cur, "pick": a})
            cur = []
        elif op in skill_ops:
            cur.append(a)
        else:
            raise A.PlanError("块解析遇到未知 op=%r" % (op,), code="plan_invalid")
    if cur:
        out.append({"skills": cur, "pick": None})
    return out


LEGACY_SKILL_OPS = ("macro",)
DSL_SKILL_OPS = ("include", "use_servant_skill", "use_master_skill",
                 "order_change", "select_enemy", "cancel", "wait_phase",
                 "reread_hand")


# ---------------------------------------------------------------- 比对

def _add(res, kind, msg):
    res[kind].append(msg)


def compare_blocks(lb, db, res):
    """第一层的核心：逐回合比 pick 与"有没有技能"。"""
    if len(lb) != len(db):
        _add(res, "problems", "回合数不一致：legacy %d / DSL %d"
             % (len(lb), len(db)))
        return
    for i, (l, d) in enumerate(zip(lb, db), 1):
        lp, dp = l["pick"], d["pick"]
        if lp is None or dp is None:
            _add(res, "problems", "回合 %d：有一侧没有出卡（legacy=%s / DSL=%s）"
                 % (i, lp is not None, dp is not None))
            continue
        if lp.get("turn") != dp.get("turn"):
            _add(res, "problems", "回合 %d：turn 不一致（legacy %r / DSL %r）"
                 % (i, lp.get("turn"), dp.get("turn")))
        if bool(lp.get("attack")) != bool(dp.get("attack")):
            _add(res, "problems", "回合 %d：attack 不一致（legacy %r / DSL %r）"
                 % (i, bool(lp.get("attack")), bool(dp.get("attack"))))
        ls, ds = norm_slots(lp.get("slots")), norm_slots(dp.get("slots"))
        if ls != ds:
            for j in range(max(len(ls), len(ds))):
                a = ls[j] if j < len(ls) else None
                b = ds[j] if j < len(ds) else None
                if a != b:
                    _add(res, "problems",
                         "回合 %d 槽 %d：legacy %s / DSL %s"
                         % (i, j + 1,
                            json.dumps(a, ensure_ascii=False, sort_keys=True),
                            json.dumps(b, ensure_ascii=False, sort_keys=True)))
        if bool(l["skills"]) != bool(d["skills"]):
            _add(res, "problems", "回合 %d：技能有无不一致（legacy %d 个 / DSL %d 个）"
                 % (i, len(l["skills"]), len(d["skills"])))


#: `loop` 里**不参与等价判定**的键。
#:
#: `apple` 是"AP 不够时用哪种果实"——它不改变任何一个战斗动作，而且随用户当天
#: 有多穷而变（用户 2026-11-14 明确要求"AP 不够吃铜苹果，不碰晶石"）。把它算进
#: 等价性，结果是：用户在 GUI 里把下拉框从黄金果实改成赤铜果实、点一次播放，
#: 这份忠实迁移的 DSL 就永久判"与旧计划不等价"，逼人二选一。
#: `count` / `interval_s` 仍然严格比——那两个才真的改变"打几遍、隔多久"。
LOOP_RUNTIME_ONLY = ("apple",)


def compare_loop(legacy_loop, dsl_loop, res):
    a, b = dict(legacy_loop or {}), dict(dsl_loop or {})
    for k in LOOP_RUNTIME_ONLY:
        a.pop(k, None)
        b.pop(k, None)
    if a != b:
        _add(res, "problems", "loop 不一致：legacy %s / DSL %s"
             % (json.dumps(a, ensure_ascii=False, sort_keys=True),
                json.dumps(b, ensure_ascii=False, sort_keys=True)))


def _same_skill(want, got):
    """一个技能原子在两层之间是否"同一个动作"。

    规则（2026-11-13 定）：**DSL 侧允许比录像多 `target`**，那是人工补的语义修正
    （大空洞 t2 的御主技3、t3 的三条都是这样来的，2026-11-08 真机确认过）。
    其余字段必须逐个相同；**不允许 DSL 侧少字段、换值**。
    """
    for k, v in want.items():
        if got.get(k) != v:
            return False
    extra = set(got) - set(want) - {"target"}
    return not extra


def _tpl_atoms(name, quest_dir, root):
    """读模板原子：**关卡自己的 `skills/` 优先**，再退回 `templates.template_dirs`。

    `templates.template_dirs(root)` 只认 `<root>/quests/<关>/skills/`，这在正常
    目录结构下没问题；但迁移时可能先把模板放关卡目录里试跑，测试也会把整个关卡
    复制到 `tests/_tmp/` 下改着玩——那种位置不在 root 的 quests/ 里，所以这里
    先直接看一眼关卡自己的 skills/。
    """
    local = os.path.join(quest_dir, "skills", "%s.json" % name)
    if os.path.exists(local):
        with open(local, encoding="utf-8-sig") as f:
            d = json.load(f)
        if d.get("schema_version") != A.SCHEMA_VERSION:
            raise A.PlanError("模板 %r 的 schema_version=%r（本程序支持 %d）"
                              % (name, d.get("schema_version"),
                                 A.SCHEMA_VERSION), local,
                              code="plan_schema_unsupported")
        return d.get("atoms") or []
    return TPL.load_template(name, root)


def compare_tier2(quest_dir, legacy_raw, lb, db, res, root=None, km=None,
                  ignore=None):
    """第二层：把 macro 段翻成原子，和模板展开的原子按顺序比。

    只在「这一段 unmapped 为 0」时比；否则记 unverified。
    比法见 `_same_skill()`：DSL 侧多 `target` 算过，少字段/换值算不一致。
    """
    import geom
    km = geom.load_keymap() if km is None else km
    for i, (l, d) in enumerate(zip(lb, db), 1):
        macros = [a for a in l["skills"] if a.get("op") == "macro"]
        if not macros or not d["skills"]:
            continue
        if len(macros) > 1:
            _add(res, "notes", "回合 %d：legacy 有 %d 个 macro，跳过第二层"
                 % (i, len(macros)))
            continue
        m = macros[0]
        # DSL 侧：include 展开成原子（其它 op 原样）
        want = []
        troot = root or default_root(quest_dir)
        for a in d["skills"]:
            if a.get("op") == "include":
                want.extend(norm_atom(x) for x in
                            _tpl_atoms(a["template"], quest_dir, troot))
            else:
                want.append(norm_atom(a))
        try:
            got_atoms, info, _seg = R.extract_segment(
                quest_dir, legacy_raw, m.get("src"), m.get("seg"), km,
                ignore=ignore, fold=True)
        except FileNotFoundError as exc:
            _add(res, "unverified", "回合 %d：录像段读不到（%s）" % (i, exc))
            continue
        unmapped = info.get("unmapped") or []
        if unmapped:
            _add(res, "unverified",
                 "回合 %d：%s/%s 有 %d 个 unmapped 手势（%s），第二层没验"
                 % (i, m.get("src"), m.get("seg"), len(unmapped),
                    "、".join("(%s,%s)" % (u.get("x"), u.get("y"))
                              for u in unmapped[:3])))
            continue
        got = [norm_atom(x) for x in got_atoms]
        if len(got) != len(want):
            _add(res, "problems", "回合 %d：技能个数不一致（录像 %d / 模板 %d）\n"
                 "    legacy(录像) %s\n    DSL(模板)   %s"
                 % (i, len(got), len(want),
                    json.dumps(got, ensure_ascii=False, sort_keys=True),
                    json.dumps(want, ensure_ascii=False, sort_keys=True)))
            continue
        for j, (g, w) in enumerate(zip(got, want), 1):
            if not _same_skill(g, w):
                _add(res, "problems",
                     "回合 %d 技能 %d 不一致\n    legacy(录像) %s\n    DSL(模板)   %s"
                     % (i, j,
                        json.dumps(g, ensure_ascii=False, sort_keys=True),
                        json.dumps(w, ensure_ascii=False, sort_keys=True)))
        added = [w["target"] for g, w in zip(got, want)
                 if "target" in w and "target" not in g]
        if added:
            _add(res, "notes", "回合 %d：DSL 侧补了 %d 个 target（%s）——人工语义修正，允许"
                 % (i, len(added), "、".join(str(t) for t in added)))


def default_root(quest_dir):
    """推出"模板根"：模板搜索是 `<root>/skills/` + `<root>/quests/<关>/skills/`。

    正常情况 `quests/大空洞` 的上两级就是工程根。但测试里把关卡复制到
    `tests/_tmp/.../<关名>` 时，那条链上**没有** `skills/`，所以改成
    「从关卡目录往上找第一个带 `skills/` 的祖先」，找不到才退回工程根。
    """
    d = os.path.abspath(quest_dir)
    cur = os.path.dirname(d)
    while True:
        if os.path.isdir(os.path.join(cur, "skills")):
            return cur
        up = os.path.dirname(cur)
        if up == cur:
            return ROOT
        cur = up


def compare_quest(quest_dir, root=None, km=None, ignore=None):
    """比一关。返回 `{"ok": bool, "problems": [...], "notes": [...], "unverified": [...]}`。"""
    res = {"problems": [], "notes": [], "unverified": []}
    root = root or default_root(quest_dir)
    legacy_path = os.path.join(quest_dir, "plan.json")
    dsl_path = os.path.join(quest_dir, "battle.dsl.json")
    if not os.path.exists(legacy_path):
        _add(res, "notes", "没有 plan.json（不是迁移对象）")
        return _done(res)
    if not os.path.exists(dsl_path):
        _add(res, "notes", "没有 battle.dsl.json（还没迁）")
        return _done(res)
    legacy = A.load_plan(legacy_path)
    d = D.load(dsl_path)
    # 模板根必须是工程根：`templates.template_dirs()` 会去找 `<root>/skills/`
    # 和各关的 `skills/`；`dsl.compile_to_ir` 自己也默认用 ROOT。
    ir = D.compile_to_ir(d, root)
    if legacy.quest and ir.get("quest") and legacy.quest != ir.get("quest"):
        _add(res, "problems", "quest 名不一致：legacy %r / DSL %r"
             % (legacy.quest, ir.get("quest")))
    compare_loop(legacy.loop, ir.get("loop"), res)
    lb = blocks(legacy.atoms, LEGACY_SKILL_OPS)
    db = blocks(ir["atoms"], DSL_SKILL_OPS)
    compare_blocks(lb, db, res)
    if not res["problems"]:
        compare_tier2(quest_dir, legacy.raw, lb, db, res, root=root,
                      km=km, ignore=ignore)
    return _done(res)


def _done(res):
    res["ok"] = not res["problems"]
    return res


# ---------------------------------------------------------------- CLI

def report(quest_dir, res):
    tag = "等价" if res["ok"] else "**不一致**"
    print("== %s：%s" % (quest_dir, tag))
    for p in res["problems"]:
        print("   ✗ %s" % p)
    for n in res["unverified"]:
        print("   ? %s" % n)
    for n in res["notes"]:
        print("   · %s" % n)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 6
    dirs = []
    for a in argv:
        hit = sorted(glob.glob(a))
        dirs.extend(hit or [a])
    bad = 0
    for q in dirs:
        if not os.path.isdir(q):
            print("不是目录：%s" % q)
            return 6
        res = compare_quest(q)
        report(q, res)
        if not res["ok"]:
            bad += 1
    print("合计 %d 关，%d 关不一致" % (len(dirs), bad))
    return 2 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

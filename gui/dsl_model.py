# -*- coding: utf-8 -*-
"""DSL 计划的数据层（**不依赖 Qt**，可无头单测）。

为什么单独一层：`gui/app2.py` 原来只认 `plan.json`（`sequence` 的 record/cards 两步），
DSL 重构之后 `battle.dsl.json` 成了**唯一入口**（`plan.ir.json` 是生成物）。GUI 要能
读它、改它、校验它、编译它、跑它，但把这些逻辑塞进 Qt 控件里就没法测了——所以
模型层单独一个文件，`app2.py` 只负责把控件事件翻译成这里的函数调用。

## 谁是真源

`battle.dsl.json` 是唯一真源；`plan.ir.json` 是 `dsl.compile_to_ir()` 的产物，**永远
由本模块重写**，不做手改（`tests/test_dsl.py` 有「生成物与 DSL 同步」的守卫）。
`plan.json` 是迁移前的旧格式原件，本模块只在 `legacy_plan()` 里读它。

## 单档 vs 多档（S3-4b 的有序兜底链）

DSL 源里两种写法二选一：
- `missing: "any"`            —— 单档，编译成 IR 的**字符串**（保旧 IR 逐字节不变）
- `on_shortfall: ["any_red", "any"]` —— 多档，编译成 IR 的**数组**（有序兜底链）

本模块对外统一成「链」（list）：`slot_chain()` 读、`set_slot_chain()` 写，写的时候
单档落 `missing`、多档落 `on_shortfall`——这样人读 JSON 时最常见的单档最顺眼。
"""
import copy
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import actions as A            # noqa: E402
import dsl as D                # noqa: E402
import templates as TPL        # noqa: E402

DSL_NAME = "battle.dsl.json"
IR_NAME = "plan.ir.json"
LEGACY_NAME = "plan.json"

#: JSON 落盘缩进。**必须与 `runner/dsl.py` / `runner/actions.py` 的 `indent=1`
#: 一致**——仓库里所有 DSL 与 `plan.ir.json` 都是 1 空格缩进；GUI 用 2 的话，
#: 用户点一次「保存」或「编译 IR」，整份文件就因为缩进全变而重写一遍，
#: git diff 变成几百行纯格式噪声，「IR 是否过期」这种真改动反而被淹没。
INDENT = 1

#: 新建回合时的安全缺省：`any` 兜底（缺卡也凑满 3 张，不会停在选卡界面）。
#: 与 `gui/app2.py::DEFAULT_PICK` 同口径，但 DSL 侧没有"必填 token"的角色，
#: 所以这里只用最简单的 role/missing。
DEFAULT_SLOT = {"role": "any", "missing": "any"}
DEFAULT_LOOP = {"count": 1, "interval_s": 12, "apple": "gold"}
DEFAULT_CARDS = {"attack": True,
                 "slots": [{"role": "np", "missing": "any"},
                           {"role": "any", "missing": "any"},
                           {"role": "any", "missing": "any"}]}

#: 回合里那五个"语义动作"字段（顺序就是编译顺序，见 dsl.compile_to_ir 的 docstring）
ACTION_KEYS = ("cancel", "wait", "swap", "skills", "select_enemy", "reread")
#: 本 GUI 直接支持的语义动作（`skills` 与 `cards` 走专门的编辑器）
SEMANTIC_KEYS = ("cancel", "wait", "swap", "select_enemy", "reread")


def dsl_path(quest_dir):
    return os.path.join(quest_dir, DSL_NAME)


def ir_path(quest_dir):
    return os.path.join(quest_dir, IR_NAME)


def legacy_path(quest_dir):
    return os.path.join(quest_dir, LEGACY_NAME)


def has_dsl(quest_dir):
    return bool(quest_dir) and os.path.exists(dsl_path(quest_dir))


def has_legacy(quest_dir):
    return bool(quest_dir) and os.path.exists(legacy_path(quest_dir))


# ---------------------------------------------------------------- 读 / 写
def load(quest_dir):
    """读 `battle.dsl.json`。文件不存在返回 None；格式问题抛 `dsl.DslError`。

    用 `dsl.load()` 而不是自己 `json.load`：错误码（`dsl_unreadable` /
    `dsl_bad_json` / `dsl_bad_root`）与命令行工具保持同一套，GUI 只要把
    `e.code` / `str(e)` 打到日志里就和 `runner/dsl.py` 的输出对得上。
    """
    p = dsl_path(quest_dir)
    if not os.path.exists(p):
        return None
    d = D.load(p)
    d["_path"] = p
    return d


def save(quest_dir, d, path=None):
    """原子写回 DSL（先写 `.tmp` 再 `os.replace`，写坏不毁原件）。

    `_` 开头的键（本模块塞的 `_path` 等运行时信息）不落盘——DSL 的结构校验
    `_check_keys` 只认那几个顶层键，多一个下划线键会被判非法。
    """
    p = path or dsl_path(quest_dir)
    out = {k: v for k, v in d.items() if not str(k).startswith("_")}
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=INDENT)
        f.write("\n")
    os.replace(tmp, p)
    d["_path"] = p
    return p


def legacy_plan(quest_dir):
    """读旧格式 `plan.json`（只在没有 DSL 的关卡上用于显示/运行）。"""
    p = legacy_path(quest_dir)
    if not os.path.exists(p):
        return None
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


# ---------------------------------------------------------------- 新建 / 骨架
def skeleton(quest, record_store="record_store", turns=1):
    """新建一份最小可编译的 DSL（1 个回合、3 槽 any 兜底、无技能）。"""
    return {
        "dsl_version": D.DSL_VERSION,
        "quest": quest,
        "record_store": record_store,
        "loop": dict(DEFAULT_LOOP),
        "turns": [new_turn(i + 1) for i in range(max(1, int(turns)))],
        "note": "由 GUI 新建；技能用 skills/ 下的模板名，出卡槽的 missing 是"
                "缺卡兜底（单档），多档有序链写 on_shortfall。",
    }


def new_turn(turn):
    """新建一个回合：无技能、3 槽 any 兜底、需要先点攻击。"""
    return {"turn": int(turn),
            "skills": [],
            "cards": copy.deepcopy(DEFAULT_CARDS)}


def new_slot(role="any", missing="any"):
    return {"role": role, "missing": missing}


# ---------------------------------------------------------------- 校验 / 编译
def validate(d, root=None):
    """结构校验。合法返回 `[]`；非法返回 `[可读消息]`（**不抛**）。

    GUI 的「校验」按钮要一次把所有问题列出来，而不是第一个错就抛——所以这里
    把 `DslError` 收成一条消息。注意 `dsl.validate()` 本身是"遇错即抛"的
    （命令行工具只需要一个错），一次只能报一条；这够用，因为改完再点一次即可。
    """
    root = root or ROOT
    try:
        D.validate(d, root)
        return []
    except A.PlanError as e:
        return ["[%s] %s" % (getattr(e, "code", None) or "dsl_invalid",
                             str(e))]


def compile_ir(d, root=None):
    """编译成 IR dict（结构与 `plan.ir.json` 一致）。非法抛 `A.PlanError`。"""
    return D.compile_to_ir(d, root or ROOT)


def write_ir(quest_dir, d=None, root=None):
    """编译并写回 `plan.ir.json`。返回 `(ir_dict, path)`；非法抛 `A.PlanError`。

    写之前先 `validate`，失败就**不写**——宁可让磁盘上留着上一次能跑的产物，
    也不要留一份编译不过的 IR 让人以为已经更新了。
    """
    root = root or ROOT
    d = d if d is not None else load(quest_dir)
    if d is None:
        raise A.PlanError("没有 %s，无从编译" % DSL_NAME)
    D.validate(d, root)
    ir = D.compile_to_ir(d, root)
    p = ir_path(quest_dir)
    out = {k: v for k, v in ir.items() if not str(k).startswith("_")}
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=INDENT)
        f.write("\n")
    os.replace(tmp, p)
    return ir, p


def load_for_run(quest_dir, root=None):
    """给执行器用的计划 dict：**有 DSL 就用编译产物**，否则回落旧 `plan.json`。

    返回 `(plan_dict, source)`，`source` ∈ `"dsl"` / `"legacy"` / `None`。
    `plan_dict` 里带 `_path`，执行器据此把 IR 解析错误指回具体文件。
    """
    if has_dsl(quest_dir):
        d = load(quest_dir)
        ir = compile_ir(d, root)
        ir["_path"] = d.get("_path")
        return ir, "dsl"
    lp = legacy_plan(quest_dir)
    if lp is not None:
        lp["_path"] = legacy_path(quest_dir)
        return lp, "legacy"
    return None, None


# ---------------------------------------------------------------- 模板名
def template_names(quest_dir, root=None):
    """本关可用的技能模板名（**全局 `skills/` + 本关 `skills/`**）。

    与 `templates.template_dirs()` 的查找顺序一致：全局优先，本关补充。
    只返回名字，不加载内容——GUI 的下拉框只需要名字。
    """
    root = root or ROOT
    names = []
    for d in (os.path.join(root, "skills"),
              os.path.join(quest_dir or "", "skills")):
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json"):
                continue
            n = fn[:-5]
            if n not in names:
                names.append(n)
    return names


def template_atoms(name, quest_dir=None, root=None):
    """读一个模板的原子列表（本关优先，再全局）。读不到返回 None。"""
    root = root or ROOT
    for d in (os.path.join(quest_dir or "", "skills"),
              os.path.join(root, "skills")):
        p = os.path.join(d, name + ".json")
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8-sig") as f:
                    return json.load(f).get("atoms") or []
            except (OSError, ValueError):
                return None
    return None


# ---------------------------------------------------------------- 兜底链
def slot_chain(slot):
    """槽 → 有序兜底链（list）。`missing` 与 `on_shortfall` 二选一，都没有 → []。"""
    if not isinstance(slot, dict):
        return []
    one = slot.get("missing")
    if one is not None:
        return [one]
    chain = slot.get("on_shortfall")
    if isinstance(chain, list):
        return list(chain)
    if isinstance(chain, str):      # 手写 JSON 时可能漏了方括号
        return [chain]
    return []


def set_slot_chain(slot, chain):
    """把链写回槽：单档落 `missing`（字符串），多档落 `on_shortfall`（数组）。

    两个键**互斥**（同时存在 `dsl._shortfall_chain` 会报错），所以先都删掉。

    **单档时保留原写法**（2026-11-13 夜发现）：`missing: "any"` 与
    `on_shortfall: ["any"]` 编译出来的 IR 完全一样，但已入库的 9 关里两种写法
    都有。如果一律归成 `missing`，用户"打开关卡 → 什么都不改 → 保存"就会看到
    一份莫名其妙的 diff。所以这里记住槽位原来用哪种写法，单档时照着写回去。
    """
    prefer_array = "on_shortfall" in slot
    slot.pop("missing", None)
    slot.pop("on_shortfall", None)
    chain = [c for c in (chain or []) if c]
    if not chain:
        return slot
    if len(chain) == 1 and not prefer_array:
        slot["missing"] = chain[0]
    else:
        slot["on_shortfall"] = list(chain)
    return slot


def parse_chain(text):
    """把用户输入的 `any_red, any, skip` 解析成链（容忍中英文逗号/顿号/空格）。

    非法档位**原样保留**（不静默丢弃）——让 `validate()` 去报错，比悄悄改成
    `any` 安全：用户会看到"这个档位不存在"，而不是以为改动生效了。
    """
    out = []
    for part in (text or "").replace("，", ",").replace("、", ",").split(","):
        for tok in part.split():
            tok = tok.strip()
            if tok:
                out.append(tok)
    return out


def chain_text(chain):
    return ", ".join(chain or [])


# ---------------------------------------------------------------- 描述（给树/日志用）
def describe_slot(slot):
    """一个槽的人读描述，如 `np(np3) ← any` / `color red ← any_red,any,skip`。"""
    if not isinstance(slot, dict):
        return "?"
    role = slot.get("role") or "?"
    bits = [role]
    if slot.get("np"):
        bits.append("(%s)" % slot["np"])
    if slot.get("token"):
        bits.append("(%s)" % slot["token"])
    if slot.get("color"):
        bits.append(" %s" % slot["color"])
    head = "".join(bits)
    chain = slot_chain(slot)
    if len(chain) > 1:
        return "%s ← %s" % (head, " → ".join(chain))
    return head


def describe_turn(turn):
    """一个回合的人读描述（树的详情列）。"""
    if not isinstance(turn, dict):
        return "?"
    parts = []
    if turn.get("cancel"):
        parts.append("取消弹窗")
    if turn.get("wait"):
        w = turn["wait"]
        if isinstance(w, dict):
            parts.append("等 %s" % "/".join(w.get("phases") or []))
        else:
            parts.append("等 %s" % w)
    if turn.get("swap"):
        s = turn["swap"]
        if isinstance(s, dict):
            parts.append("换人 %s→%s" % (s.get("from"), s.get("to")))
        else:
            parts.append("换人")
    skills = turn.get("skills") or []
    if skills:
        parts.append("技能 " + ", ".join(str(s) for s in skills))
    if turn.get("select_enemy"):
        parts.append("选敌 %s" % turn["select_enemy"])
    if turn.get("reread"):
        parts.append("重读手牌")
    cards = turn.get("cards") or {}
    slots = cards.get("slots") or []
    if slots:
        parts.append("出卡 " + " | ".join(describe_slot(s) for s in slots))
    if cards.get("attack"):
        parts.append("先点攻击")
    return "  ".join(parts) if parts else "（空回合）"


def stats(d):
    """统计：回合数 / 技能引用数 / 槽数 / 多档链数（给状态栏一句话摘要）。"""
    turns = (d or {}).get("turns") or []
    n_slot = n_chain = 0
    for t in turns:
        for s in ((t or {}).get("cards") or {}).get("slots") or []:
            n_slot += 1
            if len(slot_chain(s)) > 1:
                n_chain += 1
    return {"turns": len(turns),
            "skills": sum(len((t or {}).get("skills") or []) for t in turns),
            "slots": n_slot,
            "chains": n_chain}


def summary_line(d):
    st = stats(d)
    return ("%d 回合 / %d 个技能引用 / %d 个出卡槽（其中 %d 个用多档兜底链）"
            % (st["turns"], st["skills"], st["slots"], st["chains"]))

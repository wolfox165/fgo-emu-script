# -*- coding: utf-8 -*-
"""**声明式 DSL（S3-4a）**：人写的关卡语法 → 现有 IR 原子（`runner/actions.py` v1）。

## 这一层是干什么的

今天写一关要直接写 IR：

```json
{"op": "include", "template": "t1_luoxi_skill1"},
{"op": "pick", "turn": 1, "attack": true,
 "slots": [{"role": "np", "missing": "any"}, ...]}
```

S3-4 要的是**按"回合"写**，而不是按"原子"写：

```json
{"dsl_version": 1, "quest": "大空洞", "record_store": "record_store",
 "loop": {"count": 1, "interval_s": 12, "apple": "gold"},
 "turns": [
   {"turn": 1, "skills": ["t1_luoxi_skill1"], "cards": {"slots": [...]}},
   {"turn": 2, "skills": ["t2_oberon_burst_chain"], "cards": {"slots": [...]}}
 ]}
```

编译器只做"翻译"，**不碰执行层**：产物就是 IR，`plan_runner` 照旧跑。
所以 S3-4a 的正确性可以用**离线等价性测试**证明（编译产物 == 现有 plan.ir.json），
不需要真机、不花 AP。

## 边界（故意不做的事）

- **不引入 `wave` 层**：今天 9 份计划里没有 wave 的任何数据结构（wave 隐含在录像段里）。
  先只做 `turn`；等真有"按面写"的需求再加，不要凭空发明一层。
- **`on_shortfall` 支持多档**（S3-4b，2026-11-11 起）：单档 `["any"]` 编译成字符串
  （等价于旧的 `pick.slots[].missing`，既有 IR 逐字节不变）；多档
  `["any_red", "any", "skip"]` 编译成数组 = **有序兜底链**，由
  `gui/strategy.py::resolve` 逐档尝试、第一个点得到的胜出，链尾的 `skip`/`stop`
  决定全试完之后的处置（没有终态标记 → `stop`，fail-closed）。

## 用法

```bash
py -3.10 -X utf8 runner/dsl.py quests/大空洞/battle.dsl.json          # 编译 + 打印
py -3.10 -X utf8 runner/dsl.py quests/大空洞/battle.dsl.json --ir      # 只看原子
py -3.10 -X utf8 runner/dsl.py x.dsl.json --write quests/大空洞/plan.ir.json
```

退出码：0 = 编译通过；2 = DSL 本身有问题（看 code）；6 = 参数/文件问题。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import actions as A            # noqa: E402  （复用 IR 的 code 体系与校验）
import templates as TPL        # noqa: E402  （模板名合法性）

DSL_VERSION = 1

#: `cards.slots[].role` 允许值（与 strategy.VALID_ROLE 对齐；这里只做编译期白名单）
VALID_ROLES = ("np", "color", "badge", "any", "no_badge")
#: `on_shortfall` 单档允许值（= 今天 strategy.VALID_MISSING）
VALID_MISSING = ("stop", "skip", "any", "any_red", "any_blue", "any_green",
                 "any_np")
#: `turn.wait` 允许的画面相位（= `phase_detect.detect()` 的返回值，去掉兜底的 "other"）
VALID_PHASES = ("bond_up", "card_select", "command", "defeat", "overlay",
                "popup", "ready", "result", "target_select", "used")
#: 回合级字段（2026-11-11 新增后五个：语义层）
TURN_KEYS = ("turn", "skills", "cards", "actions", "note",
             "cancel", "wait", "swap", "select_enemy", "reread")

#: 逃生口允许的 op——判据是**"DSL 语义层还没有写法"**，不是"执行器没实现"。
#: 2026-11-08 拍板：逃生口的用途是"先占位"，不是"顺手写个原子"的便门。
#:
#: ⚠️ 两类要分清（2026-11-11 核对代码后修正）：
#:   · `select_enemy` / `wait_phase` —— **执行器已经实现**（`plan_runner.play_select_enemy`
#:     / `play_wait_phase` 且已接入分发），缺的是 DSL 写法；
#:   · `order_change` / `cancel` / `reread_hand` —— 执行器也还没接（`runnable=False`）。
#: 两者在"语义层没有位置可写"这一点上是一样的，所以都在这里；等它们各自有了字段，
#: 就从这张表里删掉，逃生口随之收窄（最终应当**一个都不剩**）。
#: 2026-11-11：五个动作全部有了语义层字段，**逃生口因此为空表**。
#: 保留 `actions` 这个键是给将来"新的、还没语义化的原子"用的；空表期间写什么都报
#: `dsl_escape_hatch_closed`，并指出该用哪个字段。
ESCAPE_HATCH_OPS = ()


def _is_escape_hatch_op(op):
    return op in ESCAPE_HATCH_OPS


#: 报错时告诉人该改用什么字段（2026-11-11：五个动作全部语义化）
ESCAPE_HATCH_HINTS = {
    "select_enemy": "select_enemy: 1–3",
    "wait_phase": "wait: \"command\"（或相位名数组）",
    "order_change": "swap: {from, to}",
    "cancel": "cancel: true",
    "reread_hand": "reread: true",
}


class DslError(A.PlanError):        # 复用 PlanError（带 code）
    """DSL 编译错误。`code` 与动作层失败码同一套命名。"""


def _err(code, msg):
    raise DslError(msg, code=code)


# ---------------------------------------------------------------- 读 + 校验
def load(path):
    """读 DSL 文件 → dict（结构非法直接抛 DslError）。"""
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
    except OSError as e:
        _err("dsl_unreadable", "读不到 DSL：%s（%s）" % (path, e))
    except ValueError as e:
        _err("dsl_bad_json", "DSL 不是合法 JSON：%s（%s）" % (path, e))
    if not isinstance(d, dict):
        _err("dsl_bad_root", "DSL 根必须是对象")
    return d


def _check_keys(d, allowed, path, code="dsl_unknown_field"):
    extra = [k for k in d if k not in allowed and not k.startswith("_")]
    if extra:
        _err(code, "%s 里有不认识的键：%r（允许：%s）"
             % (path, extra, ", ".join(sorted(allowed))))


def validate(d, template_dir=None):
    """结构校验（不编译）。合法返回 None，非法抛 DslError。"""
    template_dir = template_dir or ROOT
    _check_keys(d, ("dsl_version", "quest", "record_store", "loop", "turns",
                    "note"), "dsl")
    ver = d.get("dsl_version")
    if not A._is_int(ver) or int(ver) != DSL_VERSION:
        _err("dsl_bad_version",
             "dsl_version 必须是 %d（拿到 %r）——版本不对宁可拒绝，不要猜"
             % (DSL_VERSION, ver))
    if not isinstance(d.get("quest"), str) or not d.get("quest", "").strip():
        _err("dsl_bad_quest", "quest 必须是非空字符串")
    turns = d.get("turns")
    if not isinstance(turns, list) or not turns:
        _err("dsl_empty", "turns 必须是非空数组（空计划跑不出东西）")
    loop = d.get("loop")
    if loop is not None:
        if not isinstance(loop, dict):
            _err("dsl_bad_loop", "loop 必须是对象")
        _check_keys(loop, ("count", "interval_s", "apple"), "loop")
        for k in ("count", "interval_s"):
            if k in loop and not A._is_int(loop[k]):
                _err("dsl_bad_loop", "loop.%s 必须是整数" % k)
        apple = loop.get("apple")
        if apple is not None and apple not in ("gold", "silver", "bronze",
                                               "copper", "none"):
            _err("dsl_bad_loop", "loop.apple 只能是 gold/silver/bronze/copper/none")
    seen_turns = set()
    for i, t in enumerate(turns):
        path = "turns[%d]" % i
        if not isinstance(t, dict):
            _err("dsl_bad_turn", "%s 必须是对象" % path)
        _check_keys(t, TURN_KEYS, path)
        turn = t.get("turn")
        if turn is not None:
            if not A._is_int(turn) or int(turn) < 1:
                _err("dsl_bad_turn", "%s.turn 必须是 >=1 的整数" % path)
            if int(turn) in seen_turns:
                _err("dsl_bad_turn", "%s.turn=%d 重复（同一回合写了两遍）"
                     % (path, int(turn)))
            seen_turns.add(int(turn))
        skills = t.get("skills")
        if skills is not None:
            if not isinstance(skills, list):
                _err("dsl_bad_skills", "%s.skills 必须是数组" % path)
            for j, name in enumerate(skills):
                if not isinstance(name, str):
                    _err("dsl_bad_skills",
                         "%s.skills[%d] 只能是模板名（拿到 %r）。\n"
                         "  2026-11-08 拍板：skills **不收敛内联原子**——"
                         "能写动作的地方只有 actions，且只限尚未实现的那几个。"
                         % (path, j, type(name).__name__))
                if TPL.find_template(name, template_dir) is None:
                    _err("dsl_unknown_skill",
                         "%s.skills[%d] 引用了不存在的模板 %r"
                         "（skills/ 下没有）" % (path, j, name))
        cards = t.get("cards")
        if cards is not None:
            _validate_cards(cards, "%s.cards" % path)
        acts = t.get("actions")
        if acts is not None:
            if not isinstance(acts, list):
                _err("dsl_bad_actions", "%s.actions 必须是数组" % path)
            for j, a in enumerate(acts):
                ap = "%s.actions[%d]" % (path, j)
                if not isinstance(a, dict):
                    _err("dsl_bad_actions", "%s 必须是对象" % ap)
                errs = A.validate_atom(a, ap)
                if errs:
                    _err("dsl_bad_actions", "；".join(errs))
                op = a.get("op")
                if not _is_escape_hatch_op(op):
                    hint = ESCAPE_HATCH_HINTS.get(op)
                    _err("dsl_escape_hatch_closed",
                         "%s op=%s 已经有语义层写法了，不许走逃生口%s"
                         % (ap, op,
                            ("；请改用 turn.%s" % hint) if hint else ""))
                note = a.get("note")
                if not isinstance(note, str) or not note.strip():
                    _err("dsl_escape_hatch_no_note",
                         "%s op=%s 是在借还没实现的能力，必须写 note 说明"
                         "为什么语义层表达不了（短短一句也行，但要有）" % (ap, op))
        _validate_turn_verbs(t, path)
        if (skills is None and cards is None and acts is None
                and not _has_verb(t)):
            _err("dsl_bad_turn",
                 "%s 是空回合：至少要写 skills / cards / actions，"
                 "或 cancel / wait / swap / select_enemy / reread 之一" % path)


def _has_verb(t):
    """回合里有没有"至少一件要做的事"（含 2026-11-11 新增的五个语义动作）。"""
    if t.get("cancel") or t.get("reread"):
        return True
    for k in ("wait", "swap", "select_enemy"):
        if t.get(k) is not None:
            return True
    return False


def _wait_phases(value):
    """`turn.wait` → 相位名元组（允许写一个字符串或字符串数组）。"""
    if isinstance(value, str):
        return (value,)
    return tuple(value)


def _validate_turn_verbs(t, path):
    """校验回合级语义动作（cancel / wait / swap / select_enemy / reread）。"""
    cancel = t.get("cancel")
    if cancel is not None and not isinstance(cancel, bool):
        _err("dsl_bad_turn", "%s.cancel 必须是 true/false（拿到 %r）"
             % (path, cancel))
    reread = t.get("reread")
    if reread is not None and not isinstance(reread, bool):
        _err("dsl_bad_turn", "%s.reread 必须是 true/false（拿到 %r）"
             % (path, reread))
    wait = t.get("wait")
    if wait is not None:
        if isinstance(wait, str):
            if not wait.strip():
                _err("dsl_bad_turn", "%s.wait 不能是空字符串" % path)
        elif isinstance(wait, (list, tuple)):
            if not wait:
                _err("dsl_bad_turn", "%s.wait 是空数组（写它干什么）" % path)
            for i, ph in enumerate(wait):
                if not isinstance(ph, str) or not ph.strip():
                    _err("dsl_bad_turn", "%s.wait[%d] 必须是非空字符串" % (path, i))
        else:
            _err("dsl_bad_turn",
                 "%s.wait 只能是相位名字符串或字符串数组（拿到 %r）"
                 % (path, type(wait).__name__))
        for ph in _wait_phases(wait):
            if ph not in VALID_PHASES:
                _err("dsl_bad_turn",
                     "%s.wait=%r 不是合法相位（允许：%s）"
                     % (path, ph, ", ".join(VALID_PHASES)))
    swap = t.get("swap")
    if swap is not None:
        if not isinstance(swap, dict):
            _err("dsl_bad_turn", "%s.swap 必须是对象 {from, to}" % path)
        _check_keys(swap, ("from", "to"), "%s.swap" % path)
        for k in ("from", "to"):
            v = swap.get(k)
            if not A._is_int(v) or not 1 <= int(v) <= 6:
                _err("dsl_bad_turn",
                     "%s.swap.%s 必须是 1–6 的整数（1–3 前排，4–6 后排；拿到 %r）"
                     % (path, k, v))
        if int(swap["from"]) == int(swap["to"]):
            _err("dsl_bad_turn", "%s.swap 的 from 与 to 不能相同（%d）"
                 % (path, int(swap["from"])))
    se = t.get("select_enemy")
    if se is not None:
        if not A._is_int(se) or not 1 <= int(se) <= 3:
            _err("dsl_bad_turn",
                 "%s.select_enemy 必须是 1–3 的整数（敌人从左到右；拿到 %r）"
                 % (path, se))


def _validate_cards(cards, path):
    if not isinstance(cards, dict):
        _err("dsl_bad_cards", "%s 必须是对象" % path)
    _check_keys(cards, ("slots", "attack", "needs_attack", "turn", "note"), path)
    slots = cards.get("slots")
    if not isinstance(slots, list) or not slots:
        _err("dsl_bad_cards", "%s.slots 必须是非空数组" % path)
    if len(slots) > 3:
        _err("dsl_bad_cards",
             "%s.slots 最多 3 个（IR 的 pick 只允许 1–3 槽；手牌 5 张但一回合只点 3 张）"
             % path)
    for i, s in enumerate(slots):
        sp = "%s.slots[%d]" % (path, i)
        if not isinstance(s, dict):
            _err("dsl_bad_cards", "%s 必须是对象" % sp)
        _check_keys(s, ("role", "missing", "on_shortfall", "color", "token",
                        "id", "np"), sp)
        role = s.get("role")
        if role not in VALID_ROLES:
            _err("dsl_bad_cards", "%s.role=%r 不合法（允许 %s）"
                 % (sp, role, "/".join(VALID_ROLES)))
        _shortfall_chain(s, sp)      # 只校验；编译时再取一次


def _shortfall_chain(slot, path):
    """把 `missing` 与 `on_shortfall` 归一成一条链。

    单档 → 只含一个元素的链，编译时落成**字符串**（保旧 IR 逐字节不变）；
    多档 → 有序兜底链，编译时落成**数组**（`strategy.resolve` 逐档尝试）。
    两者都写 = 报错（`on_shortfall` 是 `missing` 的上位写法）。
    """
    one = slot.get("missing")
    chain = slot.get("on_shortfall")
    if one is not None and chain is not None:
        _err("dsl_bad_cards",
             "%s 同时写了 missing 与 on_shortfall（二选一；on_shortfall 是它们的上位）"
             % path)
    if one is not None:
        if one not in VALID_MISSING:
            _err("dsl_bad_cards", "%s.missing=%r 不合法（允许 %s）"
                 % (path, one, "/".join(VALID_MISSING)))
        return [one]
    if chain is None:
        return []
    if not isinstance(chain, list):
        _err("dsl_bad_cards", "%s.on_shortfall 必须是数组" % path)
    if not chain:
        _err("dsl_bad_cards", "%s.on_shortfall 是空数组（写它干什么）" % path)
    out = []
    for i, tier in enumerate(chain):
        if tier not in VALID_MISSING:
            _err("dsl_bad_cards",
                 "%s.on_shortfall[%d]=%r 不合法（允许 %s）"
                 % (path, i, tier, "/".join(VALID_MISSING)))
        out.append(str(tier))
    return out


# ---------------------------------------------------------------- 编译
def compile_to_ir(d, template_dir=None):
    """DSL dict → IR plan dict（结构与 `plan.ir.json` 完全一致）。

    **一个回合内的展开顺序是固定的**（2026-11-11 定，照着读就像照着打）：

    1. `cancel`  关掉当前弹窗/退出选卡
    2. `wait`    等到指定画面
    3. `swap`    换人
    4. `skills`  放技能（按数组顺序）
    5. `select_enemy`  指定本回合攻击目标
    6. `reread`  重读手牌
    7. `cards`   出卡

    这个顺序是**语义约定**，不是实现细节：DSL 里不提供"把这五个插到别处"的写法
    （要插到别处就拆成独立回合）。它们的执行器侧行为照旧——`select_enemy` 已有真机验证，
    其余四个仍按 `actions.OPS` 的 `runnable` 决定能不能跑。
    """
    template_dir = template_dir or ROOT
    validate(d, template_dir)
    atoms = []
    for t in d["turns"]:
        if t.get("cancel"):
            atoms.append({"op": "cancel"})
        if t.get("wait") is not None:
            atoms.append({"op": "wait_phase",
                          "phases": list(_wait_phases(t["wait"]))})
        swap = t.get("swap")
        if swap is not None:
            atoms.append({"op": "order_change",
                          "from": int(swap["from"]), "to": int(swap["to"])})
        for name in (t.get("skills") or []):
            # validate 已保证是字符串模板名（内联原子 2026-11-08 拍板移除）
            atoms.append({"op": "include", "template": name})
        for a in (t.get("actions") or []):
            atoms.append(dict(a))
        if t.get("select_enemy") is not None:
            atoms.append({"op": "select_enemy", "index": int(t["select_enemy"])})
        if t.get("reread"):
            atoms.append({"op": "reread_hand"})
        cards = t.get("cards")
        if cards:
            atoms.append(_compile_cards(cards, t.get("turn")))
    plan = {"schema_version": A.SCHEMA_VERSION,
            "quest": d["quest"],
            "atoms": atoms}
    if d.get("record_store"):
        plan["record_store"] = d["record_store"]
    if d.get("loop"):
        plan["loop"] = dict(d["loop"])
    if d.get("note"):
        plan["note"] = d["note"]
    # 顺带用 IR 自己的校验再跑一遍（防止编译器自己写出非法原子）
    try:
        A.plan_from_dict(plan, "<dsl>")
    except A.PlanError as e:
        _err("dsl_compile_invalid",
             "编译产物没通过 IR 校验：[%s] %s" % (getattr(e, "code", "?"), e))
    return plan


def _compile_cards(cards, turn):
    atom = {"op": "pick", "slots": []}
    if turn is not None:
        atom["turn"] = int(turn)
    if cards.get("turn") is not None:      # cards 里显式 turn 覆盖外层
        atom["turn"] = int(cards["turn"])
    for key in ("attack", "needs_attack"):
        if key in cards:
            atom[key] = bool(cards[key])
    for s in cards["slots"]:
        out = {"role": s["role"]}
        chain = _shortfall_chain(s, "cards.slots")
        if len(chain) == 1:
            out["missing"] = chain[0]        # 单档 → 字符串（与旧 IR 完全一致）
        elif chain:
            out["missing"] = list(chain)     # 多档 → 有序兜底链（S3-4b）
        for k in ("color", "token", "id", "np"):
            if k in s:
                out[k] = s[k]
        atom["slots"].append(out)
    return atom


# ---------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description="S3-4a 声明式 DSL → IR 编译器")
    ap.add_argument("path", help="battle.dsl.json")
    ap.add_argument("--ir", action="store_true", help="只打印原子")
    ap.add_argument("--write", default=None, metavar="OUT",
                    help="把编译结果写到 OUT（覆盖前会先打印目标）")
    args = ap.parse_args(argv)

    p = args.path if os.path.isabs(args.path) else os.path.join(ROOT, args.path)
    if not os.path.exists(p):
        print("文件不存在：%s" % p)
        return 6
    try:
        d = load(p)
        plan = compile_to_ir(d)
    except A.PlanError as e:
        print("DSL 编译失败 [%s]：%s" % (getattr(e, "code", "?"), e))
        return 2

    atoms = plan["atoms"]
    if args.ir:
        for i, a in enumerate(atoms, 1):
            print("%2d %s" % (i, json.dumps(a, ensure_ascii=False)))
        return 0
    print("✓ %s → %d 个原子（schema v%d）" % (os.path.basename(p), len(atoms),
                                              plan["schema_version"]))
    for i, a in enumerate(atoms, 1):
        extra = ""
        if a["op"] == "include":
            extra = " template=%s" % a["template"]
        elif a["op"] == "pick":
            extra = " turn=%s slots=%d" % (a.get("turn"),
                                           len(a.get("slots") or []))
        print("  %2d %-20s%s" % (i, a["op"], extra))
    if args.write:
        out = args.write if os.path.isabs(args.write) else os.path.join(ROOT,
                                                                        args.write)
        print("→ 写入 %s" % out)
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(plan, f, ensure_ascii=False, indent=1)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())

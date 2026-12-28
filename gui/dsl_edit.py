# -*- coding: utf-8 -*-
"""DSL **编辑层**的纯逻辑（不依赖 Qt，可无头单测）。

## 为什么又拆一层

`gui/dsl_model.py` 管"读/写/校验/编译"这些**文件级**的事；`gui/app2.py` 是控件。
控件接线（HANDOFF_20261114 §3.4 的六步）真正难测的不是控件，而是中间那堆
"把一次点击翻译成对 dict 的哪几处改动"——比如上移一个回合要不要重排 `turn`、
改兜底链要不要保留原写法、`loop.apple` 的 `off`/`none` 怎么对。

这些逻辑放进 Qt 槽函数就只能靠人点，放进这里就能被 `tests/test_dsl_edit.py`
钉住。`app2.py` 只剩"把信号接到这里 + 把结果画出来"。

## 与 §3.4 六步的对应

| 步骤 | 这里的函数 |
|---|---|
| ①只读预览 | `tree_rows()` / `detail_text()` |
| ②校验 / 编译 IR | `save()`（先校验）/ `ir_sync_note()` |
| ③出卡槽编辑 | `chain_preview()` / `apply_chain_text()` / `role_columns()` |
| ④技能编辑 | `skill_text()` / `set_skills()` / `add_skill()` / `drop_skill()` |
| ⑤保存 | `save()` / `apply_loop()` |
| ⑥运行 | `run_plan()` |

## 一条硬规则：回合号必须 1..N 连续

`dsl.validate()` 拒绝 `turn < 1` 与重复回合号，但**不要求连续**。GUI 侧一律
重排成 1..N（`renumber_turns()`）——理由和 `app2._renumber_turns()` 一样：
`turn` 只是显示与告警用的编号，留空洞只会让日志里的"第 3 回合"对不上树里的
第 2 项。
"""
import copy
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import actions as A            # noqa: E402
import dsl as D                # noqa: E402
import dsl_model as DM         # noqa: E402

#: 与 `runner/dsl.py` 的白名单同源（不在 GUI 里另抄一份，抄了就会漂）
ROLES = D.VALID_ROLES
MISSING = D.VALID_MISSING
PHASES = D.VALID_PHASES

#: 角色 → 哪些列**参与查找**（矩阵与 `app2.PICK_ROLE_COLUMNS` 同源；见该处注释）。
#: `app2` 现在直接复用这份，避免两处各写一套。
ROLE_COLUMNS = {
    "np": {"token": False, "color": False, "np": True},
    "badge": {"token": True, "color": True, "np": False},
    "no_badge": {"token": False, "color": True, "np": False},
    "color": {"token": False, "color": True, "np": False},
    "any": {"token": False, "color": False, "np": False},
}

#: `loop.apple` 的两套词表：DSL 用 `none`，执行器/GUI 用 `off`（HANDOFF 坑表外的一条，
#: 接线时最容易漏——漏了就会在"不使用（人工）"档位上报 `dsl_bad_loop`）。
APPLE_GUI_TO_DSL = {"off": "none"}
APPLE_DSL_TO_GUI = {"none": "off"}


def role_columns(role):
    """角色 → {列名: 是否参与查找}。未知角色按"都不参与"处理（不误导用户）。"""
    return ROLE_COLUMNS.get(role, {"token": False, "color": False, "np": False})


# ---------------------------------------------------------------- apple 映射
def apple_to_dsl(key):
    """GUI 档位键 → DSL `loop.apple` 值（`off` → `none`，其余同名）。"""
    key = (key or "").strip()
    return APPLE_GUI_TO_DSL.get(key, key or "gold")


def apple_to_gui(value):
    """DSL `loop.apple` → GUI 档位键（`none` → `off`，其余同名）。"""
    value = (value or "").strip()
    return APPLE_DSL_TO_GUI.get(value, value or "gold")


# ---------------------------------------------------------------- 回合/槽访问
def turns(d):
    """DSL 的回合数组（缺失时返回空 list，**不造**）。"""
    return (d or {}).get("turns") or []


def turn_at(d, i):
    """第 i 个回合；越界返回 None。"""
    ts = turns(d)
    return ts[i] if 0 <= i < len(ts) else None


def cards_slots(turn):
    """回合的出卡槽数组（没有 cards 时返回空 list）。"""
    return ((turn or {}).get("cards") or {}).get("slots") or []


def new_cards(n=3):
    """新建一份出卡配置：`n` 个 any 兜底槽 + 先点攻击。"""
    n = max(1, min(3, int(n)))
    return {"attack": True,
            "slots": [{"role": "np" if i == 0 else "any", "missing": "any"}
                      for i in range(n)]}


# ---------------------------------------------------------------- 回合增删改
def renumber_turns(d):
    """把回合号重排成 1..N。返回是否有改动（便于日志只说一次）。"""
    changed = False
    for i, t in enumerate(turns(d)):
        if not isinstance(t, dict):
            continue
        if t.get("turn") != i + 1:
            t["turn"] = i + 1
            changed = True
    return changed


def add_turn(d, at=None):
    """插入一个空回合（默认追加到末尾），并重排回合号。返回新回合 dict。"""
    ts = d.setdefault("turns", [])
    n = len(ts) + 1
    t = DM.new_turn(n)
    pos = len(ts) if at is None else max(0, min(len(ts), int(at)))
    ts.insert(pos, t)
    renumber_turns(d)
    return t


def delete_turn(d, i):
    """删掉第 i 个回合并重排回合号。越界返回 None（不抛）。"""
    ts = turns(d)
    if not (0 <= i < len(ts)):
        return None
    out = ts.pop(i)
    renumber_turns(d)
    return out


def move_turn(d, i, delta):
    """上移/下移一个回合（delta=-1/+1）。越界不动，返回是否真的换了位置。"""
    ts = turns(d)
    j = i + int(delta)
    if not (0 <= i < len(ts)) or not (0 <= j < len(ts)):
        return False
    ts[i], ts[j] = ts[j], ts[i]
    renumber_turns(d)
    return True


# ---------------------------------------------------------------- 回合语义动作
#: 回合级五个语义动作（顺序 = `dsl.compile_to_ir` 的展开顺序）。
#: 与 `dsl_model.SEMANTIC_KEYS` 同集合，但这里带上 `wait` 的归一化语义。
VERB_KEYS = ("cancel", "wait", "swap", "select_enemy", "reread")

#: `swap` 的槽位范围（`dsl.validate` 的判据：1–6，from≠to）
SWAP_RANGE = (1, 6)


def verbs_on(t):
    """回合里哪几个语义动作是开着的（`{键: bool}`）。

    `cancel`/`reread` 看真值；`wait`/`swap`/`select_enemy` 看**是否写了键**——
    `dsl.validate` 用的就是 `t.get(k) is not None`（见 `dsl._has_verb`），
    这里跟着它走，免得"界面说开着、校验说空回合"。
    """
    t = t or {}
    return {"cancel": bool(t.get("cancel")),
            "wait": t.get("wait") is not None,
            "swap": t.get("swap") is not None,
            "select_enemy": t.get("select_enemy") is not None,
            "reread": bool(t.get("reread"))}


def wait_phases(t):
    """回合的 `wait` 相位数组（原文件写字符串也归一成数组；没写返回 `[]`）。"""
    w = (t or {}).get("wait")
    if isinstance(w, dict):                     # 历史形态：{"phases": [...]}
        w = w.get("phases")
    if isinstance(w, str):
        return [w] if w.strip() else []
    return [str(x) for x in (w or [])]


def turn_actions(t):
    """回合里五个语义动作的 GUI 态（回合动作对话框的预填数据）。

    `wait` 一律返回相位**数组**——写回时由 `apply_turn_actions()` 还原原写法。
    """
    t = t or {}
    s = t.get("swap")
    swap = None
    if isinstance(s, dict):
        swap = {"from": s.get("from"), "to": s.get("to")}
    return {"cancel": bool(t.get("cancel")),
            "reread": bool(t.get("reread")),
            "wait": wait_phases(t),
            "swap": swap,
            "select_enemy": t.get("select_enemy")}


def apply_turn_actions(t, vals):
    """把五个语义动作写回回合（原地改）。返回**改动过的键**列表（给日志用）。

    三条写作约定，都是"别制造假 diff"的同一条道理（坑表 #11 的邻居）：
    - `cancel`/`reread` 为假 → **删键**，不写 `false`（校验接受 false，但写进去
      只是噪声，而且下次人读 JSON 会以为"显式关掉了什么"）；
    - `wait` 只剩一个相位、且原写法是字符串 → **保留字符串写法**；
    - `swap`/`select_enemy` 为 None → 删键。
    """
    t = t if isinstance(t, dict) else {}
    vals = vals or {}
    changed = []

    for k in ("cancel", "reread"):
        cur, want = bool(t.get(k)), bool(vals.get(k))
        if cur == want:
            continue
        if want:
            t[k] = True
        else:
            t.pop(k, None)
        changed.append(k)

    old = t.get("wait")
    old_list = wait_phases(t) if old is not None else []
    want_list = []
    for x in (vals.get("wait") or []):
        x = str(x).strip()
        if x and x not in want_list:
            want_list.append(x)
    if want_list != old_list:
        if not want_list:
            t.pop("wait", None)
        elif len(want_list) == 1 and (old is None or isinstance(old, str)):
            t["wait"] = want_list[0]
        else:
            t["wait"] = list(want_list)
        changed.append("wait")

    cur_swap = t.get("swap")
    want_swap = vals.get("swap")
    if want_swap:
        s = {"from": want_swap.get("from"), "to": want_swap.get("to")}
        if cur_swap != s:
            t["swap"] = s
            changed.append("swap")
    elif cur_swap is not None:
        t.pop("swap", None)
        changed.append("swap")

    cur_se = t.get("select_enemy")
    want_se = vals.get("select_enemy")
    if want_se is None:
        if cur_se is not None:
            t.pop("select_enemy", None)
            changed.append("select_enemy")
    elif cur_se != want_se:
        t["select_enemy"] = want_se
        changed.append("select_enemy")

    return changed


def verbs_text(t):
    """五个语义动作的一句话概括（日志用；空的写「无言语义动作」）。"""
    t = t or {}
    on = verbs_on(t)
    bits = []
    if on["cancel"]:
        bits.append("取消弹窗")
    if on["wait"]:
        bits.append("等画面 %s" % "/".join(wait_phases(t)))
    if on["swap"]:
        s = t.get("swap") if isinstance(t.get("swap"), dict) else {}
        bits.append("换人 %s→%s" % (s.get("from"), s.get("to")))
    if on["select_enemy"]:
        bits.append("选敌 第%s位" % t["select_enemy"])
    if on["reread"]:
        bits.append("重读手牌")
    return "、".join(bits) or "（无语义动作）"


def turn_action_count(d, i, quest_dir=None, root=None):
    """一个回合展开成多少个动作（状态行的「本回合 N 个动作」）。

    三类**分开计数**，因为它们的"一个动作"不是同一种东西：语义动作各 1 步、
    一个技能模板会展开成 1–N 个原子、出卡算 1 步。合成一个数会让人以为
    "加个技能只多 1 步"——而 `t2_oberon_burst_chain` 是 4 步。
    """
    t = turn_at(d, i)
    if t is None:
        return {"verbs": 0, "atoms": 0, "cards": 0, "total": 0}
    verbs = sum(1 for k, v in verbs_on(t).items() if v)
    atoms = 0
    for n in (t.get("skills") or []):
        atoms += len(DM.template_atoms(n, quest_dir=quest_dir,
                                      root=root) or [])
    cards = 1 if cards_slots(t) else 0
    return {"verbs": verbs, "atoms": atoms, "cards": cards,
            "total": verbs + atoms + cards}


def actions_line(d, i, quest_dir=None, root=None):
    """状态行里那句「T1：5 个动作（语义 2 / 技能原子 2 / 出卡 1）」。无选中返回空串。"""
    t = turn_at(d, i)
    if t is None:
        return ""
    c = turn_action_count(d, i, quest_dir, root=root)
    if not c["total"]:
        return "T%s：0 个动作（空回合，校验会报 dsl_bad_turn）" % t.get(
            "turn", i + 1)
    return "T%s：%d 个动作（语义 %d / 技能原子 %d / 出卡 %d）" % (
        t.get("turn", i + 1), c["total"], c["verbs"], c["atoms"], c["cards"])


def add_slot(turn, at=None, role="any", missing="any"):
    """往回合的出卡配置里加一个槽（最多 3 个，IR 的 pick 只允许 1–3）。"""
    cards = turn.setdefault("cards", {})
    slots = cards.setdefault("slots", [])
    if len(slots) >= 3:
        return None
    s = {"role": role, "missing": missing}
    slots.insert(len(slots) if at is None else max(0, min(len(slots), int(at))), s)
    return s


def delete_slot(turn, j):
    """删掉第 j 个槽；**至少留一个**（空 slots 是 `dsl_bad_cards` 硬错误）。"""
    slots = cards_slots(turn)
    if len(slots) <= 1 or not (0 <= j < len(slots)):
        return None
    return slots.pop(j)


# ---------------------------------------------------------------- 技能编辑
def skill_text(name, quest_dir=None, root=None):
    """技能行的人读文本：模板名 + 原子数（读不到模板要说"缺失"，不能装作 0 原子）。"""
    atoms = DM.template_atoms(name, quest_dir=quest_dir, root=root)
    if atoms is None:
        return "%s（模板缺失）" % name
    return "%s（%d 原子）" % (name, len(atoms))


def set_skills(d, i, names):
    """整体替换第 i 个回合的技能列表（去空、去重保序）。返回写回的列表。"""
    t = turn_at(d, i)
    if t is None:
        return []
    out = []
    for n in names or []:
        n = str(n).strip()
        if n and n not in out:
            out.append(n)
    t["skills"] = out
    return out


def add_skill(d, i, name):
    """追加一个技能模板名（重复则不加）。返回是否加了。"""
    t = turn_at(d, i)
    name = (name or "").strip()
    if t is None or not name:
        return False
    cur = list(t.get("skills") or [])
    if name in cur:
        return False
    cur.append(name)
    t["skills"] = cur
    return True


def drop_skill(d, i, name):
    """按名字移除一个技能（同名只可能有一个）。返回是否移除了。"""
    t = turn_at(d, i)
    cur = list((t or {}).get("skills") or [])
    if name not in cur:
        return False
    cur.remove(name)
    t["skills"] = cur
    return True


def move_skill(d, i, name, delta):
    """技能顺序有意义（`skills` 按数组顺序展开成 include 原子）——必须能调。"""
    t = turn_at(d, i)
    cur = list((t or {}).get("skills") or [])
    if name not in cur:
        return False
    j = cur.index(name) + int(delta)
    if not (0 <= j < len(cur)):
        return False
    cur.remove(name)
    cur.insert(j, name)
    t["skills"] = cur
    return True


# ---------------------------------------------------------------- 兜底链
def chain_preview(text):
    """链输入框的实时预览：`第 1 档 → 第 2 档 → …`（非法档位就地标出）。

    非法档位**不静默丢弃**（与 `dsl_model.parse_chain` 同口径）：用户要看到
    "这个档位不存在"，而不是以为改动生效了。
    """
    chain = DM.parse_chain(text)
    if not chain:
        return "（空：等于不写兜底，缺卡时按执行器默认 stop 处理）"
    bad = [c for c in chain if c not in MISSING]
    out = " → ".join("第 %d 档 %s" % (k + 1, c) for k, c in enumerate(chain))
    if bad:
        out += "    ⚠ 不合法档位：%s（允许 %s）" % (", ".join(bad),
                                                  "/".join(MISSING))
    return out


def apply_chain_text(slot, text):
    """把链输入框的文本写回槽。返回非法档位列表（空 = 全部合法）。

    写回走 `dsl_model.set_slot_chain()`：单档落 `missing`、多档落 `on_shortfall`，
    且**保留槽位原来的写法**（坑表 #11——否则"打开→不改→保存"会产生假 diff）。
    """
    chain = DM.parse_chain(text)
    bad = [c for c in chain if c not in MISSING]
    DM.set_slot_chain(slot, chain)
    return bad


def slot_row(slot):
    """槽的一行显示：`角色 / token / 颜色 / 链`（表格行的纯数据版）。"""
    slot = slot or {}
    return {"role": slot.get("role") or "?",
            "token": slot.get("token") or "",
            "color": slot.get("color") or "",
            "np": slot.get("np") or "",
            "chain": DM.chain_text(DM.slot_chain(slot))}


# ---------------------------------------------------------------- 树 / 详情
def tree_rows(d, quest_dir=None, root=None):
    """左侧树的纯数据形态：`[{label, detail, kind, index, children}]`。

    子项顺序**照 `dsl.compile_to_ir` 的展开顺序**（cancel → wait → swap → skills
    → select_enemy → reread → cards）——树里怎么排，编译器就怎么展开，读一眼
    就知道实际会按什么顺序打。
    """
    rows = []
    for i, t in enumerate(turns(d)):
        if not isinstance(t, dict):
            continue
        kids = []
        if t.get("cancel"):
            kids.append({"label": "取消弹窗", "detail": "关弹窗/退出选卡",
                         "kind": "verb", "index": i})
        if t.get("wait") is not None:
            w = t["wait"]
            ph = ("/".join(w.get("phases") or []) if isinstance(w, dict)
                  else str(w))
            kids.append({"label": "等画面", "detail": ph, "kind": "verb",
                         "index": i})
        if t.get("swap") is not None:
            s = t["swap"] if isinstance(t["swap"], dict) else {}
            kids.append({"label": "换人", "detail": "%s→%s"
                         % (s.get("from"), s.get("to")), "kind": "verb",
                         "index": i})
        for name in (t.get("skills") or []):
            kids.append({"label": "技能",
                         "detail": skill_text(name, quest_dir, root=root),
                         "kind": "skill", "index": i, "name": name})
        if t.get("select_enemy") is not None:
            kids.append({"label": "选敌", "detail": "第 %s 个"
                         % t["select_enemy"], "kind": "verb", "index": i})
        if t.get("reread"):
            kids.append({"label": "重读手牌", "detail": "", "kind": "verb",
                         "index": i})
        for j, s in enumerate(cards_slots(t)):
            kids.append({"label": "槽 #%d" % (j + 1),
                         "detail": DM.describe_slot(s), "kind": "slot",
                         "index": i, "slot": j})
        rows.append({"label": "T%s" % t.get("turn", i + 1),
                     "detail": DM.describe_turn(t), "kind": "turn",
                     "index": i, "children": kids})
    return rows


def detail_text(d, i, quest_dir=None, root=None):
    """选中一个回合时右侧详情区的内容（含**原始 JSON**，便于核对将要落盘的内容）。"""
    t = turn_at(d, i)
    if t is None:
        return ""
    lines = ["=== 第 %d 回合（T%s）===" % (i + 1, t.get("turn", i + 1)),
             "摘要: %s" % DM.describe_turn(t)]
    if t.get("note"):
        lines.append("备注: %s" % t["note"])
    skills = t.get("skills") or []
    lines.append("技能（按此顺序展开）: %s"
                 % ("、".join(skill_text(n, quest_dir, root=root)
                              for n in skills)
                    if skills else "（无）"))
    slots = cards_slots(t)
    if slots:
        lines.append("-- 出卡槽（缺失时=有序兜底链，逐档尝试）--")
        for j, s in enumerate(slots, 1):
            chain = DM.slot_chain(s)
            lines.append("#%d %-28s 链: %s"
                         % (j, DM.describe_slot(s),
                            " → ".join(chain) if chain
                            else "（无，缺卡按 stop 停）"))
        lines.append("先点攻击: %s" % ("是" if (t.get("cards") or {}).get(
            "attack") else "否"))
    lines.append("-- 原始 JSON（保存时原样落盘）--")
    lines.append(json.dumps(t, ensure_ascii=False, indent=2))
    return "\n".join(lines)


# ---------------------------------------------------------------- 保存 / 运行
def apply_loop(d, count, interval_s, apple_gui):
    """把右侧控件值写回 `loop`（GUI 档位键 → DSL 值，见 `apple_to_dsl`）。"""
    d["loop"] = {"count": int(count),
                 "interval_s": int(interval_s),
                 "apple": apple_to_dsl(apple_gui)}
    return d["loop"]


def save(quest_dir, d, force=False, root=None):
    """校验后原子写回。返回 `(path, problems)`。

    `problems` 非空且 `force=False` → **不写**（返回 `(None, problems)`）。
    §3.4 ⑤ 允许保存半成品：GUI 拿到 problems 后弹确认框，用户坚持就用
    `force=True` 再调一次。

    `root` 是**模板根**：校验要按"编辑器看到的那个 skills/"去找模板，否则
    界面里能编辑的模板会被判成 `dsl_unknown_skill`。
    """
    problems = DM.validate(d, root)
    if problems and not force:
        return None, problems
    return DM.save(quest_dir, d), problems


#: 判"生成物是否过期"要比对的键。**`note` 不在内**：它只是人读备注，改备注不会
#: 改变任何要执行的原子，把它算作"过期"会让用户为了改一句话去重新编译 IR。
#: 与 `tests/test_dsl.py::test_shipped_ir_in_sync_with_dsl` 的判据同口径（比 atoms）。
_SEMANTIC_KEYS = ("schema_version", "quest", "record_store", "loop", "atoms")


def ir_sync_note(quest_dir, d=None, root=None):
    """磁盘上的 `plan.ir.json` 与 DSL 编译结果是否一致（给"编译 IR"按钮兜底提示）。

    返回 `"同步"` / `"同步（仅备注不同…）"` / `"过期：…"` / `"缺失：…"` /
    `"编译不过：…"`。只读，不写盘。
    """
    p = DM.ir_path(quest_dir)
    if not os.path.exists(p):
        return "缺失：还没有 plan.ir.json（点「编译 IR」生成）"
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            on_disk = json.load(f)
    except (OSError, ValueError) as e:
        return "过期：plan.ir.json 读不出来（%s）" % e
    try:
        d = d if d is not None else DM.load(quest_dir)
        ir = DM.compile_ir(d, root)
    except A.PlanError as e:
        return "编译不过：[%s] %s" % (getattr(e, "code", "?") or "?", e)
    want = {k: v for k, v in ir.items() if not str(k).startswith("_")}
    diff = [k for k in _SEMANTIC_KEYS if (on_disk or {}).get(k) != want.get(k)]
    if not diff:
        if (on_disk or {}).get("note") != want.get("note"):
            return ("同步（仅备注不同：plan.ir.json 里是旧 note，"
                    "点「编译 IR」可刷新）")
        return "同步"
    return ("过期：plan.ir.json 与 battle.dsl.json 的编译结果不同（%s）"
            "（磁盘 %d 个原子 / 编译 %d 个原子）"
            % ("、".join(diff),
               len((on_disk or {}).get("atoms") or []),
               len(want.get("atoms") or [])))


def run_plan(quest_dir):
    """给执行器的计划：`(plan, source, err)`。

    有 DSL 走编译产物（`atoms`），否则回落 `plan.json`（`sequence`）。编译不过
    **不抛**，把带 code 的错误文本交回 GUI——运行按钮不该让异常穿到 Qt 槽里。
    """
    try:
        plan, source = DM.load_for_run(quest_dir)
    except A.PlanError as e:
        return None, None, "[%s] %s" % (getattr(e, "code", "?") or "?", e)
    if plan is None:
        return None, None, ("既没有 %s 也没有 %s，无可运行的计划"
                            % (DM.DSL_NAME, DM.LEGACY_NAME))
    return plan, source, None


def readiness_notes(quest_dir, d, registry=None):
    """切换关卡时的"待办"清单（DSL 版；空 list = 配置完整）。"""
    notes = []
    if registry is None or not registry.get("emblems"):
        notes.append("纹章未标定")
    elif not registry.get("no_emblem_refs"):
        notes.append("无纹章参照未标定")
    if d is None:
        notes.append("%s 读不出来" % DM.DSL_NAME)
        return notes
    if not turns(d):
        notes.append("计划为空（没有回合）")
    problems = DM.validate(d)
    if problems:
        notes.append("DSL 校验不通过（%d 条）" % len(problems))
    note = ir_sync_note(quest_dir, d)
    if note != "同步":
        notes.append("IR %s" % note.split("：", 1)[0])
    rs = os.path.join(quest_dir, (d or {}).get("record_store") or "record_store")
    if not os.path.isdir(rs):
        notes.append("record_store 缺失")
    return notes

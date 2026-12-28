# -*- coding: utf-8 -*-
"""S3-1：动作原子 + 稳定 IR（execution IR）。

## 为什么

现状：`plan.json` 的 `sequence` 是**异构 dict 的列表**（`type: record` /
`type: cards`），"动作"没有独立表示——想加"用技能换牌"没有地方可写
（`resolve()` 是纯匹配函数，没有动作概念）。而 S3-4（声明式 DSL）能否便宜地
后补，**完全取决于这一层有没有把 schema 版本定死**：

- 定稳了 → S3-4 只是"解析器 + 迁移器"，只碰新文件；
- 没定稳 → S3-4 要回头改 S3-1/2/3（8–12 天 + 全量回归）。

所以本模块只做三件事：**给原子下定义、版本钉死、把 v1 计划无损转进 IR**。

## IR 形状

```json
{"schema_version": 1, "quest": "大空洞", "record_store": "record_store",
 "atoms": [
   {"op": "macro", "src": "xxx.record", "seg": "S1"},
   {"op": "pick",  "turn": 1, "attack": true,
    "slots": [{"role": "np"}, {"role": "any"}, {"role": "any"}]}
 ],
 "loop": {"count": 1, "interval_s": 12}}
```

## 原子清单（`OPS`）

| op | 语义 | 必填 | 本期可执行 |
|---|---|---|---|
| `macro` | 回放录像的某一段（旧 `type: record`） | `src`, `seg` | ✅ |
| `pick` | 开攻击 → 选卡（旧 `type: cards`） | `slots`(1–3) | ✅ |
| `use_servant_skill` | 从者技能 | `servant`(1–3), `skill`(1–3) | ⏳ 定义好、执行器未接 |
| `use_master_skill` | 御主技能 | `skill`(1–3) | ⏳ |
| `order_change` | 换人 | `from`(1–6), `to`(1–6) | ✅ 已标定（`keymap.order_change`） |
| `select_enemy` | 选目标 | `index`(1–3) | ⏳ |
| `cancel` | 取消（关弹窗/退出选卡） | — | ✅ 已标定（`keymap.cancel`，仅选卡界面） |
| `wait_phase` | 等某个画面 | `phases` | ⏳ |
| `reread_hand` | 重读手牌（C5 换卡事务用） | — | ✅ 仅限选卡相位 |

**2026-11-11：九个原子全部接了执行器**（S3-1 的欠账补齐）。剩下的区别不是
"有没有实现"，而是"缺不缺标定"：`cancel` / `order_change` 需要 `keymap` 里的
坐标，缺了会在**开跑前的预检**就以 `cancel_uncalibrated` / `order_change_uncalibrated`
停下（不会跑到一半才炸、也不会盲点）。

将来若再加新原子，先按老规矩只登记 `OPS`（`runnable=False`）：加载阶段合法、
执行到会以 `unsupported_atom` 点名停下——先定契约，再填实现。

## 兼容

- v1（`plan_version: 1`，`sequence`）→ 自动转 IR：`record` → `macro`、
  `cards` → `pick`（`needs_attack` → `attack`），其余字段原样保留。
- v2（`schema_version: 1`，`atoms`）→ 直接校验。
- 版本不认识 → `PlanError`（fail-closed，绝不"猜着执行"）。
"""
import json
import os

SCHEMA_VERSION = 1

#: 旧的 v1 计划（`plan_version: 1`）
LEGACY_PLAN_VERSION = 1

#: 原子定义：op → {required: [...], optional: [...], runnable: bool}
OPS = {
    "macro": {
        "required": ("src", "seg"),
        "optional": ("name", "note"),
        "runnable": True,
    },
    "pick": {
        "required": ("slots",),
        "optional": ("turn", "attack", "needs_attack", "note"),
        "runnable": True,
    },
    "use_servant_skill": {
        "required": ("servant", "skill"),
        "optional": ("target", "note"),
        "runnable": True,
    },
    "use_master_skill": {
        "required": ("skill",),
        "optional": ("target", "note"),
        "runnable": True,
    },
    "order_change": {
        "required": ("from", "to"),
        "optional": ("note",),
        "runnable": True,
    },
    "select_enemy": {
        "required": ("index",),
        "optional": ("note",),
        "runnable": True,
    },
    "cancel": {"required": (), "optional": ("note",), "runnable": True},
    "wait_phase": {
        "required": ("phases",),
        "optional": ("timeout_s", "note"),
        "runnable": True,
    },
    "reread_hand": {"required": (), "optional": ("note",), "runnable": True},
    # S3-3：引用**全局命名模板**（`skills/<name>.json`）。加载期展开成真实原子，
    # 所以执行器永远看不到 include（`runnable` 只是说明"不需要执行器"）。
    "include": {
        "required": ("template",),
        "optional": ("note",),
        "runnable": True,
    },
}

#: `pick` 里每个槽允许的 role——**唯一权威是 `gui/strategy.VALID_ROLES`**。
#: runner 不 import gui（层次倒挂），所以这里复制一份，并用测试钉死
#: `test_actions.py::TestVocabulary.test_pick_roles_match_strategy` 防漂移。
#: 语义：np=点宝具位 / badge=按纹章字母 / no_badge=排除某纹章 /
#:       color=按卡色 / any=任意牌。
PICK_ROLES = ("np", "badge", "no_badge", "color", "any")

#: `pick` 槽里除 role 外允许出现的字段（与 strategy.resolve 读的一致）
PICK_SLOT_FIELDS = ("role", "missing", "color", "token", "id", "np")


class PlanError(Exception):
    """计划非法（带路径信息 + 可选的既有 reason code）。

    `code` 让上层能把"哪一类非法"映射回**既有**失败码，保证零回归：
    - 版本不认识 → `plan_schema_unsupported`
    - v1 里出现未知 `type` → `step_unknown`（旧行为就是这个码）
    - 其余 → `plan_invalid`
    """

    def __init__(self, message, path="", code=None):
        self.path = path
        self.message = message
        self.code = code
        super().__init__("%s: %s" % (path, message) if path else message)


class Plan(object):
    """加载后的计划（IR）。`atoms` 是规范化后的原子列表。"""

    __slots__ = ("schema_version", "quest", "record_store", "atoms", "loop",
                 "source_version", "raw", "origins")

    def __init__(self, schema_version, quest, record_store, atoms, loop,
                 source_version, raw=None):
        self.schema_version = int(schema_version)
        self.quest = quest
        self.record_store = record_store
        self.atoms = list(atoms)
        self.loop = dict(loop or {})
        self.source_version = source_version
        self.raw = raw
        #: 每个原子的来源模板名（S3-3 展开时填；None = 计划自身写的）
        self.origins = [None] * len(self.atoms)

    def __len__(self):
        return len(self.atoms)

    def __iter__(self):
        return iter(self.atoms)

    def to_dict(self):
        """导出成 v2 IR（可被 load_plan 原样读回）。"""
        return {
            "schema_version": self.schema_version,
            "quest": self.quest,
            "record_store": self.record_store,
            "atoms": [dict(a) for a in self.atoms],
            "loop": dict(self.loop),
        }

    def describe(self):
        return " ＋ ".join(
            a["op"] if a["op"] != "macro"
            else "macro(%s/%s)" % (a.get("seg", "?"), a.get("src", "?"))
            for a in self.atoms)


# ---------------------------------------------------------------- 校验
def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def validate_atom(atom, path="atom"):
    """校验单个原子；返回错误列表（空 = 通过）。"""
    errs = []
    if not isinstance(atom, dict):
        return ["%s: 原子必须是对象，实际是 %r" % (path, type(atom).__name__)]
    op = atom.get("op")
    if not isinstance(op, str):
        return ["%s: 缺少 op（字符串）" % path]
    spec = OPS.get(op)
    if spec is None:
        return ["%s: 未知 op %r（可选：%s）"
                % (path, op, "、".join(sorted(OPS)))]
    for k in spec["required"]:
        if k not in atom or atom[k] in (None, ""):
            errs.append("%s: op=%s 缺少必填字段 %s" % (path, op, k))
    allowed = set(spec["required"]) | set(spec["optional"]) | {"op"}
    for k in atom:
        if k not in allowed:
            errs.append("%s: op=%s 有未知字段 %r（拼错了？）" % (path, op, k))
    if op == "macro":
        for k in ("src", "seg"):
            v = atom.get(k)
            if v is not None and not isinstance(v, str):
                errs.append("%s: macro.%s 必须是字符串" % (path, k))
    if op == "pick":
        slots = atom.get("slots")
        if not isinstance(slots, list):
            errs.append("%s: pick.slots 必须是列表" % path)
        else:
            if not 1 <= len(slots) <= 3:
                errs.append("%s: pick.slots 只能 1–3 个槽（实际 %d）"
                            % (path, len(slots)))
            for i, s in enumerate(slots, 1):
                if not isinstance(s, dict):
                    errs.append("%s: pick.slots[%d] 必须是对象" % (path, i))
                    continue
                role = s.get("role")
                if role not in PICK_ROLES:
                    errs.append("%s: pick.slots[%d].role=%r 不合法（可选：%s）"
                                % (path, i, role, "、".join(PICK_ROLES)))
                for k in s:
                    if k not in PICK_SLOT_FIELDS:
                        errs.append("%s: pick.slots[%d] 有未知字段 %r"
                                    % (path, i, k))
                if role == "badge" and not (s.get("token") or s.get("id")):
                    errs.append("%s: pick.slots[%d] role=badge 必须带 token"
                                % (path, i))
                if role in ("badge", "color") and not s.get("color"):
                    errs.append("%s: pick.slots[%d] role=%s 建议带 color"
                                "（strategy 会校验）" % (path, i, role))
    if op in ("use_servant_skill",):
        v = atom.get("servant")
        if v is not None and not (_is_int(v) and 1 <= v <= 3):
            errs.append("%s: servant 必须是 1–3" % path)
    if op in ("use_servant_skill", "use_master_skill"):
        v = atom.get("skill")
        if v is not None and not (_is_int(v) and 1 <= v <= 3):
            errs.append("%s: skill 必须是 1–3" % path)
    if op in ("use_servant_skill", "use_master_skill"):
        # 2026-11-08：「请选择对象」模态的目标槽（1–3 = 先发顺序）。
        # 少了这条校验，写成 "target": "娄希" 这种会一路到执行器才炸。
        v = atom.get("target")
        if v is not None and not (_is_int(v) and 1 <= v <= 3):
            errs.append("%s: target 必须是 1–3（先发从者槽位）" % path)
    if op == "order_change":
        for k in ("from", "to"):
            v = atom.get(k)
            if v is not None and not (_is_int(v) and 1 <= v <= 6):
                errs.append("%s: order_change.%s 必须是 1–6" % (path, k))
    if op == "select_enemy":
        v = atom.get("index")
        if v is not None and not (_is_int(v) and 1 <= v <= 3):
            errs.append("%s: index 必须是 1–3" % path)
    if op == "include":
        v = atom.get("template")
        if v is not None and (not isinstance(v, str) or not v.strip()):
            errs.append("%s: include.template 必须是非空字符串" % path)
    if op == "wait_phase":
        ph = atom.get("phases")
        if ph is not None and not isinstance(ph, (list, str)):
            errs.append("%s: wait_phase.phases 必须是字符串或列表" % path)
    return errs


# ---------------------------------------------------------------- v1 → IR
def _convert_v1_step(step, path):
    """旧 `sequence` 的一项 → 原子。"""
    if not isinstance(step, dict):
        raise PlanError("sequence 项必须是对象", path)
    stype = step.get("type")
    if stype == "record":
        atom = {"op": "macro", "src": step.get("src", ""),
                "seg": step.get("seg", "")}
        if step.get("name"):
            atom["name"] = step["name"]
        return atom
    if stype == "cards":
        slots = []
        for s in step.get("picks") or []:
            if not isinstance(s, dict):
                raise PlanError("picks 项必须是对象", path)
            slot = {"role": s.get("role") or "any"}
            for k in ("missing", "color", "token", "id", "np"):
                if s.get(k) is not None:
                    slot[k] = s[k]
            slots.append(slot)
        atom = {"op": "pick", "slots": slots,
                "attack": bool(step.get("needs_attack", True))}
        if step.get("turn") is not None:
            atom["turn"] = step["turn"]
        return atom
    raise PlanError("未知的 sequence.type=%r（v1 只支持 record/cards）"
                    % (stype,), path, code="step_unknown")


def from_v1(d, source="<v1>"):
    """把 v1 计划 dict 转成 `Plan`（IR）。"""
    if not isinstance(d, dict):
        raise PlanError("计划必须是对象", source)
    seq = d.get("sequence")
    if not isinstance(seq, list):
        raise PlanError("v1 计划缺少 sequence 列表", source)
    atoms = [_convert_v1_step(s, "%s.sequence[%d]" % (source, i))
             for i, s in enumerate(seq)]
    plan = Plan(SCHEMA_VERSION, d.get("quest"), d.get("record_store"),
                atoms, d.get("loop"), source_version=LEGACY_PLAN_VERSION,
                raw=d)
    _validate_plan(plan, source)
    return plan


# ---------------------------------------------------------------- 校验整份计划
def _validate_plan(plan, source="<plan>"):
    errs = []
    # 注：**空计划不算非法**（旧行为：空 sequence 在 dry 下走 dry_done rc=0，
    # 现场用它做"连通性演练"）。需要拦的话由 CLI --check 报警，不在这里 fail。
    for i, atom in enumerate(plan.atoms):
        errs.extend(validate_atom(atom, "%s.atoms[%d]" % (source, i)))
    loop = plan.loop
    if loop and not isinstance(loop, dict):
        errs.append("%s: loop 必须是对象" % source)
    if isinstance(loop, dict):
        for k in ("count", "interval_s"):
            v = loop.get(k)
            if v is not None and not _is_int(v):
                errs.append("%s: loop.%s 必须是整数" % (source, k))
    if errs:
        raise PlanError("；".join(errs), source)


# ---------------------------------------------------------------- 加载
def load_plan(path):
    """读计划文件 → `Plan`。版本不认识 / 结构非法 → `PlanError`。"""
    if not os.path.exists(path):
        raise PlanError("计划文件不存在", path)
    with open(path, "r", encoding="utf-8-sig") as f:
        try:
            d = json.load(f)
        except ValueError as e:
            raise PlanError("JSON 解析失败：%s" % e, path)
    return plan_from_dict(d, path)


def plan_from_dict(d, source="<dict>"):
    if not isinstance(d, dict):
        raise PlanError("计划必须是对象", source)
    if "atoms" in d or "schema_version" in d:
        ver = d.get("schema_version")
        if ver != SCHEMA_VERSION:
            raise PlanError("不认识的 schema_version=%r（本程序支持 %d）"
                            % (ver, SCHEMA_VERSION), source,
                            code="plan_schema_unsupported")
        atoms = d.get("atoms")
        if not isinstance(atoms, list):
            raise PlanError("schema_version=%d 的计划必须有 atoms 列表" % ver,
                            source)
        plan = Plan(ver, d.get("quest"), d.get("record_store"),
                    [dict(a) if isinstance(a, dict) else a for a in atoms],
                    d.get("loop"), source_version=ver, raw=d)
        _validate_plan(plan, source)
        return plan
    # 没有 atoms → 只可能是 v1
    pv = d.get("plan_version", LEGACY_PLAN_VERSION)
    if pv != LEGACY_PLAN_VERSION:
        raise PlanError("不认识的 plan_version=%r" % (pv,), source,
                        code="plan_schema_unsupported")
    return from_v1(d, source)


def runnable_ops():
    return sorted(k for k, v in OPS.items() if v["runnable"])


def unsupported_ops(plan):
    """计划里出现、但执行器还没接的 op（执行前就该知道会停）。"""
    return sorted({a["op"] for a in plan.atoms
                   if a["op"] in OPS and not OPS[a["op"]]["runnable"]})


def has_include(plan):
    """是否还有未展开的 include（说明加载时没给模板目录）。"""
    return any(a.get("op") == "include" for a in plan.atoms)


# ---------------------------------------------------------------- CLI
def main(argv=None):
    import argparse
    import sys
    ap = argparse.ArgumentParser(
        description="S3-1 计划 IR：校验 / 转换 / 打印")
    ap.add_argument("paths", nargs="+", help="plan.json 路径（可多个，支持通配）")
    ap.add_argument("--ir", action="store_true", help="打印转换后的 IR")
    ap.add_argument("--write", action="store_true",
                    help="把 IR 写回 <plan>.ir.json（不覆盖原文件）")
    ap.add_argument("--json", action="store_true", help="错误也以 JSON 输出")
    args = ap.parse_args(argv)

    bad = 0
    out = []
    for p in args.paths:
        try:
            plan = load_plan(p)
        except PlanError as e:
            bad += 1
            out.append({"path": p, "ok": False, "error": str(e)})
            print("✗ %s\n  %s" % (p, e))
            continue
        info = {"path": p, "ok": True, "atoms": len(plan.atoms),
                "ops": [a["op"] for a in plan.atoms],
                "loop": plan.loop,
                "unsupported": unsupported_ops(plan)}
        out.append(info)
        print("✓ %-42s %2d 个原子  %s%s"
              % (p, len(plan.atoms), plan.describe(),
                 ("  ⏳未接执行器: " + "、".join(info["unsupported"]))
                 if info["unsupported"] else ""))
        if args.ir:
            print(json.dumps(plan.to_dict(), ensure_ascii=False, indent=1))
        if args.write:
            dst = os.path.splitext(p)[0] + ".ir.json"
            with open(dst, "w", encoding="utf-8", newline="\n") as f:
                json.dump(plan.to_dict(), f, ensure_ascii=False, indent=1)
            print("  → %s" % dst)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

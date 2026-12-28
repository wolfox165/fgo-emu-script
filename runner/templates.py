# -*- coding: utf-8 -*-
"""S3-3：命名技能模板（跨关卡复用）。

## 要治的问题

现状 8 个关卡里有 **3 关引用同一份 `(2).record`**——说明"开场放哪几个技能"这件事
被重复录了很多遍，而且**旧段库 JSON 随重录作废**（用户每次重录都要重标一遍）。

做法：把"一段技能序列"提到**全局命名空间**，计划里只写引用：

```
skills/np_farm_t1.json      {"schema_version":1,"name":"np_farm_t1",
                             "atoms":[{"op":"use_servant_skill","servant":3,"skill":1}, ...]}
quests/<关>/plan.json       {"atoms":[{"op":"include","template":"np_farm_t1"},
                                      {"op":"pick","slots":[...]}]}
```

## 规则

- 模板目录：**全局 `skills/` 优先**；`quests/<关>/skills/` 也参与查找（当前
  全局优先，关卡级"覆盖"尚未做——若需要，得把 quest 上下文传进 find_template）；
- 展开在**加载期**完成（执行器永远看不到 `include`），并记录来源便于排查：
  `Plan.origins[i] = "np_farm_t1"`；
- **环检测**：A 引 B、B 引 A → `PlanError(code="template_cycle")`；
- **深度上限**（默认 3 层）→ `template_too_deep`；
- 模板不存在 → `template_missing`；模板本身非法 → `template_invalid`。
- 模板里的原子**不能**再含 `macro`（模板是"技能序列"，回放录像段没有跨关意义，
  也避免把"某关的录像"偷偷塞进全局命名空间）。

## 为什么模板只放技能类原子

`macro` 与关卡强绑定（录像里有该关的出手顺序/敌人位置）。模板的价值在
"开场技能序列 / 换人套路"这种**跨关通用**的动作，所以这里做硬约束。
"""
import json
import os

import actions as ACT

#: 模板目录（相对工程根）
DEFAULT_DIRS = ("skills",)
#: 展开深度上限
MAX_DEPTH = 3
#: 模板里允许出现的 op（技能类动作 + 嵌套 include；**不含 macro/pick**）
ALLOWED_OPS = ("use_servant_skill", "use_master_skill", "order_change",
               "select_enemy", "cancel", "wait_phase", "reread_hand",
               "include")

#: 便于调用方不必再 import actions
has_include = ACT.has_include


def template_dirs(root):
    """候选模板目录（工程根下的 skills/ + 各关卡自己的 skills/）。"""
    out = []
    for rel in DEFAULT_DIRS:
        d = os.path.join(root, rel)
        if os.path.isdir(d):
            out.append(d)
    qroot = os.path.join(root, "quests")
    if os.path.isdir(qroot):
        for name in sorted(os.listdir(qroot)):
            d = os.path.join(qroot, name, "skills")
            if os.path.isdir(d):
                out.append(d)
    return out


def find_template(name, root):
    """按目录顺序找 `<name>.json`；找不到返回 None。"""
    if not name or not root:
        return None
    for d in template_dirs(root):
        p = os.path.join(d, "%s.json" % name)
        if os.path.exists(p):
            return p
    return None


def load_template(name, root):
    """读模板 → 原子列表。失败抛 `PlanError`（带 code）。"""
    p = find_template(name, root)
    if p is None:
        raise ACT.PlanError("找不到模板 %r（在 %s 里都没找到）"
                            % (name, "、".join(template_dirs(root)) or "<无模板目录>"),
                            code="template_missing")
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise ACT.PlanError("模板 %r 读取/解析失败：%r" % (name, e), p,
                            code="template_invalid")
    if not isinstance(d, dict):
        raise ACT.PlanError("模板 %r 必须是对象" % name, p, code="template_invalid")
    ver = d.get("schema_version")
    if ver != ACT.SCHEMA_VERSION:
        raise ACT.PlanError("模板 %r 的 schema_version=%r（本程序支持 %d）"
                            % (name, ver, ACT.SCHEMA_VERSION), p,
                            code="plan_schema_unsupported")
    atoms = d.get("atoms")
    if not isinstance(atoms, list) or not atoms:
        raise ACT.PlanError("模板 %r 缺少非空 atoms" % name, p,
                            code="template_invalid")
    errs = []
    for i, a in enumerate(atoms):
        errs.extend(ACT.validate_atom(a, "%s.atoms[%d]" % (p, i)))
        if isinstance(a, dict) and a.get("op") not in ALLOWED_OPS:
            errs.append("%s.atoms[%d]: 模板里不允许 op=%r（只放技能类动作）"
                        % (p, i, a.get("op")))
    if errs:
        raise ACT.PlanError("；".join(errs), p, code="template_invalid")
    return atoms


def expand(plan, root, max_depth=None):
    """把 `Plan` 里的 include 递归展开（返回新的 `Plan`，不改原对象）。"""
    if not root:
        return plan
    limit = MAX_DEPTH if max_depth is None else int(max_depth)
    atoms, origins = [], []

    def _walk(atom_list, stack, depth, origin):
        for a in atom_list:
            if not isinstance(a, dict):
                raise ACT.PlanError("原子必须是对象", code="template_invalid")
            if a.get("op") != "include":
                atoms.append(dict(a))
                origins.append(origin)
                continue
            name = a.get("template")
            if name in stack:
                raise ACT.PlanError("模板循环引用：%s → %s"
                                    % (" → ".join(stack), name),
                                    code="template_cycle")
            if depth + 1 > limit:
                raise ACT.PlanError("模板嵌套超过 %d 层（%s → %s）"
                                    % (limit, " → ".join(stack), name),
                                    code="template_too_deep")
            for sub in load_template(name, root):
                _walk([sub], stack + [name], depth + 1, name)

    _walk(plan.atoms, [], 0, None)
    out = ACT.Plan(plan.schema_version, plan.quest, plan.record_store,
                   atoms, plan.loop, source_version=plan.source_version,
                   raw=plan.raw)
    out.origins = origins
    return out


def load_plan(path, root=None):
    """读计划并展开 include（root 默认取计划的关卡目录的上级）。"""
    plan = ACT.load_plan(path)
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(path)))
    return expand(plan, root)


def main(argv=None):
    import argparse
    import sys
    ap = argparse.ArgumentParser(description="S3-3 模板：列出 / 校验 / 展开预览")
    ap.add_argument("--root", default=os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--plan", help="展开某个计划并打印结果")
    args = ap.parse_args(argv)
    dirs = template_dirs(args.root)
    print("模板目录：%s" % ("、".join(dirs) or "<无>"))
    for d in dirs:
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json"):
                continue
            name = fn[:-5]
            try:
                atoms = load_template(name, args.root)
                print("  ✓ %-24s %d 个原子：%s"
                      % (name, len(atoms), "、".join(a["op"] for a in atoms)))
            except ACT.PlanError as e:
                print("  ✗ %-24s %s" % (name, e))
    if args.plan:
        plan = load_plan(args.plan, args.root)
        print("\n展开后 %s：%d 个原子" % (args.plan, len(plan)))
        for i, (a, o) in enumerate(zip(plan.atoms, plan.origins), 1):
            print("  %2d %-20s %s%s" % (i, a["op"],
                                        "  ← %s" % o if o else "",
                                        "  " + str({k: v for k, v in a.items()
                                                    if k != "op"})
                                        if a["op"] != "pick" else ""))
    return 0


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

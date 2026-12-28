# -*- coding: utf-8 -*-
"""技能模板的**编辑层**（纯逻辑，不依赖 Qt，可无头单测）。

## 为什么又拆一个文件

`gui/dsl_model.py` 只管"读一个模板的原子"（`template_atoms`，够画树用）；
`gui/app2.py` 里要的是另一套东西：**把模板当文件增删改**——新建 / 重命名 /
删除 / 另存为 / 编辑原子列表 / 查"被哪些关卡引用"。

这些逻辑塞进对话框就只能靠人点，放进这里就能被 `tests/test_dsl_templates.py`
钉住（和 `dsl_model` / `dsl_edit` 同一条思路：控件只负责翻译信号）。

## 一个必须守住的字节约定（坑表 #11 / #22 的同族）

模板文件的**行尾与末尾换行**在仓库里并不统一：

| 文件 | 行尾 | 末尾换行 |
|---|---|---|
| `skills/t1_luoxi_skill1.json` | LF | **没有** |
| `skills/t2_oberon_burst_chain.json` | LF | 有 |
| `quests/*/skills/*.json`（11 个） | **CRLF**（autocrlf 工作区副本） | 有 |

所以 `save()` **按原文件的写法写回**：先探现有字节的行尾与末尾换行，再照抄。
否则"打开模板 → 什么都不改 → 保存"就会整份文件重写一遍，`git diff` 变成
几百行格式噪声（这正是坑 #22 在 DSL 上踩过的坑，模板侧同一个道理）。

新建文件（`create` / `duplicate` 到新路径）用 LF + 末尾换行，与 `dsl_model.INDENT`
同口径。

## `find()` 为什么跟 `templates.find_template()` 走

模板查找顺序有一处**既有的不一致**（2026-11-15 读码确认，A 级）：

- 编译/校验走 `runner/templates.find_template()`：**全局 `skills/` 先**，再各关
  `quests/<关>/skills/`；
- GUI 的 `dsl_model.template_atoms()` 反过来：**本关先**，再全局。

两处目前没有名字冲突（已扫：11 个关卡级模板与 3 个全局模板无重名），所以
没暴露过。本模块的 `find()` **跟编译走**（全局先），因为编辑器要改的是
"真正会被编译进去的那一份"；同时提供 `shadowed()` 把被遮住的那一份报出来，
避免"我改了却不生效"。
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import actions as A            # noqa: E402
import dsl as D                # noqa: E402
import dsl_model as DM         # noqa: E402
import templates as TPL        # noqa: E402

#: 落盘缩进与 `dsl_model` 同源（坑 #22）
INDENT = DM.INDENT

#: 模板里允许的 op，与 `templates.ALLOWED_OPS` 同源（不另抄一份，抄了就会漂）
ALLOWED_OPS = TPL.ALLOWED_OPS

#: 动作编辑器里 op 的显示顺序：先常用技能类，`include` 放最后（它是"引用"不是动作）
OP_ORDER = ("use_servant_skill", "use_master_skill", "order_change",
            "select_enemy", "cancel", "wait_phase", "reread_hand",
            "include")

OP_LABELS = {
    "use_servant_skill": "从者技能",
    "use_master_skill": "御主技能",
    "order_change": "换人",
    "select_enemy": "选敌",
    "cancel": "取消弹窗",
    "wait_phase": "等待画面",
    "reread_hand": "重读手牌",
    "include": "引用其它模板",
}

#: 字段规格：`kind` 决定用哪种控件、怎么转换。
#:   `int`   → 数字框，`lo`–`hi`（与 `actions.validate_atom` 的区间同源）
#:   `float` → 数字框（超时秒）
#:   `phases`→ 相位多选（`dsl.VALID_PHASES`）
#:   `template` → 模板名下拉
#:   `text`  → 单行文本（备注）
FIELDS = {
    "servant": {"label": "从者槽", "kind": "int", "lo": 1, "hi": 3},
    "skill": {"label": "技能号", "kind": "int", "lo": 1, "hi": 3},
    "target": {"label": "选目标", "kind": "int", "lo": 1, "hi": 3},
    "from": {"label": "换下", "kind": "int", "lo": 1, "hi": 6},
    "to": {"label": "换上", "kind": "int", "lo": 1, "hi": 6},
    "index": {"label": "敌人位", "kind": "int", "lo": 1, "hi": 3},
    "phases": {"label": "等画面", "kind": "phases"},
    "timeout_s": {"label": "超时(秒)", "kind": "float"},
    "template": {"label": "模板名", "kind": "template"},
    "note": {"label": "备注", "kind": "text"},
}

#: 默认相位（`wait_phase` 新增行时用；必须是 `dsl.VALID_PHASES` 里的）
DEFAULT_PHASE = "command"

#: 新建模板时的默认原子（模板的 `atoms` 不允许为空，所以必须给一条）
DEFAULT_ATOM = {"op": "use_servant_skill", "servant": 1, "skill": 1}

#: 模板名允许的字符：仓库里现有名字（`t1_luoxi_skill1` / `zl_s1b` / `qgnoah_s1`）
#: 都在这个集合内。禁止路径分隔符与点开头（防止 `../` 写到别处）。
_NAME_RE = re.compile(r"^[A-Za-z0-9_+\-][A-Za-z0-9_+.\-]*$")


class TemplateError(Exception):
    """模板文件级错误（带 `code`，与 `actions.PlanError` 同风格）。"""

    def __init__(self, msg, code="template_error", path=None):
        Exception.__init__(self, msg)
        self.code = code
        self.path = path


# ---------------------------------------------------------------- 目录与查找
def template_dirs(quest_dir=None, root=None):
    """候选模板目录（**全局先、本关后**，与 `templates.template_dirs` 同序）。

    返回 `[{"dir": 绝对路径, "scope": "global"|"quest", "quest": 关卡名或 None}]`。
    """
    root = root or ROOT
    out = []
    g = os.path.join(root, "skills")
    if os.path.isdir(g):
        out.append({"dir": g, "scope": "global", "quest": None})
    q = os.path.join(quest_dir or "", "skills")
    if quest_dir and os.path.isdir(q):
        out.append({"dir": q, "scope": "quest",
                    "quest": os.path.basename(os.path.normpath(quest_dir))})
    return out


def find(name, quest_dir=None, root=None):
    """按编译顺序找一个模板的**磁盘路径**（全局先、本关后）。找不到返回 None。"""
    root = root or ROOT
    if not name:
        return None
    for d in template_dirs(quest_dir, root):
        p = os.path.join(d["dir"], "%s.json" % name)
        if os.path.exists(p):
            return p
    return None


def shadowed(name, quest_dir=None, root=None):
    """同名但**不会被编译用到**的那几份（被前面的目录遮住）。返回路径列表。"""
    root = root or ROOT
    hits = []
    seen = False
    for d in template_dirs(quest_dir, root):
        p = os.path.join(d["dir"], "%s.json" % name)
        if not os.path.exists(p):
            continue
        if seen:
            hits.append(p)
        seen = True
    return hits


def scope_of(path, quest_dir=None, root=None):
    """一个路径属于哪一层（`"global"` / `"quest"` / `None`）。"""
    root = root or ROOT
    p = os.path.normcase(os.path.abspath(path))
    for d in template_dirs(quest_dir, root):
        base = os.path.normcase(os.path.abspath(d["dir"]))
        if os.path.dirname(p) == base:
            return d["scope"]
    return None


def names(quest_dir=None, root=None):
    """本关可用的模板名（全局 + 本关，全局在前）。"""
    return DM.template_names(quest_dir, root)


# ---------------------------------------------------------------- 读 / 写
def _style(path):
    """探原文件的行尾与末尾换行 → `(eol, trailing_newline)`。新文件用 LF + 换行。"""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return "\n", True
    if not raw:
        return "\n", True
    eol = "\r\n" if b"\r\n" in raw else "\n"
    return eol, raw.endswith(b"\n")


def load(path):
    """读一个模板文件 → dict（带 `_path`）。读不出来抛 `TemplateError`。"""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise TemplateError("模板读不出来：%r" % (e,), "template_unreadable", path)
    try:
        d = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as e:
        raise TemplateError("模板解析失败：%r" % (e,), "template_bad_json", path)
    if not isinstance(d, dict):
        raise TemplateError("模板必须是 JSON 对象", "template_bad_root", path)
    d["_path"] = path
    return d


def save(path, d):
    """原子写回模板（**按原文件的写法**：同缩进、同行尾、同末尾换行）。

    `_` 开头的键（本模块塞的 `_path`）不落盘——模板的键是 `schema_version` /
    `name` / `note` / `atoms`，多一个会被 `templates.load_template` 当成非法。
    """
    out = {k: v for k, v in d.items() if not str(k).startswith("_")}
    eol, tail = _style(path)
    text = json.dumps(out, ensure_ascii=False, indent=INDENT)
    if tail:
        text += "\n"
    if eol != "\n":
        text = text.replace("\n", eol)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(text.encode("utf-8"))
    os.replace(tmp, path)
    d["_path"] = path
    return path


# ---------------------------------------------------------------- 校验
def validate_atoms(atoms):
    """校验一个原子列表（**不抛**，返回消息列表）。

    判据 = `templates.load_template()` 那三条（非空 / 逐条 `validate_atom` /
    op ∈ `ALLOWED_OPS`）**再加一条更严的**：`wait_phase.phases` 必须是
    `dsl.VALID_PHASES` 里的相位。

    为什么更严：`actions.validate_atom` 只查 phases 是不是"字符串或列表"，
    相位名写错要等真机 `wait_phase_timeout` 才发现（跑一局才暴露）。模板是
    离线编辑的，这里立刻挡住更划算。**注意这比加载器严**：加载器放行的东西
    这里可能拦——那是故意的（fail-closed）。
    """
    errs = []
    if not isinstance(atoms, list) or not atoms:
        return ["模板缺少非空 atoms（至少要有一个动作）"]
    for i, a in enumerate(atoms):
        path = "atoms[%d]" % i
        errs.extend(A.validate_atom(a, path))
        if not isinstance(a, dict):
            continue
        op = a.get("op")
        if op not in ALLOWED_OPS:
            errs.append("%s: 模板里不允许 op=%r（只放技能类动作）" % (path, op))
        if op == "wait_phase":
            ph = a.get("phases")
            got = [ph] if isinstance(ph, str) else (ph or [])
            if isinstance(got, list):
                for k, name in enumerate(got):
                    if name not in D.VALID_PHASES:
                        errs.append("%s: phases[%d]=%r 不是合法相位（允许：%s）"
                                    % (path, k, name,
                                       "/".join(D.VALID_PHASES)))
    return errs


def validate_template(d):
    """校验整份模板（含 `name` 与 `schema_version`）。返回消息列表。"""
    errs = []
    if not isinstance(d, dict):
        return ["模板必须是 JSON 对象"]
    ver = d.get("schema_version")
    if ver != A.SCHEMA_VERSION:
        errs.append("schema_version=%r（本程序支持 %d）"
                    % (ver, A.SCHEMA_VERSION))
    nm = d.get("name")
    if not isinstance(nm, str) or not nm.strip():
        errs.append("缺少 name（字符串）")
    errs.extend(validate_atoms(d.get("atoms")))
    return errs


# ---------------------------------------------------------------- 原子 ↔ 行
def fields_for(op):
    """一个 op 需要哪些字段：先必填、后可选（顺序照 `actions.OPS`）。返回 `[key]`。"""
    spec = A.OPS.get(op) or {}
    keys = list(spec.get("required") or ()) + list(spec.get("optional") or ())
    return [k for k in keys if k in FIELDS]


def required_for(op):
    spec = A.OPS.get(op) or {}
    return [k for k in (spec.get("required") or ()) if k in FIELDS]


def default_atom(op, **over):
    """新建一条动作的默认值（必填字段给最小值，保证"一插行就是合法的"）。

    只填**必填**字段：`use_servant_skill` 的 `target` 是"先发从者槽位"，
    默认填上它就等于"顺手选了目标"——语义变了，不能替用户做主。
    可选字段在编辑面板里用 0 / 空表示"不写这个键"。
    """
    if op not in OP_ORDER:
        raise TemplateError("不支持的 op：%r" % (op,), "template_bad_op")
    out = {"op": op}
    for k in required_for(op):
        spec = FIELDS[k]
        kind = spec["kind"]
        if kind == "int":
            out[k] = spec["lo"]
        elif kind == "float":
            out[k] = 1.0 if k == "timeout_s" else 0.0
        elif kind == "phases":
            out[k] = [DEFAULT_PHASE]
        elif kind == "template":
            out[k] = ""
        # text（note）默认不写
    out.update(over)
    return out


def row_values(atom):
    """一条原子 → 行控件的初值（只取 `fields_for` 认识的键）。"""
    atom = atom or {}
    out = {}
    for k in fields_for(atom.get("op")):
        if k not in atom:
            continue
        v = atom[k]
        if isinstance(v, str) and not v.strip():
            continue
        out[k] = list(v) if isinstance(v, (list, tuple)) else v
    return out


def atom_from_row(op, values):
    """行控件的值 → 一条原子。空值直接**不写这个键**（与手写 JSON 的习惯一致）。

    数值转换失败时保留原值——让 `validate_atom` 去报"必须是 1–3"，比在这里
    静默改成默认值安全（用户会看到"这个值不对"，而不是以为改动生效了）。
    """
    out = {"op": op}
    for k in fields_for(op):
        v = (values or {}).get(k)
        if v is None:
            continue
        kind = FIELDS[k]["kind"]
        if kind == "int":
            if isinstance(v, str):
                v = v.strip()
                if not v:
                    continue
            try:
                out[k] = int(v)
            except (TypeError, ValueError):
                out[k] = v                      # 原样留着，交给校验报错
        elif kind == "float":
            try:
                out[k] = float(v)
            except (TypeError, ValueError):
                out[k] = v
        elif kind == "phases":
            got = [str(x).strip() for x in
                   ([v] if isinstance(v, str) else (v or []))]
            got = [x for x in got if x]
            if got:
                out[k] = got
        else:
            s = str(v).strip()
            if s:
                out[k] = s
    return out


def describe_atom(atom):
    """一条动作的人读一行（表格里的"说明"列）。

    手写的 JSON 可能是任何东西，这里**不抛异常**——表格要能显示坏行，
    让用户看见"这一行是坏的、去改它"，而不是整张表打不开。
    """
    if not isinstance(atom, dict):
        return "（不是动作对象：%r）" % (atom,)
    op = atom.get("op")
    if op == "use_servant_skill":
        s = "从者 %s 技 %s" % (atom.get("servant"), atom.get("skill"))
        if atom.get("target"):
            s += " → 目标 %s" % atom["target"]
        return s
    if op == "use_master_skill":
        s = "御主技 %s" % atom.get("skill")
        if atom.get("target"):
            s += " → 目标 %s" % atom["target"]
        return s
    if op == "order_change":
        return "换人 %s → %s" % (atom.get("from"), atom.get("to"))
    if op == "select_enemy":
        return "选敌 第 %s 位" % atom.get("index")
    if op == "cancel":
        return "取消弹窗"
    if op == "wait_phase":
        ph = atom.get("phases")
        ph = [ph] if isinstance(ph, str) else (ph or [])
        return "等画面 %s" % "/".join(str(x) for x in ph)
    if op == "reread_hand":
        return "重读手牌"
    if op == "include":
        return "引用模板 %s" % (atom.get("template") or "（未填）")
    return "op=%s（模板里不允许）" % (op,)


# ---------------------------------------------------------------- 模板 CRUD
def _check_name(name):
    name = (name or "").strip()
    if not name:
        raise TemplateError("模板名不能为空", "template_bad_name")
    if not _NAME_RE.match(name):
        raise TemplateError(
            "模板名 %r 不能用作文件名（只允许字母/数字/下划线/连字符/点，"
            "且不能以点开头）" % (name,), "template_bad_name")
    return name


def _dir_for(scope, quest_dir, root):
    root = root or ROOT
    if scope == "quest":
        if not quest_dir:
            raise TemplateError("没有选中关卡，无法建关卡级模板",
                                "template_no_quest")
        d = os.path.join(quest_dir, "skills")
        if not os.path.isdir(d):
            os.makedirs(d)
        return d
    d = os.path.join(root, "skills")
    if not os.path.isdir(d):
        os.makedirs(d)
    return d


def new_dict(name, atoms=None, note=""):
    """一份新模板的 dict（`schema_version` 与原子默认值都在这里定）。"""
    return {"schema_version": A.SCHEMA_VERSION,
            "name": name,
            "note": note or "",
            "atoms": [dict(a) for a in (atoms or [DEFAULT_ATOM])]}


def create(name, quest_dir=None, root=None, scope="global", atoms=None,
           note=""):
    """新建模板文件。返回 `(path, dict)`；重名抛 `template_exists`。"""
    name = _check_name(name)
    d = _dir_for(scope, quest_dir, root)
    p = os.path.join(d, "%s.json" % name)
    if os.path.exists(p):
        raise TemplateError("模板 %r 已经存在（%s）" % (name, p),
                            "template_exists", p)
    tpl = new_dict(name, atoms, note)
    save(p, tpl)
    return p, tpl


def rename(path, new_name, fix_inner=False):
    """重命名一个模板文件。返回新路径。

    默认**只改文件名、不动内容**——加载器（`templates.load_template`）只看
    文件名，内容里的 `name` 纯属给人和搜索看的，两个名字不一致不会影响编译，
    `check_name_consistency()` 负责把这种不一致报出来。

    `fix_inner=True` 时顺手把内容里的 `name` 也改成新名（GUI 的重命名走这条：
    用户点一下改名，不该在界面上留一条"名字不一致"的警告当纪念品）。
    文件读不出来就只改文件名，不因为改名失败。
    """
    new_name = _check_name(new_name)
    d = os.path.dirname(os.path.abspath(path))
    newp = os.path.join(d, "%s.json" % new_name)
    if os.path.abspath(newp) == os.path.abspath(path):
        newp = path
    elif os.path.exists(newp):
        raise TemplateError("目标名 %r 已存在（%s）" % (new_name, newp),
                            "template_exists", newp)
    else:
        os.replace(path, newp)
    if fix_inner:
        try:
            tpl = load(newp)
        except TemplateError:
            return newp
        if tpl.get("name") != new_name:
            tpl["name"] = new_name
            save(newp, tpl)
    return newp


def delete(path):
    """删除一个模板文件。返回被删的路径。"""
    os.remove(path)
    return path


def duplicate(path, new_name, quest_dir=None, root=None, scope=None):
    """另存为新模板（一键复制再改——HANDOFF §5 入口 0 的必备入口）。

    `scope=None` 表示"跟着源文件走"（源在关卡里就存到关卡里，源在全局就存到
    全局）。返回 `(新路径, 新 dict)`。
    """
    new_name = _check_name(new_name)
    src = load(path)
    if scope is None:
        scope = scope_of(path, quest_dir, root) or "global"
    d = _dir_for(scope, quest_dir, root)
    newp = os.path.join(d, "%s.json" % new_name)
    if os.path.exists(newp):
        raise TemplateError("目标名 %r 已存在（%s）" % (new_name, newp),
                            "template_exists", newp)
    tpl = {"schema_version": src.get("schema_version", A.SCHEMA_VERSION),
           "name": new_name,
           "note": src.get("note") or "",
           "atoms": [dict(a) for a in (src.get("atoms") or [])]}
    save(newp, tpl)
    return newp, tpl


def save_template(path, d):
    """校验后写回（校验不过**不写**）。返回 `(path, problems)`。"""
    problems = validate_template(d)
    if problems:
        return None, problems
    return save(path, d), []


def check_name_consistency(path):
    """文件内容里的 `name` 与文件名是否一致（只报告，不改）。"""
    try:
        d = load(path)
    except TemplateError:
        return []
    stem = os.path.basename(path)[:-5] if path.endswith(".json") else path
    inner = d.get("name")
    if isinstance(inner, str) and inner.strip() and inner.strip() != stem:
        return ["文件里 name=%r 与文件名 %r 不一致（加载器只看文件名，"
                "不影响编译；但搜索时容易找不到）" % (inner.strip(), stem)]
    return []


# ---------------------------------------------------------------- 引用查询
def references(name, root=None, quest_dir=None):
    """哪些地方**引用**了这个模板（改它会影响谁）。

    三处引用来源（都只读）：
      1. `quests/<关>/battle.dsl.json` 的 `turns[].skills` —— 最主要的引用方；
      2. `skills/*.json` 与 `quests/*/skills/*.json` 里 `op=include` 的原子；
      3. （legacy `plan.json` 不查：模板只可能出现在 DSL / 模板里。）

    返回 `[{"kind","label","path","detail"}]`，`kind` ∈ `"quest"` / `"template"`。
    """
    root = root or ROOT
    name = (name or "").strip()
    out = []
    if not name:
        return out
    qroot = os.path.join(root, "quests")
    if os.path.isdir(qroot):
        for qn in sorted(os.listdir(qroot)):
            p = os.path.join(qroot, qn, DM.DSL_NAME)
            if not os.path.exists(p):
                continue
            try:
                d = load(p)
            except TemplateError:
                continue
            turns = [t for t in (d.get("turns") or [])
                     if isinstance(t, dict)]
            hit = [t.get("turn", i + 1) for i, t in enumerate(turns)
                   if name in (t.get("skills") or [])]
            if hit:
                out.append({"kind": "quest", "label": "关卡 %s" % qn,
                            "path": p,
                            "detail": "T%s" % "、T".join(str(x) for x in hit)})
    for d0 in template_dirs(quest_dir, root):
        for fn in sorted(os.listdir(d0["dir"])):
            if not fn.endswith(".json"):
                continue
            stem = fn[:-5]
            if stem == name:
                continue
            p = os.path.join(d0["dir"], fn)
            try:
                d = load(p)
            except TemplateError:
                continue
            pos = [i + 1 for i, a in enumerate(d.get("atoms") or [])
                   if isinstance(a, dict) and a.get("op") == "include"
                   and a.get("template") == name]
            if pos:
                out.append({"kind": "template",
                            "label": "模板 %s" % stem, "path": p,
                            "detail": "第 %s 条" % "、".join(str(x)
                                                            for x in pos)})
    return out


def reference_text(name, root=None, quest_dir=None):
    """引用方的一句话摘要（给对话框的提示行/删除前的确认文字）。"""
    refs = references(name, root, quest_dir)
    if not refs:
        return "（没有关卡或模板引用它）"
    return "；".join("%s（%s）" % (r["label"], r["detail"]) for r in refs)

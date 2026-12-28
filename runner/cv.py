# -*- coding: utf-8 -*-
"""S2-B1：`cv.json` 式画面库（数据驱动的感知层）。

## 为什么

S1 之前，感知层的每个阈值/区域/模板名都写死在
`runner/phase_detect.py::PhaseConfig` 的类属性里，旁边挂着一段"为什么是这个数"
的实测注释。问题不在注释多，而在：

1. **换画面/换设备 = 改 Python**。加一个 UI 变体（新皮肤、新活动面板）要动代码、
   跑测试、重启 GUI，而不是加一条数据。
2. **谁在用哪个数说不清**。同一个阈值可能被 GUI、plan_runner、replay 三处引用，
   改一处不知道会影响谁。
3. **没法"先试后改"**。想试一版新阈值，只能改文件→跑一局→不满意再改回来。

B1 把**数值**搬进 `cv.json`，把**判定顺序**留在代码里（覆盖态优先、overlay 的
卡桶守卫这些是语义，不是参数）。

## 文件位置与形状

- 文件：工程根目录 `cv.json`（与 `anchors/`、`quests/` 同级）。
- 形状：`screens → variants → elements`。

```json
{
  "cv_version": 1,
  "resolution": [1600, 900],
  "screens": {
    "command": {
      "variants": {
        "default": {
          "elements": [
            {"name": "disc_shape", "kind": "template",
             "conf": {"attack_disc_template": "anchors/attack_disc.png",
                      "attack_disc_region": [0.8125, 0.7111, 0.9875, 1.0],
                      "attack_disc_score": 0.60,
                      "attack_disc_missing_score": 1.0}}
          ]
        }
      }
    }
  }
}
```

### 为什么是 `conf` 而不是 `{template, region, threshold}`

方案原文写的是 `elements{template, region, threshold}`。实施时发现我们这套配置
是**扁平的、逐键调过的**（`attack_disc_region` / `sort_dialog_region` /
`bond_up_title_region`…每个区域的标定来源都不同），如果强行拆成
`{template, region, threshold}` 三件套，就得在代码里再维护一张"元素类型 → 哪个
属性"的映射表——那只是把硬编码从数值搬到了映射上，等于换地方写死。

所以 `conf` 的**键名直接就是 `PhaseConfig` 的属性名**，值是数值/路径/区域。
好处：加一条数据就能改一个阈值，加载器零映射；坏处：键名与代码耦合，所以
`cv.validate()` 会把"JSON 里有、代码里没有"的键报成问题（测试会红）。

### 归一化

- `region`（4 个数）与 `center`/`*_center`（2 个数）一律写 **0~1 的归一化坐标**，
  按 `resolution` 换算成设备像素（`to_px_region`）。这样 B3（归一键位）接手时
  只需换换算入口，不用再洗一遍数据。
- 像素类标量（`*_min_px`、`radius`、桶宽等）**保持像素**，它们是"1600x900 口径"
  的实测值，换分辨率要靠 B4（模板按帧宽缩放）与 `resolution` 一起处理。
- 阈值（matchTemplate 得分、亮度比、变化比）是**无量纲**的，不随分辨率变。

## 缺文件/坏文件怎么办

- 文件不存在 → 全部走 `PhaseConfig` 的类属性兜底（= B1 之前的行为），不报错。
- 文件解析失败/结构非法 → 同样兜底，并把原因记在 `cv.last_error()`，测试与
  `replay.py` 会把它打出来（**静默退回旧行为**才是这里最危险的失败模式）。
- JSON 里有代码不认识的键 → 不 set，记进 `validate()` 的问题清单（拼写错误
  必须可见，而不是"改了没生效还以为是别的毛病"）。

## 边界

- 本模块**只做数据加载/换算/校验**，不含任何判定逻辑；判定顺序仍在
  `phase_detect.classify()`。
- 不读图、不碰 cv2 —— 加载应当快到可以在每帧调用（实测由 mtime 缓存兜住）。
"""
import json
import os

#: 工程根目录（本文件在 `<root>/runner/cv.py`）。
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 默认画面库路径（与 anchors/、quests/ 同级）。
DEFAULT_PATH = os.path.join(ROOT, "cv.json")

#: 参考分辨率：cv.json 里的归一化坐标按它标定。
REF_RES = (1600, 900)

_CACHE = {}        # path -> (key, data, error)


# ---------------------------------------------------------------- 加载

def load(path=None, force=False):
    """读画面库；**绝不抛**。失败返回 {}（调用方走兜底），原因记在 last_error。

    ★ 返回的是**缓存对象**（按 mtime 复用），调用方**不得就地修改**；
      要改先 `copy.deepcopy` / `json.loads(json.dumps(...))`，否则会污染
      整个进程（含后续 PhaseConfig）的画面库。测试里踩过这个坑。
    """
    path = path or DEFAULT_PATH
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        _CACHE[path] = (None, {}, "cv.json 不存在: %s" % path)
        return {}
    hit = _CACHE.get(path)
    if hit is not None and not force and hit[0] == key:
        return hit[1]
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        _CACHE[path] = (key, {}, "cv.json 解析失败: %s" % e)
        return {}
    if not isinstance(data, dict):
        _CACHE[path] = (key, {}, "cv.json 顶层必须是对象")
        return {}
    _CACHE[path] = (key, data, None)
    return data


def last_error(path=None):
    """最近一次加载的失败原因（成功为 None）。"""
    hit = _CACHE.get(path or DEFAULT_PATH)
    return hit[2] if hit else None


# ---------------------------------------------------------------- 换算

def _as_float(v):
    return float(v)


def to_px_region(region, res=None):
    """归一化 4 元组 → 设备像素 (x1, y1, x2, y2)。越界值留给调用方裁剪。"""
    res = res or REF_RES
    w, h = float(res[0]), float(res[1])
    x1, y1, x2, y2 = (_as_float(v) for v in region[:4])
    return (int(round(x1 * w)), int(round(y1 * h)),
            int(round(x2 * w)), int(round(y2 * h)))


def to_px_point(pt, res=None):
    """归一化 2 元组 → 设备像素 (x, y)。"""
    res = res or REF_RES
    w, h = float(res[0]), float(res[1])
    return (int(round(float(pt[0]) * w)), int(round(float(pt[1]) * h)))


def resolve_path(p):
    """模板路径 → 绝对路径（相对路径按工程根解析；绝对路径原样返回）。"""
    p = str(p)
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(ROOT, p))


def _is_region_key(k):
    return k == "region" or k.endswith("_region")


def _is_point_key(k):
    return k == "center" or k.endswith("_center")


def _is_path_key(k):
    return k == "template" or k.endswith("_template")


def convert_value(key, value, res=None):
    """按**键名约定**把 JSON 值换算成运行时值（零映射表）。

    - `*_region` / `region`（4 个数）→ 归一化 → 像素元组
    - `*_center` / `center`（2 个数）→ 归一化 → 像素点
    - `*_template` / `template` → 工程根相对路径 → 绝对路径
    - 其它 → 原样（bool/int/float/str/list/dict）
    """
    if _is_region_key(key):
        if isinstance(value, (list, tuple)) and len(value) == 4:
            if all(abs(float(v)) <= 1.0 for v in value):
                return to_px_region(value, res)
            return tuple(int(round(float(v))) for v in value)   # 已是像素
        return value
    if _is_point_key(key):
        if isinstance(value, (list, tuple)) and len(value) == 2:
            if all(abs(float(v)) <= 1.0 for v in value):
                return to_px_point(value, res)
            return (int(round(float(value[0]))), int(round(float(value[1]))))
        return value
    if _is_path_key(key):
        return resolve_path(value) if isinstance(value, str) else value
    return value


def iter_elements(data):
    """(screen, variant, element) 逐个产出；结构不对的跳过（不抛）。"""
    screens = (data or {}).get("screens") or {}
    if not isinstance(screens, dict):
        return
    for sname, screen in screens.items():
        variants = (screen or {}).get("variants") or {}
        if not isinstance(variants, dict):
            continue
        for vname, variant in variants.items():
            for el in (variant or {}).get("elements") or []:
                if isinstance(el, dict) and el.get("name"):
                    yield str(sname), str(vname), el


def values(data=None, res=None):
    """画面库 → {PhaseConfig 属性名: 运行时值}（扁平）。坏条目跳过。"""
    data = data if data is not None else load()
    out = {}
    for _s, _v, el in iter_elements(data):
        conf = el.get("conf") or {}
        if not isinstance(conf, dict):
            continue
        for k, v in conf.items():
            out[str(k)] = convert_value(str(k), v, res)
    for section in ("global", "legacy"):
        block = (data or {}).get(section) or {}
        if not isinstance(block, dict):
            continue
        for k, v in block.items():
            if str(k).startswith("_"):
                continue
            out[str(k)] = convert_value(str(k), v, res)
    return out


def forbidden_screens(data=None, res=None):
    """闸门3 的禁止画面表：{name: {template, region, threshold, why}}。

    与 PhaseConfig 属性无关（它不是阶段判据），单独读，缺失时返回 {}，
    调用方（tap_gate）退回自己的常量。
    """
    data = data if data is not None else load()
    res = res or (data or {}).get("resolution") or REF_RES
    out = {}
    block = (data or {}).get("forbidden_screens") or {}
    if not isinstance(block, dict):
        return out
    for name, v in block.items():
        if str(name).startswith("_") or not isinstance(v, dict):
            continue
        tpl = v.get("template")
        if not isinstance(tpl, str):
            continue
        try:
            out[str(name)] = {
                "template": resolve_path(tpl),
                "region": convert_value("region", v.get("region"), res),
                "threshold": float(v.get("threshold", 0.6)),
                "why": v.get("_why") or v.get("why") or "",
            }
        except (TypeError, ValueError):
            continue
    return out


# ---------------------------------------------------------------- 校验

_REQUIRED_ELEMENTS = {
    # screen: 必须存在的元素（少一个就意味着某条判据没了数据来源）
    "command": ("disc_shape",),
    "card_select": ("card_band",),
    "result": ("result_banner",),
    "bond_up": ("banner",),
    "popup": ("status",),
    "target_select": ("dialog",),
    "defeat": ("screen",),
    "overlay": ("bright_band",),
}


def validate(data=None, known_attrs=None):
    """结构校验；返回问题清单（空 = 通过）。**只报，不修**。"""
    problems = []
    data = data if data is not None else load()
    if not isinstance(data, dict) or not data:
        return ["cv.json 为空或不可用"]
    if int(data.get("cv_version") or 0) != 1:
        problems.append("cv_version 必须是 1（当前=%r）" % data.get("cv_version"))
    res = data.get("resolution")
    if not (isinstance(res, (list, tuple)) and len(res) == 2
            and all(int(v) > 0 for v in res)):
        problems.append("resolution 必须是 [宽, 高] 两个正整数（当前=%r）" % (res,))
    screens = data.get("screens")
    if not isinstance(screens, dict) or not screens:
        return problems + ["screens 必须是非空对象"]
    for sname in _REQUIRED_ELEMENTS:
        if sname not in screens:
            problems.append("缺少 screen: %s" % sname)
    seen = set()
    for sname, vname, el in iter_elements(data):
        name = el.get("name")
        if (sname, name) in seen:
            problems.append("元素重名: %s/%s" % (sname, name))
        seen.add((sname, name))
        kind = el.get("kind")
        if kind not in ("template", "metric"):
            problems.append("%s/%s: kind 必须是 template/metric（当前=%r）"
                            % (sname, name, kind))
        conf = el.get("conf")
        if not isinstance(conf, dict) or not conf:
            problems.append("%s/%s: conf 必须是非空对象" % (sname, name))
            continue
        for k, v in conf.items():
            if known_attrs is not None and k not in known_attrs:
                problems.append("%s/%s: 代码里没有属性 %r（拼错了？）"
                                % (sname, name, k))
            if _is_region_key(k):
                if not (isinstance(v, (list, tuple)) and len(v) == 4):
                    problems.append("%s/%s: %s 必须是 4 个数" % (sname, name, k))
            elif _is_point_key(k):
                if not (isinstance(v, (list, tuple)) and len(v) == 2):
                    problems.append("%s/%s: %s 必须是 2 个数" % (sname, name, k))
            elif _is_path_key(k):
                if not isinstance(v, str):
                    problems.append("%s/%s: %s 必须是路径字符串" % (sname, name, k))
    for sname, names in _REQUIRED_ELEMENTS.items():
        got = {el.get("name") for _s, _v, el in iter_elements(data)
               if _s == sname}
        for want in names:
            if want not in got:
                problems.append("%s 缺少必需元素: %s" % (sname, want))
    # 闸门3 的禁止画面（S1 的圣晶石/好友申请守卫）必须至少有一条
    fs = data.get("forbidden_screens")
    if not isinstance(fs, dict):
        problems.append("缺少 forbidden_screens（闸门3 会退回代码常量）")
    else:
        for name in ("ap_recover", "friend_request"):
            if name not in fs:
                problems.append("forbidden_screens 缺少 %s" % name)
        for name, v in fs.items():
            if str(name).startswith("_"):
                continue
            if not isinstance(v, dict):
                problems.append("forbidden_screens.%s 必须是对象" % name)
                continue
            if not isinstance(v.get("template"), str):
                problems.append("forbidden_screens.%s.template 必须是路径" % name)
            reg = v.get("region")
            if not (isinstance(reg, (list, tuple)) and len(reg) == 4):
                problems.append("forbidden_screens.%s.region 必须是 4 个数" % name)
            try:
                float(v.get("threshold"))
            except (TypeError, ValueError):
                problems.append("forbidden_screens.%s.threshold 必须是数" % name)
    return problems


def check_templates(data=None):
    """模板文件是否存在；返回缺失清单（不抛）。

    2026-12-16 修：相对路径必须按工程根解析（与 convert_value/forbidden_screens
    同一口径）。旧实现直接 os.path.exists(v) → 结果随进程 cwd 变：源码版从
    gui/ 启动（run_gui.bat 不切目录）时 4 个必需模板全报缺、启动前检查拒跑。
    """
    missing = []
    for _s, _v, el in iter_elements(data if data is not None else load()):
        conf = el.get("conf") or {}
        for k, v in conf.items():
            if (_is_path_key(k) and isinstance(v, str)
                    and not os.path.exists(resolve_path(v))):
                missing.append((k, v))
    return missing


def preflight(data=None):
    """S2-B6 启动前检查：画面库坏了/必需模板缺失 → **不许开跑**。

    区分两档，因为处置不同：

    - `problems`：画面库结构不合法（解析失败/缺必需 screen/键拼错…）——配置错误，
      重跑无用；
    - `missing_required`：标了 `"required": true` 的模板不存在——缺失时识别会
      **静默**退化成"没这个画面"（把"未知"当"否定"），正是 B6 要消灭的行为；
    - `missing_optional`：可选模板缺失——只记警告（少一条辅助证据，不影响主判断）。

    注意：**cv.json 整个不存在时 `problems=[]`**——那是"没启用画面库"，
    退回代码默认值属于合法状态（发行版/旧数据），不该拦启动。
    """
    data = data if data is not None else load()
    if not data:
        return {"problems": [], "missing_required": [], "missing_optional": [],
                "cv_present": False}
    problems = validate(data)
    req, opt = [], []
    for sname, _v, el in iter_elements(data):
        conf = el.get("conf") or {}
        for k, v in conf.items():
            if not (_is_path_key(k) and isinstance(v, str)):
                continue
            # 相对路径按工程根解析（见 check_templates 2026-12-16 注）
            if os.path.exists(resolve_path(v)):
                continue
            item = (sname, el.get("name"), k, v)
            (req if el.get("required") else opt).append(item)
    return {"problems": problems, "missing_required": req,
            "missing_optional": opt, "cv_present": True}


def format_preflight(pf):
    """把 preflight 结果压成一行/多行中文（日志用）。"""
    if not pf.get("cv_present"):
        return "画面库未启用（cv.json 不存在）→ 用代码默认值"
    parts = []
    if pf["problems"]:
        parts.append("画面库问题 %d 条：%s"
                     % (len(pf["problems"]), "；".join(pf["problems"][:3])))
    if pf["missing_required"]:
        parts.append("必需模板缺失 %d 个：%s"
                     % (len(pf["missing_required"]),
                        "、".join(x[3] for x in pf["missing_required"][:3])))
    if pf["missing_optional"]:
        parts.append("可选模板缺失 %d 个（只告警）" % len(pf["missing_optional"]))
    return "；".join(parts) if parts else "画面库自检通过"

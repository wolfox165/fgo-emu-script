# -*- coding: utf-8 -*-
"""S1 闸门1（点击后复检）/ 闸门3（禁止区前置拦截）：纯判定逻辑。

## 闸门1 为什么非做不可（2026-11-07 真机实证）

大空洞 live 第一跑：S2 段第 7 个手势是攻击 (1448,739)。旧实现只验证
"点击区画面有变化"（实测 0.386），于是"点了就算做过"；随后段退出校验等
`card_select` 40s 超时 → rc=2 / `segment_phase_failed`。

跑完后**单独点同一个坐标 → 立刻进入 card_select**。坐标是对的，
那次点击被技能演出吞掉了：录制里 #6（技能目标 t=13001）与 #7（攻击 t=16001）
只隔 3 秒，而本机当前画质下技能演出 + 目标选择动画略长于 3 秒，输入仍被锁。

补充口径（用户 2026-11-07 口述，这是录脚本时的习惯）：**每个技能释放后要等
技能特效播完、再等 ~3 秒才做下一个动作，点攻击键也一样**。录制里各手势的间隔
就是这个余量。它之所以会被吃掉，是因为特效长度随从者/技能、画质、战斗速度、
模拟器负载变——所以**不要靠"加长录制间隔"来修**（那会把每段都拖慢，换个大技能
照样踩边界），要靠执行层兜底。

结论（写进铁律）：**点击区有变化 ≠ 操作已生效**。变化可能只是技能特效/按钮
呼吸光效。所以：

- **攻击键**点的效果是确定的——"进 card_select"，就用**阶段**判定它，
  没进就在有界次数内重试；
- 技能/御主技能/目标弹窗**绝不重试**（重试 = 技能二次释放或点到别的对象），
  只做证据记录。

本模块只放**纯函数**（角色分类、禁区判定、阈值），重试编排在
`plan_runner.PlanRunner` 里（它才有 adb/截图/日志）。

## 闸门3：为什么禁止区不能只写成"矩形"

`申请好友` 按钮的实测 bbox 是 (984,727)-(1389,809)——它**整块压在九键技能条上**
（h=(997,721)、i=(1110,726)，而大空洞 S2 段的从者3-技3 就是 (1097,740)）。
把这块静写成"永远禁止"，S2/S3 段的合法技能点击会被自己拦死。

所以禁区分两类：

1. **静态禁区**（任何画面都禁止）：令咒按钮、战斗菜单（撤退入口）。
   这两个区域在任何战斗画面里都没有合法点击。
2. **禁止画面**（识别到该画面就一律不点）：行动力回复弹窗（圣晶石行所在）、
   『是否发送好友申请?』弹窗（右下=申请好友）。它们靠本模块的模板匹配识别。
"""

import os

#: 手势语义角色（闸门1/闸门3 共用；与 import_record.region_role 的语义对齐，
#: 但这里的坐标全部来自 keymap，避免又多一份写死的几何）。
ROLE_ATTACK = "attack"    # 攻击键：唯一允许"点完复检阶段 + 重试"的角色
ROLE_SKILL = "skill"      # 九键从者技能：只验证，不重试
ROLE_MASTER = "master"    # 御主技能/对话带（x>=1050, 340<=y<560）：可能是弹窗项 → 不重试
ROLE_CARD = "card"        # 选卡带（y 500..690）——段内出现即数据异常
ROLE_ENEMY = "enemy"      # 顶部敌人名牌/目标切换带
ROLE_TOPR = "topr"        # 右上收拢/战斗菜单带
ROLE_POPUP = "popup"      # 目标弹窗选人区（280..900, 450..650）
ROLE_OTHER = "other"

#: keymap 缺省时的几何兜底（1600x900 设备坐标，2026-11-07 现场标定）。
ATTACK_CENTER = (1420, 770)     # keymap.attack（圆盘实测）
ATTACK_BOX_TOL = (110, 95)      # 圆心容差：洞内记录实测 (1426,736)/(1448,739)/(1407,734)
SKILL_KEY_TOL = 140             # 九键"近邻"半径（记录实测最大偏离 33px）
CARD_BAND = (60, 500, 1560, 690)
MASTER_BAND = (1050, 340, 1600, 560)
TOPR_BAND = (1050, 0, 1600, 330)
ENEMY_BAND = (60, 0, 1400, 235)
POPUP_ZONE = (280, 450, 900, 650)

#: 静态禁区：任何画面都禁止点击（含"段手势/出卡/np位/试探点击"全部入口）。
#: 依据：2026-11-07 战斗 command 界面实测截图（tests/_tmp/live_now/battle1.png）。
DEFAULT_FORBIDDEN_ZONES = (
    {
        "name": "cmd_spell",
        "rect": [1240, 60, 1380, 190],
        "why": "令咒按钮（铁律：令咒默认不用；误点会开令咒面板/消耗令咒）",
    },
    {
        "name": "battle_menu",
        "rect": [1375, 150, 1525, 275],
        "why": "『战斗菜单』入口（撤退/续战在下一层）；误点会遮挡战斗画面",
    },
)

#: 禁止画面用的模板（与 gui/battle_loop.py 同一批 anchors，避免重复标定）
_ANCHORS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "anchors")

#: 画面名 -> (模板文件名, 搜索区域, 阈值)
#: 阈值沿用 battle_loop 的实测分离度（弹窗帧 1.0 / 最强负样本 ≤0.21）。
#: S2-B1 起**优先读 cv.json 的 `forbidden_screens`**，本表只在画面库缺失时兜底。
FORBIDDEN_SCREENS = {
    "ap_recover": ("ap_recover.png", (300, 20, 1300, 300), 0.60),
    "friend_request": ("friend_request_title.png", (380, 150, 1220, 360), 0.60),
}

_TEMPLATE_CACHE = {}


def _load_template(fn):
    """读模板（按 路径+mtime 缓存；读失败返回 None，不抛）。

    `fn` 可以是 anchors 下的文件名（旧口径），也可以是绝对路径（cv.json 口径）。
    """
    path = fn if os.path.isabs(str(fn)) else os.path.join(_ANCHORS, fn)
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime)
    if key in _TEMPLATE_CACHE:
        return _TEMPLATE_CACHE[key]
    try:
        import phase_detect as pd
        tpl = pd.load_frame(path)
    except Exception:      # noqa: BLE001 - 模板坏了只能退化为"不拦"
        tpl = None
    _TEMPLATE_CACHE[key] = tpl
    return tpl


def match_score(img, region, tpl_fn):
    """区域模板匹配分（TM_CCOEFF_NORMED 最大值）；任何异常/不适用 → 0.0。"""
    if img is None or getattr(img, "ndim", 0) != 3 or img.size == 0:
        return 0.0
    tpl = _load_template(tpl_fn)
    if tpl is None:
        return 0.0
    x1, y1, x2, y2 = region
    h, w = img.shape[:2]
    x1, y1 = max(0, int(x1)), max(0, int(y1))
    x2, y2 = min(w, int(x2)), min(h, int(y2))
    if x2 - x1 < 8 or y2 - y1 < 8:
        return 0.0
    sub = img[y1:y2, x1:x2]
    if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
        return 0.0
    try:
        import cv2
        res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
        mx = float(res.max())
    except Exception:      # noqa: BLE001
        return 0.0
    return 0.0 if mx != mx else mx      # NaN 守卫


def forbidden_screens_table():
    """当前生效的禁止画面表：cv.json 优先，缺失/为空时退回内置常量。

    返回 {name: (template, region, threshold)}；模板路径可能是绝对路径。
    """
    try:
        import cv as cv_lib
        table = cv_lib.forbidden_screens()
    except Exception:       # noqa: BLE001 - 画面库坏了只能退回常量
        table = {}
    if table:
        return {k: (v["template"], v["region"], v["threshold"])
                for k, v in table.items()}
    return dict(FORBIDDEN_SCREENS)


def forbidden_screen(img, screens=None):
    """当前帧是否是"一律不许点"的画面。

    返回 (name, score) 或 (None, 0.0)。多画面命中取分最高者。
    """
    screens = screens or forbidden_screens_table()
    best, best_sc = None, 0.0
    for name, (fn, region, th) in screens.items():
        sc = match_score(img, region, fn)
        if sc >= th and sc > best_sc:
            best, best_sc = name, sc
    return best, best_sc


def _in_rect(x, y, rect):
    x1, y1, x2, y2 = rect
    return x1 <= x <= x2 and y1 <= y <= y2


def attack_box(km=None):
    """攻击键矩形（keymap.attack + attack_box_tol 可调）。"""
    km = km or {}
    atk = km.get("attack") or {}
    cx = int(atk.get("x", ATTACK_CENTER[0]))
    cy = int(atk.get("y", ATTACK_CENTER[1]))
    tol = km.get("attack_box_tol") or ATTACK_BOX_TOL
    try:
        tx, ty = int(tol[0]), int(tol[1])
    except (TypeError, ValueError, IndexError):
        tx, ty = ATTACK_BOX_TOL
    return (cx - tx, cy - ty, cx + tx, cy + ty)


def _skill_keys(km):
    out = []
    for v in (km.get("skill_keys") or {}).values():
        try:
            out.append((float(v[0]), float(v[1])))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def tap_role(x, y, km=None):
    """点击坐标 → 语义角色。顺序与 import_record.region_role 对齐（先卡带后攻击）。"""
    km = km or {}
    x, y = int(x), int(y)
    if _in_rect(x, y, attack_box(km)) and not _in_rect(x, y, CARD_BAND):
        return ROLE_ATTACK
    if _in_rect(x, y, CARD_BAND):
        return ROLE_CARD
    keys = _skill_keys(km)
    if keys:
        tol = float(km.get("skill_key_tol", SKILL_KEY_TOL))
        if any(abs(x - kx) <= tol and abs(y - ky) <= tol for kx, ky in keys):
            return ROLE_SKILL
    if _in_rect(x, y, ENEMY_BAND):
        return ROLE_ENEMY
    if _in_rect(x, y, TOPR_BAND):
        return ROLE_TOPR
    if _in_rect(x, y, MASTER_BAND):
        return ROLE_MASTER
    if _in_rect(x, y, POPUP_ZONE):
        return ROLE_POPUP
    return ROLE_OTHER


def zones_from_keymap(km=None):
    """静态禁区表：keymap.forbidden_zones 可整体覆盖/追加。

    形状：`[{"name": "...", "rect": [x1,y1,x2,y2], "why": "..."}, ...]`
    `keymap.forbidden_zones_disable: ["cmd_spell"]` 可单项关闭（仅供标定/排障，
    不变量测试会钉死默认值必须包含令咒与战斗菜单）。
    """
    km = km or {}
    custom = km.get("forbidden_zones")
    zones = [dict(z) for z in DEFAULT_FORBIDDEN_ZONES]
    if isinstance(custom, list):
        for z in custom:
            if isinstance(z, dict) and z.get("rect") and z.get("name"):
                zones.append(dict(z))
    off = set(str(s) for s in (km.get("forbidden_zones_disable") or []))
    if off:
        zones = [z for z in zones if z.get("name") not in off]
    return zones


def forbidden_hit(x, y, zones=None):
    """坐标是否落在静态禁区。返回命中的 zone dict（含 why）或 None。"""
    for z in (zones if zones is not None else DEFAULT_FORBIDDEN_ZONES):
        rect = z.get("rect")
        if not rect or len(rect) != 4:
            continue
        try:
            if _in_rect(int(x), int(y), [int(v) for v in rect]):
                return z
        except (TypeError, ValueError):
            continue
    return None


def describe_zone(z):
    """日志用的一行描述。"""
    if not z:
        return "-"
    r = z.get("rect") or [0, 0, 0, 0]
    return "%s [%d,%d,%d,%d] %s" % (z.get("name"), r[0], r[1], r[2], r[3],
                                    z.get("why") or "")

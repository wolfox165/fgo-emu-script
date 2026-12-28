# -*- coding: utf-8 -*-
"""card_find：指令卡色字+纹章双匹配（波次2乱序自适应）。

原理（2026-08-16 实测标定）：
- 卡类型 = 卡下部彩色文字（力击=红 / 迅击=绿 / 技击=蓝）；
- 卡右上角 = 纹章（同色卡不同从者纹章不同，需色字+纹章双匹配才是同一张卡）；
- 五槽水平中心（2026-08-29 战斗帧，1600x900；B1 2026-09-05 与 keymap 权威
  布局对齐）：180/500/820/1140/1460，卡面 y≈660；色字带 y≈650-810（实测
  y0 600~690 浮动，固定带+邻近带兜底）；纹章窗口=徽章锚点相对偏移
  EMB_BADGE（锚=keymap badges x=255+N*320, y=515）。
  注：旧 docstring 的 165/450/750/1050/1350 与文字带 y690-800 已被上述
  B1 几何取代（2026-09-07 更新，防误导标定）。

用法：
  py -3.10 -X utf8 runner\\card_find.py --profile <card_select帧...>
  # 或 import find_cards(img)
"""
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from phase_detect import load_frame  # noqa: E402

COLORS = ["red", "green", "blue"]
# 本场实测槽位（2026-08-29 战斗帧，1600x900）。跨关卡全自动槽位检测经实测
# 不稳定（沙漠背景污染色带、金组件歧义、暗面板法在暗背景失效——均已踩坑），
# 因此按"关"标定：keymap.json card_slots_layout 可覆盖（见 _quest_layout）。
# B1（2026-09-05）：回退几何与 keymap 权威布局对齐 x=180+N*320（旧值
# x=165+N*285 / badges=cx+90 与 keymap 差 30-95px，keymap/quest.json 缺失
# 时整手牌静默错读）；徽章锚点 = cx+75（=255+N*320，与 keymap 一致）。
SLOTS = [(180, 660), (500, 660), (820, 660), (1140, 660), (1460, 660)]
TEXT_REGION = (-95, 650, 95, 810)     # (dx1, y1, dx2, y2) 相对槽心（回退用）
# 纹章身份匹配（2026-08-31 标定）：
#   gui/card_refs/emblems.json 已知模板（同色卡不同纹章=不同卡）；
#   运行期新纹章自动登记（同回合与其它卡区域不相似 → 新纹章 C/D/E…，仅本会话）。
# 徽章窗口按 keymap badges 绝对锚点取（EMB_BADGE 相对偏移）；旧固定搜索区
# (cx+30..cx+250, y450..640) 已废弃。判定阈值 0.85。
EMB_BADGE = (-48, -80, 52, 60)        # 徽章窗口相对锚点（锚=keymap badges）
EMBLEM_TH = 0.85
EMBLEM_SIB_TH = 0.85      # 与同回合其它卡区域相似 ≥ 此值 → 同一卡面/不可区分，不登记
_EMBLEM_REFS = None       # {color: [(label, name3, ref), ...]} emblems.json
_SESSION_REFS = []        # [(color, label, name3, region_ref)] 运行期新增
_AUTO_NEXT = [0]          # 自动字母游标（跳过已用 label）
_LIB_NAME_CACHE = {}      # 手工模板名次缓存 "path|session:label" -> (cid, name3)
                          # 2026-09-05：曾在 legacy 路径被引用但从未定义（潜伏
                          # NameError，任何 find_cards(img) 无 quest 且 legacy 命中
                          # 即崩溃）；补回定义。


def _nan0(v):
    """NaN 守卫（2026-09-05 C5）：cv2.matchTemplate(TM_CCOEFF_NORMED) 对
    平坦模板/空白搜索区返回 NaN（NaN 与阈值比较恒 False → 静默"未命中"）。
    统一转 0.0，避免 NaN 分数进入日志/决策。"""
    return 0.0 if v != v else float(v)


def _sim(a, b):
    """区域相似度：模板 b 必须不大于 a（匹配窗口 vs 模板；超尺寸=0 分）。
    注：跨关模板尺寸可能大于当前窗口（如旧关模板 125x130 vs 新窗 100x140），
    直接报错——统一返回 0 分（2026-08-31 踩坑修复）。"""
    if a.shape[0] < b.shape[0] or a.shape[1] < b.shape[1]:
        return 0.0
    return _nan0(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED).max())


def _load_emblem_refs():
    """加载已知纹章参考 {color: [(label, name3, ref), ...]}；无配置返回 {}。"""
    global _EMBLEM_REFS
    if _EMBLEM_REFS is not None:
        return _EMBLEM_REFS
    _EMBLEM_REFS = {}
    ref_dir = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "gui", "card_refs")
    idx = os.path.join(ref_dir, "emblems.json")
    if not os.path.exists(idx):
        return _EMBLEM_REFS
    with open(idx, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    for color, items in data.items():
        if not isinstance(items, list):
            continue
        for it in items:
            p = os.path.join(ref_dir, it.get("file", ""))
            label = str(it.get("label", ""))
            name3 = str(it.get("name", "") or "")[:3]
            if p and os.path.exists(p):
                _EMBLEM_REFS.setdefault(color, []).append(
                    (label, name3, load_frame(p), p))
    return _EMBLEM_REFS


def _next_auto_label():
    """自动标签 A..Z（跳过已用 label）。"""
    while True:
        _AUTO_NEXT[0] += 1
        label = chr(ord("A") + _AUTO_NEXT[0] - 1)
        used = {l for l, _n, _r, _p in sum(_load_emblem_refs().values(), [])}
        used |= {l for _c, l, _n, _r in _SESSION_REFS}
        if label not in used:
            return label


def _quest_layout(quest_dir=None):
    """当前关卡的布局（keymap.json card_slots_layout，按关绝对坐标标定）：
    cards=卡面中心 x=180+N*320 / badges=徽章锚点 x=255+N*320（学姐杀狐关，
    2026-08-31 用户实测）。缺失则回退：cards=SLOTS，badges=cx+90。
    2026-09-05：quest_dir 给定时优先关卡级 quest.json（quest_config），
    其次 keymap（旧关卡未迁移时不变）。
    2026-09-13 修 #10：旧实现 `sys.path.insert(0, gui_dir)` 后用
    `sys.path.pop()` 收尾——pop() 弹的是**列表尾部**（实测把 site-packages
    删掉，gui 目录反而重复留在 sys.path）→ 后续 import 可能失败。改为只在
    确实新增时 append/remove 自己那一项。"""
    gui_dir = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "gui")
    if quest_dir:
        _added = gui_dir not in sys.path
        if _added:
            sys.path.insert(0, gui_dir)
        try:
            from quest_config import load_quest_config
            qc = load_quest_config(quest_dir)
            cards = (qc.get("layout") or {}).get("cards")
            badges = (qc.get("layout") or {}).get("badges")
            if cards and len(cards) == 5 and badges and len(badges) == 5:
                return ([(int(p[0]), int(p[1])) for p in cards],
                        [(int(p[0]), int(p[1])) for p in badges])
        except Exception:
            pass
        finally:
            if _added:
                try:
                    sys.path.remove(gui_dir)
                except ValueError:
                    pass
    try:
        kp = os.path.join(gui_dir, "keymap.json")
        if os.path.exists(kp):
            # S2-B3：keymap 里坐标是 0~1 归一化 → 必须经 geom 还原成像素，
            # 否则这里会拿到 0.1125 这种分数（表现为"模板比搜索区还大"崩掉）。
            _added2 = gui_dir not in sys.path
            if _added2:
                sys.path.insert(0, gui_dir)
            try:
                import geom
                km = geom.load_keymap(kp)
            except Exception:            # noqa: BLE001
                with open(kp, "r", encoding="utf-8-sig") as f:
                    km = json.load(f)
            finally:
                if _added2:
                    try:
                        sys.path.remove(gui_dir)
                    except ValueError:
                        pass
            lay = km.get("card_slots_layout") or {}
            cards = lay.get("cards")
            badges = lay.get("badges")
            if cards and len(cards) == 5 and badges and len(badges) == 5:
                return ([(int(p[0]), int(p[1])) for p in cards],
                        [(int(p[0]), int(p[1])) for p in badges])
    except Exception:
        pass
    return (SLOTS, [(cx + 75, 515) for cx, _cy in SLOTS])


def _region_img(img, bx, by):
    """徽章窗口（相对徽章锚点）：(bx-48..bx+52, by-80..by+60)。
    徽章本体+勋章顶部同框；模板（emblems.json）需按同一几何采样。"""
    return img[by + EMB_BADGE[1]:by + EMB_BADGE[3],
               bx + EMB_BADGE[0]:bx + EMB_BADGE[2]]


def _classify_text_color(img, region, y0_cands=(620, 650, 680)):
    """HSV 色相统计：色字背景爆光（红/绿/蓝），取占比最高者。返回
    (color, conf, best_y0)。
    2026-09-05：色字带随卡面浮动 ±20~40px（实测最优 y0 600~690），固定带
    650 带高 160px 本就覆盖浮动（实测全槽命中，无回归）；仅当固定带判
    'none' 时才尝试邻近带兜底（候选 620/680，即实测 600~690 中段两档；
    只移窗口，不做全自动槽位检测——知识库 LESSONS：全自动卡位检测多次踩坑）。"""
    x1, y1, x2, y2 = region
    h, w = img.shape[:2]
    x1, x2 = max(0, x1), min(w, x2)
    # 固定带
    for y0 in (y1,):
        yy1, yy2 = max(0, y0), min(h, y0 + 160)
        if yy2 - yy1 < 100:
            continue
        c, conf = _hue_dominant(img, yy1, yy2, x1, x2)
        if c != "none":
            return c, conf, y0
    # 兜底：邻近带（固定带判 none 才走）
    best = ("none", 0.0, y1)
    for y0 in y0_cands:
        if y0 == y1:
            continue
        yy1, yy2 = max(0, y0), min(h, y0 + 160)
        if yy2 - yy1 < 100:
            continue
        c, conf = _hue_dominant(img, yy1, yy2, x1, x2)
        if c != "none" and conf > best[1]:
            best = (c, conf, y0)
    return best


def _hue_dominant(img, yy1, yy2, x1, x2):
    """窗口内主色相占比。返回 (color|'none', conf)。"""
    sub = img[yy1:yy2, x1:x2]
    if sub.size == 0:
        return "none", 0.0
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    m = (hsv[..., 1] > 120) & (hsv[..., 2] > 90)
    hues = hsv[..., 0][m]
    if hues.size < 50:
        return "none", 0.0
    n = hues.size
    red = int(((hues < 15) | (hues > 165)).sum())
    green = int(((hues >= 35) & (hues <= 85)).sum())
    blue = int(((hues >= 95) & (hues <= 135)).sum())
    scores = {"red": red, "green": green, "blue": blue}
    color = max(scores, key=scores.get)
    return color, round(scores[color] / float(n), 3)


def find_cards(img, quest=None):
    """返回 [{slot, cx, cy, color, confidence, crest, crest_score, order, dup,
             emblem_id, emblem_name3, emblem_score, emblem_margin}]
    卡面中心=keymap card_slots_layout.cards；徽章窗口=同布局 badges 绝对锚点
    （均按关标定，缺省回退固定 SLOTS/cx+90）。
    quest=None 走 legacy（emblems.json + 会话自动登记，过渡期）；
    quest=本关注册表（quest_emblem.load_registry）时优先小分类器（P2），
    色名/徽章锚点以注册表为准（geometry.badges_abs 若 5 个有效则覆盖）。"""
    from quest_emblem import classify_badge, locate_badge  # noqa: E402 局部导入防循环
    quest_dir = (quest or {}).get("_quest_dir")
    slots, badges = _quest_layout(quest_dir)
    if quest:
        qbadges = (quest.get("geometry") or {}).get("badges_abs") or []
        if len(qbadges) == 5:
            badges = [(int(b[0]), int(b[1])) for b in qbadges]
    out = []
    for i, ((cx, cy), (bx, by)) in enumerate(zip(slots, badges), 1):
        tx1, ty1, tx2, ty2 = TEXT_REGION
        region_t = (cx + tx1, ty1, cx + tx2, ty2)
        color, conf, _best_y0 = _classify_text_color(img, region_t)
        # 纹章身份（P2）：本关注册表小分类器优先（同从者同色卡唯一信号）。
        emblem, embl3, esc = "none", "", 0.0
        r_em = {"emblem_id": None, "emblem_name3": "", "emblem_score": 0.0,
                "emblem_margin": 0.0, "emblem_engine": "quest",
                "has_emblem": None, "emblem_gate": None}
        if quest and color != "none":
            qr = classify_badge(img, bx, by, color, quest)
            # 浮动定位回退（2026-09-04 月光 2T 现场 + 2026-09-05 首回合现场）：
            # 徽章随卡面浮动（y 偏移实测 -74..+17 / x -49..+8），固定锚点整窗
            # 匹配可能被边缘 UI 干扰压到阈值下（0.678<0.80）→ 只要直接分类
            # 未命中就尝试区域滑窗定位（核心窗口分真命中 ≥0.844），并重分类。
            # 定位模板命中分≥0.72 直接采信 token（核心窗分数带较整窗高≥0.16；
            # 0.72 与"无纹章参照"分离带 0.35 间隔安全，见 CORE_WINDOW 注释）。
            if qr["emblem_id"] is None:
                loc = locate_badge(img, bx, by, color, quest)
                if loc is not None:
                    lx, ly, bent, lsc = loc
                    qr = classify_badge(img, lx, ly, color, quest)
                    if qr["emblem_id"] is None and bent is not None and lsc >= 0.72:
                        qr = dict(qr)
                        qr.update(emblem_id=bent.get("id") or bent.get("token"),
                                  name=bent.get("name", ""),
                                  name3=bent.get("name3", ""),
                                  has_emblem=True, score=round(lsc, 3),
                                  margin=round(max(0.0, lsc - 0.7), 3))
            if qr["emblem_id"] is not None:
                emblem, embl3, esc = qr["emblem_id"], qr["name3"], qr["score"]
            else:
                emblem, embl3, esc = "none", "", qr.get("score") or 0.0
            r_em = {"emblem_id": qr["emblem_id"],
                    "emblem_name3": qr["name3"],
                    "emblem_score": qr["score"],
                    "emblem_margin": qr["margin"],
                    "has_emblem": qr["has_emblem"],
                    "emblem_gate": qr["gate"],
                    "emblem_engine": "quest"}
        if not quest:
            # ---- legacy：已知模板（emblems.json）+ 会话自动登记（A/B/C…）----
            ri = _region_img(img, bx, by)
            refs = list(_load_emblem_refs().get(color, []))
            refs += [(l, n3, r, None) for (c, l, n3, r) in _SESSION_REFS
                     if c == color]
            best = None
            for label, name3, ref, path in refs:
                sc = _sim(ri, ref)
                if sc >= EMBLEM_TH and (best is None or sc > best[0]):
                    best = (sc, label, name3, ref, path)
            if best:
                emblem, embl3, esc = best[1], best[2], round(best[0], 3)
                if not embl3:
                    # 手工模板（紧密裁剪）未命名 → 用库自动命名（仅对紧密模板可靠）
                    key = best[4] or ("session:" + best[1])
                    hit = _LIB_NAME_CACHE.get(key)
                    if hit is None:
                        try:
                            gui_dir = os.path.join(os.path.dirname(os.path.dirname(
                                os.path.abspath(__file__))), "gui")
                            if gui_dir not in sys.path:
                                sys.path.insert(0, gui_dir)
                            from emblem_match import find_best  # noqa: E402
                            _sc, _cid, _n3 = find_best(best[3])
                        except Exception:
                            _sc, _cid, _n3 = 0.0, None, ""
                        hit = (_cid, _n3)
                        _LIB_NAME_CACHE[key] = hit
                    if hit[1]:
                        embl3 = hit[1]
                        emblem = "L%s" % hit[0]
            else:
                # 与同回合其它卡区域最相似度：高 → 不可区分，不登记；
                # 低 → 新纹章 → 自动登记为 C/D/E…
                sim_sib = 0.0
                for j, (_cxj, _cyj, bxj, byj) in enumerate(
                        [(c1, c2, b1, b2) for (c1, c2), (b1, b2) in
                         zip(slots, badges)], 1):
                    if j == i:
                        continue
                    sim_sib = max(sim_sib, _sim(ri, _region_img(img, bxj, byj)))
                if sim_sib < EMBLEM_SIB_TH:
                    label = _next_auto_label()
                    _SESSION_REFS.append((color, label, "", ri))
                    emblem, embl3, esc = label, "", 1.0
            r_em = {"emblem_id": emblem if emblem != "none" else None,
                    "emblem_name3": embl3, "emblem_score": esc,
                    "emblem_margin": 0.0, "emblem_engine": "legacy",
                    # B10（2026-09-05）：legacy 命中/登记模板 = 已知有纹章 →
                    # has_emblem=True（旧实现恒 None，badge_any 无法选中）；
                    # 未命中仍 None（无法区分"无纹章/未识别"，保守留给 no_badge）。
                    "has_emblem": True if emblem != "none" else None,
                    "emblem_gate": None}
        sig = "%s|%s" % (color, emblem)
        out.append({"slot": i, "cx": cx, "cy": cy,
                    "color": color, "confidence": conf,
                    "crest": emblem, "crest_score": esc,
                    "emblem": emblem, "emblem_name3": embl3,
                    "emblem_id": r_em.get("emblem_id"),
                    "emblem_engine": r_em.get("emblem_engine"),
                    "emblem_score": r_em.get("emblem_score"),
                    "emblem_margin": r_em.get("emblem_margin"),
                    "has_emblem": r_em.get("has_emblem"),
                    "emblem_gate": r_em.get("emblem_gate"),
                    "sig": sig, "order": 0})

    # 同色卡出现次序（slot 升序；有重色时全部带序号 红1/红2…；纹章仅作辅助展示）
    cnt = {}
    for r in out:
        if r["color"] != "none":
            cnt[r["color"]] = cnt.get(r["color"], 0) + 1
    seen = {}
    for r in out:
        if r["color"] != "none":
            seen[r["color"]] = seen.get(r["color"], 0) + 1
            r["order"] = seen[r["color"]]
        else:
            r["order"] = 0
    for r in out:
        r["dup"] = cnt.get(r["color"], 0) > 1
    return out


def deco_label(r):
    """显示标签：同色不同纹章 → 纹章名头3字（如 红-八叶之 / 红-A）；
    无纹章匹配时退回 红1/红2（同色按出现次序）。"""
    color = r["color"]
    if color == "none":
        return ""
    if r.get("emblem") and r["emblem"] != "none":
        nm = r.get("emblem_name3") or r.get("emblem")
        return "%s-%s" % (color, nm)
    if r.get("dup"):
        return "%s%d" % (color, r.get("order", 1))
    return color


def profile(paths):
    for p in paths:
        img = load_frame(p)
        print("--- %s" % os.path.basename(p))
        for r in find_cards(img):
            print("    slot%d(%d,%d) color=%-6s conf=%.2f crest=%-6s c=%.2f"
                  % (r["slot"], r["cx"], r["cy"], r["color"],
                     r["confidence"], r["crest"], r["crest_score"]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    paths = [a for a in sys.argv[1:] if a != "--profile"]
    profile(paths)
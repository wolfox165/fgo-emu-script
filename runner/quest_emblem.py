# -*- coding: utf-8 -*-
"""quest_emblem：本关纹章小分类器（P2 v3：无纹章参照闸门 + token 区分）。

设计见 docs/dev/P2_quest_emblem_design.md。v3 变更（2026-09-01 用户提议，真机帧量化）：
- 原则：**工具只做区分，不做命名**。输出 token（A/B/C），名字仅作 GUI 展示备注，
  策略只引用 token。
- 第0层闸门：每色 1 张"无纹章参照"（本关标定采集），大窗滑动匹配：
    gate >= badge_off_min(0.50)  ⇒ 无纹章（直接返回，零模板开销）
    gate <= badge_on_max(0.42)   ⇒ 有纹章（进入第1层识别 token）
    0.42..0.50                    ⇒ 不确定：有模板走模板；无模板保守判无纹章
  实测（大窗匹配）：无纹章同色卡 0.565~0.748 vs 有纹章卡 0.308~0.391 —— 间隙干净。
- 第1层区分：本关 2~4 枚屏幕同几何模板 → token；仅"同色多纹章"的颜色才需要模板。
"""
import json
import os

import cv2
import numpy as np

WINDOW = (-48, -80, 52, 60)      # 徽章模板窗口（与 card_find EMB_BADGE 同几何）
SEARCH_PAD = (90, 110)           # 大窗搜索边距（±x, ±y；卡间距320 不越邻卡）
DEFAULT_SCALES = [0.90, 0.95, 1.0, 1.05, 1.10]
# 核心窗口（2026-09-05 实测）：模板窗口(100x140)内的"立绘主体"子窗。
# 背景：整窗模板含边缘 UI 元素（左侧橙色暴击星标、顶部充能文字、底部金盾），
# 浮动/叠加时把 TM_CCOEFF_NORMED 压到 0.678（真命中）~0.912，与阈值 0.80 交叉
# → 09-04 07:24 月光 2T 首回合 s4 红 A 未识别 → 只出 2 张。核心窗实测分离：
#   真命中 0.844~0.987（失败槽 0.678→0.880），异模板 ≤0.61，无纹章参照分
#   （闸门）0.850~0.912 vs 有纹章 0.351~0.382 —— 阈值沿用 0.80/0.42/0.50。
CORE_WINDOW = (32, 8, 96, 120)   # (x1, y1, x2, y2)，相对 100x140 窗口
BADGE_TPL_SHAPE = (140, 100)     # 标准徽章模板尺寸 (H, W)；异尺寸模板不切核心
DEFAULT_TH = {"top1": 0.80, "margin": 0.05,
              "badge_on_max": 0.42, "badge_off_min": 0.50}
_UNKNOWN_BASE = {"emblem_id": None, "name": "", "name3": "",
                 "score": 0.0, "margin": 0.0,
                 "has_emblem": None, "gate": None}


def load_frame(path):
    """B4（2026-09-07）：复用 phase_detect.load_frame（np.fromfile+imdecode +
    IOError 守卫）；旧版此函数丢掉 None 守卫（imdecode 失败静默返回 None，
    下游 _tpl 判空时语义不一致）。"""
    from phase_detect import load_frame as _pd_load_frame
    return _pd_load_frame(path)


def crop_badge(img, bx, by, window=None):
    """模板窗口裁剪（标定用；运行匹配走 _match_region）。"""
    w = window or WINDOW
    return img[by + w[1]:by + w[3], bx + w[0]:bx + w[2]]


def _nan0(v):
    """NaN 守卫（2026-09-05 C5）：平坦模板/空白窗口 TM_CCOEFF_NORMED 返回 NaN，
    与阈值比较恒 False → 静默未命中；统一转 0.0。"""
    return 0.0 if v != v else float(v)


def _region_of(img, bx, by, pad=None):
    px, py = pad or SEARCH_PAD
    x1, y1 = max(0, int(bx) - px), max(0, int(by) - py)
    x2, y2 = min(img.shape[1], int(bx) + px), min(img.shape[0], int(by) + py)
    return img[y1:y2, x1:x2]


def _match_region(img, bx, by, tpl, scales, pad=None):
    """在锚点 ±pad 的搜索区内滑动匹配，返回最大分（0~1）。超尺寸跳过。"""
    sub = _region_of(img, bx, by, pad)
    if sub.shape[0] < 40 or sub.shape[1] < 40:
        return 0.0
    best = 0.0
    for s in scales:
        tw = max(1, int(round(tpl.shape[1] * s)))
        th = max(1, int(round(tpl.shape[0] * s)))
        if th > sub.shape[0] or tw > sub.shape[1]:
            continue
        tt = cv2.resize(tpl, (tw, th)) if (tw, th) != tpl.shape[:2][::-1] else tpl
        r = cv2.matchTemplate(sub, tt, cv2.TM_CCOEFF_NORMED)
        best = max(best, _nan0(r.max()))
    return best


def _sim(win, tpl, scales):
    """窗口内匹配（兼容标定建议等场景）。"""
    if win.shape[0] < 40 or win.shape[1] < 40:
        return 0.0
    best = 0.0
    for s in scales:
        tw = max(1, int(round(tpl.shape[1] * s)))
        th = max(1, int(round(tpl.shape[0] * s)))
        if th > win.shape[0] or tw > win.shape[1]:
            continue
        t = cv2.resize(tpl, (tw, th)) if (tw, th) != tpl.shape[:2][::-1] else tpl
        r = cv2.matchTemplate(win, t, cv2.TM_CCOEFF_NORMED)
        best = max(best, _nan0(r.max()))
    return best


def _core_of(reg):
    """注册表的核心窗口：geometry.core 覆盖（标定时可写），默认 CORE_WINDOW。"""
    g = (reg or {}).get("geometry") or {}
    c = g.get("core")
    if isinstance(c, (list, tuple)) and len(c) == 4:
        return tuple(int(v) for v in c)
    return CORE_WINDOW


def _core_crop(tpl, core):
    """模板 → 核心子窗。非标准尺寸（旧库遗留模板）原样返回。"""
    if (core is None or tpl.shape[0] != BADGE_TPL_SHAPE[0]
            or tpl.shape[1] != BADGE_TPL_SHAPE[1]):
        return tpl
    x1, y1, x2, y2 = core
    return tpl[y1:y2, x1:x2]


def load_registry(quest_dir):
    """quests/<quest> 目录 → 注册表 dict（模板/参照解析为绝对路径）。无 → None。"""
    p = os.path.join(quest_dir, "emblems.json")
    if not os.path.exists(p):
        return None
    with open(p, "r", encoding="utf-8-sig") as f:
        reg = json.load(f)
    reg["_quest_dir"] = quest_dir    # 2026-09-05：供 card_find 读取关卡级几何
    core = _core_of(reg)
    for e in reg.get("emblems", []):
        fp = e.get("file", "")
        if not os.path.isabs(fp):
            fp = os.path.join(quest_dir, fp)
        e["_path"] = fp
        tpl = load_frame(fp) if os.path.exists(fp) else None
        e["_tpl"] = tpl
        e["_tpl_core"] = _core_crop(tpl, core) if tpl is not None else None
    for r in reg.get("no_emblem_refs", []):
        fp = r.get("file", "")
        if not os.path.isabs(fp):
            fp = os.path.join(quest_dir, fp)
        r["_path"] = fp
        ref = load_frame(fp) if os.path.exists(fp) else None
        r["_ref"] = ref
        r["_ref_core"] = _core_crop(ref, core) if ref is not None else None
    return reg


def _th(reg):
    th = dict(DEFAULT_TH)
    rth = (reg or {}).get("threshold") or {}
    for k in ("top1", "margin", "badge_on_max", "badge_off_min"):
        v = rth.get(k)
        if v is not None:
            th[k] = float(v)
    scales = rth.get("scales") or list(DEFAULT_SCALES)
    return th, [float(s) for s in scales]


def classify_badge(img, bx, by, color, reg):
    """单槽分类。返回 {emblem_id(token|None), name, name3, score, margin,
    has_emblem(bool|None), gate(分数|None)}。
    v4（2026-09-05）：核心窗口匹配——模板/参照取 _tpl_core/_ref_core
    （立绘主体子窗，去边缘 UI 干扰；实测见 CORE_WINDOW 注释）。"""
    out = dict(_UNKNOWN_BASE)
    if not reg:
        return out
    th, scales = _th(reg)
    noem = next((r for r in reg.get("no_emblem_refs", [])
                 if r.get("color") == color
                 and (r.get("_ref_core") if r.get("_ref_core") is not None
                      else r.get("_ref")) is not None),
                None)
    emblems = [e for e in reg.get("emblems", [])
               if e.get("color") == color
               and (e.get("_tpl_core") if e.get("_tpl_core") is not None
                    else e.get("_tpl")) is not None]
    # 第0层：无纹章闸门
    if noem is not None:
        ref = (noem["_ref_core"] if noem.get("_ref_core") is not None
               else noem["_ref"])
        g = _match_region(img, bx, by, ref, scales)
        out["gate"] = round(g, 3)
        if g >= th["badge_off_min"]:
            out.update(has_emblem=False, score=round(g, 3), margin=round(g, 3))
            return out
        if g <= th["badge_on_max"]:
            out["has_emblem"] = True
        elif not emblems:
            # 不确定且无模板 → 保守判无纹章（有模板时交给第1层复核）
            out.update(has_emblem=False)
            return out
    # 第1层：token 区分（同色多纹章时才需要）
    if emblems:
        scored = [(_match_region(img, bx, by,
                                 e["_tpl_core"] if e.get("_tpl_core") is not None
                                 else e["_tpl"], scales), e)
                  for e in emblems]
        scored.sort(key=lambda kv: kv[0], reverse=True)
        top1, best = scored[0]
        margin = top1 - scored[1][0] if len(scored) > 1 else top1
        if top1 >= th["top1"] and margin >= th["margin"]:
            out.update(emblem_id=best.get("id") or best.get("token"),
                       name=best.get("name", ""), name3=best.get("name3", ""),
                       has_emblem=True, score=round(top1, 3),
                       margin=round(margin, 3))
            return out
        # 模板未命中：如实报告最强分（不再吞成 0.0 —— 2026-09-05 诊断改进）
        if out["has_emblem"] is None:
            out["has_emblem"] = False
        out["score"] = round(top1, 3)
        out["margin"] = round(margin, 3)
    elif out["has_emblem"] is None:
        out["has_emblem"] = False
    return out


def locate_badge(img, bx, by, color, reg, min_score=0.55):
    """纹章徽章浮动定位（2026-09-04 月光 2T 现场：徽章随卡面浮动，固定锚点窗口
    可能恰好切掉徽章——红A 徽章实测在 (846,441)，锚点窗差 1px → 整窗全空
    score 0.000 → 纹章 A 未识别 → 出卡只解析 2 张 → rc=6 "fewer_than_3"）。
    在该卡上方区域 (bx±200, by-110..by+70) 用注册表模板（v4：核心窗口子模板）
    滑窗定位徽章真实位置。返回 (best_x, best_y, best_emblem_dict|None, score)
    或 None。"""
    if not reg:
        return None
    x1, y1 = max(0, bx - 200), max(0, by - 110)
    x2, y2 = min(1600, bx + 200), min(900, by + 70)
    region = img[y1:y2, x1:x2]
    if region.size == 0:
        return None
    best = (0.0, None, None)
    best_noem = (0.0, None, None)

    def _scan(tpl, core_x=0, core_y=0):
        """区域滑窗匹配；返回 (分, 窗口锚点)。锚点 = 模板左上角 + 偏移到
        100x140 窗口锚点（48,80）：核心子窗偏移 (48-core_x1, 80-core_y1)。"""
        if region.shape[0] < tpl.shape[0] or region.shape[1] < tpl.shape[1]:
            return None
        res = cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED)
        if res.size and not np.isfinite(res).all():
            return None          # NaN（平坦模板/空白区）→ 本模板不参与定位
        _, mx, _, mxl = cv2.minMaxLoc(res)
        ax = x1 + mxl[0] + (48 - core_x)
        ay = y1 + mxl[1] + (80 - core_y)
        return (float(mx), (ax, ay))

    core = _core_of(reg)
    for e in reg.get("emblems", []):
        if e.get("color") != color:
            continue
        tpl = (e.get("_tpl_core") if e.get("_tpl_core") is not None
               else e.get("_tpl"))
        if tpl is None:
            continue
        is_core = tpl is e.get("_tpl_core")
        hit = _scan(tpl, *(core[:2] if is_core else (0, 0)))
        if hit and hit[0] > best[0]:
            best = (hit[0], hit[1], e)
    for r in reg.get("no_emblem_refs", []):
        if r.get("color") != color:
            continue
        ref = (r.get("_ref_core") if r.get("_ref_core") is not None
               else r.get("_ref"))
        if ref is None:
            continue
        is_core = ref is r.get("_ref_core")
        hit = _scan(ref, *(core[:2] if is_core else (0, 0)))
        if hit and hit[0] > best_noem[0]:
            best_noem = (hit[0], hit[1], None)
    cand = best if best[0] >= best_noem[0] else best_noem
    if cand[0] >= min_score and cand[1] is not None:
        return (cand[1][0], cand[1][1], cand[2], cand[0])
    return None


def classify_frame(img, reg, badges=None):
    """整帧逐槽浏览（颜色无关；不做闸门）。badges=[[bx,by]x5]。v4：核心窗口。"""
    out = {}
    if not reg:
        return out
    emblems = [e for e in reg.get("emblems", [])
               if (e.get("_tpl_core") if e.get("_tpl_core") is not None
                   else e.get("_tpl")) is not None]
    th, scales = _th(reg)
    for i, (bx, by) in enumerate(badges or [], 1):
        res = dict(_UNKNOWN_BASE)
        scored = [(_match_region(img, bx, by,
                                 e["_tpl_core"] if e.get("_tpl_core") is not None
                                 else e["_tpl"], scales), e)
                  for e in emblems]
        scored.sort(key=lambda kv: kv[0], reverse=True)
        if scored:
            top1, best = scored[0]
            margin = top1 - scored[1][0] if len(scored) > 1 else top1
            if top1 >= th["top1"] and margin >= th["margin"]:
                res.update(emblem_id=best.get("id") or best.get("token"),
                           name=best.get("name", ""), name3=best.get("name3", ""),
                           has_emblem=True, score=round(top1, 3),
                           margin=round(margin, 3))
            else:
                res["score"] = round(top1, 3)
                res["margin"] = round(margin, 3)
        out[i] = res
    return out


# ---- 标定辅助 ----
def suggest_from_legacy(img, bx, by, legacy_emblems_dir, window=None):
    """与 gui/card_refs/emblems.json 手工模板匹配（仅建议，返回 name）。"""
    idx = os.path.join(legacy_emblems_dir, "emblems.json")
    if not os.path.exists(idx):
        return None
    with open(idx, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    cands = []
    for color, items in data.items():
        if not isinstance(items, list):
            continue
        for it in items:
            fp = os.path.join(legacy_emblems_dir, it.get("file", ""))
            if not os.path.exists(fp):
                continue
            tpl = load_frame(fp)
            win = crop_badge(img, bx, by, window)
            sc = _sim(win, tpl, DEFAULT_SCALES)
            cands.append((sc, color, it.get("label"), it.get("name")))
    cands.sort(key=lambda kv: kv[0], reverse=True)
    if not cands:
        return None
    top = cands[0]
    if top[0] >= 0.90 and (len(cands) < 2 or top[0] - cands[1][0] >= 0.05):
        return {"score": round(top[0], 3), "color": top[1],
                "label": top[2], "name": top[3]}
    return None


def _write_png(fp, buf):
    """PNG 落盘：走 `builtins.open`，而**不要**用 `ndarray.tofile`。

    ★2026-09-21 A3：`ndarray.tofile()` 既不经过 `builtins.open` 也不经过
    `os.*`，因此**绕过 exe 版 entry.patch_paths 的 BUNDLE→HOME 路径映射**
    （且 ndarray 是 C 类型，无法 monkeypatch）。后果与 os.replace 双参数 bug
    同源：纹章模板 PNG 会被写进 _MEIPASS（退出即随临时目录消失），新建关卡
    时直接报 FileNotFoundError。
    """
    with open(fp, "wb") as f:
        f.write(buf.tobytes())


def save_template(quest_dir, emblem_id, img, bx, by, window=None):
    os.makedirs(os.path.join(quest_dir, "emblems"), exist_ok=True)
    win = crop_badge(img, bx, by, window)
    fp = os.path.join(quest_dir, "emblems", emblem_id + ".png")
    ok, buf = cv2.imencode(".png", win)
    if not ok:
        raise IOError("imencode failed: %s" % fp)
    _write_png(fp, buf)
    return os.path.relpath(fp, quest_dir)


def save_no_emblem_ref(quest_dir, color, img, bx, by, window=None):
    os.makedirs(os.path.join(quest_dir, "noem"), exist_ok=True)
    win = crop_badge(img, bx, by, window)
    fp = os.path.join(quest_dir, "noem", color + "_ref.png")
    ok, buf = cv2.imencode(".png", win)
    if not ok:
        raise IOError("imencode failed: %s" % fp)
    _write_png(fp, buf)
    return os.path.relpath(fp, quest_dir)


def save_registry(quest_dir, reg):
    os.makedirs(quest_dir, exist_ok=True)
    with open(os.path.join(quest_dir, "emblems.json"), "w",
              encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2)

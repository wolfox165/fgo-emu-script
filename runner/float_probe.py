# -*- coding: utf-8 -*-
"""float_probe：纹章徽章浮动证据测量（只读诊断，2026-09-05）。

背景：月光关首回合出卡 2/3 中断（loop_20260904_072434/_hand.png）——
槽4 红卡徽章未识别。固定锚点 (1215,515) 直接匹配 <0.5，locate_badge 滑窗找到
(1218,511) 但命中仅 0.678 < 0.72 直采阈值（且 <0.80 top1）→ 徽章明明在窗内却
判"无纹章"。同帧实测徽章窗口内容：角色立绘与模板一致，但窗口左侧多了橙色
暴击星小图标 + 数 px 偏移，整窗相关被压到 0.678。

本工具对一组卡牌选择帧逐槽测量：固定锚点分数 / 滑动定位最佳位置与分数 /
相对锚点偏移 (dx,dy)。输出 JSON 证据表（含 per-slot 的模板分对手表），
供阈值与"核心窗口"设计使用——不修改任何运行逻辑。

用法：
  py -3.10 -X utf8 runner/float_probe.py --quest quests/月光学姐杀狐2T \\
      --frames <png...> [--out work/float_evidence.json] [--verbose]
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quest_emblem as QE  # noqa: E402
from phase_detect import load_frame  # noqa: E402


def scan_slot(img, bx, by, color, reg, scales=None, pad=None, core=None):
    """单槽全区域扫描（含核心窗口模式）。

    返回 dict: {anchor_score, best: {x, y, score, template}, candidates:[...]}
    core = (dx1, dy1, dx2, dy2) 相对模板窗口(100x140)的子窗；None=整窗。
    """
    th, scales = QE._th(reg)
    px, py = pad or (200, 160)   # x ±200 / y -160..+80（比 locate_badge 更宽，测量用）
    x1, y1 = max(0, bx - px), max(0, by - py)
    x2, y2 = min(img.shape[1], bx + px), min(img.shape[0], by + 80)
    region = img[y1:y2, x1:x2]
    if region.size == 0:
        return None
    anchor_scr = 0.0
    cands = []
    for e in reg.get("emblems", []):
        tpl = e["_tpl"]
        if tpl is None or e.get("color") != color:
            continue
        if core is not None:
            tpl = tpl[core[1]:core[3], core[0]:core[2]]
        if tpl.shape[0] > region.shape[0] or tpl.shape[1] > region.shape[1]:
            continue
        best = (0.0, None)
        for s in scales:
            tw = max(1, int(round(tpl.shape[1] * s)))
            thh = max(1, int(round(tpl.shape[0] * s)))
            if thh > region.shape[0] or tw > region.shape[1]:
                continue
            t = cv2.resize(tpl, (tw, thh)) if (tw, thh) != tpl.shape[:2][::-1] else tpl
            res = cv2.matchTemplate(region, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, mxl = cv2.minMaxLoc(res)
            if mx > best[0]:
                best = (float(mx), (x1 + mxl[0] + tw // 2, y1 + mxl[1] + thh // 2))
        if best[1] is not None:
            cands.append({"template": e.get("id"),
                          "color_matched": e.get("color"),
                          "score": round(best[0], 3),
                          "x": best[1][0], "y": best[1][1],
                          "dx": best[1][0] - bx, "dy": best[1][1] - by})
    # 固定锚点分数（多尺度整窗；与 locate_badge 同款几何，便于对比）
    try:
        anchor_scr = QE._match_region(img, bx, by, reg["emblems"][0]["_tpl"],
                                      scales)
    except Exception:
        anchor_scr = 0.0
    best = max(cands, key=lambda c: c["score"]) if cands else None
    return {"anchor_x": bx, "anchor_y": by,
            "anchor_score": round(anchor_scr, 3) if anchor_scr else 0.0,
            "best": best, "candidates": cands}


def main():
    ap = argparse.ArgumentParser(description="纹章徽章浮动证据测量（只读）")
    ap.add_argument("--quest", required=True, help="quest 目录")
    ap.add_argument("--frames", nargs="+", required=True, help="卡牌选择帧 PNG")
    ap.add_argument("--out", default="work/float_evidence.json")
    ap.add_argument("--core", default=None,
                    help='核心窗口 "x1,y1,x2,y2"（模板窗口内子窗；默认整窗）')
    args = ap.parse_args()
    reg = QE.load_registry(args.quest)
    if reg is None:
        print("注册表不存在: %s" % args.quest)
        return 1
    core = None
    if args.core:
        core = tuple(int(v) for v in args.core.split(","))
    badges = (reg.get("geometry") or {}).get("badges_abs")
    if not badges or len(badges) != 5:
        print("注册表无 badges_abs 几何")
        return 1
    evid = {"quest": os.path.basename(os.path.abspath(args.quest)),
            "core": list(core) if core else None,
            "frames": []}
    import card_find as CF  # noqa: 局部导入防循环
    for fp in args.frames:
        img = load_frame(fp)
        cards = CF.find_cards(img)   # 只取颜色（无 quest=legacy 路径）
        slots = []
        for i in range(1, 6):
            s = next((c for c in cards if c["slot"] == i), None)
            color = s["color"] if s else "none"
            rec = {"slot": i, "color": color,
                   "anchors": scan_slot(img, badges[i - 1][0], badges[i - 1][1],
                                        color, reg, core=core) if color != "none"
                   else None}
            slots.append(rec)
        evid["frames"].append({"file": os.path.basename(fp), "slots": slots})
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(evid, f, ensure_ascii=False, indent=1)
    # 摘要打印
    print("frames=%d -> %s" % (len(evid["frames"]), args.out))
    for fr in evid["frames"]:
        for sl in fr["slots"]:
            a = sl["anchors"]
            if not a or not a["best"]:
                continue
            b = a["best"]
            print("%-34s s%d %-5s best=%.3f @(%d,%d) d=(%+d,%+d)"
                  % (fr["file"], sl["slot"], sl["color"], b["score"],
                     b["x"], b["y"], b["dx"], b["dy"]))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

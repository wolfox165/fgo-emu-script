# -*- coding: utf-8 -*-
"""纹章库匹配：屏幕纹章区 vs Chaldea 指令纹章图标库（230 枚）。

匹配算法：alpha 蒙版 TM_CCORR_NORMED 多尺度搜索（对缩放/小位移鲁棒；
已验证：两枚基准均正确排名第1，得分 0.973/0.971；次名 0.903/0.955）。
注（2026-09-07 修正 docstring）：文档早期宣称"直方图粗筛→精细"两级，
实际从未实现且已废弃（全库精细匹配对 230 枚可接受，直方图粗筛会把真身排到
-0.2 位——已踩坑）。

库路径：gui/card_refs/chaldea/（codes.json + icons/，由 build_chaldea_lib.py 生成）
中文名：gui/card_refs/chaldea/cn_names.json（日文名→国服名，缺失回退日文前3字）

用法：
  from emblem_match import find_best
  score, cid, cn_name = find_best(screen_emblem_crop)
"""
import json
import os

import cv2
import numpy as np

LIB_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "gui", "card_refs", "chaldea")
# 宽缩放档：徽章在补丁中占比 0.35~1.2 全覆盖（紧凑模板最优 ~0.6，小补丁 ~0.4）
SCALES = (0.35, 0.40, 0.45, 0.50, 0.60, 0.70, 0.80, 1.00, 1.20)
NAME_MIN = 0.92    # 精细匹配置信门槛（>= 才用库名）
MARGIN_MIN = 0.015  # 与次名差值门槛（>= 才用库名；实测聚类：真身参考
                    # 0.016~0.07，相近误配 ≤0.004——2026-08-31 新关五卡实测）

_codes = None      # [{id, nameJa, icon}]
_cn_names = None   # {ja: cn}
_cache = {}        # icon path -> (bgr, alpha)


def _load_codes():
    global _codes
    if _codes is None:
        p = os.path.join(LIB_DIR, "codes.json")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                _codes = json.load(f)
        else:
            _codes = []
    return _codes


def _load_cn():
    global _cn_names
    if _cn_names is None:
        p = os.path.join(LIB_DIR, "cn_names.json")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8-sig") as f:
                _cn_names = json.load(f)
        else:
            _cn_names = {}
    return _cn_names


def _asset(icon):
    """加载图标：去透明 bbox（缓存）。"""
    path = os.path.join(LIB_DIR, "icons", icon)
    if path not in _cache:
        # 2026-09-13 修 #19：统一走 phase_detect.load_frame_alpha（np.fromfile +
        # imdecode，保留 alpha）——工程约定（KB 教训#3/B4）不使用 cv2.imread。
        try:
            from phase_detect import load_frame_alpha
            im = load_frame_alpha(path)
        except Exception:
            im = None
        if im is None:
            _cache[path] = None
        else:
            if im.shape[2] == 4:
                a = im[..., 3:4]
                bgr = im[..., :3]
            else:
                a = np.full(im.shape[:2] + (1,), 255, np.uint8)
                bgr = im
            ys, xs = np.where(a[..., 0] > 10)
            if len(xs) == 0:
                _cache[path] = None
            else:
                bgr = bgr[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
                a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
                _cache[path] = (bgr, a)
    return _cache[path]


def masked_score(screen, bgr, a):
    """alpha 蒙版多尺度匹配（生产 + benchmark 共用，2026-09-07 B3 合并，
    消除 benchmark 独立 SCALES 发散的漂移风险）。"""
    best = 0.0
    sf = screen.astype(np.float32)
    for s in SCALES:
        h = max(8, int(bgr.shape[0] * s))
        w = max(8, int(bgr.shape[1] * s))
        t = cv2.resize(bgr, (w, h), interpolation=cv2.INTER_AREA)
        tm = (cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA)
              .astype(np.float32) / 255.0)
        if h > screen.shape[0] or w > screen.shape[1]:
            continue
        r = cv2.matchTemplate(sf, t.astype(np.float32),
                              cv2.TM_CCORR_NORMED, mask=tm)
        best = max(best, float(r.max()))
    return best


def find_best(screen):
    """返回 (score, code_id, name3) 或 (0, None, '')。

    注意：screen 必须是**紧密纹章裁剪**（徽章占大部分区域，如卡牌右上
    角的徽章本体 ~95x110）。大区域（含大量卡面艺术/白发）会与立绘类
    图标产生 0.97+ 的伪匹配（实测 8401410 白发纹章在卡面头发上 0.979），
    因此本函数只对紧密模板可靠；整卡区域请走 A/B/C 会话登记。
    全库精细匹配（无粗筛：直方图预筛会把真身排到 -0.2 位——已踩坑）。
    置信规则：top1 >= NAME_MIN 且 与 top2 差值 >= MARGIN_MIN 才返回名字，
    否则返回 (0, None, '')（调用方走 A/B/C 兜底，防止相近图案误配）。"""
    scored = []
    for it in _load_codes():
        asset = _asset(it["icon"])
        if asset is None:
            continue
        bgr, a = asset
        cn = _load_cn().get(it["nameJa"], it["nameJa"])
        scored.append((masked_score(screen, bgr, a), it["id"], str(cn)[:3]))
    scored.sort(reverse=True)
    if len(scored) >= 2:
        top, top2 = scored[0], scored[1]
        if top[0] < NAME_MIN or (top[0] - top2[0]) < MARGIN_MIN:
            return 0.0, None, ""
        return top
    return (0.0, None, "") if not scored else scored[0]

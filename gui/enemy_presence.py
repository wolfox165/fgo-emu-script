# -*- coding: utf-8 -*-
"""敌方存活检测：顶部血条"名字文本"SAD 匹配（名字在=该敌存活）。

为什么用名字而不是整条血条：
- 同类型敌人（如 魔偶B / 魔偶A）血条几乎全同（徽章/红条/数值），TM_CCOEFF
  交叉匹配 0.954 无法区分（2026-08-31 实测）；
- 名字子图 SAD 判别干净：同名 ≈0、同前缀只差 1 字 ≈20.7、异名 ≈59（阈值 12）；
- 名字文本的 x 位置会随敌人数变化（死敌移除后剩余血条整体重排），因此
  全顶栏 x 滑动扫描，y 固定（血量条条带 y25..48 恒定）。

模板：gui\\enemy_refs\\enemy_N.png = 第 N 个敌人的名字文本裁剪
（本关：敌1=魔偶B 敌2=水晶魔偶 敌3=魔偶A；换 Quest 需重采，见 calib 流程）。
"""
import os

import numpy as np

NAME_Y = (25, 48)          # 名字文本条带 y 范围（1600x900）
NAME_X_RANGE = (20, 1450)  # 扫描范围
NAME_SAD_TH = 12.0         # 平均绝对差阈值：<=12 视为命中

_tpls = None


def _load():
    """加载 {k: name_crop}；无模板返回 {}。"""
    global _tpls
    if _tpls is None:
        from phase_detect import load_frame
        _tpls = {}
        for k in (1, 2, 3):
            p = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "enemy_refs", "enemy_%d.png" % k)
            if os.path.exists(p):
                try:
                    _tpls[k] = load_frame(p)
                except Exception:
                    pass
    return _tpls


def _min_sad(img, name):
    """名字模板在顶栏 x 滑动的平均绝对差最小值（y 固定 NAME_Y）。

    2026-09-13 修 #19：扫描区间为空（模板比可用带还宽/图像过小）时返回 **0.0**
    （=命中，保守判"存活"），与 docstring"模板缺失/异常时保守视为存活"一致；
    旧实现返回 999.0 → detect_enemies 判该敌已死（方向相反，GUI 会显示错）。"""
    y1, y2 = NAME_Y
    h, w = img.shape[:2]
    x0, x1r = NAME_X_RANGE
    th, tw = name.shape[:2]
    best = None
    for x in range(x0, min(x1r, w - tw)):
        sub = img[y1:y2, x:x + tw].astype(np.int16)
        if sub.shape[0] != th or sub.shape[1] != tw:
            continue
        d = float(np.abs(sub - name.astype(np.int16)).mean())
        if best is None or d < best:
            best = d
    return best if best is not None else 0.0


def detect_enemies(img):
    """返回 {1: bool, 2: bool, 3: bool}（True=存活）。
    模板缺失/异常时保守视为存活（宁可默认敌3，不做无谓跳过）。"""
    tpls = _load()
    out = {}
    for k in (1, 2, 3):
        name = tpls.get(k)
        if name is None:
            out[k] = True
            continue
        out[k] = _min_sad(img, name) <= NAME_SAD_TH
    return out

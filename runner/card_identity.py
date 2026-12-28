# -*- coding: utf-8 -*-
"""S4-D1：卡身份聚类（纯视觉，不读内存）。

## 目标

"这张卡是谁的哪一张"——现在的 `pick` 只能按**颜色**选（`role=color`），
或按纹章字母（`badge`，依赖徽章检测）。若能从**卡面立绘本身**判定身份，
就能写"打从者 A 的蓝卡"，也让"缺卡就停"的判断更有依据。

## 做法（MASH/`fgo-py` 的路子，但先只做聚类这一层）

1. 按 `keymap.card_slots_layout.cards` 切出 5 张卡的 ROI；
2. 两两做**灰度 NCC + 位移搜索**（±`MAX_SHIFT`），得到相似度矩阵；
3. 阈值 0.75 做并查集合并 → 聚类；
4. 规则校验：同一簇内的卡**颜色必须一致**（颜色是独立检测出来的，
   两者矛盾说明聚类或颜色错了）；每簇大小 ≤ 3 是"一个从者最多 3 张卡"的
   弱上界，超出只标 `suspect`，不阻断。

## 为什么只切上半张

卡的下半是"生命/宝具%"数值区，**同一张卡不同回合会变**（NP 40% → 60%）。
拿全卡做 NCC 会把"同一张卡"因为数值不同而拆开。所以 ROI 只取立绘带
（`y0 = cy - 215` 到 `cy + 120`），数值区不参与匹配。

## 边界

- 这是**聚类**，不是识别：它只知道"这两张是同一张卡"，不知道"这是谁"。
  要叫出从者名得靠 S4-D2（资产库）或纹章字母。
- 阈值来自实测（见 `tests/test_card_identity.py` 的 15 张真机卡），
  换分辨率/改卡面 UI 需要重标。
"""
import os

#: ROI：以卡槽中心为准，只取立绘带（避开数值区）
HALF_W = 110
UP = 215
DOWN = 120
#: 位移搜索上限（px）
MAX_SHIFT = 8
#: 聚类阈值。真机实测（3 手 15 张，见 tests/test_card_identity.py）：
#: **同一张卡（同从者同色）0.832~0.954；不同卡 ≤0.780** → 0.75 两侧都有余量。
#: 若只按"同从者"聚类（不分色），会到 0.9 以上（同立绘不同色）——所以身份
#: 必须带上颜色，颜色另由 card_find 检测。
NCC_TH = 0.75


def _load(path):
    import numpy as np
    import cv2
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise IOError("cannot read image: %s" % path)
    return img


def card_roi(img, cx, cy, half_w=None, up=None, down=None):
    """按卡槽中心切立绘带；越界自动裁到画面内。"""
    half_w = HALF_W if half_w is None else half_w
    up = UP if up is None else up
    down = DOWN if down is None else down
    h, w = img.shape[:2]
    x1, x2 = max(0, int(cx) - half_w), min(w, int(cx) + half_w)
    y1, y2 = max(0, int(cy) - up), min(h, int(cy) + down)
    if x2 - x1 < 20 or y2 - y1 < 20:
        return None
    return img[y1:y2, x1:x2]


def gray(img):
    import cv2
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def ncc(a, b, max_shift=None):
    """灰度 NCC，**带位移搜索**。

    ★ 切片尺寸相同时 matchTemplate 只有**唯一**位置，等于零位移比较；
    手牌入场动画会让同一张卡在不同帧偏 2~6px，零位移下 0.93 会掉到 0.6 级。
    所以把 a 用 replicate 补边 max_shift，再让 b 在里面滑。
    """
    import cv2
    max_shift = MAX_SHIFT if max_shift is None else max_shift
    if a is None or b is None or a.size == 0 or b.size == 0:
        return 0.0
    ga, gb = gray(a).astype("float32"), gray(b).astype("float32")
    if ga.shape[0] > gb.shape[0] or ga.shape[1] > gb.shape[1]:
        pass
    else:
        ga, gb = gb, ga          # ga 必须是较大的那块（被搜索的图）
    if ga.shape[0] < gb.shape[0] or ga.shape[1] < gb.shape[1]:
        return 0.0
    pad = int(max_shift)
    ga = cv2.copyMakeBorder(ga, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    res = cv2.matchTemplate(ga, gb, cv2.TM_CCOEFF_NORMED)
    v = float(res.max())
    return 0.0 if v != v else v


def similarity_matrix(crops, max_shift=None):
    """crops → (n, n) 对称相似度矩阵。"""
    n = len(crops)
    m = [[1.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            v = ncc(crops[i], crops[j], max_shift)
            m[i][j] = m[j][i] = v
    return m


def cluster(sim, th=None, keys=None):
    """并查集聚类。返回 [[idx...], ...]（按首元素排序）。

    `keys`：每张卡的附加身份键（这里就是**颜色**）。给了就要求"颜色相同"
    才允许合并——因为**同一从者的三种颜色是同一张立绘加色偏**，纯 NCC 会把
    它们并成一个大簇（实测把 3 色娄希并成 5 张一簇）。颜色由 `card_find`
    独立检测，两个通道互相校验。
    """
    th = NCC_TH if th is None else float(th)
    n = len(sim)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(n):
        for j in range(i + 1, n):
            if sim[i][j] < th:
                continue
            if keys is not None and keys[i] != keys[j]:
                continue
            union(i, j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return sorted(groups.values(), key=lambda g: g[0])


def check_clusters(groups, labels, max_per_servant=3):
    """规则校验：同簇颜色必须一致；簇大小 >3 标 suspect。

    labels: 与 crops 同序的 [{"color": "red", ...}, ...]（可缺省）
    """
    issues = []
    for gi, g in enumerate(groups):
        colors = {labels[i].get("color") for i in g
                  if i < len(labels) and labels[i].get("color")}
        if len(colors) > 1:
            issues.append({"cluster": gi, "why": "color_mixed",
                           "colors": sorted(colors), "members": g})
        if len(g) > max_per_servant:
            issues.append({"cluster": gi, "why": "suspect_too_big",
                           "size": len(g), "members": g})
    return issues


def load_hand_crops(frame_path, slots):
    """一张手牌帧 → 5 个 ROI（按 keymap 的卡槽中心）。"""
    img = _load(frame_path)
    out = []
    for cx, cy in slots:
        out.append(card_roi(img, cx, cy))
    return out


def main(argv=None):
    import argparse
    import json
    import sys
    ap = argparse.ArgumentParser(description="卡身份聚类（只看卡面立绘）")
    ap.add_argument("--frames", nargs="+", required=True,
                    help="手牌帧（card_select 截图），可多个")
    ap.add_argument("--report", help="输出 JSON 报告路径")
    ap.add_argument("--th", type=float, default=NCC_TH)
    args = ap.parse_args(argv)
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "gui"))
    import geom
    km = geom.load_keymap()
    slots = km["card_slots_layout"]["cards"]
    import card_find as CF
    crops, meta, colors = [], [], []
    for fp in args.frames:
        hand = load_hand_crops(fp, slots)
        img = _load(fp)
        detected = {c["slot"]: c for c in CF.find_cards(img)}
        for si, c in enumerate(hand, 1):
            if c is None:
                continue
            crops.append(c)
            got = detected.get(si) or {}
            colors.append(got.get("color"))
            meta.append({"file": os.path.basename(fp), "slot": si,
                         "color": got.get("color")})
    sim = similarity_matrix(crops)
    groups = cluster(sim, args.th, keys=colors)
    rep = {"frames": [os.path.basename(f) for f in args.frames],
           "cards": len(crops), "threshold": args.th,
           "clusters": [{"members": [meta[i] for i in g],
                         "size": len(g)} for g in groups]}
    print("卡片 %d 张 → %d 簇（NCC 阈值 %.2f，且要求颜色一致）"
          % (len(crops), len(groups), args.th))
    issues = check_clusters(groups, meta)
    if issues:
        for it in issues:
            print("  ⚠ 规则问题：%s" % it)
    for gi, g in enumerate(groups, 1):
        names = "、".join("%s#%d" % (meta[i]["file"].split("_")[0],
                                     meta[i]["slot"]) for i in g)
        print("  簇%d（%d）：%s" % (gi, len(g), names))
    if args.report:
        with open(args.report, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print("→ %s" % args.report)
    return 0


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

# -*- coding: utf-8 -*-
"""**敌方血条读取器**：读「场上现在还有几个敌人、各自在第几槽」，给 `select_enemy` 用。

## 为什么要有它

`select_enemy` 原来是**按 keymap 点固定像素**（`gui/keymap.json` 的
`enemy_targets.enemy_1/2/3`，2026-08-31 单关标定）。敌人一死，**槽位就空掉**，
`enemy_2` 这个固定坐标在只剩两敌时会点到空处 —— 2026-12-10 用户报的
「点第二面就不动了」就是这个（`index=2` 落到 0 号槽与 2 号槽之间的空白）。

## 判据：**槽位锚定 + 三证据投票**（2026-12-10 现场 12 帧实测）

血条**不随敌数重排**：三个槽位的几何是固定的（1600x900 基准像素）：

| 槽 | 左端 | 右端 | 宽 | 中心 cx |
|---|---|---|---|---|
| 1 | 108 | 279 | 172 | 193 |
| 2 | 420 | 591 | 172 | 505 |
| 3 | 732 | 903 | 172 | 818 |

（实测 `work/annotated_enemies.png` 红填充 `109..278 / 421..590 / 734..903`，
`work/_live/s0..s2` 两敌 `110..278 / 735..903` —— **只剩 1、3 槽**。）

每个槽位各自投三票，**任一票过门限即认为该槽有敌人**：

```python
gold: y41:46  |B-88|+|G-114|+|R-147| <= 30       # 血条上边框（金线）
red : y47:57  S>=120 & V>=110 & (H>=168 | H<=12)  # 血条填充（纯红）
```

**为什么不能只用红填充**：血量掉到 2% 或 Boss 帧里填充只剩几十像素
（实测 `temp/_probe/now2.png` 中槽 1 填充 14px、槽 3 填充 59px），
只认填充会把**活着的敌人读成没有** —— 而「空血但仍活着」恰恰是必须选中它的场景。
金线上边框**与血量无关**，只要敌人还在画面上就整条亮着（实测满血/空血都是 127–159px）。

**为什么不能只用白数字**：数字只在有伤害数字时才出现，且 `card_select`
阶段整屏会被卡面/特效盖住（实测 `work/_live/s3.png` 三槽白像素 181/161/171
但**全在卡面上**，不是血条）。白数字因此**只做加分，不做主判据**。

**槽位缺席即空槽**：某槽三票全灭 = 那里没有敌人（`prim` 实测 0.00），
不会因为读不出来就当成「不知道」——这是本模块与旧版最大的区别。

## 与「未知 ≠ 否定」的关系（S2-B6）

`detect()` 返回 `(spots, info)`：

- `spots` = 按 x 从左到右的 `[(cx, cy, (x0, x1)), ...]`，空表 = **这一帧没有任何敌人血条**；
- `info["why"]` 说明为什么空：`bad_img` / `no_roi` / `no_band` / `too_many` / `not_battle`。

★ **空表仍然必须 fail-closed**：调用方拿到 `[]` 只能报错停下，
绝不能退化成「点默认坐标」或「点第一行」。`select_enemy` 的相位闸门
（只认 command / card_select）是**第一道**防线，本模块是第二道。

特别地：**非战斗画面（演出/结算/卡面全屏）三票会全灭**，
`detect` 会返回空表 + `why="no_band"`。不要把它当「敌人全灭」。

## 已知边界（写下来免得以后当成 bug 修）

- **只认 1600x900 基准几何**。`slots` 存基准像素，运行时按帧宽等比缩放
  （与 `hud_wave` 同口径）；**没有验证过**非等比拉伸的帧（模拟器不会产生）。
- **2 敌 = 槽 1 + 槽 3**（中间空），实测于 `work/_live/s0..s2`。
  1 敌 = 只剩**最右槽**。这是游戏 HUD 的布局，不是我们选的。
- **点击落点仍用 keymap 的 y**：血条本身的 y≈52，但 2026-11-07 真机实测
  「点血条正下方会落在空隙里、不切目标」，可点的是立绘 (193,420)/(505,420)/(800,470)。
  所以本模块只负责**给出槽位 cx**，y 与 x 的微调由调用方决定
  （见 `docs/dev/HANDOFF_20261107_refactor_s1.md` §13.13）。
- **6 敌人布局未标定**：`slots` 只有三条，多出来的槽一律 `too_many` 全弃。

## 用法

```bash
py -3.10 -X utf8 runner/enemy_bars.py work/annotated_enemies.png   # 打印槽位读数
py -3.10 -X utf8 runner/enemy_bars.py work/_live/*.png -q          # 批量
```

退出码：0 = 至少读到一条；1 = 一条都没读到；6 = 参数/文件问题。
"""
import glob
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

#: 默认配置。与 `cv.json` 的 `enemy_bars` 段同名键，运行时由 `load_config()` 覆盖。
DEFAULTS = {
    # 三个槽位的 (左端, 右端)（1600x900 基准像素）。实测值，见模块 docstring 的表。
    "slots": ((108, 279), (420, 591), (732, 903)),
    # 金线上边框：血条顶部 y=41..46 的那条亮黄线，像素恒为 BGR≈(88,114,147)。
    "gold_band_y": (41, 46),
    "gold_tol": 30,
    # 红填充：只取填充那 10 行（47..57），避开上下暗棕边框与「充能」金色雪佛龙。
    "red_band_y": (47, 57),
    "red_min_s": 120,
    "red_min_v": 110,
    # 白数字（加分项，不做主判据）：血条下方的伤害/血量数字。
    "num_band_y": (45, 66),
    "num_min_s": 60,
    "num_min_v": 200,
    # —— 门限（按「槽宽 172px 里命中多少像素」的**比例**，不是绝对像素数）——
    # 主判据 gold|red 任一票的比例门限。实测：有敌人 0.29–0.86，空槽恒 0.00。
    # 下限 0.29 是 **Boss 槽**：血条左端被金色星形图标盖住，金线与红填充都被挡住
    # （temp/_probe/now2.png 槽 3 = 满血 1,471,393 却只有 gold 0.291 / red 0.343）。
    "prim_min_frac": 0.20,
    # gold / red 各自的独立门限（任一达标即可入围，主要给 trace 用）。
    "gold_min_frac": 0.15,
    "red_min_frac": 0.15,
    # 白数字比例门限：只用来给已入围的槽加分/写 trace，**不单独决定有敌人**。
    "num_min_frac": 0.10,
    # 槽宽容差：实测槽宽 172，留 ±12 给抗锯齿。
    "slot_pad": 12,
    # ——— 「目标标记」检测（2026-12-10 真机实测，**选敌后自检用**）———
    # 被选中的敌人身上会画一个「目标」标记：菱形双圈 + 中心「目标」二字，
    # 在**立绘胸口高度**（cy≈237），不在血条上（血条 y≈52）。
    # ★ 标记有**红/蓝两种配色**，与职阶无关：同一位置同一尺寸，只是色相不同，
    #   所以两个颜色必须取**并集**（只用任一色都会漏一半帧）。
    # ★ 不能用「职阶徽章的亮蓝描边」判选中：Saber/Caster 徽章本身就是蓝/青色
    #   星芒，会误报（2026-12-10 图像复核）。
    # 搜索窗（1600x900 基准像素）：x95..700 避开左侧 UI 条与右侧血条区，
    # y150..400 覆盖立绘胸口。窗内只找形状对得上的连通域。
    "marker_roi": (95, 150, 700, 400),
    # 三个槽的**标记锚点 x**（实测簇心 151 / 359 / 546，与血条中心 193/505/818 不同）
    "marker_cx": (151, 359, 546),
    # 簇心 x 与锚点的最大偏移；超过就不归任何槽（宁可不判，不猜）。
    "marker_dx_max": 110,
    # 红色：H<12 或 H>168（OpenCV 的 H 是 0..179）
    "marker_red_h": 12,
    "marker_red_s": 110,
    "marker_red_v": 120,
    # 蓝色：H 95..125
    "marker_blue_h": (95, 125),
    "marker_blue_s": 120,
    "marker_blue_v": 130,
    # 连通域形状门限（实测面积 1614~2822、高 82~100、宽 51~56）
    # ★ 2026-12-10 收紧：只给下限时，立绘/徽章/砖墙上的红块也能过（w30..82 h104..152），
    #   实测 11 张非战斗帧误报。菱形标记的尺寸是**双侧有界**的，所以上下界都要卡：
    #   9 张真值帧 w51..55 h82..100（含标记漂移到 dx=87 的 now3.png），留足余量取 44..64 / 78..118。
    "marker_min_area": 700,
    "marker_min_h": 78,
    "marker_max_h": 118,
    "marker_min_w": 44,
    "marker_max_w": 64,
    # 底端填充率：菱形下端是**尖角**（最底 5 行只占 0.05..0.11 宽），
    # 而立绘/砖墙/徽章的红块底部是**齐边**（0.35..0.65）。超过这个值就当"不是菱形尖角"丢掉。
    "marker_bot_frac": 0.30,
    # 形态学闭运算核（实测 5x5 能把双圈接成一个域）
    "marker_close": 5,
    # ——— 第二级（宽松）颜色门限：card_select 相位整屏被压暗 ~0.68 倍 ———
    # ★ 2026-12-10 真机实测：**同一枚标记**在 command 相位 V 峰值 254、在 card_select
    #   相位只有 179；S 几乎不变（213 vs 213），几何尺寸也一致（w52..56 / h97..100）。
    #   严格门限（blue_v=130）会把压暗后的标记切成碎片（h66..76、area 516..599），
    #   被 `marker_min_h=78` 挡掉 ⇒ card_select 里「点完读不到选中框」→ 三次重试后
    #   报 `select_enemy_not_selected`，**功能在选卡界面完全失效**。
    # 做法：先按严格门限读，**读不到才**退到宽松门限再读一次。串联而不是放宽单套门限，
    #   因为把 V 直接降到 80 会让 738 帧里 7 张非战斗帧冒出来（结算水晶/弹窗红框）。
    # 实测（8 张误报帧 + 6 张真值帧）：串联后误报 0 张、真值 6/6。
    "marker_blue_v_loose": 80,
    "marker_red_v_loose": 80,
    # ——— 「状态变化详细」弹窗标题带（2026-12-10 实测：白字占 0.159 / 没开恒 0.000）———
    "popup_band_y": (226, 244),
    "popup_band_x": (620, 980),
    "popup_white_min": 190,
    "popup_white_frac": 0.04,
}

_CFG_CACHE = {}


def _default_cfg():
    return dict(DEFAULTS)


def load_config(data=None):
    """读 `cv.json` 的 `enemy_bars` 段，回落到 `DEFAULTS`。

    与 `hud_wave.load_config` 同口径：单独读、不进 `PhaseConfig`。
    `slots` / `*_band_y` 保持 **1600x900 基准像素**（键名故意不叫 `*_region`：
    台账里 `*_region` 一律归一化坐标）。
    """
    import cv as cv_lib                                 # noqa: E402（延迟导入避免循环）

    data = data if data is not None else cv_lib.load()
    cfg = _default_cfg()
    block = (data or {}).get("enemy_bars") or {}
    if isinstance(block, dict):
        for k, v in block.items():
            if str(k).startswith("_"):
                continue
            if k in cfg:
                cfg[k] = v
    # 归一化：slots 一定是 [(int,int)] * 3；band 一定是 (int,int)
    slots = []
    for pair in (cfg.get("slots") or DEFAULTS["slots"]):
        try:
            a, b = int(round(float(pair[0]))), int(round(float(pair[1])))
        except (TypeError, ValueError, IndexError):
            slots = [tuple(p) for p in DEFAULTS["slots"]]
            break
        slots.append((a, b))
    if not slots:
        slots = [tuple(p) for p in DEFAULTS["slots"]]
    cfg["slots"] = tuple(slots)
    for k in ("gold_band_y", "red_band_y", "num_band_y"):
        b = cfg.get(k) or DEFAULTS[k]
        try:
            cfg[k] = (int(round(float(b[0]))), int(round(float(b[1]))))
        except (TypeError, ValueError, IndexError):
            cfg[k] = DEFAULTS[k]
    _mr = cfg.get("marker_roi") or DEFAULTS["marker_roi"]
    try:
        cfg["marker_roi"] = tuple(int(round(float(v))) for v in _mr)[:4]
        if len(cfg["marker_roi"]) != 4:
            raise ValueError
    except (TypeError, ValueError):
        cfg["marker_roi"] = DEFAULTS["marker_roi"]
    _mb = cfg.get("marker_blue_h") or DEFAULTS["marker_blue_h"]
    try:
        cfg["marker_blue_h"] = tuple(int(round(float(v))) for v in _mb)[:2]
        if len(cfg["marker_blue_h"]) != 2:
            raise ValueError
    except (TypeError, ValueError):
        cfg["marker_blue_h"] = DEFAULTS["marker_blue_h"]
    _mc = list(cfg.get("marker_cx") or DEFAULTS["marker_cx"])
    try:
        cfg["marker_cx"] = tuple(int(round(float(v))) for v in _mc)
    except (TypeError, ValueError):
        cfg["marker_cx"] = DEFAULTS["marker_cx"]
    for k in ("gold_tol", "red_min_s", "red_min_v", "num_min_s", "num_min_v",
              "slot_pad", "marker_red_h", "marker_red_s", "marker_red_v",
              "marker_blue_s", "marker_blue_v", "marker_dx_max",
              "marker_blue_v_loose", "marker_red_v_loose",
              "marker_min_area", "marker_min_h", "marker_max_h",
              "marker_min_w", "marker_max_w", "marker_close"):
        try:
            cfg[k] = int(cfg[k])
        except (TypeError, ValueError):
            cfg[k] = DEFAULTS[k]
    try:
        cfg["marker_bot_frac"] = float(cfg["marker_bot_frac"])
    except (TypeError, ValueError):
        cfg["marker_bot_frac"] = DEFAULTS["marker_bot_frac"]
    _px = cfg.get("popup_band_x") or DEFAULTS["popup_band_x"]
    try:
        cfg["popup_band_x"] = (int(round(float(_px[0]))), int(round(float(_px[1]))))
    except (TypeError, ValueError, IndexError):
        cfg["popup_band_x"] = DEFAULTS["popup_band_x"]
    _py = cfg.get("popup_band_y") or DEFAULTS["popup_band_y"]
    try:
        cfg["popup_band_y"] = (int(round(float(_py[0]))), int(round(float(_py[1]))))
    except (TypeError, ValueError, IndexError):
        cfg["popup_band_y"] = DEFAULTS["popup_band_y"]
    for k in ("popup_white_min",):
        try:
            cfg[k] = int(cfg[k])
        except (TypeError, ValueError):
            cfg[k] = DEFAULTS[k]
    for k in ("prim_min_frac", "gold_min_frac", "red_min_frac", "num_min_frac",
              "popup_white_frac"):
        try:
            cfg[k] = float(cfg[k])
        except (TypeError, ValueError):
            cfg[k] = DEFAULTS[k]
    return cfg


def _masks(img, cfg):
    """在 **1600x900 基准帧**上算三张列掩码，供各槽切片。

    调用方必须先保证 `img` 已经是基准尺寸（`detect` 里做了 resize）。

    返回 `(gold_cols, red_cols, num_cols)`，每个都是长度 = 1600 的 bool 数组。
    """
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    b = img[:, :, 0].astype(np.int32)
    g = img[:, :, 1].astype(np.int32)
    r = img[:, :, 2].astype(np.int32)
    gy0, gy1 = cfg["gold_band_y"]
    tol = cfg["gold_tol"]
    gold = (np.abs(b - 88) + np.abs(g - 114) + np.abs(r - 147)) <= tol
    gold_cols = gold[gy0:gy1, :].sum(axis=0) >= 1

    ry0, ry1 = cfg["red_band_y"]
    red = (((hsv[:, :, 0] >= 168) | (hsv[:, :, 0] <= 12))
           & (hsv[:, :, 1] >= cfg["red_min_s"])
           & (hsv[:, :, 2] >= cfg["red_min_v"]))
    # 列内至少 80% 的行是填充才认（填充带高 10 行 → 8 行）
    need = max(1, int(round((ry1 - ry0) * 0.8)))
    red_cols = red[ry0:ry1, :].sum(axis=0) >= need

    ny0, ny1 = cfg["num_band_y"]
    num = ((hsv[:, :, 1] <= cfg["num_min_s"])
           & (hsv[:, :, 2] >= cfg["num_min_v"]))
    num_cols = num[ny0:ny1, :].sum(axis=0) >= 3
    return gold_cols, red_cols, num_cols


def _slot_fracs(gold_cols, red_cols, num_cols, x0, x1, pad):
    """一个槽位里三路证据各占多少（0..1）。分母是槽宽（+pad 不参与分母）。"""
    a = max(0, x0 - pad)
    b = min(len(gold_cols), x1 + pad + 1)
    if b <= a:
        return 0.0, 0.0, 0.0
    w = float(max(1, x1 - x0 + 1))
    g = float(gold_cols[a:b].sum()) / w
    r = float(red_cols[a:b].sum()) / w
    n = float(num_cols[a:b].sum()) / w
    return g, r, n


def detect(img, cfg=None, info=None):
    """读槽位，按 x 从左到右返回 `([(cx, cy, (x0, x1)), ...], info)`。

    `cx/cy` 是 1600x900 基准像素坐标（与 `keymap.json` 同口径）。
    `cy` 取**血条带竖直中点**（≈52）；它**不是**可点中的立绘点，见模块 docstring。

    `info` 里始终写入 `why` 与 `slots`（每槽的 `(gold, red, num, alive)` 明细），
    供 trace / 排障用。空表原因：`bad_img` / `no_roi` / `no_band` / `too_many` / `not_battle`。

    **空表是「这一帧没有任何敌人血条」，不是「可以随便点」**——调用方必须 fail-closed。
    """
    cfg = cfg or load_config()
    why = info if info is not None else {}
    try:
        if img is None or getattr(img, "ndim", 0) < 2 or img.size == 0:
            why["why"] = "bad_img"
            return []
        h, w = img.shape[:2]
        if h <= 0 or w <= 0:
            why["why"] = "bad_img"
            return []
        slots = cfg["slots"]
        if len(slots) > 3:
            why["why"] = "too_many"
            return []
        # ★ 2026-12-10 实测：0.6 倍降采样的帧（960x540）里血条只剩 6 行，
        #   「y47:57 里 8/10 行都是红」这个判据**根本无法成立**（实测 0.00）。
        #   所以先把帧升回 1600x900 基准再判 —— 金线仍是 1 行、红填充仍是 10 行，
        #   判据原样可用（实测 s0_small 升采样后 gold 命中 121 列、red 命中 170 列）。
        if (w, h) != (1600, 900):
            img = cv2.resize(img, (1600, 900), interpolation=cv2.INTER_LINEAR)
        gold_cols, red_cols, num_cols = _masks(img, cfg)
        if not (gold_cols.any() or red_cols.any()):
            why["why"] = "no_band"        # 整帧连一条金线/红填充都没有 → 不是战斗面
            return []
        rows = []
        for i in range(len(slots)):
            x0, x1 = slots[i]
            g, r, n = _slot_fracs(gold_cols, red_cols, num_cols, x0, x1,
                                  cfg["slot_pad"])
            prim = max(g, r)
            alive = prim >= cfg["prim_min_frac"]
            rows.append((x0, x1, g, r, n, prim, alive))
        why["slots"] = [dict(slot=i + 1, x0=r[0], x1=r[1],
                             gold=round(r[2], 3), red=round(r[3], 3),
                             num=round(r[4], 3), prim=round(r[5], 3),
                             alive=bool(r[6])) for i, r in enumerate(rows)]
        live = [r for r in rows if r[6]]
        if not live:
            # 有金线/红填充的像素，但没有任何槽过门限 → 画面是别的东西
            why["why"] = "not_battle"
            return []
        cy = int(round((cfg["red_band_y"][0] + cfg["red_band_y"][1] + 1) / 2.0))
        return [(int(round((r[0] + r[1]) / 2.0)), cy, (r[0], r[1])) for r in live]
    except Exception as exc:                            # noqa: BLE001
        # ★兜底不是"静默"：把异常类型写进 why，否则真实 bug 会伪装成"读不出画面"。
        #   （2026-12-10 就是这么被 NameError 骗过一次。）
        why["why"] = "bad_img"
        why["error"] = "%s: %s" % (type(exc).__name__, exc)
        return []


def status_popup(img, cfg=None):
    """画面上是否开着**「状态变化详细」**弹窗（点已选中的敌人会弹它）。

    ## 为什么需要它

    2026-12-10 真机实测：**点「已经选中」的那个敌人**（血条或立绘都算），
    游戏弹出「状态变化详细 / Buff&Debuff」模态窗口；点别的敌人只会切换选中、
    不弹窗。`phase_detect.classify()` **认不出**这个窗口（实测两帧都判成
    `command`），所以 `_poll` 的 `if ph == "popup": BACK` 分支救不了它 ——
    必须由调用方自己看。

    ## 判据（11 张现场帧，分离度极大）

    弹窗标题带 `y226:244, x620:980` 里是**白字压深色横幅**：

    ```python
    white_frac = (灰度 > 190).mean()   # 实测 0.159（开着）/ 0.000（没开）
    ```

    阈值取 `white_min_frac = 0.04`：正例 0.159、反例恒 0.000（含 card_select、
    演出、弹窗关掉后的帧），余量 4 倍。

    ★ 不要用这一带的**平均亮度**做判据：开着的帧 `card_select` 变体只有
    mean≈23（深色横幅 + 少量白字），而 `target_select` 那一带的 UI 能到 30，
    亮度均值会把「开着」和「别的深色 UI」混在一起；白像素占比是干净的。

    ## 关闭方式

    ✕ 在 **(1333,143)**，但它**落在 `tap_gate` 的 `cmd_spell` 禁区里**
    （令咒矩形 [1240,60,1380,190]），`_tap` 会被拦——这是对的，不能为了关弹窗
    去绕闸门。可行路径是 **BACK（keyevent 4）**：真机实测在 `command` 相位
    无弹窗时按 BACK 是**空操作**（三帧仍判 command），有弹窗时能关掉且**选中
    不变**。★ 但 `card_select` 相位下 BACK 会取消出卡，**只许在 command 用**。
    最好的做法是**根本不弹**：点之前先读 `selected_slots()`，目标已选中就
    不点（见 `play_select_enemy`）。
    """
    cfg = cfg or load_config()
    try:
        if img is None or getattr(img, "ndim", 0) < 3 or img.size == 0:
            return False
        h, w = img.shape[:2]
        if h <= 0 or w <= 0:
            return False
        # 裁图（ROI/测试切片）不能判：整帧尺寸才对得上标题带的像素位置。
        # 实测反例 `topbar.png`（1760x240 切片）升采样后白像素占比虚高。
        if w < 1200 or h < 700:
            return False
        if (w, h) != (1600, 900):
            img = cv2.resize(img, (1600, 900), interpolation=cv2.INTER_LINEAR)
        y0, y1 = cfg["popup_band_y"]
        x0, x1 = cfg["popup_band_x"]
        band = img[y0:y1, x0:x1].astype(np.float32).mean(axis=2)
        if band.size == 0:
            return False
        return float((band > cfg["popup_white_min"]).mean()) >= cfg["popup_white_frac"]
    except Exception:                                   # noqa: BLE001
        return False


def selected_slots(img, cfg=None, info=None, alive=None):
    """读**被选中**的敌人槽号（1 起，可能多个；通常 0 或 1 个）。

    ## 判据（2026-12-10 真机实测，1600x900 基准，22 帧全过）

    被选中的敌人身上会画一个**「目标」标记**：菱形双圈 + 中心「目标」二字。
    它画在**立绘胸口高度**（实测簇心 cy≈237），**不在血条上**（血条 y≈52）——
    所以按血条 cx 开竖窗一定读不到，必须按实测锚点 `marker_cx` 归槽。

    ```python
    red  = ((H < 12) | (H > 168)) & S > 110 & V > 120      # 红配色标记
    blue = (H 95..125) & S > 120 & V > 130                 # 蓝配色标记
    mask = close(red | blue, 5x5) → connectedComponents
    保留 area >= 700, h 78..118, w 44..64, 且底端收尖 的连通域 → 簇心 x 就近归槽
    ```

    ## 为什么尺寸是**双侧有界**的（2026-12-10 v2.1.3）

    只卡下限时，**非战斗帧**上的红块也会被读成「有敌人被选中」：立绘（w67 h131）、
    砖墙（w73 h116）、剧情脸侧红块（w47 h104）。全帧 327 张里 **11 张误报**，
    而假阳性在 `play_select_enemy` 里两处都有实际危害 —— 点前判「已选中」会
    **静默跳过点击**、点后会**假成功**。真标记实测 w51..55 / h82..100，
    所以 `marker_min_w=44 / marker_max_w=64 / marker_min_h=78 / marker_max_h=118`。
    再加 `marker_bot_frac=0.30`：菱形下端收成**尖角**（最底 5 行填充率 0.077..0.208），
    立绘红块底部是**齐边**（`overlay_dark_b04.png` 0.664）。
    ★ **不要收紧 `marker_dx_max`** —— 标记 x 随立绘漂移（真帧 `now3.png` 在 cx=459、
    dx=87），收紧会砍掉真帧；漂移由「只和活着的槽比距离」自然吸收。

    ## 为什么是「红 ∪ 蓝」

    标记**有两种配色**，与职阶/是不是 Boss 无关——实测红簇 `(547,240,51~56,82~100)`
    与蓝簇 `(151..546,232..243,51~56,97~100)` **同 x、同宽高，只是色相不同**。
    单用任一色都会漏掉一半现场帧（只红漏 12 帧、只蓝漏 5 帧）。

    ## 为什么不用「职阶徽章的亮蓝描边」（`badge_dx` 那套，已删）

    徽章本身可能**就是蓝/青色的星芒**（Saber / Caster 等职阶），整枚徽章都是蓝的，
    于是「选中/未选中」两态都满蓝 —— 判据失效。2026-12-10 用标注图复核确认了这一
    点（槽 1 的 Caster 徽章在未选中时蓝像素也远超门限）。

    ## 返回

    ## 参数 `alive`

    可选，传**当前活着的槽号**列表（由 `detect()` 读到的血条换算）。标记的 x 会随立绘
    漂移，最近锚点有时不是真正被选中的槽：实测 `temp/_live_c/now3.png`（2 敌消失，
    只剩槽 2）标记在 **cx=459**，到锚点 359 差 100、到 546 差 87 —— 就近会归到**槽 3**，
    而画面上只有槽 2 活着。把候选锚点限定在活槽里就自然归对（槽 2）。
    不传 = 保持旧行为（所有锚点都参与），向后兼容。

    `[slot_no, ...]`；读不出/非战斗画面返回 `[]`（调用方 fail-closed）。
    ★ 与 `detect()` 不同：`[]` 在这里**不代表出错**，只代表"当前没有（读不到的）选中框"。
    弹窗帧（`cm_popup.png`）上标记会被弹窗遮住，读到 `[]` 或别的槽都算正常，
    **调用方必须同时看 `status_popup()`**，不能只靠这里。
    """
    cfg = cfg or load_config()
    info = info if info is not None else {}
    want = []
    try:
        if img is None or getattr(img, "ndim", 0) < 2 or img.size == 0:
            info["selected_why"] = "bad_img"
            return want
        h, w = img.shape[:2]
        if h <= 0 or w <= 0:
            info["selected_why"] = "bad_img"
            return want
        # 裁剪帧（ROI/切片）不能判：锚点是按 1600x900 整帧实测的。
        if w < 1200 or h < 700:
            info["selected_why"] = "crop"
            return want
        if (w, h) != (1600, 900):
            img = cv2.resize(img, (1600, 900), interpolation=cv2.INTER_LINEAR)
        x0, y0, x1, y1 = cfg["marker_roi"]
        roi = img[y0:y1, x0:x1]
        if roi.size == 0:
            info["selected_why"] = "no_roi"
            return want
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        hh = hsv[:, :, 0].astype(np.int32)
        ss = hsv[:, :, 1].astype(np.int32)
        vv = hsv[:, :, 2].astype(np.int32)
        rh = int(cfg["marker_red_h"])
        bh = cfg["marker_blue_h"]

        def _scan(red_v, blue_v, level):
            """按给定 V 门限扫一遍；返回 (det, why)。"""
            red = (((hh < rh) | (hh > 180 - rh))
                   & (ss > cfg["marker_red_s"]) & (vv > red_v))
            blue = ((hh >= bh[0]) & (hh <= bh[1])
                    & (ss > cfg["marker_blue_s"]) & (vv >= blue_v))
            m = (red | blue).astype(np.uint8) * 255
            ks = int(cfg["marker_close"])
            if ks >= 3:
                m = cv2.morphologyEx(m, cv2.MORPH_CLOSE,
                                     np.ones((ks, ks), np.uint8))
            n, _lab, stats, cents = cv2.connectedComponentsWithStats(m, 8)
            found = []
            for i in range(1, n):
                area = int(stats[i, cv2.CC_STAT_AREA])
                bw = int(stats[i, cv2.CC_STAT_WIDTH])
                bh_ = int(stats[i, cv2.CC_STAT_HEIGHT])
                if (area < cfg["marker_min_area"]
                        or bh_ < cfg["marker_min_h"] or bh_ > cfg["marker_max_h"]
                        or bw < cfg["marker_min_w"] or bw > cfg["marker_max_w"]):
                    continue
                # 菱形下端收成尖角；立绘/砖墙/徽章的红块底部是齐边 —— 用它把两者分开。
                bx = int(stats[i, cv2.CC_STAT_LEFT])
                by = int(stats[i, cv2.CC_STAT_TOP])
                sub = (m[by:by + bh_, bx:bx + bw] > 0)
                rows = sub.sum(axis=1)
                nz = np.nonzero(rows)[0]
                if len(nz) >= 4:
                    bot = int(nz[-1])
                    tail = float(rows[max(0, bot - 4):bot + 1].sum())
                    if tail > float(cfg["marker_bot_frac"]) * 5.0 * bw:
                        continue
                cx = int(round(cents[i][0])) + x0
                cy = int(round(cents[i][1])) + y0
                best, dist = None, None
                for k, anc in enumerate(cfg["marker_cx"]):
                    # 只和**活着**的槽比距离：标记会随立绘漂移，全局最近可能落到空槽上。
                    if alive and (k + 1) not in alive:
                        continue
                    d = abs(int(anc) - cx)
                    if dist is None or d < dist:
                        best, dist = k, d
                found.append(dict(x=cx, y=cy, w=bw, h=bh_, px=area,
                                  slot=(best + 1) if dist is not None
                                  and dist <= cfg["marker_dx_max"] else 0,
                                  dx=dist, level=level))
            return found

        # ★ 两级串联（2026-12-10 真机）：card_select 相位整屏被压暗到 ~0.68 倍，
        #   同一枚标记 V 峰值 254→179，严格门限会把菱形切成碎片（h66..76）被尺寸门限
        #   挡掉 ⇒ 选卡界面里「点完读不到选中框」→ 重试三次后报错，功能实际失效。
        #   所以严格读不到时才退到宽松 V 再读一次。**不要**直接把严格门限的 V 调低：
        #   738 帧扫描显示那会让结算水晶/弹窗红框冒出来（7 张非战斗帧误报）。
        det = _scan(cfg["marker_red_v"], cfg["marker_blue_v"], "strict")
        level = "strict"
        if not det:
            det = _scan(cfg["marker_red_v_loose"],
                        cfg["marker_blue_v_loose"], "loose")
            level = "loose" if det else "-"
        det.sort(key=lambda r: (r["slot"] == 0, -(r["px"])))
        if det:
            info["markers"] = det
        for r in det:
            if r["slot"] and r["slot"] not in want:
                want.append(r["slot"])
        info["selected_why"] = "ok" if det else "no_marker"
        info["selected_level"] = level
        return want
    except Exception as exc:                            # noqa: BLE001
        info["selected_why"] = "bad_img"
        info["selected_error"] = "%s: %s" % (type(exc).__name__, exc)
        return want


def count(img, cfg=None, info=None):
    """只要个数（`detect` 的薄包装）；读不出来返回 0。"""
    return len(detect(img, cfg, info))


def pick(spots, index):
    """从 `detect()` 的结果里取第 `index` 个（1 起，**按活着的敌人从左到右**）。

    越界返回 `None` —— 调用方应据此 fail-closed，**不要**夹到端点。
    """
    try:
        i = int(index)
    except (TypeError, ValueError):
        return None
    if i < 1 or i > len(spots or []):
        return None
    return spots[i - 1]


def _load(path):
    import phase_detect as pd                          # noqa: E402
    return pd.load_frame(path)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 6
    quiet = "-q" in argv or "--quiet" in argv
    paths = []
    for a in argv:
        if a in ("-q", "--quiet"):
            continue
        paths.extend(sorted(glob.glob(a, recursive=True)) or [a])
    cfg = load_config()
    hit = 0
    for p in paths:
        try:
            img = _load(p)
        except Exception as exc:                        # noqa: BLE001
            if not quiet:
                print("%-64s 读不出图：%s" % (p, exc))
            continue
        info = {}
        spots = detect(img, cfg, info)
        rel = os.path.relpath(os.path.abspath(p), ROOT).replace(os.sep, "/")
        if spots:
            hit += 1
            print("%-64s %d 槽  cx=%s"
                  % (rel, len(spots), [s[0] for s in spots]))
        elif not quiet:
            print("%-64s --    拒：%s" % (rel, info.get("why") or "?"))
    if not hit:
        print("一条都没读出来（%d 个文件）" % len(paths))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

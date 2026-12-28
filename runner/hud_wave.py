# -*- coding: utf-8 -*-
"""**战斗场次读取器（面边界判据）**：从右上 HUD 读出「战斗场次 N/M」，不靠 OCR。

## 为什么要有它

S3-4b 的后半是「**面边界判据**」：跑图时要能回答「还在这一面，还是已经进下一面」。
没有这个判据，一面打完（HUD 的 N 从 1 变 2）和「这一面还没打完、只是卡面慢」
在计划层面是同一个状态，runner 只能靠等或靠猜。

交接文档 `docs/dev/HANDOFF_20261112_next_session.md:105-115` 给的三个信号按可靠性排：

1. 右上「战斗场次 N/3」——最直接，但**原文说「要 OCR」**；
2. 「敌方单位 还剩 N 名」；
3. 敌方血条/立绘数量（CV，最省，但要新判据 + 阈值台账）。

**本模块证明第 1 条不需要 OCR**：那一格是「白字 + 黑描边」的数字，位置与字形
在 1600x900 下逐像素稳定，用「二值化 → 列投影切三段 → 24x24 letterbox →
`TM_CCOEFF_NORMED` 比字形」就能读，代价是十几个像素的列投影，比任何 OCR 都快，
而且**不需要多装几十 MB 的依赖**（工程现状：`gui/support_ocr.py` 是可选项，
Windows.Media.Ocr 对短名几乎全空、RapidOCR 会读错短名）。

## 数据从哪来（不联网、不 OCR）

`anchors/hud_wave_digits.png` 是 **72x24 灰度字形表**：三格 24x24 并排，
依次是数字 1 / 2 / 3 的字形，从三张真机帧里裁下来（见 `_sprite()` 的注释）。
它由 `temp/_probe/make_sprite.py` 生成，源头是：

- `1` ← `work/w1_cmd.png`（战斗场次 1/2）
- `2` ← `work/live_20261107_s2_closure/frames/f0081_tap_verify.jpg`（2/3）
- `3` ← `work/evidence-20261108/state_1858.png`（3/3）

## 用法

```bash
py -3.10 -X utf8 runner/hud_wave.py work/w1_cmd.png            # 打印 1/2 + 匹配分
py -3.10 -X utf8 runner/hud_wave.py work/**/frames/*.jpg -q    # 批量（-q 只打印读出的）
```

退出码：0 = 至少读出一张；1 = 一张都没读出来；6 = 参数/文件问题。

## 判据（2026-11-13 在 `work/**` 全部 1600x900 现场帧上实测）

- 参与 **313** 帧：读出 **107** 帧、正确拒 **206** 帧、**0** 例低置信；
- 有 ground truth 的 4 帧全对：(1,2)/(3,3)/(2,3)/(1,1)；
- 各录像段读数序列单调且符合实况（`[(1,3),(2,3),(3,3)]`），**没有任何一帧读出 `N > M`**；
- 拒的全是「没有战斗 HUD」的画面（选卡/结算/羁绊/弹窗/桌面），这正是 fail-closed 想要的。

## 已知边界（写下来免得以后当成 bug 修）

- **放大没问题**：`segments()` 检测到 `sx > 1.0` 时会把 ROI 先缩回 1600x900 基准
  尺寸再二值化，所以 1920x1080 / 2560x1440 全部读对。不这么做的话「1」会退化
  （它只有 7px 宽，上采样把笔画拉粗，实测 0.644 / 0.605 < 0.70）。
- **缩小有下限**：6 张夹具 × 6 档分辨率里，1280x720 与 1440x810 各有一处落在
  阈值边缘（`hud_wave_1of2` 的「1」在 1280 得 0.688、`master_panel_open` 的「3」
  在 1440 得 0.683）。**这两处不修**——源字形只有 7px 宽，缩小就是丢笔画；
  按「未知 ≠ 否定」，读不出就返回 None 让调用方重拍，绝不靠调低阈值换「能读」。
- **JPEG 质量 ≥75 全稳**；q=60 时 (1,1) 那种帧会偶发翻车（`1` 掉到 0.553），
  q=40 又恢复——是量化表的偶发共振，不是单调退化。live 截图是 PNG 无损，
  实际不受影响。
- 数字上限按 `wave_max_value=9`：战斗场次不会有两位数，读到 0 或 >9 一律当未知。

## 与「未知 ≠ 否定」的关系（S2-B6）

读不出来返回 `None`，并且 `info["why"]` 说明是哪一步失败的
（`no_roi` / `too_few_white` / `not_three_runs` / `blob_too_small` /
`gap_out_of_range` / `low_score` / `num_gt_den` / `no_template`）。
**调用方必须把 `None` 当成「不知道」，不能当成「没进下一面」**——
两者在真机上的处置完全相反（前者应该重拍一帧，后者应该继续等）。
"""
import glob
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

CANVAS = 24          # 字形归一化方框（24x24）
PAD = 4              # letterbox 每边留白总和，实际字形缩到 20px
SPRITE_COLS = 3      # 字形表里有几格（1/2/3）

#: 默认配置。与 `cv.json` 的 `hud` 段同名键，运行时由 `load_config()` 覆盖。
DEFAULTS = {
    # 右上「战斗场次」的值区（1600x900 像素；运行时按分辨率缩放）
    "wave_box": (1080, 8, 1200, 58),
    # 字形表（三格并排）
    "wave_digit_template": "anchors/hud_wave_digits.png",
    # 白字二值化阈值：>200 只留「白字芯」，黑描边被去掉
    "wave_binarize_th": 200,
    # 字形匹配阈值与「最优-次优」边际。margin 是防「2/3 长得像」的关键：
    # 2 vs 3 的互相匹配分能到 0.482，只有靠 margin 才不会在两个都 0.7 时乱选。
    "wave_score_min": 0.70,
    "wave_margin_min": 0.25,
    # 几何守卫：整条值区至少这么多白像素，否则当成「没有 HUD」
    "wave_min_white_px": 40,
    # 段与段之间的空隙范围（分子/斜杠/分母之间的空白列数）
    "wave_gap_min": 4,
    "wave_gap_max": 22,
    # 单段最小尺寸：高 8px、宽 3px（数字「1」实测 7px 宽，够用）
    "wave_blob_min_h": 8,
    "wave_blob_min_w": 3,
    # 合法面数上界（战斗场次不会有两位数）
    "wave_max_value": 9,
}

_CFG_CACHE = {}


def load_config(data=None):
    """读 `cv.json` 的 `hud` 段，回落到 `DEFAULTS`。

    为什么不用 `PhaseConfig`：HUD 不是「相位」，把它塞进 `_CONFIG_ATTRS`
    会让 `tests/test_cv.py::test_data_matches_legacy_values` 把一套与相位无关的
    参数当成阶段判据来管，语义是错的。这里单独读，键名与台账一一对应。

    `wave_box` 保持 **1600x900 基准像素**（键名故意不叫 `*_region`：
    台账里 `*_region` 一律当归一化坐标，而这组是像素，改名避免误读）。
    实际缩放发生在 `segments()` 里（按传入帧的尺寸），这样同一个 cfg 能喂给任意分辨率的帧。
    """
    import cv as cv_lib                                 # noqa: E402（延迟导入避免循环）

    data = data if data is not None else cv_lib.load()
    cfg = dict(DEFAULTS)
    block = (data or {}).get("hud") or {}
    if isinstance(block, dict):
        for k, v in block.items():
            if str(k).startswith("_"):
                continue
            if k in cfg:
                cfg[k] = v
    cfg["wave_box"] = tuple(int(round(float(v)))
                               for v in (cfg.get("wave_box")
                                         or DEFAULTS["wave_box"])[:4])
    path = cfg.get("wave_digit_template") or DEFAULTS["wave_digit_template"]
    if not os.path.isabs(path):
        path = os.path.join(ROOT, path)
    cfg["wave_digit_template"] = path
    for k in ("wave_binarize_th", "wave_min_white_px", "wave_gap_min",
              "wave_gap_max", "wave_blob_min_h", "wave_blob_min_w",
              "wave_max_value"):
        cfg[k] = int(cfg[k])
    for k in ("wave_score_min", "wave_margin_min"):
        cfg[k] = float(cfg[k])
    return cfg


def _sprite(path):
    """把 72x24 字形表切成 {数字字符: 24x24 float32}；缺失返回 (None, why)。"""
    key = (path, os.path.getmtime(path) if os.path.exists(path) else 0)
    if key in _CFG_CACHE:
        return _CFG_CACHE[key]
    try:
        raw = cv2.imdecode(np.fromfile(path, dtype=np.uint8),
                           cv2.IMREAD_GRAYSCALE)
    except Exception:
        raw = None
    if raw is None or raw.dtype != np.uint8:
        out = (None, "no_template")
        _CFG_CACHE[key] = out
        return out
    if raw.ndim == 3:
        raw = raw[:, :, 0]
    h, w = raw.shape
    if h != CANVAS or w % SPRITE_COLS:
        out = (None, "bad_template")
        _CFG_CACHE[key] = out
        return out
    step = w // SPRITE_COLS
    protos = {}
    for i in range(SPRITE_COLS):
        cell = raw[:, i * step:(i + 1) * step].astype(np.float32) / 255.0
        if cell.max() <= 0.0:
            out = (None, "empty_template")
            _CFG_CACHE[key] = out
            return out
        protos[str(i + 1)] = cell
    out = (protos, "")
    _CFG_CACHE[key] = out
    return out


def _runs_of(mask, minw=2):
    """列投影 → 连续非零列段（宽度 ≥ minw）。"""
    proj = mask.sum(axis=0) > 0
    out, i, n = [], 0, len(proj)
    while i < n:
        if proj[i]:
            j = i
            while j < n and proj[j]:
                j += 1
            if j - i >= minw:
                out.append((i, j))
            i = j
        else:
            i += 1
    return out


def letterbox(blob, canvas=CANVAS, pad=PAD):
    """**保长宽比**缩到 (canvas-pad) 方框里再居中补零。

    为什么不是直接 resize 到 24x24：14x24 的「1」被拉伸到 24x24 会变胖，
    和「2/3」的笔画粗细对不上，实测拉低匹配分。
    """
    h, w = blob.shape
    s = (canvas - pad) / float(max(h, w))
    nh = max(1, int(round(h * s)))
    nw = max(1, int(round(w * s)))
    small = cv2.resize(blob.astype(np.float32), (nw, nh),
                       interpolation=cv2.INTER_AREA)
    out = np.zeros((canvas, canvas), np.float32)
    y0 = (canvas - nh) // 2
    x0 = (canvas - nw) // 2
    out[y0:y0 + nh, x0:x0 + nw] = small
    return out


def segments(img, cfg=None):
    """切出「分子 / 斜杠 / 分母」三个二值 blob。返回 (blobs, why)。"""
    cfg = cfg or load_config()
    base_x0, base_y0, base_x1, base_y1 = cfg["wave_box"]
    h, w = img.shape[:2]
    # 区域存的是 1600x900 基准像素，按帧尺寸缩放（与 phase_detect 的 _scaled_config 同口径）
    sx, sy = float(w) / 1600.0, float(h) / 900.0
    x0, y0 = int(round(base_x0 * sx)), int(round(base_y0 * sy))
    x1, y1 = int(round(base_x1 * sx)), int(round(base_y1 * sy))
    if x1 <= x0 or y1 <= y0 or x0 < 0 or y0 < 0 or x1 > w or y1 > h:
        return None, "no_roi"
    roi = img[y0:y1, x0:x1]
    if roi.size == 0:
        return None, "no_roi"
    if sx > 1.0:
        # ★ 放大帧要先把 ROI 缩回基准尺寸（INTER_AREA，干净的下采样）。
        # 不这么做的话，字形的笔画粗细取决于运行分辨率：数字「1」在基准帧里
        # 只有 7px 宽，上采样到 1920/2560 后笔画被拉粗，24x24 letterbox 之后
        # 与字形表对不上（2026-11-13 实测：1920 得 0.644 / 2560 得 0.605，
        # 都低于 0.70）。缩回基准尺寸后 1920/2560 全部读对。
        roi = cv2.resize(roi, (base_x1 - base_x0, base_y1 - base_y0),
                         interpolation=cv2.INTER_AREA)
        if roi.size == 0:
            return None, "no_roi"
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
    mask = (gray > cfg["wave_binarize_th"]).astype(np.uint8)
    if int(mask.sum()) < cfg["wave_min_white_px"]:
        return None, "too_few_white"
    runs = _runs_of(mask, 2)
    if len(runs) != 3:
        return None, "not_three_runs"
    gaps = (runs[1][0] - runs[0][1], runs[2][0] - runs[1][1])
    if not (cfg["wave_gap_min"] <= gaps[0] <= cfg["wave_gap_max"]
            and cfg["wave_gap_min"] <= gaps[1] <= cfg["wave_gap_max"]):
        return None, "gap_out_of_range"
    blobs = []
    for a, b in runs:
        sub = mask[:, a:b]
        rows = np.where(sub.any(axis=1))[0]
        cols = np.where(sub.any(axis=0))[0]
        if len(rows) < cfg["wave_blob_min_h"] or len(cols) < cfg["wave_blob_min_w"]:
            return None, "blob_too_small"
        blobs.append(sub[rows.min():rows.max() + 1, cols.min():cols.max() + 1])
    return blobs, ""


def _classify(blob, protos, cfg):
    """单字分类：返回 (数字字符, 最高分, margin) 或 (None, 分, margin)。"""
    feat = letterbox(blob)
    scored = sorted(((k, float(cv2.matchTemplate(feat, v,
                                                 cv2.TM_CCOEFF_NORMED)[0, 0]))
                     for k, v in protos.items()), key=lambda kv: -kv[1])
    best, score = scored[0]
    margin = score - scored[1][1] if len(scored) > 1 else score
    if score < cfg["wave_score_min"] or margin < cfg["wave_margin_min"]:
        return None, score, margin
    return best, score, margin


def read_wave(img, cfg=None, info=None):
    """读「战斗场次 N/M」。成功返回

        {"num": 1, "den": 2,
         "num_score": .., "num_margin": .., "den_score": .., "den_margin": ..}

    **读不出来返回 None**（并把原因写进 `info["why"]`）。
    `None` 表示「不知道」，绝不能被调用方当成「没进下一面」。
    """
    cfg = cfg or load_config()
    why_holder = info if info is not None else {}
    protos, why = _sprite(cfg["wave_digit_template"])
    if protos is None:
        why_holder["why"] = why
        return None
    blobs, why = segments(img, cfg)
    if blobs is None:
        why_holder["why"] = why
        return None
    num, sn, mn = _classify(blobs[0], protos, cfg)
    den, sd, md = _classify(blobs[2], protos, cfg)
    if num is None or den is None:
        why_holder["why"] = "low_score"
        why_holder["detail"] = ({"num": (num, round(sn, 3), round(mn, 3))}
                               if num is None else
                               {"den": (den, round(sd, 3), round(md, 3))})
        return None
    n, d = int(num), int(den)
    top = cfg["wave_max_value"]
    if n < 1 or d < 1 or n > top or d > top:
        why_holder["why"] = "out_of_range"
        return None
    if n > d:
        why_holder["why"] = "num_gt_den"
        return None
    why_holder["why"] = ""
    return {"num": n, "den": d,
            "num_score": round(sn, 4), "num_margin": round(mn, 4),
            "den_score": round(sd, 4), "den_margin": round(md, 4)}


def same(a, b):
    """两面读数是否是「同一面」（任一侧未知 → None，不猜）。"""
    if not a or not b:
        return None
    return (a["num"], a["den"]) == (b["num"], b["den"])


def advanced(prev, cur):
    """`cur` 是否已经进了下一面。任一侧未知 → None（不猜）。

    只在**分母相同**时给出判断：分母变了说明换了一场战斗（或换了关卡），
    那不是「这一面打完」，此时返回 None 让调用方重新取基准。
    """
    if not prev or not cur:
        return None
    if prev["den"] != cur["den"]:
        return None
    if cur["num"] > prev["num"]:
        return True
    if cur["num"] < prev["num"]:
        return False
    return False


class WaveTracker(object):
    """记住上一面，回答「这一帧是不是已经进下一面了」。

    典型用法（一拍一帧）：

        tr = WaveTracker()
        ev = tr.observe(frame)      # "first" / "same" / "next" / "back" / "unknown"
        if ev == "next":
            ...                     # 这一面结束了

    `unknown` 表示这一帧没读出 HUD —— 重拍，**不要**据此认定面没变。
    """

    def __init__(self, cfg=None):
        self.cfg = cfg or load_config()
        self.last = None

    def observe_reading(self, cur):
        """状态机的核心：吃一个已读出的读数（或 None），返回事件字符串。

        拆出来是为了能单测——不用真去读图。
        """
        if cur is None:
            return "unknown"
        if self.last is None:
            self.last = cur
            return "first"
        if cur["den"] != self.last["den"]:
            # 换了一场战斗：重新取基准，不报 next/back
            self.last = cur
            return "first"
        if cur["num"] > self.last["num"]:
            self.last = cur
            return "next"
        if cur["num"] < self.last["num"]:
            self.last = cur
            return "back"
        return "same"

    def observe(self, img, info=None):
        return self.observe_reading(read_wave(img, self.cfg, info))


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
        got = read_wave(img, cfg, info)
        rel = os.path.relpath(os.path.abspath(p), ROOT).replace(os.sep, "/")
        if got:
            hit += 1
            print("%-64s %d/%d  分 %.3f/%.3f 边际 %.3f/%.3f"
                  % (rel, got["num"], got["den"], got["num_score"],
                     got["den_score"], got["num_margin"], got["den_margin"]))
        elif not quiet:
            print("%-64s --     拒：%s" % (rel, info.get("why") or "?"))
    if not hit:
        print("一张都没读出来（%d 个文件）" % len(paths))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

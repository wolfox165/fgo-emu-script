# -*- coding: utf-8 -*-
"""技能可用性识别（S3-1 下半的前置）。

## 现场事实（用户 2026-11-07 确认）

> "技能 CD 中时没有数字倒计时，只有变色。"

所以判据只能是**图标本身变暗/变色**，没有"读剩余回合数"这种捷径。

## 为什么用"相对基线"而不是绝对阈值

同一批真机帧（`work/live_20261107_s2_closure_v2/frames`，1600x900）里 9 个技能键
的饱和度本身就差很远——`b` 是 220，`a` 只有 128（不同技能图标配色不同）。
任何"饱和度 < X"的绝对阈值都会把某种图标永久判成"不可用"。

亮度（HSV 的 V）在 CD 前后是**同一个人同一个键**的稳定比值：

| 键 | 就绪 V | CD 时 V | 比值 |
|---|---|---|---|
| g | 200 | 101 | 0.51 |
| a | 221 | 117 | 0.53 |
| b | 142 | 72 | 0.51 |
| i | 195 | 97 | 0.50 |

⇒ 基线**在战斗开始时现场采样**（那时 9 个键都是就绪态），之后逐帧比：

- `v / v_base ≥ READY_RATIO(0.75)` → `ready`
- `v / v_base ≤ CD_RATIO(0.75)` → `on_cd`
- 全屏都暗（`v_base` 的 `DARK_RATIO(0.35)` 以下，例如技能演出淡出/结算白屏）
  → **`unknown`**，绝不当成"CD"（否则演出期间会把整队判成不可用）

## 边界

- 只适用于 `command` 画面（`card_select` 时这些位置是手牌，不是技能键）。
- 敌方/我方从者换人后基线要重采（`prime()` 会覆盖）。
- 本模块**只判"能不能点"**，不判"点了有没有效"（那是闸门1 的活）。
"""
import os

#: 以 keymap 坐标为心的采样窗半宽（px）：52x52 覆盖图标主体、避开边框
SLOT_HALF = 26
#: 就绪门槛：v/v_base ≥ 该值算可用
READY_RATIO = 0.75
#: 全屏暗（演出淡出）门槛：整体中位数 < v_base 中位数的该比例 → unknown
DARK_RATIO = 0.35
#: 采满一帧的基线至少要有这么多个键是亮的（防"在淡出帧上采基线"）
PRIME_MIN_BRIGHT = 5


def _hsv(img):
    import cv2
    return cv2.cvtColor(img, cv2.COLOR_BGR2HSV)


def slot_stats(img, km):
    """返回 {key: {"v": 亮度均值, "s": 饱和度均值}}；键来自 keymap.skill_keys。"""
    import numpy as np
    keys = (km or {}).get("skill_keys") or {}
    out = {}
    if img is None or getattr(img, "size", 0) == 0:
        return out
    h, w = img.shape[:2]
    hsv = _hsv(img)
    for key, pos in keys.items():
        try:
            x, y = float(pos[0]), float(pos[1])
        except (TypeError, IndexError, ValueError):
            continue
        x, y = int(round(x)), int(round(y))
        x1, x2 = max(0, x - SLOT_HALF), min(w, x + SLOT_HALF)
        y1, y2 = max(0, y - SLOT_HALF), min(h, y + SLOT_HALF)
        if x2 - x1 < 8 or y2 - y1 < 8:
            continue
        sub = hsv[y1:y2, x1:x2]
        out[key] = {"v": float(sub[..., 2].mean()),
                    "s": float(sub[..., 1].mean())}
    return out


def slot_key(km, servant, skill):
    """(从者 1–3, 技能 1–3) → keymap 的键名（a..i）；越界 → None。"""
    try:
        rows = (km or {}).get("skills_slots") or []
        return rows[int(servant) - 1][int(skill) - 1]
    except (IndexError, TypeError, ValueError):
        return None


class SkillWatcher(object):
    """按"相对基线"判技能可用性（每场战斗一个实例）。"""

    def __init__(self, km, ready_ratio=None, dark_ratio=None):
        self.km = km or {}
        self.ready_ratio = READY_RATIO if ready_ratio is None else float(ready_ratio)
        self.dark_ratio = DARK_RATIO if dark_ratio is None else float(dark_ratio)
        self.baseline = {}

    # ---- 基线 ----
    def prime(self, img):
        """采样基线（战斗开始、技能全就绪时调用）。返回是否采到。"""
        stats = slot_stats(img, self.km)
        if not stats:
            return False
        bright = [k for k, s in stats.items() if s["v"] >= 60.0]
        if len(bright) < PRIME_MIN_BRIGHT:
            # 淡出/黑屏帧——不拿它当基线（否则之后全员"就绪"或全员"CD"）
            return False
        self.baseline = {k: float(s["v"]) for k, s in stats.items()}
        return True

    @property
    def primed(self):
        return bool(self.baseline)

    # ---- 判态 ----
    def states(self, img):
        """返回 {key: "ready"/"on_cd"/"unknown"}；另附 `_frame` 汇总键。"""
        stats = slot_stats(img, self.km)
        out = {}
        if not stats or not self.baseline:
            return {k: "unknown" for k in stats} if stats else {}
        ratios = {}
        for k, s in stats.items():
            base = self.baseline.get(k)
            if not base or base <= 1e-6:
                out[k] = "unknown"
                continue
            ratios[k] = s["v"] / base
        if not ratios:
            return out
        # 全屏偏暗（演出淡出/白屏）→ 全部 unknown，绝不判 CD
        vals = sorted(ratios.values())
        med = vals[len(vals) // 2]
        if med < self.dark_ratio:
            for k in ratios:
                out[k] = "unknown"
            out["_frame"] = "dark"
            return out
        for k, r in ratios.items():
            out[k] = "ready" if r >= self.ready_ratio else "on_cd"
        out["_frame"] = "lit"
        return out

    def is_ready(self, img, key):
        """单个键是否可点；未知状态返回 None（调用方必须 fail-closed）。"""
        st = self.states(img).get(key)
        if st is None:
            return None
        if st in ("ready", "on_cd"):
            return st == "ready"
        return None

    def describe(self, img):
        """一行中文描述（日志用）：`a=ready b=on_cd … (frame=lit)`。"""
        st = self.states(img)
        frame = st.pop("_frame", "?")
        if not st:
            return "技能状态：无法读取（没有基线或画面异常）"
        order = "abcdefghi"
        items = ["%s=%s" % (k, st.get(k, "unknown"))
                 for k in order if k in st]
        return "技能状态：%s（frame=%s）" % (" ".join(items), frame)


def main(argv=None):
    """标定/自检 CLI：给一张 command 截图，打印 9 个键的亮度与判定。"""
    import argparse
    import sys
    ap = argparse.ArgumentParser(description="技能可用性：标定/自检")
    ap.add_argument("--frame", required=True, help="当前帧（命令阶段截图）")
    ap.add_argument("--baseline", help="基线帧（战斗开始、技能全就绪）；"
                                     "不给就自己当基线（只打印统计）")
    args = ap.parse_args(argv)

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                    + os.sep + "gui")
    import geom
    import phase_detect as pd
    km = geom.load_keymap()
    img = pd.load_frame(args.frame)
    phase = pd.classify(img)[0]
    print("phase:", phase)
    stats = slot_stats(img, km)
    for k in "abcdefghi":
        if k in stats:
            print("  %s  x=%4d y=%4d  v=%6.1f  s=%6.1f"
                  % (k, km["skill_keys"][k][0], km["skill_keys"][k][1],
                     stats[k]["v"], stats[k]["s"]))
    w = SkillWatcher(km)
    if args.baseline:
        base_img = pd.load_frame(args.baseline)
        print("prime from baseline:", w.prime(base_img))
    print(w.describe(img))
    if not args.baseline:
        print("（未给 --baseline：以上只做统计，不做判定）")
    return 0


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

# -*- coding: utf-8 -*-
"""S2-B5：阈值台账（`cv.json` 里每个数的"出处 + 现状"一页看全）。

## 为什么

B1 把所有阈值搬进 `cv.json` 之后，**数值有了唯一位置**，但"这个 0.60 是怎么来的"
仍散在 JSON 的 `_note` 里（人能读，但不能对账）。台账要解决的是三件事：

1. **可审**：一页看全所有阈值/区域/计数，带标定来源；
2. **可对**：`--check` 与仓库里那份台账逐字节比对，**改阈值忘了更新台账就红**
   （"越界即红"的实用版：不是拦数值本身，而是拦"悄悄改"）；
3. **可交付**：评审/交接时把台账当清单看，不用点开 JSON 逐条翻。

## 用法

```bash
py -3.10 -X utf8 runner/threshold_ledger.py --write    # 重新生成 docs/THRESHOLDS.md
py -3.10 -X utf8 runner/threshold_ledger.py --check    # 只校验（CI/测试用，退出码 1=过期）
```

台账**不手动维护**：它是 `cv.json` + `device.json` + `keymap.json` 的投影。
改完数据跑一次 `--write`，diff 会告诉你"这次动了哪些数"。
"""
import argparse
import difflib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "gui"))

import cv as cv_lib  # noqa: E402

ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "THRESHOLDS.md")

HEADER = """# 阈值台账（自动生成，勿手改）

> 由 `runner/threshold_ledger.py --write` 从 `cv.json` / `device.json` / `keymap.json` 投影生成。
> 改完数据必须重跑；`tests/test_cv.py::test_ledger_is_up_to_date` 会拦住"改了数不更新台账"。
>
> 单位说明：`*_region` / `*_center` 是**归一化**坐标（运行时按分辨率还原成像素）；
> `*_min_px` / `*_max_px` / `*_bucket_min_px` 是**像素计数**（随面积缩放）；
> `*_score` / `*_min` / `*_max`（亮度比、变化比）是**无量纲比例**。

"""


def _fmt(v):
    if isinstance(v, float):
        return ("%.4f" % v).rstrip("0").rstrip(".")
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join("%.6g" % x if isinstance(x, float) else str(x)
                               for x in v) + "]"
    return str(v)


def _kind(key):
    if key.endswith("_region") or key == "region":
        return "归一化区域"
    if key.endswith("_center") or key == "center":
        return "归一化点"
    if key.endswith("_template") or key == "template":
        return "模板路径"
    if key.endswith("_min_px") or key.endswith("_max_px") or \
            key.endswith("_bucket_min_px"):
        return "像素计数"
    if key.endswith("_score") or key.endswith("_min") or \
            key.endswith("_max") or key.endswith("_need"):
        return "阈值/数量"
    if key in ("card_buckets", "radius", "attack_radius"):
        return "数量/像素"
    return "参数"


def _short(text, n=90):
    if not text:
        return ""
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[:n] + "…"


def build(data=None):
    """生成台账 Markdown（纯函数：同样的数据 → 同样的文本）。"""
    data = data if data is not None else cv_lib.load()
    lines = [HEADER]
    # 1) 感知阈值（按 screen → variant → element）
    lines.append("## 1. 感知判据（cv.json）\n")
    for sname, vname, el in cv_lib.iter_elements(data):
        req = "（必需）" if el.get("required") else ""
        note = _short(el.get("_note"))
        lines.append("### %s / %s / %s%s" % (sname, vname, el.get("name"), req))
        if note:
            lines.append("")
            lines.append("> " + note)
        lines.append("")
        lines.append("| 键 | 类型 | 值 |")
        lines.append("|---|---|---|")
        for k, v in (el.get("conf") or {}).items():
            lines.append("| `%s` | %s | `%s` |" % (k, _kind(k), _fmt(v)))
        lines.append("")
    # 2) 全局参数
    gl = data.get("global") or {}
    if gl:
        lines.append("## 2. 全局参数\n")
        lines.append("| 键 | 值 | 说明 |")
        lines.append("|---|---|---|")
        for k, v in gl.items():
            if str(k).startswith("_"):
                continue
            lines.append("| `%s` | `%s` | %s |" % (k, _fmt(v), _kind(k)))
        lines.append("")
    # 2b) 战斗场次 HUD（面边界判据）
    hud = data.get("hud") or {}
    if hud:
        lines.append("## 2b. 战斗场次 HUD（S3-4b 面边界判据）\n")
        note = _short(hud.get("_note"))
        if note:
            lines.append("> " + note)
            lines.append("")
        lines.append("| 键 | 类型 | 值 |")
        lines.append("|---|---|---|")
        for k, v in hud.items():
            if str(k).startswith("_"):
                continue
            lines.append("| `%s` | %s | `%s` |" % (k, _kind(k), _fmt(v)))
        lines.append("")
    # 3) 禁止画面（闸门3）
    fs = data.get("forbidden_screens") or {}
    if fs:
        lines.append("## 3. 禁止画面（S1 闸门3）\n")
        lines.append("| 画面 | 模板 | 区域 | 阈值 | 为什么 |")
        lines.append("|---|---|---|---|---|")
        for name, v in fs.items():
            if str(name).startswith("_") or not isinstance(v, dict):
                continue
            lines.append("| `%s` | `%s` | `%s` | `%s` | %s |"
                         % (name, os.path.basename(str(v.get("template"))),
                            _fmt(v.get("region")), _fmt(v.get("threshold")),
                            _short(v.get("_why"), 60)))
        lines.append("")
    # 4) 几何/设备
    try:
        import geom
        dev = geom.load_device()
        lines.append("## 4. 几何与设备（device.json / keymap.json）\n")
        lines.append("| 项 | 值 |")
        lines.append("|---|---|")
        lines.append("| 基准分辨率（归一化坐标的标定基准） | `%s` |"
                     % _fmt(dev.get("reference_resolution")))
        lines.append("| 当前游戏分辨率 | `%s` |" % _fmt(dev.get("resolution")))
        lines.append("| DPI | `%s` |" % _fmt(dev.get("dpi")))
        km = geom.load_keymap()
        for key in ("attack", "target", "top_right"):
            v = km.get(key) or {}
            if "x" in v:
                lines.append("| `keymap.%s`（像素） | `(%s, %s)` |"
                             % (key, v.get("x"), v.get("y")))
        lines.append("")
    except Exception as e:      # noqa: BLE001 - 台账不该因几何缺失而崩
        lines.append("> 几何段生成失败：%r\n" % (e,))
    return "\n".join(lines).rstrip() + "\n"


def write(path=OUT, data=None):
    text = build(data)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path


def check(path=OUT, data=None):
    """返回 (ok, diff_text)。文件不存在也算过期。"""
    text = build(data)
    try:
        with open(path, "r", encoding="utf-8") as f:
            old = f.read()
    except OSError:
        return False, "台账不存在：%s" % path
    if old == text:
        return True, ""
    diff = "".join(difflib.unified_diff(old.splitlines(True),
                                        text.splitlines(True),
                                        fromfile="台账（旧）", tofile="数据（新）",
                                        n=2))
    return False, diff


def main(argv=None):
    ap = argparse.ArgumentParser(description="阈值台账（cv.json 的投影）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true", help="重新生成 docs/THRESHOLDS.md")
    g.add_argument("--check", action="store_true", help="校验是否过期（1=过期）")
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args(argv)
    if args.write:
        print("已写入 %s（%d 行）"
              % (write(args.out), len(build().splitlines())))
        return 0
    ok, diff = check(args.out)
    if ok:
        print("台账与 cv.json 一致")
        return 0
    print("台账过期（改了数据没重跑 --write）：\n" + diff[:4000])
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

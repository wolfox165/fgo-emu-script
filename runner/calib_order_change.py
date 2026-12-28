# -*- coding: utf-8 -*-
"""换人面板**标定**：战斗内、command 相位跑一次，产出换人面板截图 + 网格图。

## 为什么需要这个工具

`order_change`（换人）的执行器已经写好了，缺的是面板里的坐标：
`slots`（前后排 6 个从者位中心）和 `confirm`（「进行更替」）。
它们必须在**战斗内**量——换人面板只在战斗里出现。

★2026-12-13：`keymap.order_change` 里**不再有** `master_skill`——开面板
不归 order_change 管（面板也可能来自从者技能/场地效果）。本工具仍需要
`--skill` 来**把面板打开**（标定用），它读的是 `keymap.master_skills`，
不写回 order_change。

面板里 6 个头像不是规整网格（前后排 y 不同、头像带边框），模板匹配反而脆；
这一步只需**人工量一次**，写进 keymap 就能长期复用。所以本工具只负责
"把面板打开、拍下来、画出刻度"，**不猜坐标**。

## 安全（三不）

1. **不在面板里点任何东西**——点了就会真的换人，改变场上阵容；
2. 相位不是 `command` 时一个点击都不注入；
3. 默认 dry（只截图），`--live` 才点。

## 用法

```bash
py -3.10 -X utf8 runner/calib_order_change.py --dry     # 只看现在是什么相位（不点）
py -3.10 -X utf8 runner/calib_order_change.py --live    # 开面板 → 点技能3 → 截图 + 网格图
py -3.10 -X utf8 runner/calib_order_change.py --frame a.png --annotate a.png   # 离线补刻度
```

产物落在 `work/calib_order_change_<时间戳>/`：
`01_command.png` / `02_master_panel.png` / `03_swap_dialog.png` /
`03_swap_dialog_grid.png`（带 100px 刻度，用来量坐标）。

退出码：0 = 成功；2 = 相位不对/面板没打开（没注入任何点击）；6 = 参数问题。
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import adbwrap                    # noqa: E402
import phase_detect as pd         # noqa: E402

MASTER_SKILL_DEFAULT = 3
#: 坐标一律按 1600x900 的游戏坐标算（与 keymap 的归一化值互转）
W, H = 1600, 900


def _log(msg):
    print("[calib-swap] %s" % msg, flush=True)


def _norm_to_px(v):
    """keymap 里的 [0~1, 0~1] → 游戏像素。"""
    return int(round(float(v[0]) * W)), int(round(float(v[1]) * H))


def _snap(adb, path):
    adb.screencap(path)
    return pd.load_frame(path)


def _phase(img):
    try:
        return pd.classify(img)[0]
    except Exception as e:              # noqa: BLE001
        _log("相位判定失败：%r" % e)
        return None


def annotate(src, dst, step=100):
    """在图上画 100px 刻度（标 x/y），方便人眼读坐标。"""
    from PIL import Image, ImageDraw
    im = Image.open(src).convert("RGB")
    d = ImageDraw.Draw(im)
    for x in range(0, im.width, step):
        color = (255, 60, 60) if x % (step * 2) == 0 else (120, 40, 40)
        d.line([(x, 0), (x, im.height)], fill=color, width=1)
        if x % (step * 2) == 0:
            d.text((x + 2, 2), str(x), fill=(255, 255, 0))
    for y in range(0, im.height, step):
        color = (60, 160, 255) if y % (step * 2) == 0 else (40, 70, 120)
        d.line([(0, y), (im.width, y)], fill=color, width=1)
        if y % (step * 2) == 0:
            d.text((2, y + 1), str(y), fill=(255, 255, 0))
    im.save(dst)
    return dst


def main(argv=None):
    ap = argparse.ArgumentParser(description="换人面板标定（只开面板、只截图、不换人）")
    ap.add_argument("--live", action="store_true", help="真注入点击（默认 dry 只截图）")
    ap.add_argument("--dry", action="store_true", help="显式 dry（与默认一致）")
    ap.add_argument("--skill", type=int, default=MASTER_SKILL_DEFAULT,
                    help="打开换人面板的御主技能号（默认 3）")
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--step", choices=("open", "skill", "both"), default="both",
                    help="分步执行：open=只开面板，skill=只点技能（面板已开时用）")
    ap.add_argument("--frame", default=None,
                    help="离线模式：只对已有 PNG 画刻度，不连设备")
    args = ap.parse_args(argv)

    if args.frame:
        dst = os.path.splitext(args.frame)[0] + "_grid.png"
        annotate(args.frame, dst)
        _log("已生成刻度图：%s" % dst)
        return 0

    outdir = args.outdir or os.path.join(
        ROOT, "work", "calib_order_change_%s" % time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(outdir, exist_ok=True)

    import json
    km = json.load(open(os.path.join(ROOT, "gui", "keymap.json"),
                        encoding="utf-8"))
    ms = km.get("master_skills") or {}
    if not ms.get("open") or not ms.get(str(args.skill)):
        _log("✗ keymap.master_skills 缺 open/%d，先标定御主技能" % args.skill)
        return 6
    open_px = _norm_to_px(ms["open"])
    skill_px = _norm_to_px(ms[str(args.skill)])

    adb = adbwrap.Adb(dry_run=not args.live)
    live = bool(args.live)

    # ---- 第 1 步：确认在 command 相位（不在就一个点击都不注入）
    p1 = os.path.join(outdir, "01_command.png")
    img = _snap(adb, p1)
    ph = _phase(img)
    _log("当前相位=%s（图 %s）" % (ph, p1))
    if ph != "command":
        _log("✗ 不在 command 相位 → 不点任何东西（先把战斗推进到出牌前再来）")
        return 2
    if not live:
        _log("dry：将点「御主技能」%s 开面板 → 点技能%d %s"
             % (open_px, args.skill, skill_px))
        _log("确认后加 --live 真跑")
        return 0

    # ---- 第 2 步：开御主技能面板
    if args.step in ("open", "both"):
        _log("点「御主技能」%s" % (open_px,))
        adb.tap(*open_px)
        time.sleep(1.8)
        p2 = os.path.join(outdir, "02_master_panel.png")
        img2 = _snap(adb, p2)
        ph2 = _phase(img2)
        _log("面板后相位=%s（图 %s）" % (ph2, p2))
        if args.step == "open":
            _log("★ 只开了面板，没点技能。看一眼 %s 再决定" % p2)
            return 0

    # ---- 第 3 步：点技能 3（换人）→ 面板弹出，**不点面板里任何位置**
    _log("点技能%d %s" % (args.skill, skill_px))
    adb.tap(*skill_px)
    time.sleep(1.5)
    p3 = os.path.join(outdir, "03_swap_dialog.png")
    img3 = _snap(adb, p3)
    ph3 = _phase(img3)
    time.sleep(1.0)                      # 面板展开动画后再拍一张（选稳定那张去量）
    p4 = os.path.join(outdir, "03_swap_dialog_after1s.png")
    img4 = _snap(adb, p4)
    ph4 = _phase(img4)
    grid = annotate(p4, os.path.join(outdir, "03_swap_dialog_grid.png"))
    _log("换人面板后相位=%s → %s" % (ph3, ph4))
    _log("图：%s / %s" % (p3, p4))
    _log("刻度图（量坐标用）：%s" % grid)
    if ph4 not in ("popup", "target_select", "overlay", "other"):
        _log("⚠ 面板后相位是 %s——技能可能没打开换人面板（换人服没装备？）" % (ph4,))
        return 2
    _log("★ 面板现在是**开着**的：里面一下都没点。请你自己按返回/取消退出。")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())

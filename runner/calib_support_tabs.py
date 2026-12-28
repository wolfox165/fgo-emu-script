# -*- coding: utf-8 -*-
"""助战职阶页签**标定/体检**：点一下、比前后两帧，验证 keymap 里的 x 是否还准。

为什么有这个工具（2026-11-08 现场）：
  `keymap.support_class_tabs` 是 2026-11-07 手工量的（节距 75px）。11-08 再跑
  「大空洞」IR 验收时，游戏 UI 变成节距 84px、最左多出一个「滚动箭头」槽位，
  于是整排坐标左偏一格：`extra=815` 点中的其实是 **EX 按钮**，代码却以为切到了
  混合职阶 —— 扫了三轮全在错的页上，最后还因为礼装门排在名字门前，把"页签点错"
  打印成"好友换了礼装，请重存参照"（差一点让人把还能用的参照重存掉）。

  这类漂移在日志里看不出来（页签点了、也没报错），所以做成工具：

    py -3.10 -X utf8 runner/calib_support_tabs.py             # 体检当前 keymap
    py -3.10 -X utf8 runner/calib_support_tabs.py --shot      # 出一张标注图供人看
    py -3.10 -X utf8 runner/calib_support_tabs.py --frame a.png --shot

判据（不依赖颜色，不依赖图标长相）：
  「选中」在画面上的表现 = 该图标多一圈高亮。所以**点第 k 个页签的前后两帧**，
  差异列里必然同时出现**旧选中图标**（失去高亮）和**新选中图标**（获得高亮）。
  只要新出现的差异列组覆盖了 keymap 里的 x，就证明这个 x 落在那个页签上。

  这比模板匹配稳：不需要锚图，不受 UI 换皮影响；也比"量像素中心"稳：
  相邻钻石在高阈值下会粘连，中心量出来会糊成一片。

安全：只点**职阶页签条**(y=155)，不点行、不点确定、不消耗任何资源。
退出码：0 = 全部命中；1 = 有页签没命中（给出实测偏移）。
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

STRIP_Y = (118, 200)          # 页签条纵向范围（1600x900 实测）
CANON_ORDER = ["all", "saber", "archer", "lancer", "rider", "caster",
               "assassin", "berserker", "extra", "mixed"]


def _changed_groups(a, b, y=STRIP_Y, th=25, min_w=18):
    """两帧在页签条内的差异 → 变化列组 [(x0, x1)]。"""
    y0, y1 = y
    d = np.abs(np.asarray(a)[y0:y1].astype(int)
               - np.asarray(b)[y0:y1].astype(int)).max(axis=2)
    col = (d >= th).sum(axis=0)
    need = max(2, (y1 - y0) // 8)
    groups, cur = [], None
    for x, c in enumerate(col):
        if c >= need:
            cur = [x, x] if cur is None else [cur[0], x]
        else:
            if cur and cur[1] - cur[0] >= min_w:
                groups.append(tuple(cur))
            cur = None
    if cur and cur[1] - cur[0] >= min_w:
        groups.append(tuple(cur))
    return groups


def _which(groups, x, tol=28):
    """差异组里是否有一组覆盖 x（±tol）。返回命中的组或 None。"""
    for a, b in groups:
        if a - tol <= x <= b + tol:
            return (a, b)
    return None


def _load_keymap():
    with open(os.path.join(ROOT, "gui", "keymap.json"), "r",
              encoding="utf-8-sig") as f:
        km = json.load(f)
    cfg = km.get("support_class_tabs") or {}
    return cfg, int(cfg.get("y", 155)), dict(cfg.get("tabs") or {})


def _snap(adb, path):
    import cv2
    adb.screencap(path)
    img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError("读帧失败：%s" % path)
    return img


def main(argv=None):
    ap = argparse.ArgumentParser(description="助战职阶页签体检（只点页签条）")
    ap.add_argument("--frame", default=None, help="只体检一张已有帧（--shot 用）")
    ap.add_argument("--shot", action="store_true", help="出一张标注图供人眼核对")
    ap.add_argument("--outdir", default=os.path.join(ROOT, "tests", "_tmp"))
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    args = ap.parse_args(argv)
    os.makedirs(args.outdir, exist_ok=True)

    cfg, tab_y, tabs = _load_keymap()
    names = [n for n in CANON_ORDER if n in tabs]
    extra_keys = [n for n in tabs if n not in CANON_ORDER]

    import cv2
    from PIL import Image, ImageDraw

    if args.frame:
        img = cv2.imdecode(np.fromfile(args.frame, dtype=np.uint8),
                           cv2.IMREAD_COLOR)
        if img is None:
            print("读帧失败：%s" % args.frame)
            return 2
        shots = [("now", img)]
        report = [{"tab": n, "x": int(tabs[n]), "hit": None} for n in names]
    else:
        import adbwrap
        adb = adbwrap.Adb(dry_run=False)     # 只用于 screencap + 点页签条
        shots, report = [], []
        prev = _snap(adb, os.path.join(args.outdir, "_tab_probe_0.png"))
        shots.append(("start", prev))
        for i, n in enumerate(names, 1):
            x = int(tabs[n])
            adb.tap(x, tab_y)                # ★只点页签条 y=155
            time.sleep(float(cfg.get("settle_s", 1.4)))
            cur = _snap(adb, os.path.join(args.outdir, "_tab_probe_%d.png" % i))
            groups = _changed_groups(prev, cur)
            hit = _which(groups, x)
            report.append({"tab": n, "x": x, "hit": hit,
                           "changed": groups})
            shots.append((n, cur))
            prev = cur

    if args.shot:
        # 把帧的页签条逐条堆叠 + 画 keymap 竖线，供人眼一次看完
        rows = shots[:]
        H = 110 * len(rows)
        canvas = Image.new("RGB", (1600, H), (16, 16, 16))
        for i, (tag, im) in enumerate(rows):
            band = cv2.cvtColor(im[STRIP_Y[0]:STRIP_Y[1], :, :], cv2.COLOR_BGR2RGB)
            band = Image.fromarray(band).resize((1600, 100), Image.LANCZOS)
            d = ImageDraw.Draw(band)
            for n in names:
                X = int(tabs[n])
                d.line([(X, 0), (X, 99)], fill=(255, 60, 60), width=2)
                d.text((X + 2, 2), n[:4], fill=(255, 235, 0))
            d.text((4, 80), "after tap: %s" % tag, fill=(0, 255, 120))
            canvas.paste(band, (0, i * 110))
        p = os.path.join(args.outdir, "calib_support_tabs.png")
        canvas.save(p)
        print("标注图：%s" % p)

    bad = [r for r in report if r.get("hit") is None and not args.frame]
    if args.json:
        print(json.dumps({"y": tab_y, "tabs": tabs, "report": report,
                          "bad": [r["tab"] for r in bad],
                          "extra_keys": extra_keys}, ensure_ascii=False,
                         indent=1))
    else:
        print("页签条 y=%d，keymap 里 %d 个键（%s）"
              % (tab_y, len(tabs), ", ".join(names)))
        if extra_keys:
            print("⚠ keymap 里有多余键（不在标准顺序里，会被遍历试到）：%s"
                  % (extra_keys,))
        for r in report:
            if args.frame:
                print("  %-9s x=%4d" % (r["tab"], r["x"]))
                continue
            if r.get("hit"):
                print("  ✓ %-9s x=%4d → 差异列组 %s 覆盖该 x" % (r["tab"], r["x"], r["hit"]))
            else:
                print("  ✗ %-9s x=%4d → **没落在这个页签上**；本次差异列组 %s"
                      % (r["tab"], r["x"], r.get("changed")))
        if bad:
            print("\n结论：%d/%d 个页签坐标已过期 → 按 --shot 的标注图重新量，"
                  "再改 gui/keymap.json 的 support_class_tabs.tabs"
                  % (len(bad), len(names)))
            return 1
        if not args.frame:
            print("\n结论：%d 个页签全部命中 ✓（keymap 与当前 UI 一致）"
                  % len(names))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())

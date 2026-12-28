# -*- coding: utf-8 -*-
r"""结算期标定工具（2026-09-13 第 25 轮；只读，不注入任何点击）。

用途（两件事，都是"抓当前帧 + 叠网格 + 读数"）：
  1) **AP 恢复道具果实行**（需求 B）：把游戏停在"行动力回复"弹窗，抓帧后按
     名称文本读数，生成 anchors/ap_name_<档位>.png 并给出 keymap.loop.ap_items
     坐标（铜/青铜果实需要滚动列表后分别抓帧）。
  2) **结算期额外画面的"返回/关闭"按钮**（需求 A）：把游戏停在任意结算面板
     （满羁绊/礼装/额外掉落列表…），抓帧后读出左上角『返回』或右上 ✕ 中心，
     填 keymap.loop.settlement_generic_taps 的最后一项（默认 (52,39)）。

用法（模拟器处于目标画面时运行）：
  py -3.10 -X utf8 gui\calib_settlement.py                 # 抓帧 + 网格图
  py -3.10 -X utf8 gui\calib_settlement.py --ap-row gold 745 400
      # 额外从 (745,400) 上移 17px 裁剪 42px 高的名称带 → anchors/ap_name_gold.png

输出：runner\out\calib_settlement_<ts>\frame.png + frame_grid.png
读数说明：网格 100px/格，黄色=0/500 轴（×1.5 换算自查看器缩放的坑见 README）。
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "runner"))

import cv2  # noqa: E402

from adbwrap import Adb, DEFAULT_ADB, DEFAULT_SERIAL  # noqa: E402
import phase_detect as pd  # noqa: E402

GRID = 100          # 网格间距（设备坐标 1600x900）
AP_NAME_X = (520, 700)   # 果实名称带 x 范围（与 anchors/ap_name_*.png 同几何）
AP_NAME_DY = -17         # 名称带相对行中心的 y 偏移（行中心-17 起）
AP_NAME_H = 42           # 名称带高度
# 2026-09-13 真机实测（两个 UI 实例）：列表顶部状态行中心 圣晶石 y≈225 /
# 黄金果实 y≈400 / 白银果实 y≈578，**行距 184.5px**；青铜/赤铜在列表下方，
# 需拖滚动条到底（实测 drag (1288,300)->(1288,560)）后再抓一帧。
# 阈值提示：名称带模板的"正确行 vs 错行"实测分离=0.971~1.000 vs ≤0.785
# （青铜↔赤铜一字之差）→ keymap.loop.ap_name_th 取 0.85。


def draw_grid(img, w, h):
    g = img.copy()
    for x in range(0, w, GRID):
        major = (x % 500 == 0)
        cv2.line(g, (x, 0), (x, h - 1),
                 (0, 255, 255) if major else (0, 0, 255), 2 if major else 1)
        cv2.putText(g, str(x), (x + 3, 22), cv2.FONT_HERSHEY_SIMPLEX,
                    0.6 if major else 0.45,
                    (0, 255, 255) if major else (0, 0, 255), 1, cv2.LINE_AA)
    for y in range(0, h, GRID):
        major = (y % 500 == 0)
        cv2.line(g, (0, y), (w - 1, y),
                 (0, 255, 255) if major else (0, 0, 255), 2 if major else 1)
        cv2.putText(g, str(y), (3, y + 16), cv2.FONT_HERSHEY_SIMPLEX,
                    0.6 if major else 0.45,
                    (0, 255, 255) if major else (0, 0, 255), 1, cv2.LINE_AA)
    return g


def crop_ap_name(img, key, cy):
    """按 AP 名称带几何裁剪并写入 anchors/ap_name_<key>.png；返回路径。"""
    y1 = max(0, int(cy) + AP_NAME_DY)
    y2 = min(img.shape[0], y1 + AP_NAME_H)
    crop = img[y1:y2, AP_NAME_X[0]:AP_NAME_X[1]]
    if crop.size == 0:
        raise IOError("裁剪区域为空（行中心 %s 越界？）" % cy)
    anchors = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "anchors")
    os.makedirs(anchors, exist_ok=True)
    out = os.path.join(anchors, "ap_name_%s.png" % key)
    cv2.imencode(".png", crop)[1].tofile(out)
    return out


def main():
    ap = argparse.ArgumentParser(description="结算期标定（AP 果实行 / 返回按钮）")
    ap.add_argument("--ap-row", nargs=3, metavar=("KEY", "X", "Y"),
                    default=None,
                    help="额外裁剪果实名称带：KEY ∈ gold/silver/copper/bronze，"
                         "X Y = 果实行中心（读网格图得到）")
    ap.add_argument("--no-capture", action="store_true",
                    help="用已有 --frame 图，不再 adb 抓帧")
    ap.add_argument("--frame", default=None, help="已有 PNG（配合 --no-capture）")
    args = ap.parse_args()

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ts = time.strftime("%Y%m%d_%H%M%S")
    outdir = os.path.join(root, "runner", "out", "calib_settlement_%s" % ts)
    os.makedirs(outdir, exist_ok=True)
    p = args.frame or os.path.join(outdir, "frame.png")
    if not args.no_capture:
        adb = Adb(adb=DEFAULT_ADB, serial=DEFAULT_SERIAL, dry_run=True,
                  workdir=os.path.join(outdir, "_adb"))
        adb.screencap(p)
    img = pd.load_frame(p)
    h, w = img.shape[:2]
    print("frame: %s  尺寸=%dx%d" % (p, w, h))
    phase, feat = pd.classify(img)
    print("phase=%s bright=%.3f attack_px=%d buckets=%s"
          % (phase, feat["bright_frac"], feat["attack_px"],
             feat["card_bucket_counts"]))
    print("AP 弹窗判定: %s（标题带模板 anchors/ap_recover.png）"
          % ("是" if _is_ap(img) else "否"))
    gp = os.path.join(outdir, "frame_grid.png")
    cv2.imencode(".png", draw_grid(img, w, h))[1].tofile(gp)
    print("grid image: %s" % gp)
    if args.ap_row:
        key, x, y = args.ap_row[0], int(args.ap_row[1]), int(args.ap_row[2])
        out = crop_ap_name(img, key, y)
        print("名称带模板: %s（请在预览里确认是 '%s' 那一行）" % (out, key))
        print("→ 把 %s 行坐标填进 keymap.loop.ap_items.%s = [%d, %d]"
              % (key, key, x, y))
    print("读数提示：网格 100px/格（黄线=0/500 轴）。")
    print("  · AP 果实行（顶部状态）：圣晶石 y≈225 / 黄金果实 y≈400 / "
          "白银果实 y≈578，行距 184.5px。")
    print("  · 青铜/赤铜在列表下方 → 先拖右侧滚动条到底（实测 "
          "(1288,300)→(1288,560)，**别用列表区滑动**：起点可能落在果实行上"
          "有消耗道具风险），再抓一帧读数。")
    print("  · 结算面板『返回』按钮：读左上角白胶囊中心，填入 "
          "keymap.loop.settlement_generic_taps 第 4 项（默认 52,39）。")
    print("  · 若面板有右上 ✕：读中心后作为第 5 项追加。")


def _is_ap(img):
    try:
        import battle_loop as BL
        bl = BL.BattleLoop.__new__(BL.BattleLoop)
        bl.km = BL.load_keymap()
        bl.support_cfg = {}
        return BL.BattleLoop._is_ap_dialog(bl, img)
    except Exception:
        return False


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()

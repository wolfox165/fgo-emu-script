# -*- coding: utf-8 -*-
r"""敌方目标坐标标定：抓当前帧 → 画 100px 网格 → 保存图片供肉眼读中心点。

用法（模拟器处于战斗中，敌方可见时运行；只读，不注入）：
  py -3.10 -X utf8 gui\calib_enemies.py

输出：
  runner\out\calib_enemies_<ts>\frame.png        原始帧（1600x900 设备坐标）
  runner\out\calib_enemies_<ts>\frame_grid.png   叠加网格+坐标数字的图（每 100px 一格）

标定步骤：
  1. 进入战斗界面（command/card_select，敌方 1~3 可见）；
  2. 运行本脚本，用图片查看器打开 frame_grid.png（别用会缩放的编辑器）；
  3. 读出 敌1/敌2/敌3 的图标中心 (x,y)（黄字=0/500 轴，红字=100/200/300/400）；
  4. 把三点填入 gui\keymap.json 的 enemy_targets.enemy_1/2/3。

注意：敌人死亡后剩余敌人的位置会变化，标定坐标只对"该敌仍存活"的场景有效；
跨面/跨轮使用时请按回合(T)或重新录点。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "runner"))

import cv2  # noqa: E402

from adbwrap import Adb, DEFAULT_ADB, DEFAULT_SERIAL  # noqa: E402
import phase_detect as pd  # noqa: E402

GRID = 100  # 网格间距 px（设备坐标 1600x900）


def main():
    ts = time.strftime("%Y%m%d_%H%M%S")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    outdir = os.path.join(root, "runner", "out",
                          "calib_enemies_%s" % ts)
    os.makedirs(outdir, exist_ok=True)
    adb = Adb(adb=DEFAULT_ADB, serial=DEFAULT_SERIAL, dry_run=True,
              workdir=os.path.join(outdir, "_adb"))
    p = os.path.join(outdir, "frame.png")
    adb.screencap(p)
    img = pd.load_frame(p)
    h, w = img.shape[:2]
    print("frame: %s  尺寸=%dx%d" % (p, w, h))
    phase, feat = pd.classify(img)
    print("phase=%s feat=%s" % (phase, feat))
    if phase not in ("command", "card_select"):
        print("WARN: 当前判定阶段=%s，不在战斗界面（敌方可能不可见/位置不可靠），"
              "建议进入战斗后再标定。" % phase)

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
    gp = os.path.join(outdir, "frame_grid.png")
    cv2.imencode(".png", g)[1].tofile(gp)
    print("grid image: %s" % gp)
    print("请读出 敌1/敌2/敌3 中心 (x,y) → 填入 gui\\keymap.json 的 enemy_targets。")


if __name__ == "__main__":
    main()

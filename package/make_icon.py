# -*- coding: utf-8 -*-
"""生成 exe 图标（package/make_icon.py，构建期一次性使用）。

不引入外部素材：用与 GUI 一致的配色自绘一个 256x256 PNG
（FGO 指令卡风格：红卡 + 金框），交由 PyInstaller 转成 .ico。
需要 Qt 可在无显示环境创建 QPixmap（QGuiApplication 用 offscreen 平台）。
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF, Qt          # noqa: E402
from PySide6.QtGui import (QBrush, QColor, QFont, QGuiApplication, QPainter,
                           QPen, QPixmap)      # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "emu_icon.png")


def main():
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    assert app is not None
    S = 256
    pm = QPixmap(S, S)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    # 卡面（红）
    p.setPen(QPen(QColor(212, 168, 62), 10))
    p.setBrush(QBrush(QColor(214, 69, 65)))
    p.drawRoundedRect(QRectF(28, 20, 200, 216), 22, 22)
    # 卡面高光
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(255, 255, 255, 38)))
    p.drawRoundedRect(QRectF(44, 36, 168, 84), 16, 16)
    # 宝具金星
    p.setBrush(QBrush(QColor(212, 168, 62)))
    p.drawEllipse(QRectF(96, 84, 64, 64))
    # 「NP」字样
    p.setPen(QPen(QColor(255, 255, 255)))
    f = QFont("Arial", 44)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(0, 156, S, 64), Qt.AlignCenter, "NP")
    p.end()
    ok = pm.save(OUT, "PNG")
    print("icon ->", OUT, "ok =", ok)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

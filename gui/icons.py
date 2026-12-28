# -*- coding: utf-8 -*-
"""自绘矢量图标按钮：模仿 FGO 战斗界面布局的简化图标（不使用游戏原图）。

kind:
  skill      圆形技能图标（key=a..i；state: ready/used 用明暗区分）
  card_r/g/b 指令卡（红/绿/蓝 色带，可选显示 slot 号）
  np         宝具卡（金色圆）
  attack     攻击（蓝色大圆）
  enemy      敌方槽位
  servant    从者槽位（阵营底色 + 序号）
  master     御主/战斗菜单小图标
  target     目标选择
  top_right  右上收拢按钮
  retreat    撤退（红）
  generic    普通小方（备用）
"""
from PySide6.QtCore import Qt, QRectF, QSize, QPointF
from PySide6.QtGui import QPainter, QColor, QBrush, QPen, QFont, QFontMetrics, QPixmap, QIcon
from PySide6.QtWidgets import QPushButton

COLORS = {
    "red": QColor(214, 69, 65),
    "green": QColor(74, 160, 96),
    "blue": QColor(88, 128, 214),
    "gold": QColor(212, 168, 62),
    "dark": QColor(60, 60, 66),
    "grey": QColor(130, 130, 138),
}

FONT_FAMILY = "Microsoft YaHei"


class IconButton(QPushButton):
    def __init__(self, kind, label="", size=None, parent=None, data=None):
        super().__init__(parent)
        self.kind = kind
        self.label = label
        self.data = data or {}
        self.state = None            # skill: ready/used；其他自定义
        self.highlight = False       # np 卡等环形高亮
        self.selected = False        # 从者/敌方目标：选中显示金色外框
        self._size = QSize(*(size or (56, 56)))
        self.setFixedSize(self._size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFlat(True)

    def set_state(self, st):
        self.state = st
        self.update()

    def set_highlight(self, on):
        self.highlight = on
        self.update()

    def set_selected(self, on):
        """选中态：金色外框（点击目标从者/敌方后标注）。"""
        self.selected = on
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        pressed = self.isDown()
        if pressed:
            r.adjust(2, 2, -2, -2)
        k = self.kind
        if k == "skill":
            self._paint_circle(p, r, self._skill_color(), True)
            self._paint_text(p, r, self.label, 11)
        elif k.startswith("card_"):
            self._paint_card(p, r, k[-1])
        elif k == "np":
            self._paint_circle(p, r, COLORS["gold"], True)
            self._paint_text(p, r, "宝", 15)
        elif k == "attack":
            self._paint_circle(p, r, QColor(48, 128, 226), True)
            self._paint_text(p, r, "攻击", 13)
        elif k == "enemy":
            self._paint_circle(p, r, QColor(150, 40, 40), True)
            self._paint_text(p, r, self.label or "敌", 12)
        elif k == "servant":
            self._paint_circle(p, r, QColor(70, 90, 130), True)
            self._paint_text(p, r, self.label or "从", 14)
        elif k == "master":
            self._paint_circle(p, r, QColor(100, 100, 105), True)
            self._paint_text(p, r, self.label or "御", 11)
        elif k == "target":
            self._paint_circle(p, r, QColor(140, 60, 160), True)
            self._paint_text(p, r, self.label or "选", 12)
        elif k == "top_right":
            self._paint_round_rect(p, r, QColor(90, 95, 120))
            self._paint_text(p, r, "▣", 12)
        elif k == "retreat":
            self._paint_round_rect(p, r, QColor(190, 40, 40))
            self._paint_text(p, r, "撤退", 12)
        elif k == "generic":
            self._paint_round_rect(p, r, QColor(110, 110, 120))
            self._paint_text(p, r, self.label or "", 11)
        # 选中态：金色外框（覆盖在最上层，表明当前选中的目标）
        if self.selected:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 215, 0), 3))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5),
                              8, 8)
        p.end()

    def _skill_color(self):
        if self.state == "used":
            return COLORS["grey"]
        base = COLORS["dark"]
        return base

    def _paint_circle(self, p, r, color, border=False):
        p.setBrush(QBrush(color))
        p.setPen(QPen(QColor(255, 255, 255, 160) if border else Qt.NoPen, 2))
        p.drawEllipse(r)

    def _paint_round_rect(self, p, r, color):
        p.setBrush(QBrush(color))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(r, 8, 8)

    def _paint_card(self, p, r, kind):
        # 竖向卡片：底色深 + 左侧色带 + 中央几何标记
        color = {"r": COLORS["red"], "g": COLORS["green"],
                 "b": COLORS["blue"]}.get(kind, COLORS["grey"])
        p.setBrush(QBrush(QColor(38, 38, 44)))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(r, 6, 6)
        band = QRectF(r.x() + 4, r.y() + 4, r.width() * 0.22, r.height() - 8)
        p.setBrush(QBrush(color))
        p.drawRoundedRect(band, 3, 3)
        # 中央标记（菱形/三角/圆）
        cx, cy = r.center().x(), r.center().y()
        p.setBrush(QBrush(color))
        if kind == "r":
            hw, hh = r.width() * 0.25, r.height() * 0.25
            p.drawPolygon([QPointF(cx, cy - hh), QPointF(cx + hw, cy),
                           QPointF(cx, cy + hh), QPointF(cx - hw, cy)])
        elif kind == "g":
            p.drawEllipse(QRectF(cx - r.width() * 0.18, cy - r.height() * 0.18,
                                 r.width() * 0.36, r.height() * 0.36))
        else:
            p.drawRect(QRectF(cx - r.width() * 0.16, cy - r.height() * 0.16,
                              r.width() * 0.32, r.height() * 0.32))
        # 底部标签：同色卡区分标记（红1/红2…）
        if self.label:
            f = QFont(FONT_FAMILY)
            f.setPixelSize(10)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255))
            p.drawText(QRectF(r.x(), r.y() + r.height() * 0.70,
                              r.width(), r.height() * 0.30),
                       Qt.AlignCenter, self.label)

    def _paint_text(self, p, r, text, size):
        f = QFont(FONT_FAMILY)
        f.setPixelSize(size)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255))
        fm = QFontMetrics(f)
        tw, th = fm.horizontalAdvance(text), fm.height()
        p.drawText(r, Qt.AlignCenter, text)


def icon_pixmap(kind, label="", size=56, state=None):
    """离屏渲染一个图标（供列表/工具使用）。"""
    btn = IconButton(kind, label, size=(size, size))
    if state:
        btn.state = state
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    btn.render(pm)
    return pm


def make_icon(kind, label="", size=56, state=None):
    return QIcon(icon_pixmap(kind, label, size, state))

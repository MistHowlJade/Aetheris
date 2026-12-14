"""Aetheris Qt GUI（v0.19）：PySide6 新界面，设计规范见 DESIGN.md。

学 PCL2 的「干净」：浅色底、白卡片、大留白、圆角+柔和阴影、清晰字号层级；
保留 Aetheris 神秘以太：深空渐变 Hero、星点、紫→青点缀。
核心逻辑全部复用既有模块；旧 Tkinter GUI（gui.py）保留为 fallback。
"""
from __future__ import annotations

import math
import os
import random
import sys
import threading
import webbrowser
from pathlib import Path

from . import __version__
from .config import LauncherConfig

try:
    from PySide6.QtCore import (QEasingCurve, Property, QPropertyAnimation, Qt,
                                QThread, Signal)
    from PySide6.QtGui import (QBrush, QColor, QFont, QLinearGradient,
                               QPainter, QPainterPath, QPen, QPixmap,
                               QRadialGradient)
    from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox,
                                   QFileDialog, QFrame, QGraphicsDropShadowEffect,
                                   QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                                   QLineEdit, QListWidget, QListWidgetItem,
                                   QMainWindow, QMessageBox, QPlainTextEdit,
                                   QProgressBar, QPushButton, QScrollArea,
                                   QSlider, QSpinBox, QStackedWidget,
                                   QVBoxLayout, QWidget)
    _QT_AVAILABLE = True
except Exception:  # pragma: no cover - 无 Qt 环境走 Tk fallback
    _QT_AVAILABLE = False


def qt_available() -> bool:
    return _QT_AVAILABLE


# ---------------------------------------------------------------- 设计令牌
class T:
    """Design tokens（与 DESIGN.md 一致）。"""
    BG = "#eef0f6"          # 内容区底：浅薰衣草灰
    SIDEBAR = "#e7eaf4"
    CARD = "#ffffff"
    BORDER = "#e2e5f0"
    TEXT = "#1b1e2a"
    MUTED = "#5a6076"
    FAINT = "#8a90a6"
    ACCENT = "#6d5df0"      # 以太紫
    ACCENT_DARK = "#5a4bd8"
    ACCENT_SOFT = "#ece9ff"  # 选中胶囊底
    TEAL = "#0fb5a3"
    DANGER = "#e5484d"
    R_CARD = 12
    R_CTRL = 8
    # 深色模式
    D_BG = "#10121e"
    D_SIDEBAR = "#14172a"
    D_CARD = "#1a1e33"
    D_BORDER = "#262b47"
    D_TEXT = "#eef0ff"
    D_MUTED = "#9aa3c7"


def _qss(dark: bool = False) -> str:
    bg = T.D_BG if dark else T.BG
    side = T.D_SIDEBAR if dark else T.SIDEBAR
    card = T.D_CARD if dark else T.CARD
    border = T.D_BORDER if dark else T.BORDER
    text = T.D_TEXT if dark else T.TEXT
    muted = T.D_MUTED if dark else T.MUTED
    field = "#12152a" if dark else "#ffffff"
    hover = "#232848" if dark else "#eef0fa"
    return f"""
    QWidget {{ color: {text}; font-size: 13px; }}
    QMainWindow, #Root {{ background: {bg}; }}
    #Sidebar {{ background: {side}; border-right: 1px solid {border}; }}
    #TopBar {{ background: transparent; }}
    QLabel#PageTitle {{ font-size: 22px; font-weight: 700; color: {text}; }}
    QLabel#PageSub {{ font-size: 12px; color: {muted}; }}
    QLabel#CardTitle {{ font-size: 15px; font-weight: 700; color: {text}; }}
    QLabel#Muted {{ color: {muted}; font-size: 12px; }}
    QLabel#FieldLabel {{ color: {muted}; font-size: 12px; font-weight: 600; }}
    QLabel#StatNum {{ font-size: 24px; font-weight: 800; color: {text}; }}
    QLabel#StatLab {{ font-size: 12px; color: {muted}; }}
    QFrame#Card {{ background: {card}; border: 1px solid {border};
                   border-radius: {T.R_CARD}px; }}
    QPushButton {{ background: {card}; color: {text};
                   border: 1px solid {border}; border-radius: {T.R_CTRL}px;
                   padding: 8px 16px; font-size: 13px; }}
    QPushButton:hover {{ background: {hover}; border-color: #c9cdea; }}
    QPushButton:pressed {{ background: {T.ACCENT_SOFT}; }}
    QPushButton:disabled {{ color: {T.FAINT}; background: {hover}; }}
    QPushButton#Primary {{ background: {T.ACCENT}; color: #ffffff;
                           border: none; font-weight: 700; padding: 10px 22px; }}
    QPushButton#Primary:hover {{ background: {T.ACCENT_DARK}; }}
    QPushButton#Primary:disabled {{ background: #b9b2e8; color: #ffffff; }}
    QPushButton#Danger {{ color: {T.DANGER}; }}
    QPushButton#Danger:hover {{ background: #fdecec; border-color: #f5c6c8; }}
    QPushButton#Ghost {{ background: transparent; border: none; color: {muted};
                         padding: 6px 10px; }}
    QPushButton#Ghost:hover {{ color: {T.ACCENT}; background: {hover}; }}
    QLineEdit, QComboBox, QSpinBox {{
        background: {field}; color: {text}; border: 1px solid {border};
        border-radius: {T.R_CTRL}px; padding: 8px 12px; font-size: 13px;
        selection-background-color: {T.ACCENT_SOFT}; }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
        border: 1px solid {T.ACCENT}; }}
    QComboBox::drop-down {{ border: none; width: 28px; }}
    QComboBox QAbstractItemView {{ background: {card}; color: {text};
        border: 1px solid {border}; border-radius: 10px; padding: 6px;
        selection-background-color: {T.ACCENT_SOFT};
        selection-color: {T.ACCENT_DARK}; outline: none; }}
    QCheckBox {{ spacing: 8px; color: {text}; }}
    QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px;
        border: 1px solid {border}; background: {field}; }}
    QCheckBox::indicator:checked {{ background: {T.ACCENT};
        border-color: {T.ACCENT}; }}
    QListWidget {{ background: transparent; border: none; outline: none; }}
    QListWidget::item {{ padding: 9px 12px; border-radius: 10px;
                         color: {text}; }}
    QListWidget::item:hover {{ background: {hover}; }}
    QListWidget::item:selected {{ background: {T.ACCENT_SOFT};
                                  color: {T.ACCENT_DARK}; font-weight: 600; }}
    QPlainTextEdit {{ background: {"#12152a" if dark else "#f4f5fa"};
        color: {text}; border: 1px solid {border}; border-radius: 12px;
        padding: 10px;
        font-family: "Cascadia Code", "Consolas", "DejaVu Sans Mono", monospace;
        font-size: 12px; }}
    QPlainTextEdit#LogView {{ background: #171a2e; color: #c9d4ff;
                              border: none; }}
    QProgressBar {{ background: {hover}; border: none; border-radius: 5px;
                    height: 8px; text-align: center; color: transparent; }}
    QProgressBar::chunk {{ border-radius: 5px;
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 {T.ACCENT}, stop:1 {T.TEAL}); }}
    QSlider::groove:horizontal {{ height: 6px; border-radius: 3px;
                                  background: {hover}; }}
    QSlider::sub-page:horizontal {{ height: 6px; border-radius: 3px;
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 {T.ACCENT}, stop:1 {T.TEAL}); }}
    QSlider::handle:horizontal {{ width: 18px; height: 18px; margin: -6px 0;
        border-radius: 9px; background: #ffffff;
        border: 2px solid {T.ACCENT}; }}
    QScrollArea {{ border: none; background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: #c6cbdf; border-radius: 4px;
                                   min-height: 36px; }}
    QScrollBar::handle:vertical:hover {{ background: #a9b0cc; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0; }}
    QToolTip {{ background: {text}; color: #ffffff; border: none;
                border-radius: 6px; padding: 5px 9px; font-size: 12px; }}
    """


def _font(size: int = 13, bold: bool = False) -> "QFont":
    f = QFont()
    f.setFamilies(["Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC",
                   "Segoe UI", "sans-serif"])
    f.setPixelSize(size)
    f.setBold(bold)
    return f


def _shadow(widget, blur: int = 28, dy: int = 8, alpha: int = 26) -> None:
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setOffset(0, dy)
    eff.setColor(QColor(38, 42, 92, alpha))
    widget.setGraphicsEffect(eff)


# ---------------------------------------------------------------- 自定义绘制
class LogoWidget(QWidget):
    """以太星芒 Logo：紫→青渐变菱形 + 星芒，抗锯齿绘制。"""

    def __init__(self, size: int = 38, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.width()
        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0, QColor("#7c5cff"))
        grad.setColorAt(1, QColor("#12c2b2"))
        path = QPainterPath()
        cx = cy = s / 2
        r = s * 0.46
        for i, (dx, dy) in enumerate([(0, -1), (1, 0), (0, 1), (-1, 0)]):
            x, y = cx + dx * r, cy + dy * r
            (path.moveTo if i == 0 else path.lineTo)(x, y)
        path.closeSubpath()
        p.fillPath(path, QBrush(grad))
        # 内星芒
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 235))
        star = QPainterPath()
        R, r2 = s * 0.20, s * 0.055
        for i in range(8):
            ang = math.pi / 2 + i * math.pi / 4
            rad = R if i % 2 == 0 else r2
            x, y = cx + rad * math.cos(ang), cy - rad * math.sin(ang)
            (star.moveTo if i == 0 else star.lineTo)(x, y)
        star.closeSubpath()
        p.drawPath(star)
        p.end()


class IconWidget(QWidget):
    """极简线条图标（1.8px 圆头描边），避免廉价 Unicode 符号感。"""

    def __init__(self, kind: str, color: str = "#7a8099", size: int = 19,
                 parent=None):
        super().__init__(parent)
        self.kind = kind
        self.color = QColor(color)
        self.setFixedSize(size, size)

    def set_color(self, color: str) -> None:
        self.color = QColor(color)
        self.update()

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(self.color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        s = self.width()
        u = s / 24.0  # 24 网格

        def pt(x, y):
            return (x * u, y * u)

        def line(x1, y1, x2, y2):
            p.drawLine(*pt(x1, y1), *pt(x2, y2))

        def poly(points, close=False, fill=False):
            path = QPainterPath()
            for i, (x, y) in enumerate(points):
                (path.moveTo if i == 0 else path.lineTo)(*pt(x, y))
            if close:
                path.closeSubpath()
            if fill:
                p.fillPath(path, QBrush(self.color))
            else:
                p.drawPath(path)

        k = self.kind
        if k == "home":
            poly([(4, 11), (12, 4), (20, 11)])
            poly([(6, 9.5), (6, 20), (18, 20), (18, 9.5)])
        elif k == "play":
            poly([(8, 5), (19, 12), (8, 19)], close=True, fill=True)
        elif k == "globe":
            p.drawEllipse(*pt(4, 4), 16 * u, 16 * u)
            line(4, 12, 20, 12)
            path = QPainterPath()
            path.moveTo(*pt(12, 4))
            path.cubicTo(*pt(8.5, 8), *pt(8.5, 16), *pt(12, 20))
            path.cubicTo(*pt(15.5, 16), *pt(15.5, 8), *pt(12, 4))
            p.drawPath(path)
        elif k == "server":
            p.drawRoundedRect(4 * u, 4 * u, 16 * u, 7 * u, 2 * u, 2 * u)
            p.drawRoundedRect(4 * u, 13 * u, 16 * u, 7 * u, 2 * u, 2 * u)
            p.setBrush(QBrush(self.color))
            p.drawEllipse(*pt(7, 6.6), 1.8 * u, 1.8 * u)
            p.drawEllipse(*pt(7, 15.6), 1.8 * u, 1.8 * u)
        elif k == "box":
            poly([(12, 3), (20, 7.5), (20, 16.5), (12, 21), (4, 16.5),
                  (4, 7.5)], close=True)
            poly([(4, 7.5), (12, 12), (20, 7.5)])
            line(12, 12, 12, 21)
        elif k == "puzzle":
            p.drawRoundedRect(4 * u, 4 * u, 16 * u, 16 * u, 3 * u, 3 * u)
            line(4, 12, 20, 12)
            line(12, 4, 12, 12)
        elif k == "layers":
            poly([(12, 3), (21, 8), (12, 13), (3, 8)], close=True)
            poly([(3, 13), (12, 18), (21, 13)])
            poly([(3, 17.5), (12, 22.5), (21, 17.5)])
        elif k == "image":
            p.drawRoundedRect(3.5 * u, 5 * u, 17 * u, 14 * u, 2.5 * u, 2.5 * u)
            p.setBrush(QBrush(self.color))
            p.drawEllipse(*pt(8, 9), 2.4 * u, 2.4 * u)
            p.setBrush(Qt.NoBrush)
            poly([(4, 18), (10, 12.5), (14, 16), (16.5, 13.5), (20, 17)])
        elif k == "cube":
            poly([(12, 3), (20, 7.5), (12, 12), (4, 7.5)], close=True)
            poly([(4, 7.5), (12, 12), (12, 21), (4, 16.5)], close=True)
            poly([(20, 7.5), (12, 12), (12, 21), (20, 16.5)], close=True)
        elif k == "world":
            p.drawEllipse(*pt(4, 4), 16 * u, 16 * u)
            poly([(4.5, 9), (19.5, 9)])
            poly([(4.5, 15), (19.5, 15)])
        elif k == "user":
            p.drawEllipse(*pt(8.5, 4), 7 * u, 7 * u)
            path = QPainterPath()
            path.moveTo(*pt(4.5, 20.5))
            path.cubicTo(*pt(6, 15.5), *pt(18, 15.5), *pt(19.5, 20.5))
            p.drawPath(path)
        elif k == "download":
            line(12, 4, 12, 15)
            poly([(6.5, 10), (12, 15.5), (17.5, 10)])
            line(4.5, 19.5, 19.5, 19.5)
        elif k == "alert":
            poly([(12, 4), (21, 20), (3, 20)], close=True)
            line(12, 10, 12, 14.5)
            p.setBrush(QBrush(self.color))
            p.drawEllipse(*pt(11.2, 16.8), 1.6 * u, 1.6 * u)
        elif k == "sliders":
            line(5, 7, 19, 7)
            line(5, 12, 19, 12)
            line(5, 17, 19, 17)
            for cx, cy in [(9, 7), (15, 12), (8, 17)]:
                p.setBrush(QBrush(QColor("#ffffff")))
                p.drawEllipse(*pt(cx - 2.2, cy - 2.2), 4.4 * u, 4.4 * u)
                p.setBrush(Qt.NoBrush)
        elif k == "list":
            for y in (6, 12, 18):
                line(9, y, 20, y)
                p.setBrush(QBrush(self.color))
                p.drawEllipse(*pt(4.4, y - 0.9), 1.8 * u, 1.8 * u)
                p.setBrush(Qt.NoBrush)
        elif k == "gauge":
            path = QPainterPath()
            path.moveTo(*pt(4, 18))
            path.arcTo(4 * u, 5 * u, 16 * u, 16 * u, 180, -180)
            p.drawPath(path)
            line(12, 17, 16.5, 10)
            p.setBrush(QBrush(self.color))
            p.drawEllipse(*pt(10.9, 15.9), 2.2 * u, 2.2 * u)
        elif k == "refresh":
            path = QPainterPath()
            path.arcTo(4.5 * u, 4.5 * u, 15 * u, 15 * u, 60, 290)
            p.drawPath(path)
            poly([(19.5, 3.5), (19.8, 8.5), (14.8, 7.6)])
        elif k == "wifi":
            for r, a in [(13, 0.45), (9, 0.7), (5, 1.0)]:
                pen2 = QPen(QColor(self.color.red(), self.color.green(),
                                   self.color.blue(), int(255 * a)),
                            1.8, Qt.SolidLine, Qt.RoundCap)
                p.setPen(pen2)
                path = QPainterPath()
                path.arcTo((12 - r) * u, (19 - r) * u, 2 * r * u, 2 * r * u,
                           35, 110)
                p.drawPath(path)
            p.setPen(pen)
            p.setBrush(QBrush(self.color))
            p.drawEllipse(*pt(10.9, 17.9), 2.2 * u, 2.2 * u)
        elif k == "moon":
            path = QPainterPath()
            path.moveTo(*pt(19, 14.5))
            path.arcTo(4 * u, 3 * u, 16 * u, 16 * u, -55, 250)
            path.cubicTo(*pt(10, 16), *pt(12.5, 9), *pt(19, 4.5))
            p.drawPath(path)
        else:
            p.drawEllipse(*pt(5, 5), 14 * u, 14 * u)
        p.end()


class HeroBanner(QWidget):
    """首页 Hero：深空渐变 + 星点 + 星球辉光 + 山峦剪影（程序绘制）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(196)
        rng = random.Random(20261214)
        self._stars = [(rng.random(), rng.random() * 0.75,
                        rng.uniform(0.7, 2.1), rng.uniform(90, 255))
                       for _ in range(150)]

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        clip = QPainterPath()
        clip.addRoundedRect(0, 0, w, h, 20, 20)
        p.setClipPath(clip)
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0, QColor("#171038"))
        grad.setColorAt(0.45, QColor("#3b2385"))
        grad.setColorAt(0.8, QColor("#155e75"))
        grad.setColorAt(1, QColor("#0b3b4a"))
        p.fillRect(0, 0, w, h, QBrush(grad))
        # 星云辉光
        for cx, cy, r, col in [(0.78, 0.1, 0.55, (124, 92, 255, 70)),
                               (0.15, 0.9, 0.5, (18, 194, 178, 46)),
                               (0.55, 0.35, 0.35, (90, 140, 255, 40))]:
            rg = QRadialGradient(w * cx, h * cy, w * r)
            rg.setColorAt(0, QColor(*col))
            rg.setColorAt(1, QColor(col[0], col[1], col[2], 0))
            p.fillRect(0, 0, w, h, QBrush(rg))
        # 星点
        p.setPen(Qt.NoPen)
        for x, y, r, a in self._stars:
            p.setBrush(QColor(255, 255, 255, int(a)))
            p.drawEllipse(x * w, y * h, r, r)
        # 星球（右上）
        px, py, pr = w * 0.865, h * 0.34, min(w, h) * 0.30
        glow = QRadialGradient(px, py, pr * 1.9)
        glow.setColorAt(0, QColor(160, 140, 255, 90))
        glow.setColorAt(1, QColor(160, 140, 255, 0))
        p.fillRect(0, 0, w, h, QBrush(glow))
        pg = QRadialGradient(px - pr * 0.35, py - pr * 0.4, pr * 1.6)
        pg.setColorAt(0, QColor("#cdbfff"))
        pg.setColorAt(0.45, QColor("#7c5cff"))
        pg.setColorAt(1, QColor("#241257"))
        p.setBrush(QBrush(pg))
        p.drawEllipse(px - pr, py - pr, pr * 2, pr * 2)
        # 星环
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(140, 240, 225, 170), 2.4))
        p.save()
        p.translate(px, py)
        p.rotate(-16)
        p.drawEllipse(-pr * 1.55, -pr * 0.34, pr * 3.1, pr * 0.68)
        p.restore()
        # 山峦剪影（两层）
        for base, col, seed in [(0.86, QColor(23, 16, 56, 150), 7),
                                (0.96, QColor(13, 9, 36, 215), 13)]:
            rng = random.Random(seed)
            path = QPainterPath()
            path.moveTo(0, h)
            x = 0.0
            while x < w:
                x += w * rng.uniform(0.05, 0.11)
                y = h * (base - rng.uniform(0, 0.16))
                path.lineTo(min(x, w), y)
            path.lineTo(w, h)
            path.closeSubpath()
            p.setPen(Qt.NoPen)
            p.fillPath(path, QBrush(col))
        p.end()


class GradientButton(QPushButton):
    """大胶囊渐变主按钮：悬停提亮动画（QPropertyAnimation 驱动）。"""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(54)
        self._hover = 0.0
        self._anim = QPropertyAnimation(self, b"hoverF", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.setStyleSheet("QPushButton{background:transparent;border:none;"
                           "color:white;font-size:16px;font-weight:700;}")

    def get_hover(self):
        return self._hover

    def set_hover(self, v):
        self._hover = float(v)
        self.update()

    hoverF = Property(float, get_hover, set_hover)

    def enterEvent(self, ev):  # noqa: N802
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(1.0)
        self._anim.start()
        super().enterEvent(ev)

    def leaveEvent(self, ev):  # noqa: N802
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(0.0)
        self._anim.start()
        super().leaveEvent(ev)

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        rect = self.rect().adjusted(1, 3, -1, -3)
        # 阴影
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(109, 93, 246, 60 + int(40 * self._hover)))
        p.drawRoundedRect(rect.adjusted(0, 4, 0, 4), h / 2, h / 2)
        grad = QLinearGradient(0, 0, w, 0)
        c1 = QColor("#6d5df6").lighter(100 + int(14 * self._hover))
        c2 = QColor("#0fb5a3").lighter(100 + int(14 * self._hover))
        if not self.isEnabled():
            c1, c2 = QColor("#b9b2e8"), QColor("#9fd8d2")
        grad.setColorAt(0, c1)
        grad.setColorAt(1, c2)
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        p.setPen(QColor("#ffffff"))
        p.setFont(_font(16, bold=True))
        p.drawText(rect, Qt.AlignCenter, self.text())
        p.end()


class NavButton(QWidget):
    """侧栏导航项：图标+文字，选中胶囊高亮，悬停淡底。"""
    clicked = Signal(str)

    def __init__(self, key: str, icon: str, text: str, parent=None):
        super().__init__(parent)
        self.key = key
        self._dark = False
        self._selected = False
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(40)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 10, 0)
        lay.setSpacing(11)
        self.icon = IconWidget(icon)
        self.label = QLabel(text)
        self.label.setFont(_font(13))
        lay.addWidget(self.icon)
        lay.addWidget(self.label)
        lay.addStretch(1)

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self.set_selected(self._selected)

    def set_selected(self, on: bool) -> None:
        self._selected = on
        self.label.setFont(_font(13, bold=on))
        normal = T.D_TEXT if self._dark else T.TEXT
        selected = "#c9c2ff" if self._dark else T.ACCENT_DARK
        self.label.setStyleSheet(
            f"color:{selected if on else normal};background:transparent;"
            "font-size:13px;" + ("font-weight:700;" if on else ""))
        self.icon.set_color("#a99bff" if on else
                            (T.D_MUTED if self._dark else T.MUTED))
        self.update()

    def enterEvent(self, ev):  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(ev)

    def mousePressEvent(self, _ev):  # noqa: N802
        self.clicked.emit(self.key)

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self._selected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2a2f52" if self._dark else T.ACCENT_SOFT))
            p.drawRoundedRect(self.rect().adjusted(0, 1, 0, -1), 11, 11)
            p.setBrush(QColor(T.ACCENT))
            p.drawRoundedRect(0, 11, 3, self.height() - 22, 1.5, 1.5)
        elif self._hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#232848" if self._dark else "#e9ecf7"))
            p.drawRoundedRect(self.rect().adjusted(0, 1, 0, -1), 11, 11)
        p.end()


# ---------------------------------------------------------------- 基础控件
def _label(text: str, style: str = "", size: int = 13, bold: bool = False,
           color: str = "") -> "QLabel":
    lab = QLabel(text)
    if style:
        lab.setObjectName(style)
    lab.setFont(_font(size, bold))
    css = f"font-size:{size}px;background:transparent;"
    if bold:
        css += "font-weight:700;"
    if color:
        css += f"color:{color};"
    lab.setStyleSheet(css)
    lab.setWordWrap(True)
    return lab


def _btn(text: str, kind: str = "", on_click=None) -> "QPushButton":
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    b.setFont(_font(13, bold=(kind == "Primary")))
    if on_click:
        b.clicked.connect(on_click)
    return b


def _card(title: str = "", subtitle: str = "") -> tuple:
    """返回 (card, content_layout)。白卡片+柔和阴影+标题行。"""
    card = QFrame()
    card.setObjectName("Card")
    _shadow(card)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(20, 18, 20, 18)
    lay.setSpacing(12)
    if title:
        lay.addWidget(_label(title, "CardTitle", 15, True))
    if subtitle:
        lay.addWidget(_label(subtitle, "Muted", 12))
    return card, lay


def _field(label_text: str, widget) -> "QVBoxLayout":
    lay = QVBoxLayout()
    lay.setSpacing(6)
    lay.addWidget(_label(label_text, "FieldLabel", 12, True))
    if isinstance(widget, (QVBoxLayout, QHBoxLayout)):
        lay.addLayout(widget)
    else:
        lay.addWidget(widget)
    return lay


def _row(*widgets, spacing: int = 8, stretch_last: bool = False) -> "QHBoxLayout":
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    for i, w in enumerate(widgets):
        if isinstance(w, (QVBoxLayout, QHBoxLayout)):
            lay.addLayout(w, 1 if (stretch_last and i == len(widgets) - 1) else 0)
        else:
            lay.addWidget(w, 1 if (stretch_last and i == len(widgets) - 1) else 0)
    return lay


def _empty_hint(text: str) -> "QLabel":
    lab = _label(text, "Muted", 12)
    lab.setAlignment(Qt.AlignCenter)
    lab.setMinimumHeight(72)
    return lab


class Worker(QThread):
    """后台任务：fn(log, progress) 在线程跑，结果/异常回主线程。"""
    done = Signal(object)
    failed = Signal(str)
    log_msg = Signal(str)
    progress = Signal(int, int, str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):  # noqa: N802
        try:
            result = self._fn(self.log_msg.emit,
                              lambda d, t, m="": self.progress.emit(d, t, m))
            self.done.emit(result)
        except Exception as exc:  # GUI 统一兜底
            self.failed.emit(str(exc) or exc.__class__.__name__)


class Segmented(QWidget):
    """页内二级胶囊标签（PCL2 式）：选中 accent-soft 底。"""
    changed = Signal(str)

    def __init__(self, items: list, parent=None):
        super().__init__(parent)
        self._buttons = {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        for key, text in items:
            b = QPushButton(text)
            b.setCursor(Qt.PointingHandCursor)
            b.setFont(_font(13))
            b.clicked.connect(lambda _=False, k=key: self.select(k))
            self._buttons[key] = b
            lay.addWidget(b)
        lay.addStretch(1)
        self._current = ""
        if items:
            self.select(items[0][0], emit=False)

    def select(self, key: str, emit: bool = True) -> None:
        self._current = key
        for k, b in self._buttons.items():
            if k == key:
                b.setStyleSheet(
                    f"background:{T.ACCENT_SOFT};color:{T.ACCENT_DARK};"
                    "border:none;border-radius:16px;padding:7px 18px;"
                    "font-weight:700;")
            else:
                b.setStyleSheet(
                    f"background:transparent;color:{T.MUTED};border:none;"
                    "border-radius:16px;padding:7px 18px;")
        if emit:
            self.changed.emit(key)

    @property
    def current(self) -> str:
        return self._current


class AetherCombo(QComboBox):
    """下拉框：自绘 chevron 箭头（QSS 原生箭头在部分平台不可见）。"""

    def paintEvent(self, ev):  # noqa: N802
        super().paintEvent(ev)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy = self.width() - 18, self.height() / 2
        pen = QPen(QColor(T.MUTED), 1.8, Qt.SolidLine, Qt.RoundCap,
                   Qt.RoundJoin)
        p.setPen(pen)
        path = QPainterPath()
        path.moveTo(cx - 5, cy - 2.5)
        path.lineTo(cx, cy + 2.5)
        path.lineTo(cx + 5, cy - 2.5)
        p.drawPath(path)
        p.end()


class ListCard(QWidget):
    """通用列表卡：标题行+操作按钮行+列表+详情文本。"""

    def __init__(self, title: str, parent=None, detail_height: int = 92):
        super().__init__(parent)
        card, lay = _card(title)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(card)
        self.toolbar = QHBoxLayout()
        self.toolbar.setSpacing(8)
        self.toolbar.addStretch(1)
        lay.addLayout(self.toolbar)
        self.list = QListWidget()
        self.list.setMinimumHeight(110)
        self.list.setMaximumHeight(280)
        lay.addWidget(self.list, 1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(detail_height)
        self.detail.setPlaceholderText("详情 / 输出将显示在这里")
        lay.addWidget(self.detail)
        self._items = []

    def add_button(self, text: str, on_click, kind: str = "") -> "QPushButton":
        b = _btn(text, kind, on_click)
        self.toolbar.insertWidget(self.toolbar.count() - 1, b)
        return b

    def set_items(self, labels: list, items: list) -> None:
        self._items = list(items)
        self.list.clear()
        for text in labels:
            self.list.addItem(QListWidgetItem(text))
        if labels:
            self.list.setCurrentRow(0)

    def selected(self):
        row = self.list.currentRow()
        return self._items[row] if 0 <= row < len(self._items) else None

    def show_text(self, text: str) -> None:
        self.detail.setPlainText(str(text))


# ---------------------------------------------------------------- 主窗口
# 一级导航 5 项（DESIGN.md §6.5）：17 项功能下沉为页内二级标签
SECTIONS = [
    ("launch", "play", "启动", [("home", "主页"), ("launch", "启动设置")]),
    ("content", "box", "内容", [("modpack", "整合包"), ("mods", "Mod / 资源包"),
                                 ("datapacks", "数据包"), ("download", "下载")]),
    ("instances", "cube", "实例", [("instances", "实例"), ("worlds", "存档 / 世界"),
                                    ("screenshots", "截图")]),
    ("online", "globe", "联机", [("lan", "局域网联机"), ("servers", "服务器")]),
    ("settings", "sliders", "设置", [("account", "账户"), ("options", "游戏设置"),
                                      ("logs", "日志 / 清理"),
                                      ("performance", "性能 / 进程"),
                                      ("crash", "崩溃分析"),
                                      ("update", "更新 / 快捷方式")]),
]
PAGE_TITLES = {
    "home": ("主页", "选择版本，一键进入以太世界"),
    "launch": ("启动设置", "版本、加载器、内存与账号"),
    "modpack": ("整合包", "一键安装 Modrinth / CurseForge 整合包"),
    "mods": ("Mod / 资源包", "管理 Mod、资源包与光影，Modrinth 在线下载"),
    "datapacks": ("数据包", "按存档管理数据包"),
    "download": ("下载", "下载源、并发与文件修复"),
    "instances": ("实例", "多实例切换、导入导出与版本隔离"),
    "worlds": ("存档 / 世界", "世界信息、玩家统计与备份恢复"),
    "screenshots": ("截图", "浏览与管理游戏截图"),
    "lan": ("局域网联机", "发现局域网世界，一键加入"),
    "servers": ("服务器", "收藏服务器、延迟检测与一键加入"),
    "account": ("账户", "Microsoft 正版与外置登录、皮肤披风"),
    "options": ("游戏设置", "编辑 options.txt 常用设置"),
    "logs": ("日志 / 清理", "查看日志、导出与垃圾清理"),
    "performance": ("性能 / 进程", "JVM 预设、内存推荐与进程管理"),
    "crash": ("崩溃分析", "自动诊断崩溃原因并给出修复建议"),
    "update": ("更新 / 快捷方式", "检查更新、桌面快捷方式与语言"),
}


class MainWindow(QMainWindow):
    def __init__(self, cfg: LauncherConfig | None = None):
        super().__init__()
        self.cfg = cfg or LauncherConfig.load()
        self.profile = None
        self.manifest = None
        self._workers = []
        self._dark = False  # 新界面默认浅色（学 PCL2），可切换
        self.setWindowTitle("Aetheris 启动器")
        self.resize(1240, 800)
        self.setMinimumSize(1040, 680)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        shell.addWidget(self._build_sidebar())

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self._build_topbar())
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        shell.addLayout(right, 1)

        self.pages = {}
        self._segmented = {}
        self._sub_index = {}
        self._build_pages()
        self.setStyleSheet(_qss(self._dark))
        self.show_section("launch", "home")
        self._refresh_versions_async()
        self._detect_java_async()

    # ---------------- 外壳 ----------------
    def _build_sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(216)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(16, 20, 16, 16)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(LogoWidget(36))
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(_label("Aetheris", "", 17, True))
        titles.addWidget(_label(f"以太启动器 · v{__version__}", "Muted", 11))
        head.addLayout(titles)
        head.addStretch(1)
        lay.addLayout(head)
        lay.addSpacing(20)
        self._nav = {}
        for key, icon, text, _subs in SECTIONS:
            btn = NavButton(key, icon, text)
            btn.clicked.connect(lambda k: self.show_section(k))
            self._nav[key] = btn
            lay.addWidget(btn)
        lay.addStretch(1)
        # 底部账号卡
        acct = QFrame()
        acct.setObjectName("Card")
        alay = QHBoxLayout(acct)
        alay.setContentsMargins(12, 10, 12, 10)
        alay.setSpacing(10)
        avatar = QLabel("✦")
        avatar.setAlignment(Qt.AlignCenter)
        avatar.setFixedSize(34, 34)
        avatar.setStyleSheet(
            "background:qlineargradient(x1:0,y1:0,x2:1,y2:1,"
            "stop:0 #7c6cff, stop:1 #4fd8c4);color:white;border-radius:10px;"
            "font-size:16px;")
        alay.addWidget(avatar)
        who = QVBoxLayout()
        who.setSpacing(0)
        self.account_name = _label("未登录", "", 13, True)
        self.account_sub = _label("点击前往账户页", "Muted", 11)
        who.addWidget(self.account_name)
        who.addWidget(self.account_sub)
        alay.addLayout(who)
        acct.setCursor(Qt.PointingHandCursor)
        acct.mousePressEvent = lambda _e: self.show_section("settings", "account")
        lay.addWidget(acct)
        return side

    def _build_topbar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("TopBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(28, 20, 28, 4)
        lay.setSpacing(12)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.page_title = _label("", "PageTitle", 20, True)
        self.page_sub = _label("", "PageSub", 12)
        titles.addWidget(self.page_title)
        titles.addWidget(self.page_sub)
        lay.addLayout(titles)
        lay.addStretch(1)
        self.theme_btn = _btn("深色", "Ghost", self._toggle_theme)
        lay.addWidget(self.theme_btn)
        self.login_pill = _label("● 未登录", "", 12, True, T.MUTED)
        self.login_pill.setStyleSheet(
            f"background:{T.CARD};border:1px solid {T.BORDER};"
            "border-radius:15px;padding:6px 14px;color:#5a6076;")
        lay.addWidget(self.login_pill)
        return bar

    def _toggle_theme(self) -> None:
        self._dark = not self._dark
        self.setStyleSheet(_qss(self._dark))
        for btn in self._nav.values():
            btn.set_dark(self._dark)
        self.theme_btn.setText("浅色" if self._dark else "深色")
        self.cfg.theme_mode = "dark" if self._dark else "light"
        try:
            self.cfg.save()
        except OSError:
            pass

    # ---------------- 页面容器 ----------------
    def _page_scroll(self, content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(28, 16, 28, 28)
        lay.setSpacing(16)
        lay.addWidget(content)
        lay.addStretch(1)
        scroll.setWidget(wrap)
        return scroll

    def _register(self, key: str, widget: QWidget) -> QWidget:
        page = self._page_scroll(widget)
        self.pages[key] = page
        self.stack.addWidget(page)
        return widget

    def show_section(self, section: str, page: str = "") -> None:
        subs = dict((k, s) for k, _i, _t, s in SECTIONS)[section]
        target = page or subs[0][0]
        for k, btn in self._nav.items():
            btn.set_selected(k == section)
        self._section = section
        # 二级标签条（多于 1 页时显示在内容顶部）
        seg = self._segmented.get(section)
        if seg is not None:
            seg.select(target, emit=False)
        self._show_page(target)

    def _show_page(self, key: str) -> None:
        title, sub = PAGE_TITLES.get(key, (key, ""))
        self.page_title.setText(title)
        self.page_sub.setText(sub)
        page = self.pages[key]
        if key in getattr(self, "_sub_index", {}):
            section, idx = self._sub_index[key]
            self._inner_stacks[section].setCurrentIndex(idx)
            seg = self._segmented.get(section)
            if seg is not None and seg.current != key:
                seg.select(key, emit=False)
        self.stack.setCurrentWidget(page)
        # 淡入动画 260ms OutCubic（DESIGN §6.11）
        eff = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", self)
        anim.setDuration(260)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(lambda: page.setGraphicsEffect(None))
        anim.start()
        self._fade_anim = anim
        refresh = getattr(self, f"_refresh_{key}", None)
        if refresh:
            try:
                refresh()
            except Exception:
                pass

    def _section_page(self, section: str, builders: dict) -> None:
        """一个一级分区 = 二级胶囊 + 子页堆叠，子页各自注册到 self.pages
        的是分区容器；切换子页只换容器内堆叠。"""
        subs = dict((k, s) for k, _i, _t, s in SECTIONS)[section]
        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setContentsMargins(28, 12, 28, 28)
        lay.setSpacing(16)
        seg = Segmented(subs)
        lay.addWidget(seg)
        inner = QStackedWidget()
        lay.addWidget(inner, 1)
        self._segmented[section] = seg
        self._inner_stacks = getattr(self, "_inner_stacks", {})
        self._inner_stacks[section] = inner
        for key, _text in subs:
            widget = builders[key]()
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            wrap = QWidget()
            wlay = QVBoxLayout(wrap)
            wlay.setContentsMargins(0, 0, 0, 0)
            wlay.setSpacing(16)
            wlay.addWidget(widget)
            wlay.addStretch(1)
            scroll.setWidget(wrap)
            inner.addWidget(scroll)
            self.pages[key] = container  # 子页指向分区容器
            self._sub_index = getattr(self, "_sub_index", {})
            self._sub_index[key] = (section, inner.count() - 1)
        self.stack.addWidget(container)
        seg.changed.connect(lambda k: self._show_page(k))

    # ---------------- 通用异步 ----------------
    def run_async(self, fn, on_done=None, on_fail=None, busy_btn=None):
        worker = Worker(fn, self)
        self._workers.append(worker)
        if busy_btn is not None:
            busy_btn.setEnabled(False)

        def _done(result):
            if busy_btn is not None:
                busy_btn.setEnabled(True)
            if on_done:
                on_done(result)

        def _fail(msg):
            if busy_btn is not None:
                busy_btn.setEnabled(True)
            if on_fail:
                on_fail(msg)
            else:
                self.log(f"出错：{msg}")

        worker.done.connect(_done)
        worker.failed.connect(_fail)
        worker.log_msg.connect(self.log)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(lambda: self._workers.remove(worker)
                                if worker in self._workers else None)
        worker.start()
        return worker

    def log(self, message: str) -> None:
        text = str(message)
        if hasattr(self, "log_view"):
            self.log_view.appendPlainText(text)
        if hasattr(self, "status_line"):
            self.status_line.setText(text.splitlines()[0][:90] if text else "")

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        if hasattr(self, "progress_bar"):
            self.progress_bar.setValue(int(done * 100 / total) if total else 0)
        if msg:
            self.log(msg) if False else None
            if hasattr(self, "status_line"):
                self.status_line.setText(msg[:90])

    def collect_config(self) -> LauncherConfig:
        cfg = self.cfg
        if hasattr(self, "version_combo"):
            cfg.selected_version = self.version_combo.currentText().strip()
            cfg.loader = self.loader_combo.currentText().strip() or "vanilla"
            cfg.loader_version = self.loader_version_edit.text().strip()
            cfg.show_snapshots = self.snapshot_check.isChecked()
            cfg.memory_mb = int(self.memory_slider.value())
            cfg.game_dir = self.game_dir_edit.text().strip() or cfg.game_dir
            cfg.java_path = self.java_edit.text().strip()
            cfg.jvm_args = self.jvm_edit.text().strip()
            cfg.client_id = self.client_id_edit.text().strip()
        cfg.validate()
        from .download import set_download_source
        set_download_source(cfg.download_source)
        try:
            cfg.save()
        except OSError as exc:
            self.log(f"保存配置失败：{exc}")
        return cfg

    # ---------------- 页面组装 ----------------
    def _build_pages(self) -> None:
        self._section_page("launch", {
            "home": self._build_home,
            "launch": self._build_launch,
        })
        self._section_page("content", {
            "modpack": self._build_modpack,
            "mods": self._build_mods,
            "datapacks": self._build_datapacks,
            "download": self._build_download,
        })
        self._section_page("instances", {
            "instances": self._build_instances,
            "worlds": self._build_worlds,
            "screenshots": self._build_screenshots,
        })
        self._section_page("online", {
            "lan": self._build_lan,
            "servers": self._build_servers,
        })
        self._section_page("settings", {
            "account": self._build_account,
            "options": self._build_options,
            "logs": self._build_logs,
            "performance": self._build_performance,
            "crash": self._build_crash,
            "update": self._build_update,
        })

    # ---------------- 主页 ----------------
    def _build_home(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        hero = HeroBanner()
        _shadow(hero, blur=36, dy=12, alpha=60)
        hlay = QVBoxLayout(hero)
        hlay.setContentsMargins(32, 28, 32, 28)
        hlay.setSpacing(8)
        hlay.addWidget(_label("✦  AETHERIS", "", 12, True, "#9fe8dc"))
        greet = _label("下午好，旅行者", "", 26, True, "#ffffff")
        self.hero_greet = greet
        hlay.addWidget(greet)
        self.hero_sub = _label("以太之门已经打开，选择你的世界。", "", 13,
                               False, "rgba(255,255,255,0.82)")
        hlay.addWidget(self.hero_sub)
        hlay.addStretch(1)
        hero_row = QHBoxLayout()
        hero_row.setSpacing(12)
        self.hero_version = _label("", "", 13, True, "#ffffff")
        hero_row.addWidget(self.hero_version)
        hero_row.addStretch(1)
        go = GradientButton("▶  启动游戏")
        go.setFixedWidth(220)
        go.clicked.connect(lambda: self.launch_async())
        self.hero_launch_btn = go
        hero_row.addWidget(go)
        hlay.addLayout(hero_row)
        lay.addWidget(hero)

        stats = QHBoxLayout()
        stats.setSpacing(16)
        self._stat_labels = {}
        for key, lab in [("launches", "累计启动"), ("hours", "游玩时长"),
                         ("versions", "已安装版本"), ("instances", "实例")]:
            card, clay = _card()
            num = _label("—", "StatNum", 24, True)
            clay.addWidget(num)
            clay.addWidget(_label(lab, "StatLab", 12))
            self._stat_labels[key] = num
            stats.addWidget(card, 1)
        lay.addLayout(stats)

        cols = QHBoxLayout()
        cols.setSpacing(16)
        recent_card, rlay = _card("最近游玩")
        self.recent_list = QListWidget()
        self.recent_list.setMinimumHeight(88)
        self.recent_list.setMaximumHeight(150)
        rlay.addWidget(self.recent_list)
        cols.addWidget(recent_card, 3)
        notice_card, nlay = _card("公告")
        self.notice_label = _label("暂无公告", "Muted", 12)
        nlay.addWidget(self.notice_label)
        nlay.addLayout(_row(
            _btn("刷新", "", lambda: self._refresh_home()),
            _btn("联网获取公告", "", lambda: self._refresh_home(online=True))))
        cols.addWidget(notice_card, 2)
        lay.addLayout(cols)
        return page

    def _refresh_home(self, online: bool = False) -> None:
        def work(log, _prog):
            from .experience import build_dashboard
            return build_dashboard(self.cfg, online_announcement=online)

        def done(dash):
            stats = dash.stats or {}
            self._stat_labels["launches"].setText(
                str(stats.get("total_launches", 0)))
            hours = stats.get("total_play_seconds", 0) / 3600
            self._stat_labels["hours"].setText(f"{hours:.1f} 小时")
            self._stat_labels["versions"].setText(
                str(len(dash.installed_versions)))
            self._stat_labels["instances"].setText(str(len(dash.instances)))
            self.recent_list.clear()
            if dash.recent:
                for rec in dash.recent[:8]:
                    self.recent_list.addItem(QListWidgetItem(rec.summary()))
            else:
                self.recent_list.addItem(QListWidgetItem(
                    "还没有启动记录——第一次启动后，这里会留下你的足迹。"))
            if dash.announcement:
                ann = dash.announcement
                self.notice_label.setText(
                    f"{ann.title}\n{ann.body[:300]}" if ann.body else ann.title)
            version = self.cfg.selected_version or (
                dash.installed_versions[0] if dash.installed_versions else "")
            self.hero_version.setText(
                f"当前版本  {version}" if version else "尚未选择版本")
            if self.profile:
                self.hero_greet.setText(f"下午好，{self.profile.name}")

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.notice_label.setText(
                           f"刷新失败：{m}"))

    # ---------------- 启动设置 ----------------
    def _build_launch(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        cols = QHBoxLayout()
        cols.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(16)
        ver_card, vlay = _card("版本与加载器", "选择游戏版本与模组加载器")
        self.version_combo = AetherCombo()
        self.version_combo.setEditable(True)
        if self.cfg.selected_version:
            self.version_combo.addItem(self.cfg.selected_version)
        vlay.addLayout(_field("游戏版本", self.version_combo))
        self.snapshot_check = QCheckBox("显示快照版")
        self.snapshot_check.setChecked(self.cfg.show_snapshots)
        self.snapshot_check.toggled.connect(lambda _c: self._apply_version_filter())
        vlay.addLayout(_row(self.snapshot_check,
                            _btn("刷新版本列表", "",
                                 lambda: self._refresh_versions_async(force=True))))
        self.java_status = _label("Java：检测中…", "Muted", 12)
        vlay.addWidget(self.java_status)
        self.java_major_combo = AetherCombo()
        self.java_major_combo.addItems(["8", "17", "21"])
        self.java_major_combo.setCurrentText("21")
        vlay.addLayout(_row(self.java_major_combo,
                            _btn("下载 Java", "", self._download_java_async)))
        self.loader_combo = AetherCombo()
        self.loader_combo.addItems(["vanilla", "fabric", "forge", "neoforge",
                                    "quilt", "optifine", "liteloader"])
        self.loader_combo.setCurrentText(self.cfg.loader or "vanilla")
        vlay.addLayout(_field("模组加载器", self.loader_combo))
        self.loader_version_edit = QLineEdit(self.cfg.loader_version)
        self.loader_version_edit.setPlaceholderText("留空自动选推荐版")
        vlay.addLayout(_field("加载器版本", self.loader_version_edit))
        vlay.addWidget(_btn("安装加载器", "", self._install_loader_async))
        left.addWidget(ver_card)

        acct_card, alay = _card("Microsoft 正版登录")
        self.client_id_edit = QLineEdit(self.cfg.client_id)
        self.client_id_edit.setPlaceholderText("Azure Client ID（见 README）")
        alay.addLayout(_field("Client ID", self.client_id_edit))
        alay.addWidget(_btn("登录 Microsoft 账号", "Primary",
                            self._login_async))
        alay.addWidget(_label("未配置 Client ID 时无法登录；"
                              "本启动器不支持离线/盗版启动。", "Muted", 12))
        left.addWidget(acct_card)
        left.addStretch(1)
        cols.addLayout(left, 5)

        right = QVBoxLayout()
        right.setSpacing(16)
        set_card, slay = _card("设置")
        mem_head = QHBoxLayout()
        mem_head.addWidget(_label("分配内存", "FieldLabel", 12, True))
        mem_head.addStretch(1)
        self.memory_label = _label(f"{self.cfg.memory_mb} MB", "", 13, True)
        mem_head.addWidget(self.memory_label)
        slay.addLayout(mem_head)
        self.memory_slider = QSlider(Qt.Horizontal)
        self.memory_slider.setRange(512, 16384)
        self.memory_slider.setSingleStep(256)
        self.memory_slider.setPageStep(512)
        self.memory_slider.setValue(self.cfg.memory_mb)
        self.memory_slider.valueChanged.connect(self._on_memory)
        slay.addWidget(self.memory_slider)
        self.game_dir_edit = QLineEdit(self.cfg.game_dir)
        slay.addLayout(_field("游戏目录", _row(
            self.game_dir_edit,
            _btn("浏览…", "", lambda: self._browse_into(self.game_dir_edit)),
            stretch_last=False)))
        self.java_edit = QLineEdit(self.cfg.java_path)
        self.java_edit.setPlaceholderText("留空自动检测")
        slay.addLayout(_field("Java 路径", self.java_edit))
        self.jvm_edit = QLineEdit(self.cfg.jvm_args)
        self.jvm_edit.setPlaceholderText("可选，空格分隔")
        slay.addLayout(_field("额外 JVM 参数", self.jvm_edit))
        right.addWidget(set_card)

        act_card, actlay = _card()
        act_row = QHBoxLayout()
        act_row.setSpacing(12)
        self.install_btn = _btn("下载 / 修复版本", "", self._install_async)
        self.install_btn.setMinimumHeight(54)
        act_row.addWidget(self.install_btn)
        self.launch_btn = GradientButton("▶  启动游戏")
        self.launch_btn.clicked.connect(lambda: self.launch_async())
        act_row.addWidget(self.launch_btn, 1)
        actlay.addLayout(act_row)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        actlay.addWidget(self.progress_bar)
        self.status_line = _label("就绪", "Muted", 12)
        actlay.addWidget(self.status_line)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("LogView")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(170)
        actlay.addWidget(self.log_view)
        right.addWidget(act_card, 1)
        cols.addLayout(right, 6)
        lay.addLayout(cols)
        return page

    def _on_memory(self, value: int) -> None:
        mb = int(round(value / 256) * 256)
        if mb != value:
            self.memory_slider.setValue(mb)
        self.memory_label.setText(f"{mb} MB")

    def _browse_into(self, edit: QLineEdit) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "选择目录", edit.text() or str(Path.home()))
        if chosen:
            edit.setText(chosen)

    def _set_login_ui(self, profile) -> None:
        self.profile = profile
        self.login_pill.setText(f"● {profile.name}")
        self.account_name.setText(profile.name)
        self.account_sub.setText("Microsoft 正版 · 已登录")
        if hasattr(self, "hero_greet"):
            self.hero_greet.setText(f"下午好，{profile.name}")

    # ---------------- 版本 / Java / 登录 / 安装 / 启动 ----------------
    def _refresh_versions_async(self, force: bool = False) -> None:
        def work(log, _prog):
            from .manifest import fetch_manifest
            manifest = fetch_manifest(
                self.cfg.game_path, max_age_seconds=0 if force else 3600,
                source=self.cfg.download_source)
            log(f"版本列表已更新：最新正式版 {manifest.latest_release}，"
                f"最新快照 {manifest.latest_snapshot}")
            return manifest

        def done(manifest):
            self.manifest = manifest
            self._apply_version_filter()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.log(f"版本列表获取失败：{m}"))

    def _apply_version_filter(self) -> None:
        if not self.manifest or not hasattr(self, "version_combo"):
            return
        versions = self.manifest.filter(
            show_snapshots=self.snapshot_check.isChecked())
        ids = [v.id for v in versions]
        try:
            versions_dir = Path(self.game_dir_edit.text()) / "versions"
            installed = sorted(
                p.name for p in versions_dir.iterdir()
                if p.is_dir() and (p / f"{p.name}.json").is_file())
            ids = [i for i in installed if i not in ids] + ids
        except OSError:
            pass
        current = self.version_combo.currentText()
        self.version_combo.clear()
        self.version_combo.addItems(ids)
        if current in ids:
            self.version_combo.setCurrentText(current)
        elif ids:
            latest = (self.manifest.latest_snapshot
                      if self.snapshot_check.isChecked()
                      else self.manifest.latest_release)
            self.version_combo.setCurrentText(
                latest if latest in ids else ids[0])

    def _detect_java_async(self) -> None:
        def work(log, _prog):
            from .java_detect import find_java
            info = find_java(self.cfg.java_path)
            return (f"Java：{info.version}（{info.path}）" if info
                    else "Java：未检测到，请安装对应版本 Java（较新版本需要 21+）")

        self.run_async(work, on_done=lambda t: self.java_status.setText(t)
                       if hasattr(self, "java_status") else None,
                       on_fail=lambda _m: None)

    def _login_async(self) -> None:
        cfg = self.collect_config()
        if not cfg.effective_client_id():
            self.log("未配置 Azure Client ID，无法登录。"
                     "请按 README 注册应用后填入 Client ID。")
            return

        def work(log, _prog):
            from .auth import AuthError, MicrosoftAuth
            auth = MicrosoftAuth(cfg.effective_client_id())
            profile = None
            try:
                profile = auth.login_with_stored_refresh()
            except AuthError:
                profile = None
            if profile is None:
                def show_code(dc):
                    log(f"请在浏览器打开 {dc.verification_uri}，"
                        f"输入代码：{dc.user_code}（等待登录…）")
                    try:
                        webbrowser.open(dc.verification_uri)
                    except Exception:
                        pass
                profile = auth.login_with_device_code(show_code)
            log(f"登录成功：{profile.masked()}")
            if not auth.store.persistent:
                log("提示：未安装 keyring，登录状态不会保存，下次需重新登录。")
            return profile

        self.run_async(work, on_done=self._set_login_ui,
                       on_fail=lambda m: self.log(f"登录失败：{m}"))

    def _install_async(self) -> None:
        cfg = self.collect_config()
        version = cfg.selected_version
        if not version:
            self.log("请先选择版本。")
            return

        def work(log, prog):
            from .installer import install_version
            log(f"开始安装 {version}（已存在文件自动跳过）…")
            result = install_version(
                version, cfg.game_path, progress=prog,
                manifest=self.manifest, workers=cfg.download_threads,
                source=cfg.download_source)
            log(f"安装完成：新下载 {result.downloaded} 个，"
                f"跳过 {result.skipped} 个。")
            return result

        self.run_async(work, busy_btn=self.install_btn)

    def launch_async(self, server: str | None = None) -> None:
        cfg = self.collect_config()
        version = cfg.selected_version
        if not version:
            self.show_section("launch", "launch")
            self.log("请先选择版本。")
            return
        profile = self.profile
        manifest = self.manifest

        def work(log, prog):
            from .installer import (install_version, is_installed,
                                    load_installed_version_json)
            from .java_detect import find_java, required_java_major
            from .launch import build_launch_command, launch_game
            if not is_installed(cfg.game_path, version):
                log(f"{version} 未安装，先自动下载…")
                install_version(version, cfg.game_path, progress=prog,
                                manifest=manifest)
            version_json = load_installed_version_json(cfg.game_path, version)
            required = required_java_major(version_json)
            java = find_java(cfg.java_path, required_major=required)
            if not java:
                log("未检测到 Java，请安装对应版本 Java 后重试，"
                    "或在设置中填写 Java 路径。")
                return None
            if required and (java.major or 0) < required:
                log(f"警告：该版本需要 Java {required}+，当前为 {java.version}。")
            extra_jvm: list = []
            launch_profile = profile
            if launch_profile is None:
                from .accounts import AccountStore
                account = AccountStore().active()
                if account is None:
                    log("请先登录 Microsoft 正版账号，"
                        "或在账户页添加账户再启动。")
                    return None
                from .cli import _login_account
                launch_profile, extra_jvm = _login_account(cfg, account)
            elif getattr(launch_profile, "user_type", "") == "mojang":
                from . import authlib
                from .accounts import AccountStore
                account = AccountStore().active()
                if account is not None and account.kind == "authlib":
                    jar = authlib.download_authlib_injector(cfg.game_path)
                    extra_jvm = [authlib.javaagent_arg(jar, account.server_url)]
            game_directory = None
            try:
                from . import isolation
                from .instances import InstanceStore
                active = InstanceStore().active()
                if active is not None and active.isolated:
                    isolation.ensure_isolation(active, cfg.game_path)
                    game_directory = isolation.isolation_root(
                        active, cfg.game_path)
                    log(f"版本隔离：实例「{active.name}」gameDir={game_directory}")
            except Exception as exc:
                log(f"隔离检查失败（按共享目录启动）：{exc}")
            command = build_launch_command(
                version_json, cfg, launch_profile, java.path, server=server,
                game_directory=game_directory, extra_jvm_args=extra_jvm,
                java_major=java.major)
            try:
                from . import performance as _perf
                report = _perf.prelaunch_check(
                    cfg, version, java_info=java,
                    account_detail=f"已登录：{launch_profile.name}")
                for item in report.warnings:
                    log(f"启动前检查 {item.summary()}")
            except Exception:
                pass
            log(f"正在启动 Minecraft {version}（Java {java.version}）…")
            import time as _time
            started = _time.monotonic()
            started_epoch = _time.time()

            def _on_start(proc):
                log(f"游戏进程 PID {proc.pid}，可在「设置 → 性能/进程」"
                    "查看运行时间或强制结束。")

            code = launch_game(
                command, game_directory or cfg.game_path,
                on_line=log, on_start=_on_start, version=version,
                instance="", account=launch_profile.name)
            log(f"游戏已退出，退出码 {code}。")
            if code != 0:
                try:
                    from . import performance as _perf
                    hint = _perf.crash_hint(
                        game_directory or cfg.game_path, code,
                        since_epoch=started_epoch)
                    if hint:
                        log(hint)
                except Exception:
                    pass
            try:
                from . import experience
                from .instances import InstanceStore
                active = InstanceStore().active()
                experience.record_launch(
                    version, instance=active.name if active else "",
                    account=launch_profile.name,
                    started_monotonic=started, exit_code=code)
            except Exception:
                pass
            return launch_profile

        def done(launch_profile):
            if launch_profile is not None:
                self._set_login_ui(launch_profile)
            self._refresh_home()

        self.run_async(work, on_done=done, busy_btn=self.launch_btn)

    def _install_loader_async(self) -> None:
        cfg = self.collect_config()
        loader, game_version = cfg.loader, cfg.selected_version
        loader_version = cfg.loader_version or None
        if loader == "vanilla":
            self.log("当前是原版，无需安装加载器；请先选择 "
                     "fabric/forge/neoforge/quilt/optifine/liteloader。")
            return
        if not game_version or ("-" in game_version and loader != "neoforge"):
            self.log("请先在版本列表选择原版游戏版本（如 1.21.4）。")
            return

        def work(log, prog):
            from . import modloaders
            from .java_detect import find_java
            if loader in ("fabric", "quilt", "liteloader"):
                fn = {"fabric": modloaders.install_fabric,
                      "quilt": modloaders.install_quilt,
                      "liteloader": modloaders.install_liteloader}[loader]
                log(f"正在为 {game_version} 安装 {loader}…")
                result = fn(cfg.game_path, game_version,
                            loader_version=loader_version, progress=prog)
                log(f"{loader} 安装完成：{result.version_id}，已自动选中。")
                return result.version_id
            if loader == "optifine":
                java = find_java(cfg.java_path)
                if java:
                    log("正在下载 OptiFine 并运行安装器（来源 BMCLAPI 镜像）…")
                    modloaders.install_optifine(
                        cfg.game_path, game_version, patch=loader_version,
                        java_path=java.path, mode="installer", progress=prog)
                    log("OptiFine 安装器运行完成，请选择生成的 OptiFine 版本启动。")
                else:
                    path = modloaders.install_optifine(
                        cfg.game_path, game_version, patch=loader_version,
                        mode="mods", progress=prog)
                    log(f"OptiFine 已放入 mods/：{path.name}，请用 Forge 版启动。")
                return ""
            if loader == "forge":
                version = loader_version
                if not version:
                    options = modloaders.list_forge_versions(game_version)
                    if not options:
                        raise RuntimeError(f"没有找到 {game_version} 的 Forge 版本")
                    version = options[0]["version"]
                java = find_java(cfg.java_path)
                log(f"正在下载并运行 Forge {version} installer…")
                modloaders.install_forge(
                    cfg.game_path, game_version, version,
                    java_path=java.path if java else cfg.java_path,
                    progress=prog)
                log("Forge installer 运行完成，请选择生成的 forge 版本启动。")
                return ""
            # neoforge
            version = loader_version
            if not version:
                options = modloaders.list_neoforge_versions(game_version)
                if not options:
                    raise RuntimeError(f"没有找到 {game_version} 的 NeoForge 版本")
                version = options[-1]
            java = find_java(cfg.java_path)
            log(f"正在下载并运行 NeoForge {version} installer…")
            modloaders.install_neoforge(
                cfg.game_path, version,
                java_path=java.path if java else cfg.java_path, progress=prog)
            log("NeoForge installer 运行完成，请选择生成的 neoforge 版本启动。")
            return ""

        def done(version_id):
            self._apply_version_filter()
            if version_id:
                if self.version_combo.findText(version_id) < 0:
                    self.version_combo.insertItem(0, version_id)
                self.version_combo.setCurrentText(version_id)

        self.run_async(work, on_done=done)

    def _download_java_async(self) -> None:
        cfg = self.collect_config()
        major = int(self.java_major_combo.currentText())

        def work(log, prog):
            from .java_download import download_java
            log(f"正在下载 Temurin JRE {major}（约 40-60 MB）…")
            java_path = download_java(major, cfg.game_path / "runtimes",
                                      progress=prog)
            cfg.java_path = str(java_path)
            cfg.save()
            log(f"Java {major} 已就绪并设为默认：{java_path}")
            return str(java_path)

        def done(path):
            self.java_edit.setText(path)
            self._detect_java_async()

        self.run_async(work, on_done=done)

    # ---------------- 内容：整合包 ----------------
    def _build_modpack(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        card, clay = _card("安装整合包",
                           "支持 Modrinth .mrpack、CurseForge 格式与本地 zip，"
                           "自动创建实例并安装对应版本与加载器")
        self.modpack_path = QLineEdit()
        self.modpack_path.setPlaceholderText("选择整合包文件…")
        clay.addLayout(_row(self.modpack_path, _btn(
            "浏览…", "", lambda: self._pick_file(
                self.modpack_path, "整合包 (*.mrpack *.zip)"))))
        self.modpack_name = QLineEdit()
        self.modpack_name.setPlaceholderText("实例名（留空用整合包名）")
        clay.addLayout(_field("实例名", self.modpack_name))
        clay.addLayout(_row(_btn("查看整合包信息", "", self._modpack_info),
                            _btn("一键安装", "Primary", self._modpack_install)))
        lay.addWidget(card)
        self.modpack_out = ListCard("输出")
        self.modpack_out.list.hide()
        lay.addWidget(self.modpack_out)
        return page

    def _pick_file(self, edit: QLineEdit, filt: str = "所有文件 (*)") -> str:
        path, _ = QFileDialog.getOpenFileName(self, "选择文件", "", filt)
        if path:
            edit.setText(path)
        return path

    def _modpack_info(self) -> None:
        path = self.modpack_path.text().strip()
        if not path:
            self.modpack_out.show_text("请先选择整合包文件。")
            return

        def work(log, _p):
            from .modpack import parse_modpack
            info = parse_modpack(Path(path))
            lines = [f"名称：{info.name}", f"格式：{info.format}",
                     f"Minecraft：{info.minecraft_version}",
                     f"加载器：{info.loader} {info.loader_version}",
                     f"文件数：{len(info.files)}"]
            if info.description:
                lines.append(f"简介：{info.description}")
            return "\n".join(lines)

        self.run_async(work, on_done=self.modpack_out.show_text,
                       on_fail=lambda m: self.modpack_out.show_text(f"解析失败：{m}"))

    def _modpack_install(self) -> None:
        cfg = self.collect_config()
        path = self.modpack_path.text().strip()
        if not path:
            self.modpack_out.show_text("请先选择整合包文件。")
            return
        name = self.modpack_name.text().strip() or None

        def work(log, prog):
            from .modpack import install_modpack
            result = install_modpack(
                Path(path), cfg.game_path, instance_name=name,
                java_path=cfg.java_path, workers=cfg.download_threads,
                source=cfg.download_source,
                progress=lambda d, t, m="": prog(d, t, m))
            log(f"整合包安装完成：实例「{result.instance.name}」")
            return result

        def done(result):
            self.modpack_out.show_text(
                result.summary() + "\n到「实例」页切换后即可启动。")
            self._refresh_home()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.modpack_out.show_text(f"安装失败：{m}"))

    # ---------------- 内容：Mod / 资源包 ----------------
    def _build_mods(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        self.mods_card = ListCard("本地内容")
        self.content_kind = AetherCombo()
        self.content_kind.addItems(["Mod", "资源包", "光影包"])
        self.content_kind.currentTextChanged.connect(
            lambda _t: self._refresh_mods())
        self.mods_card.toolbar.addWidget(self.content_kind)
        self.mods_card.add_button("刷新", self._refresh_mods)
        self.mods_card.add_button("导入文件", self._import_content)
        self.mods_card.add_button("启用 / 禁用", self._toggle_content)
        self.mods_card.add_button("删除", self._delete_content, "Danger")
        self.mods_card.add_button("检查 Mod 依赖", self._check_mods)
        lay.addWidget(self.mods_card)
        search_card, slay = _card("Modrinth 在线搜索")
        self.modrinth_query = QLineEdit()
        self.modrinth_query.setPlaceholderText("搜索 Mod / 资源包 / 光影…")
        slay.addLayout(_row(self.modrinth_query,
                            _btn("搜索", "Primary", self._search_modrinth)))
        self.modrinth_list = QListWidget()
        self.modrinth_list.setMinimumHeight(140)
        slay.addWidget(self.modrinth_list)
        slay.addWidget(_btn("下载选中", "", self._download_modrinth))
        lay.addWidget(search_card)
        self._modrinth_results = []
        return page

    _KIND_MAP = {"Mod": "mods", "资源包": "resourcepacks", "光影包": "shaderpacks"}

    def _refresh_mods(self) -> None:
        from .content import list_content
        kind = self._KIND_MAP[self.content_kind.currentText()]
        try:
            items = list_content(self.cfg.game_path, kind)
        except Exception as exc:
            self.mods_card.show_text(f"读取失败：{exc}")
            return
        self.mods_card.set_items(
            [f"{'●' if i.enabled else '○'}  {i.name}"
             f"（{i.size // 1024} KB）" for i in items], items)
        if not items:
            self.mods_card.show_text("暂无内容，可导入本地文件或从 Modrinth 下载。")

    def _import_content(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入内容文件")
        if not path:
            return
        from .content import import_content
        kind = self._KIND_MAP[self.content_kind.currentText()]
        try:
            dest = import_content(self.cfg.game_path, kind, Path(path))
            self.mods_card.show_text(f"已导入：{dest.name}")
        except Exception as exc:
            self.mods_card.show_text(f"导入失败：{exc}")
        self._refresh_mods()

    def _toggle_content(self) -> None:
        item = self.mods_card.selected()
        if item is None:
            return
        from .content import toggle_content
        try:
            toggle_content(item.path)
        except Exception as exc:
            self.mods_card.show_text(f"操作失败：{exc}")
        self._refresh_mods()

    def _delete_content(self) -> None:
        item = self.mods_card.selected()
        if item is None:
            return
        if QMessageBox.question(self, "删除", f"删除 {item.name}？") \
                != QMessageBox.Yes:
            return
        from .content import delete_content
        try:
            delete_content(item.path)
        except Exception as exc:
            self.mods_card.show_text(f"删除失败：{exc}")
        self._refresh_mods()

    def _check_mods(self) -> None:
        cfg = self.collect_config()

        def work(log, _p):
            from .modcheck import check_mods, format_report
            report = check_mods(cfg.game_path,
                                minecraft_version=cfg.selected_version or None)
            return format_report(report)

        self.run_async(work, on_done=self.mods_card.show_text,
                       on_fail=lambda m: self.mods_card.show_text(f"检查失败：{m}"))

    def _search_modrinth(self) -> None:
        query = self.modrinth_query.text().strip()
        if not query:
            return
        kind = self._KIND_MAP[self.content_kind.currentText()]
        cfg = self.cfg

        def work(log, _p):
            from .content import search_modrinth
            ptype = {"mods": "mod", "resourcepacks": "resourcepack",
                     "shaderpacks": "shader"}[kind]
            return search_modrinth(query, game_version=cfg.selected_version,
                                   loader=cfg.loader, project_type=ptype)

        def done(results):
            self._modrinth_results = results
            self.modrinth_list.clear()
            for r in results:
                self.modrinth_list.addItem(QListWidgetItem(
                    f"{r.get('title', r.get('slug', ''))} — "
                    f"{r.get('description', '')[:60]}"))
            if results:
                self.modrinth_list.setCurrentRow(0)

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.mods_card.show_text(f"搜索失败：{m}"))

    def _download_modrinth(self) -> None:
        row = self.modrinth_list.currentRow()
        if not (0 <= row < len(self._modrinth_results)):
            return
        project = self._modrinth_results[row]
        cfg = self.collect_config()
        kind = self._KIND_MAP[self.content_kind.currentText()]

        def work(log, _p):
            from .content import download_modrinth
            dest = download_modrinth(
                project, cfg.game_path, game_version=cfg.selected_version,
                loader=cfg.loader, kind=kind)
            return f"已下载：{dest}"

        def done(text):
            self.mods_card.show_text(text)
            self._refresh_mods()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.mods_card.show_text(f"下载失败：{m}"))

    # ---------------- 内容：数据包 ----------------
    def _build_datapacks(self) -> QWidget:
        self.dp_card = ListCard("数据包")
        self.dp_world = AetherCombo()
        self.dp_world.currentTextChanged.connect(lambda _t: self._refresh_datapacks())
        self.dp_card.toolbar.addWidget(_label("存档", "FieldLabel", 12, True))
        self.dp_card.toolbar.addWidget(self.dp_world)
        self.dp_card.add_button("刷新", self._refresh_datapacks)
        self.dp_card.add_button("导入", self._import_datapack)
        self.dp_card.add_button("启用 / 禁用", self._toggle_datapack)
        self.dp_card.add_button("删除", self._delete_datapack, "Danger")
        return self.dp_card

    def _refresh_datapacks(self) -> None:
        from .backup import list_worlds
        from .datapacks import list_datapacks
        worlds = [w["name"] for w in list_worlds(self.cfg.game_path)]
        current = self.dp_world.currentText()
        self.dp_world.blockSignals(True)
        self.dp_world.clear()
        self.dp_world.addItems(worlds)
        if current in worlds:
            self.dp_world.setCurrentText(current)
        self.dp_world.blockSignals(False)
        world = self.dp_world.currentText()
        if not world:
            self.dp_card.set_items([], [])
            self.dp_card.show_text("暂无存档。")
            return
        try:
            items = list_datapacks(self.cfg.game_path, world)
        except Exception as exc:
            self.dp_card.show_text(f"读取失败：{exc}")
            return
        self.dp_card.set_items(
            [f"{'●' if i.enabled else '○'}  {i.name}"
             + (f" — {i.description}" if getattr(i, "description", "") else "")
             for i in items], items)

    def _import_datapack(self) -> None:
        world = self.dp_world.currentText()
        path, _ = QFileDialog.getOpenFileName(
            self, "导入数据包", "", "数据包 (*.zip)")
        if not path or not world:
            return
        from .datapacks import import_datapack
        try:
            dest = import_datapack(self.cfg.game_path, world, Path(path))
            self.dp_card.show_text(f"已导入：{dest}")
        except Exception as exc:
            self.dp_card.show_text(f"导入失败：{exc}")
        self._refresh_datapacks()

    def _toggle_datapack(self) -> None:
        item = self.dp_card.selected()
        world = self.dp_world.currentText()
        if item is None or not world:
            return
        from .datapacks import toggle_datapack
        try:
            toggle_datapack(self.cfg.game_path, world, item.name)
        except Exception as exc:
            self.dp_card.show_text(f"操作失败：{exc}")
        self._refresh_datapacks()

    def _delete_datapack(self) -> None:
        item = self.dp_card.selected()
        world = self.dp_world.currentText()
        if item is None or not world:
            return
        if QMessageBox.question(self, "删除", f"删除数据包 {item.name}？") \
                != QMessageBox.Yes:
            return
        from .datapacks import delete_datapack
        try:
            delete_datapack(self.cfg.game_path, world, item.name)
        except Exception as exc:
            self.dp_card.show_text(f"删除失败：{exc}")
        self._refresh_datapacks()

    # ---------------- 内容：下载 ----------------
    def _build_download(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        card, clay = _card("下载设置", "BMCLAPI 镜像在国内通常更快")
        self.source_combo = AetherCombo()
        self.source_combo.addItems(["official", "bmclapi"])
        self.source_combo.setCurrentText(self.cfg.download_source)
        clay.addLayout(_field("下载源（official 官方 / bmclapi 镜像）",
                              self.source_combo))
        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, 64)
        self.threads_spin.setValue(self.cfg.download_threads)
        clay.addLayout(_field("并发下载线程数", self.threads_spin))
        clay.addLayout(_row(_btn("保存设置", "Primary",
                                 self._save_download_settings),
                            _btn("校验并修复当前版本文件", "",
                                 self._repair_async)))
        lay.addWidget(card)
        self.dl_card = ListCard("最近下载任务")
        self.dl_card.add_button("刷新", self._refresh_download)
        self.dl_card.add_button("清空记录", self._clear_download)
        lay.addWidget(self.dl_card)
        return page

    def _save_download_settings(self) -> None:
        self.cfg.download_source = self.source_combo.currentText()
        self.cfg.download_threads = int(self.threads_spin.value())
        self.collect_config()
        self.dl_card.show_text("下载设置已保存。")

    def _refresh_download(self) -> None:
        from .experience import DownloadTaskRegistry
        try:
            batches = DownloadTaskRegistry().batches()
        except Exception as exc:
            self.dl_card.show_text(f"读取失败：{exc}")
            return
        self.dl_card.set_items([b.summary() for b in batches], batches)
        if not batches:
            self.dl_card.show_text("暂无下载任务记录。")

    def _clear_download(self) -> None:
        from .experience import DownloadTaskRegistry
        DownloadTaskRegistry().clear()
        self._refresh_download()

    def _repair_async(self) -> None:
        cfg = self.collect_config()
        version = cfg.selected_version
        if not version:
            self.dl_card.show_text("请先在启动设置选择版本。")
            return

        def work(log, prog):
            from .installer import repair_version
            report = repair_version(version, cfg.game_path, progress=prog,
                                    manifest=self.manifest,
                                    source=cfg.download_source)
            return report.summary() if hasattr(report, "summary") else str(report)

        self.run_async(work, on_done=self.dl_card.show_text,
                       on_fail=lambda m: self.dl_card.show_text(f"修复失败：{m}"))

    # ---------------- 实例 ----------------
    def _build_instances(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        self.inst_card = ListCard("实例列表")
        self.inst_card.add_button("刷新", self._refresh_instances)
        self.inst_card.add_button("切换到选中实例", self._use_instance, "Primary")
        self.inst_card.add_button("删除", self._delete_instance, "Danger")
        self.inst_card.add_button("导入实例目录", self._import_instance_dir)
        self.inst_card.add_button("导入实例 zip", self._import_instance_zip)
        self.inst_card.add_button("导出整合包", self._export_mrpack)
        self.inst_card.add_button("导出启动脚本", self._export_script)
        lay.addWidget(self.inst_card)
        card, clay = _card("把当前配置保存为实例")
        self.inst_name = QLineEdit()
        self.inst_name.setPlaceholderText("实例名称")
        clay.addLayout(_row(self.inst_name,
                            _btn("保存为实例", "Primary", self._save_instance)))
        self.inst_isolated = QCheckBox("版本隔离（独立 mods / saves / config）")
        clay.addWidget(self.inst_isolated)
        lay.addWidget(card)
        return page

    def _refresh_instances(self) -> None:
        from .instances import InstanceStore
        store = InstanceStore()
        active = store.active()
        items = store.list()
        self.inst_card.set_items(
            [f"{'★ ' if active and i.name == active.name else ''}{i.name} — "
             f"{i.game_version} {i.loader}"
             f"{' · 隔离' if i.isolated else ''}" for i in items], items)
        if not items:
            self.inst_card.show_text("暂无实例，可把当前配置保存为实例，"
                                     "或安装整合包自动创建。")

    def _save_instance(self) -> None:
        name = self.inst_name.text().strip()
        if not name:
            self.inst_card.show_text("请先填写实例名称。")
            return
        cfg = self.collect_config()
        from .instances import Instance, InstanceStore
        store = InstanceStore()
        store.add(Instance(name=name, game_version=cfg.selected_version,
                           loader=cfg.loader, loader_version=cfg.loader_version,
                           memory_mb=cfg.memory_mb, java_path=cfg.java_path,
                           jvm_args=cfg.jvm_args,
                           isolated=self.inst_isolated.isChecked()),
                  overwrite=True)
        store.set_active(name)
        self.inst_card.show_text(f"实例「{name}」已保存并设为当前。")
        self._refresh_instances()
        self._refresh_home()

    def _use_instance(self) -> None:
        inst = self.inst_card.selected()
        if inst is None:
            return
        from .instances import InstanceStore
        InstanceStore().set_active(inst.name)
        cfg = self.cfg
        cfg.selected_version = inst.version_id() or inst.game_version
        cfg.loader = inst.loader
        cfg.loader_version = inst.loader_version
        cfg.memory_mb = inst.memory_mb
        if hasattr(self, "version_combo"):
            if self.version_combo.findText(cfg.selected_version) < 0:
                self.version_combo.insertItem(0, cfg.selected_version)
            self.version_combo.setCurrentText(cfg.selected_version)
            self.loader_combo.setCurrentText(cfg.loader)
            self.loader_version_edit.setText(cfg.loader_version)
            self.memory_slider.setValue(cfg.memory_mb)
        self.collect_config()
        self.inst_card.show_text(f"已切换到实例「{inst.name}」。")
        self._refresh_instances()
        self._refresh_home()

    def _delete_instance(self) -> None:
        inst = self.inst_card.selected()
        if inst is None:
            return
        if QMessageBox.question(self, "删除实例",
                                f"删除实例「{inst.name}」？（不删除游戏文件）") \
                != QMessageBox.Yes:
            return
        from .instances import InstanceStore
        InstanceStore().remove(inst.name)
        self._refresh_instances()

    def _import_instance_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择实例目录")
        if path:
            self._import_instance_from(path)

    def _import_instance_zip(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "导入实例 zip", "", "Zip (*.zip *.mrpack)")
        if path:
            self._import_instance_from(path)

    def _import_instance_from(self, path: str) -> None:
        cfg = self.cfg

        def work(log, _p):
            from .porting import import_instance
            result = import_instance(Path(path), cfg.game_path)
            return str(result.summary() if hasattr(result, "summary") else result)

        def done(text):
            self.inst_card.show_text(text)
            self._refresh_instances()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.inst_card.show_text(f"导入失败：{m}"))

    def _export_mrpack(self) -> None:
        inst = self.inst_card.selected()
        if inst is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出整合包", f"{inst.name}.mrpack", "Modrinth (*.mrpack)")
        if not path:
            return
        cfg = self.cfg

        def work(log, _p):
            from .porting import export_mrpack
            out = export_mrpack(inst, cfg.game_path, Path(path))
            return f"已导出整合包：{out}"

        self.run_async(work, on_done=self.inst_card.show_text,
                       on_fail=lambda m: self.inst_card.show_text(f"导出失败：{m}"))

    def _export_script(self) -> None:
        inst = self.inst_card.selected()
        if inst is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出启动脚本")
        if not path:
            return
        cfg = self.cfg

        def work(log, _p):
            from .porting import export_launch_script
            out = export_launch_script(inst, cfg.game_path, Path(path))
            return f"已导出启动脚本：{out}（不含真实 token）"

        self.run_async(work, on_done=self.inst_card.show_text,
                       on_fail=lambda m: self.inst_card.show_text(f"导出失败：{m}"))

    # ---------------- 存档 / 世界 ----------------
    def _build_worlds(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        self.world_card = ListCard("世界")
        self.world_card.add_button("刷新", self._refresh_worlds)
        self.world_card.add_button("世界信息", self._world_info)
        self.world_card.add_button("玩家统计", self._world_stats)
        self.world_card.add_button("备份", self._backup_world, "Primary")
        self.world_card.add_button("复制", self._copy_world)
        self.world_card.add_button("重命名", self._rename_world)
        self.world_card.add_button("删除", self._delete_world, "Danger")
        lay.addWidget(self.world_card)
        self.backup_card = ListCard("备份")
        self.backup_card.add_button("刷新", self._refresh_worlds)
        self.backup_card.add_button("恢复选中备份", self._restore_backup,
                                    "Primary")
        self.backup_card.add_button("删除备份", self._delete_backup, "Danger")
        lay.addWidget(self.backup_card)
        return page

    def _refresh_worlds(self) -> None:
        from .backup import list_backups, list_worlds
        worlds = list_worlds(self.cfg.game_path)
        self.world_card.set_items(
            [f"{w['name']}（{w.get('size', 0) // 1048576} MB）" for w in worlds],
            worlds)
        backups = list_backups(self.cfg.game_path)
        self.backup_card.set_items(
            [str(b.get("name", b)) if isinstance(b, dict) else str(b)
             for b in backups], backups)

    def _selected_world_name(self) -> str:
        w = self.world_card.selected()
        return w["name"] if isinstance(w, dict) else ""

    def _world_info(self) -> None:
        name = self._selected_world_name()
        if not name:
            return
        try:
            from .worlds import world_info
            self.world_card.show_text(
                world_info(self.cfg.game_path, name).summary())
        except Exception as exc:
            self.world_card.show_text(f"读取失败：{exc}")

    def _world_stats(self) -> None:
        name = self._selected_world_name()
        if not name:
            return
        try:
            from .worlds import format_player_stats, player_stats
            self.world_card.show_text(format_player_stats(
                player_stats(self.cfg.game_path, name)))
        except Exception as exc:
            self.world_card.show_text(f"读取失败：{exc}")

    def _backup_world(self) -> None:
        name = self._selected_world_name()
        if not name:
            return

        def work(log, _p):
            from .backup import backup_world
            out = backup_world(self.cfg.game_path, name)
            return f"备份完成：{out}"

        def done(text):
            self.world_card.show_text(text)
            self._refresh_worlds()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.world_card.show_text(f"备份失败：{m}"))

    def _restore_backup(self) -> None:
        backup = self.backup_card.selected()
        if backup is None:
            return
        path = backup.get("path") if isinstance(backup, dict) else backup
        if QMessageBox.question(self, "恢复备份",
                                "恢复将覆盖当前世界（会先自动备份），继续？") \
                != QMessageBox.Yes:
            return

        def work(log, _p):
            from .backup import restore_backup
            out = restore_backup(self.cfg.game_path, Path(str(path)))
            return f"恢复完成：{out}"

        def done(text):
            self.backup_card.show_text(text)
            self._refresh_worlds()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.backup_card.show_text(f"恢复失败：{m}"))

    def _delete_backup(self) -> None:
        backup = self.backup_card.selected()
        if backup is None:
            return
        path = backup.get("path") if isinstance(backup, dict) else backup
        from .backup import delete_backup
        try:
            delete_backup(Path(str(path)))
        except Exception as exc:
            self.backup_card.show_text(f"删除失败：{exc}")
        self._refresh_worlds()

    def _copy_world(self) -> None:
        name = self._selected_world_name()
        if not name:
            return
        from PySide6.QtWidgets import QInputDialog
        new_name, ok = QInputDialog.getText(self, "复制世界", "新世界名",
                                            text=f"{name} 副本")
        if not ok or not new_name.strip():
            return

        def work(log, _p):
            from .worlds import copy_world
            out = copy_world(self.cfg.game_path, name, new_name.strip())
            return f"复制完成：{out}"

        self.run_async(work, on_done=lambda t: (self.world_card.show_text(t),
                                                self._refresh_worlds()),
                       on_fail=lambda m: self.world_card.show_text(f"复制失败：{m}"))

    def _rename_world(self) -> None:
        name = self._selected_world_name()
        if not name:
            return
        from PySide6.QtWidgets import QInputDialog
        new_name, ok = QInputDialog.getText(self, "重命名世界", "新世界名",
                                            text=name)
        if not ok or not new_name.strip():
            return

        def work(log, _p):
            from .worlds import rename_world
            out = rename_world(self.cfg.game_path, name, new_name.strip())
            return f"重命名完成：{out}"

        self.run_async(work, on_done=lambda t: (self.world_card.show_text(t),
                                                self._refresh_worlds()),
                       on_fail=lambda m: self.world_card.show_text(f"重命名失败：{m}"))

    def _delete_world(self) -> None:
        name = self._selected_world_name()
        if not name:
            return
        if QMessageBox.question(self, "删除世界",
                                f"删除世界「{name}」？删除前会自动备份。") \
                != QMessageBox.Yes:
            return

        def work(log, _p):
            from .worlds import delete_world
            out = delete_world(self.cfg.game_path, name)
            return f"已删除（备份于 {out}）"

        self.run_async(work, on_done=lambda t: (self.world_card.show_text(t),
                                                self._refresh_worlds()),
                       on_fail=lambda m: self.world_card.show_text(f"删除失败：{m}"))

    # ---------------- 截图 ----------------
    def _build_screenshots(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        self.shot_card = ListCard("截图")
        self.shot_card.add_button("刷新", self._refresh_screenshots)
        self.shot_card.add_button("打开截图目录", self._open_shots_dir)
        self.shot_card.add_button("删除选中", self._delete_screenshot, "Danger")
        self.shot_card.list.currentRowChanged.connect(
            lambda _r: self._preview_screenshot())
        lay.addWidget(self.shot_card)
        card, clay = _card("预览")
        self.shot_preview = _label("选中截图后在这里预览", "Muted", 12)
        self.shot_preview.setAlignment(Qt.AlignCenter)
        self.shot_preview.setMinimumHeight(240)
        clay.addWidget(self.shot_preview)
        lay.addWidget(card)
        return page

    def _refresh_screenshots(self) -> None:
        from .screenshots import format_size, list_screenshots
        try:
            shots = list_screenshots(self.cfg.game_path)
        except Exception as exc:
            self.shot_card.show_text(f"读取失败：{exc}")
            return
        self.shot_card.set_items(
            [f"{s.name}（{s.width or '?'}×{s.height or '?'}，"
             f"{format_size(s.size)}）" for s in shots], shots)
        if shots:
            self._preview_screenshot()
        else:
            self.shot_card.show_text("暂无截图。")

    def _preview_screenshot(self) -> None:
        shot = self.shot_card.selected()
        if shot is None:
            return
        pix = QPixmap(str(shot.path))
        if pix.isNull():
            self.shot_preview.setText(f"无法预览：{shot.name}")
            return
        self.shot_preview.setPixmap(pix.scaled(
            760, 420, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.shot_card.show_text(
            f"{shot.name} · {shot.width}×{shot.height} · {shot.path}")

    def _delete_screenshot(self) -> None:
        shot = self.shot_card.selected()
        if shot is None:
            return
        if QMessageBox.question(self, "删除截图", f"删除 {shot.name}？") \
                != QMessageBox.Yes:
            return
        from .screenshots import delete_screenshot
        try:
            delete_screenshot(self.cfg.game_path, shot.name)
        except Exception as exc:
            self.shot_card.show_text(f"删除失败：{exc}")
        self._refresh_screenshots()

    def _open_shots_dir(self) -> None:
        from .screenshots import open_screenshots_dir
        try:
            open_screenshots_dir(self.cfg.game_path)
        except Exception as exc:
            self.shot_card.show_text(f"打开失败：{exc}")

    # ---------------- 联机 ----------------
    def _build_lan(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        self.lan_card = ListCard("局域网世界")
        self.lan_card.add_button("发现局域网世界", self._discover_lan, "Primary")
        self.lan_card.add_button("加入选中世界", self._join_lan)
        self.lan_card.add_button("P2P 联机说明", self._p2p_info)
        lay.addWidget(self.lan_card)
        card, clay = _card("直连助手", "输入服务器地址，检测延迟后一键加入")
        self.direct_addr = QLineEdit()
        self.direct_addr.setPlaceholderText("如 mc.example.com 或 1.2.3.4:25565")
        clay.addLayout(_row(self.direct_addr,
                            _btn("检测延迟", "", self._direct_ping),
                            _btn("一键加入", "Primary", self._direct_join)))
        lay.addWidget(card)
        return page

    def _discover_lan(self) -> None:
        def work(log, _p):
            from .lan import discover_lan_worlds
            return discover_lan_worlds(timeout=4.0)

        def done(worlds):
            self.lan_card.set_items([w.summary() for w in worlds], worlds)
            if not worlds:
                self.lan_card.show_text(
                    "未发现局域网世界（确认对方已在同一局域网开放单人世界，"
                    "且防火墙允许 UDP 4445 组播）。")

        self.lan_card.show_text("正在发现局域网世界（约 4 秒）…")
        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.lan_card.show_text(f"发现失败：{m}"))

    def _join_lan(self) -> None:
        world = self.lan_card.selected()
        if world is None:
            self.lan_card.show_text("请先选中一个局域网世界。")
            return
        self.launch_async(server=world.address)

    def _p2p_info(self) -> None:
        from . import lan
        self.lan_card.show_text(lan.P2P_FEASIBILITY)

    def _direct_ping(self) -> None:
        addr = self.direct_addr.text().strip()
        if not addr:
            return
        cfg = self.cfg

        def work(log, _p):
            from .lan import direct_connect
            return direct_connect(addr, cfg.selected_version).summary()

        self.run_async(work, on_done=self.lan_card.show_text,
                       on_fail=lambda m: self.lan_card.show_text(f"检测失败：{m}"))

    def _direct_join(self) -> None:
        addr = self.direct_addr.text().strip()
        if addr:
            self.launch_async(server=addr)

    def _build_servers(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        self.server_card = ListCard("收藏服务器")
        self.server_card.add_button("刷新", self._refresh_servers)
        self.server_card.add_button("检测全部延迟", self._ping_servers)
        self.server_card.add_button("一键加入", self._join_server, "Primary")
        self.server_card.add_button("删除", self._delete_server, "Danger")
        lay.addWidget(self.server_card)
        card, clay = _card("添加服务器")
        self.server_name = QLineEdit()
        self.server_name.setPlaceholderText("名称")
        self.server_addr = QLineEdit()
        self.server_addr.setPlaceholderText("地址，如 mc.example.com")
        clay.addLayout(_row(self.server_name, self.server_addr,
                            _btn("添加", "Primary", self._add_server)))
        lay.addWidget(card)
        return page

    def _refresh_servers(self, statuses=None) -> None:
        from .servers import ServerStore
        entries = ServerStore().list()
        labels = []
        for i, e in enumerate(entries):
            extra = ""
            if statuses and i < len(statuses):
                extra = f" — {statuses[i].summary()}"
            labels.append(f"{e.name}（{e.address}）"
                          f"{' [' + e.group + ']' if e.group else ''}{extra}")
        self.server_card.set_items(labels, entries)
        if not entries:
            self.server_card.show_text("暂无收藏服务器，在下方添加。")

    def _add_server(self) -> None:
        from .servers import ServerStore
        try:
            ServerStore().add(self.server_name.text().strip(),
                              self.server_addr.text().strip())
        except Exception as exc:
            self.server_card.show_text(f"添加失败：{exc}")
            return
        self.server_name.clear()
        self.server_addr.clear()
        self._refresh_servers()

    def _delete_server(self) -> None:
        entry = self.server_card.selected()
        if entry is None:
            return
        from .servers import ServerStore
        try:
            ServerStore().remove(entry.address)
        except Exception as exc:
            self.server_card.show_text(f"删除失败：{exc}")
        self._refresh_servers()

    def _ping_servers(self) -> None:
        from .servers import ServerStore
        entries = ServerStore().list()
        if not entries:
            return

        def work(log, _p):
            from .servers import ping_many
            return ping_many([e.address for e in entries])

        self.server_card.show_text("正在检测延迟…")
        self.run_async(work, on_done=lambda s: self._refresh_servers(s),
                       on_fail=lambda m: self.server_card.show_text(
                           f"检测失败：{m}"))

    def _join_server(self) -> None:
        entry = self.server_card.selected()
        if entry is not None:
            self.launch_async(server=entry.address)

    # ---------------- 设置：账户 ----------------
    def _build_account(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        self.acct_card = ListCard("账户档案")
        self.acct_card.add_button("刷新", self._refresh_account)
        self.acct_card.add_button("设为当前账户", self._use_account, "Primary")
        self.acct_card.add_button("删除", self._delete_account, "Danger")
        self.acct_card.add_button("添加 Microsoft 账户", self._add_ms_account)
        lay.addWidget(self.acct_card)
        card, clay = _card("外置登录（authlib-injector）",
                           "仅支持合法的 Yggdrasil 皮肤站服务器")
        self.authlib_url = QLineEdit()
        self.authlib_url.setPlaceholderText("服务器 API 地址，如 https://littleskin.cn/api/yggdrasil")
        self.authlib_user = QLineEdit()
        self.authlib_user.setPlaceholderText("登录名（邮箱或用户名）")
        self.authlib_pass = QLineEdit()
        self.authlib_pass.setPlaceholderText("密码（仅本次登录使用，不保存）")
        self.authlib_pass.setEchoMode(QLineEdit.Password)
        clay.addLayout(_field("服务器地址", self.authlib_url))
        clay.addLayout(_row(_field("登录名", self.authlib_user),
                            _field("密码", self.authlib_pass)))
        clay.addWidget(_btn("添加外置登录账户", "Primary",
                            self._add_authlib_account))
        lay.addWidget(card)
        skin_card, sklay = _card("皮肤 / 披风", "需要已登录的 Microsoft 正版账号")
        sklay.addLayout(_row(_btn("查看皮肤信息", "", self._show_skin),
                             _btn("上传皮肤文件", "", self._upload_skin),
                             _btn("重置皮肤", "", self._reset_skin),
                             _btn("隐藏披风", "", self._hide_cape)))
        self.skin_url = QLineEdit()
        self.skin_url.setPlaceholderText("皮肤图片 URL")
        sklay.addLayout(_row(self.skin_url,
                             _btn("用 URL 设置皮肤", "", self._skin_from_url)))
        lay.addWidget(skin_card)
        return page

    def _refresh_account(self) -> None:
        from .accounts import AccountStore
        store = AccountStore()
        active = store.active()
        items = store.list()
        self.acct_card.set_items(
            [f"{'★ ' if active and a.id == active.id else ''}{a.label()}"
             for a in items], items)
        if not items:
            self.acct_card.show_text("暂无账户档案。")

    def _use_account(self) -> None:
        acct = self.acct_card.selected()
        if acct is None:
            return
        from .accounts import AccountStore
        AccountStore().set_active(acct.id)
        self.account_name.setText(acct.display_name or acct.username or acct.id)
        self.account_sub.setText("当前账户 · 启动时自动登录")
        self._refresh_account()

    def _delete_account(self) -> None:
        acct = self.acct_card.selected()
        if acct is None:
            return
        if QMessageBox.question(self, "删除账户",
                                f"删除账户档案「{acct.label()}」？") \
                != QMessageBox.Yes:
            return
        from .accounts import AccountStore
        AccountStore().remove(acct.id)
        self._refresh_account()

    def _add_ms_account(self) -> None:
        cfg = self.collect_config()
        if not cfg.effective_client_id():
            self.acct_card.show_text("请先在启动设置填写 Azure Client ID。")
            return

        def work(log, _p):
            from .accounts import Account, AccountStore
            from .auth import AuthError, MicrosoftAuth
            auth = MicrosoftAuth(cfg.effective_client_id())
            profile = None
            try:
                profile = auth.login_with_stored_refresh()
            except AuthError:
                profile = None
            if profile is None:
                def show_code(dc):
                    log(f"请在浏览器打开 {dc.verification_uri}，"
                        f"输入代码：{dc.user_code}")
                    self.acct_card.show_text(
                        f"请在浏览器打开 {dc.verification_uri}\n"
                        f"输入代码：{dc.user_code}（等待登录…）")
                    try:
                        webbrowser.open(dc.verification_uri)
                    except Exception:
                        pass
                profile = auth.login_with_device_code(show_code)
            AccountStore().add(Account(
                kind="microsoft", display_name=profile.name,
                uuid=profile.uuid))
            return profile

        def done(profile):
            self._set_login_ui(profile)
            self.acct_card.show_text(f"账户已添加：{profile.name}")
            self._refresh_account()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.acct_card.show_text(f"登录失败：{m}"))

    def _add_authlib_account(self) -> None:
        url = self.authlib_url.text().strip()
        user = self.authlib_user.text().strip()
        password = self.authlib_pass.text()
        if not url or not user or not password:
            self.acct_card.show_text("请填写服务器地址、登录名与密码。")
            return

        def work(log, _p):
            from .accounts import Account, AccountStore
            from .authlib import YggdrasilClient
            client = YggdrasilClient(url)
            session = client.authenticate(user, password)
            profile = session.to_auth_profile()
            store = AccountStore()
            acct = Account(kind="authlib", display_name=profile.name,
                           uuid=profile.uuid, username=user, server_url=url)
            store.add(acct)
            store.tokens.save_refresh_token(session.access_token, acct.token_key)
            return profile

        def done(profile):
            self.authlib_pass.clear()
            self._set_login_ui(profile)
            self.acct_card.show_text(f"外置登录账户已添加：{profile.name}")
            self._refresh_account()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.acct_card.show_text(
                           f"外置登录失败：{m}"))

    def _skin_client(self):
        if self.profile is None or not getattr(self.profile, "access_token", ""):
            self.acct_card.show_text("请先登录 Microsoft 正版账号再操作皮肤。")
            return None
        from .accounts import SkinClient
        return SkinClient(self.profile.access_token)

    def _show_skin(self) -> None:
        client = self._skin_client()
        if client is None:
            return

        def work(log, _p):
            from .accounts import parse_profile_skins
            info = parse_profile_skins(client.get_profile())
            lines = [f"角色：{info.get('name', '')}"]
            for skin in info.get("skins", []):
                lines.append(f"皮肤：{skin.get('variant', '')} "
                             f"{skin.get('url', '')}")
            for cape in info.get("capes", []):
                lines.append(f"披风：{cape.get('alias', cape.get('id', ''))}"
                             f"{'（使用中）' if cape.get('active') else ''}")
            return "\n".join(lines) or "无皮肤信息"

        self.run_async(work, on_done=self.acct_card.show_text,
                       on_fail=lambda m: self.acct_card.show_text(f"读取失败：{m}"))

    def _upload_skin(self) -> None:
        client = self._skin_client()
        if client is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择皮肤 PNG", "", "PNG (*.png)")
        if not path:
            return

        def work(log, _p):
            client.upload_skin_file(Path(path))
            return "皮肤已上传。"

        self.run_async(work, on_done=self.acct_card.show_text,
                       on_fail=lambda m: self.acct_card.show_text(f"上传失败：{m}"))

    def _skin_from_url(self) -> None:
        client = self._skin_client()
        url = self.skin_url.text().strip()
        if client is None or not url:
            return

        def work(log, _p):
            client.set_skin_url(url)
            return "皮肤已设置。"

        self.run_async(work, on_done=self.acct_card.show_text,
                       on_fail=lambda m: self.acct_card.show_text(f"设置失败：{m}"))

    def _reset_skin(self) -> None:
        client = self._skin_client()
        if client is None:
            return

        def work(log, _p):
            client.reset_skin()
            return "皮肤已重置为默认。"

        self.run_async(work, on_done=self.acct_card.show_text,
                       on_fail=lambda m: self.acct_card.show_text(f"重置失败：{m}"))

    def _hide_cape(self) -> None:
        client = self._skin_client()
        if client is None:
            return

        def work(log, _p):
            client.hide_cape()
            return "披风已隐藏。"

        self.run_async(work, on_done=self.acct_card.show_text,
                       on_fail=lambda m: self.acct_card.show_text(f"操作失败：{m}"))

    # ---------------- 设置：游戏设置 ----------------
    def _build_options(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        card, clay = _card("游戏设置（options.txt）",
                           "保存前自动备份 options.txt.bak，可一键恢复")
        self.options_form = QVBoxLayout()
        self.options_form.setSpacing(10)
        clay.addLayout(self.options_form)
        clay.addLayout(_row(_btn("刷新", "", self._refresh_options),
                            _btn("保存设置", "Primary", self._save_options),
                            _btn("恢复备份", "", self._restore_options)))
        self.options_status = _label("", "Muted", 12)
        clay.addWidget(self.options_status)
        lay.addWidget(card)
        self._option_widgets = {}
        return page

    def _refresh_options(self) -> None:
        from .options import KNOWN_OPTIONS, load_options
        # 清空旧表单
        while self.options_form.count():
            item = self.options_form.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
            elif item.layout():
                while item.layout().count():
                    sub = item.layout().takeAt(0)
                    if sub.widget():
                        sub.widget().deleteLater()
        self._option_widgets = {}
        try:
            opts = load_options(self.cfg.game_path)
        except Exception as exc:
            self.options_status.setText(f"读取失败：{exc}")
            return
        for spec in KNOWN_OPTIONS:
            raw = opts.get(spec.key, spec.default)
            row = QHBoxLayout()
            row.setSpacing(12)
            lab = _label(spec.label, "", 13)
            lab.setFixedWidth(180)
            row.addWidget(lab)
            if spec.type == "bool":
                widget = QCheckBox()
                widget.setChecked(str(raw).lower() == "true")
            elif spec.choices:
                widget = AetherCombo()
                widget.addItems(list(spec.choices))
                if str(raw) in spec.choices:
                    widget.setCurrentText(str(raw))
            else:
                widget = QLineEdit(str(raw))
            row.addWidget(widget, 1)
            self._option_widgets[spec.key] = (spec, widget)
            self.options_form.addLayout(row)
        self.options_status.setText("已加载当前 options.txt（未知键将原样保留）。")

    def _save_options(self) -> None:
        from .options import set_option
        changed = 0
        try:
            for key, (spec, widget) in self._option_widgets.items():
                if spec.type == "bool":
                    value = widget.isChecked()
                elif spec.choices:
                    value = widget.currentText()
                else:
                    value = widget.text().strip()
                set_option(self.cfg.game_path, key, value)
                changed += 1
        except Exception as exc:
            self.options_status.setText(f"保存失败：{exc}")
            return
        self.options_status.setText(f"已保存 {changed} 项设置（已自动备份）。")

    def _restore_options(self) -> None:
        from .options import restore_backup
        try:
            restore_backup(self.cfg.game_path)
            self.options_status.setText("已恢复 options.txt.bak 备份。")
            self._refresh_options()
        except Exception as exc:
            self.options_status.setText(f"恢复失败：{exc}")

    # ---------------- 设置：日志 / 清理 ----------------
    def _build_logs(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        self.logs_card = ListCard("日志文件", detail_height=220)
        self.logs_card.add_button("刷新", self._refresh_logs)
        self.logs_card.add_button("查看选中", self._view_log)
        self.logs_card.add_button("导出选中（脱敏）", self._export_log)
        lay.addWidget(self.logs_card)
        self.clean_card = ListCard("垃圾清理")
        self.clean_card.add_button("扫描可清理项", self._scan_cleanup,
                                   "Primary")
        self.clean_card.add_button("清理全部扫描项", self._do_cleanup,
                                   "Danger")
        lay.addWidget(self.clean_card)
        self._cleanup_items = []
        return page

    def _refresh_logs(self) -> None:
        from .experience import list_logs
        try:
            logs = list_logs(self.cfg.game_path)
        except Exception as exc:
            self.logs_card.show_text(f"读取失败：{exc}")
            return
        self.logs_card.set_items([log.summary() for log in logs], logs)
        if not logs:
            self.logs_card.show_text("暂无日志。")

    def _view_log(self) -> None:
        log = self.logs_card.selected()
        if log is None:
            return
        from .experience import read_log
        try:
            self.logs_card.show_text(read_log(log.path, tail_lines=300))
        except Exception as exc:
            self.logs_card.show_text(f"读取失败：{exc}")

    def _export_log(self) -> None:
        log = self.logs_card.selected()
        if log is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出日志（脱敏）",
                                              Path(log.path).name)
        if not path:
            return
        from .experience import export_log
        try:
            out = export_log(log.path, Path(path))
            self.logs_card.show_text(f"已导出（token 已脱敏）：{out}")
        except Exception as exc:
            self.logs_card.show_text(f"导出失败：{exc}")

    def _scan_cleanup(self) -> None:
        def work(log, _p):
            from .experience import scan_cleanup
            return scan_cleanup(self.cfg.game_path)

        def done(scan):
            self._cleanup_items = list(scan.items)
            self.clean_card.set_items(
                [i.summary() for i in scan.items], scan.items)
            self.clean_card.show_text(scan.summary())

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.clean_card.show_text(f"扫描失败：{m}"))

    def _do_cleanup(self) -> None:
        if not self._cleanup_items:
            self.clean_card.show_text("请先扫描。")
            return
        if QMessageBox.question(self, "垃圾清理",
                                f"清理扫描到的 {len(self._cleanup_items)} 项？") \
                != QMessageBox.Yes:
            return
        paths = [i.path for i in self._cleanup_items]

        def work(log, _p):
            from .experience import clean_items
            return clean_items(paths, self.cfg.game_path)

        def done(result):
            self.clean_card.show_text(f"清理完成：{result}")
            self._cleanup_items = []
            self._refresh_logs()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.clean_card.show_text(f"清理失败：{m}"))

    # ---------------- 设置：性能 / 进程 ----------------
    def _build_performance(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        card, clay = _card("JVM 与内存")
        self.preset_combo = AetherCombo()
        self.preset_combo.addItems(["default", "g1gc", "zgc", "low-memory"])
        self.preset_combo.setCurrentText(self.cfg.jvm_preset)
        clay.addLayout(_field("JVM 参数预设", self.preset_combo))
        clay.addLayout(_row(_btn("应用预设", "Primary", self._apply_preset),
                            _btn("内存自动推荐", "", self._memory_rec),
                            _btn("启动前检查", "", self._prelaunch_check)))
        lay.addWidget(card)
        self.perf_card = ListCard("进程与游玩时长")
        self.perf_card.add_button("刷新状态", self._refresh_performance)
        self.perf_card.add_button("强制结束游戏", self._kill_game, "Danger")
        self.perf_card.list.hide()
        lay.addWidget(self.perf_card)
        return page

    def _apply_preset(self) -> None:
        self.cfg.jvm_preset = self.preset_combo.currentText()
        self.collect_config()
        from .performance import preset_summary
        self.perf_card.show_text(preset_summary(self.cfg.jvm_preset))

    def _memory_rec(self) -> None:
        from .performance import recommend_memory, system_memory
        mem = system_memory()
        rec = recommend_memory(mem.get("total_mb"),
                               mod_count=self._mod_count())
        self.perf_card.show_text(
            f"系统内存：{mem}\n推荐分配：{rec}（已应用到启动设置滑杆）"
            if not isinstance(rec, dict) else
            f"系统内存：{mem}\n内存推荐：{rec}")
        mb = rec.get("recommended_mb") if isinstance(rec, dict) else rec
        if isinstance(mb, (int, float)) and hasattr(self, "memory_slider"):
            self.memory_slider.setValue(int(mb))

    def _mod_count(self) -> int:
        from .performance import count_mods
        try:
            return count_mods(self.cfg.game_path)
        except Exception:
            return 0

    def _prelaunch_check(self) -> None:
        cfg = self.collect_config()

        def work(log, _p):
            from .java_detect import find_java
            from .performance import prelaunch_check
            report = prelaunch_check(cfg, cfg.selected_version,
                                     java_info=find_java(cfg.java_path))
            return report.summary() if hasattr(report, "summary") else str(report)

        self.run_async(work, on_done=self.perf_card.show_text,
                       on_fail=lambda m: self.perf_card.show_text(f"检查失败：{m}"))

    def _refresh_performance(self) -> None:
        try:
            from .performance import (ProcessRegistry, format_playtime,
                                      playtime_summary)
            lines = [format_playtime(playtime_summary())]
            registry = ProcessRegistry()
            records = registry.records()
            for rec in records:
                lines.append(rec.summary() if hasattr(rec, "summary")
                             else str(rec))
            if not records:
                lines.append("当前没有正在运行的游戏进程。")
            self.perf_card.show_text("\n".join(lines))
        except Exception as exc:
            self.perf_card.show_text(f"读取失败：{exc}")

    def _kill_game(self) -> None:
        if QMessageBox.question(self, "强制结束游戏",
                                "强制结束正在运行的游戏进程？未保存进度可能丢失。") \
                != QMessageBox.Yes:
            return

        def work(log, _p):
            from .performance import ProcessRegistry, kill_pid
            registry = ProcessRegistry()
            killed = 0
            for rec in registry.records():
                pid = getattr(rec, "pid", None)
                if pid and kill_pid(pid, force=True):
                    killed += 1
            return f"已强制结束 {killed} 个游戏进程。"

        self.run_async(work, on_done=self.perf_card.show_text,
                       on_fail=lambda m: self.perf_card.show_text(f"操作失败：{m}"))

    # ---------------- 设置：崩溃分析 ----------------
    def _build_crash(self) -> QWidget:
        self.crash_card = ListCard("崩溃报告", detail_height=300)
        self.crash_card.add_button("刷新", self._refresh_crash)
        self.crash_card.add_button("分析最新崩溃", self._analyze_latest,
                                   "Primary")
        self.crash_card.add_button("分析选中", self._analyze_selected)
        return self.crash_card

    def _refresh_crash(self) -> None:
        from .crash import list_crash_files
        try:
            files = list_crash_files(self.cfg.game_path)
        except Exception as exc:
            self.crash_card.show_text(f"读取失败：{exc}")
            return
        self.crash_card.set_items(
            [f"{f.path.name}（{f.kind}）" for f in files], files)
        if not files:
            self.crash_card.show_text("暂无崩溃报告，游戏运行正常。")

    def _analyze_latest(self) -> None:
        def work(log, _p):
            from .crash import analyze_latest, format_report
            return format_report(analyze_latest(self.cfg.game_path))

        self.run_async(work, on_done=self.crash_card.show_text,
                       on_fail=lambda m: self.crash_card.show_text(
                           f"分析失败：{m}"))

    def _analyze_selected(self) -> None:
        item = self.crash_card.selected()
        if item is None:
            return

        def work(log, _p):
            from .crash import analyze_file, format_report
            return format_report(analyze_file(item.path))

        self.run_async(work, on_done=self.crash_card.show_text,
                       on_fail=lambda m: self.crash_card.show_text(
                           f"分析失败：{m}"))

    # ---------------- 设置：更新 / 快捷方式 ----------------
    def _build_update(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        card, clay = _card("版本更新", f"当前版本 v{__version__}")
        clay.addLayout(_row(_btn("检查更新", "Primary", self._check_update),
                            _btn("打开下载页", "", self._open_release)))
        self.update_status = _label("", "Muted", 12)
        clay.addWidget(self.update_status)
        lay.addWidget(card)
        card2, c2lay = _card("桌面快捷方式与语言")
        c2lay.addWidget(_btn("创建桌面快捷方式", "", self._create_shortcut))
        self.language_combo = AetherCombo()
        self.language_combo.addItems(["zh", "en"])
        self.language_combo.setCurrentText(self.cfg.language)
        c2lay.addLayout(_field("界面语言（zh 中文 / en English，重启生效）",
                               self.language_combo))
        c2lay.addWidget(_btn("应用语言", "", self._apply_language))
        lay.addWidget(card2)
        return page

    def _check_update(self) -> None:
        def work(log, _p):
            from .updater import check_for_update
            result = check_for_update(__version__)
            return result.summary() if hasattr(result, "summary") else str(result)

        self.update_status.setText("正在检查更新…")
        self.run_async(work, on_done=self.update_status.setText,
                       on_fail=lambda m: self.update_status.setText(
                           f"检查失败：{m}"))

    def _open_release(self) -> None:
        webbrowser.open("https://github.com/MistHowlJade/Aetheris/releases")

    def _create_shortcut(self) -> None:
        try:
            from .shortcuts import create_shortcut
            result = create_shortcut()
            path = getattr(result, "path", result)
            self.update_status.setText(f"快捷方式已创建：{path}")
        except Exception as exc:
            self.update_status.setText(f"创建失败：{exc}")

    def _apply_language(self) -> None:
        self.cfg.language = self.language_combo.currentText()
        self.collect_config()
        self.update_status.setText("语言已保存，重启启动器后生效。")


def main(argv: list | None = None) -> int:
    if not _QT_AVAILABLE:
        from .gui import main as tk_main
        return tk_main()
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Aetheris")
    app.setFont(_font(13))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

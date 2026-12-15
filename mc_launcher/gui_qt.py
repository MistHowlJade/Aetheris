"""Aetheris Qt GUI（v0.23）：Apple Liquid Glass 液态玻璃。

用户指定方向（替代 PCL2 方向）：半透明玻璃材质控件层浮于
内容之上——浮动胶囊顶栏导航、左侧玻璃面板、玻璃卡片、
玻璃胶囊启动按钮；高光边缘 + 内发光描边模拟折射，背景是
程序绘制的 Minecraft 像素风景（白天/夜晚），让玻璃有东西
可透。圆角大而连续（同心圆角），深浅双主题。Qt 无真实
折射，用半透明填充 + 高光渐变描边 + 预渲染背景模拟。
核心逻辑复用既有模块。

设计方法采用 unslop（Damir Sokolovsky @heydamir，CC BY 4.0，
https://github.com/heydamir/unslop），本文件为其适配成果。
"""
from __future__ import annotations

import random
import sys
import threading
import webbrowser
from pathlib import Path

from . import __version__
from .config import LauncherConfig

try:
    from PySide6.QtCore import (QEasingCurve, QObject, QPropertyAnimation,
                                QSize, Qt, QTimer,
                                QVariantAnimation,
                                QThread, Signal)
    from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QImage,
                               QLinearGradient,
                               QPainter, QPainterPath, QPen, QPixmap)
    from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox,
                                   QFileDialog, QFrame,
                                   QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                                   QLineEdit, QListWidget, QListWidgetItem,
                                   QMainWindow, QMessageBox, QPlainTextEdit,
                                   QProgressBar, QPushButton, QScrollArea, QStyle, QStyledItemDelegate,
                                   QSlider, QSpinBox, QStackedWidget,
                                   QVBoxLayout, QWidget)
    _QT_AVAILABLE = True
except Exception:  # pragma: no cover - 无 Qt 环境由入口报错提示
    _QT_AVAILABLE = False


def qt_available() -> bool:
    return _QT_AVAILABLE


# ---------------------------------------------------------------- 设计令牌
class T:
    """Design tokens：Liquid Glass（玻璃浮于像素风景之上）。"""
    BG = "#bcd9ea"
    SIDEBAR = "rgba(255,255,255,0.62)"
    CARD = "rgba(255,255,255,0.66)"
    RAISED = "rgba(255,255,255,0.72)"
    BORDER = "rgba(255,255,255,0.65)"
    TEXT = "#16222e"
    MUTED = "#4c5f70"
    FAINT = "#7d92a5"
    ACCENT = "#0a84ff"
    ACCENT_DARK = "#0060df"
    ACCENT_SOFT = "rgba(10,132,255,0.18)"
    ACCENT_SOFT_DARK = "rgba(10,132,255,0.32)"
    DANGER = "#ff453a"
    R_CARD = 20
    R_CTRL = 16
    D_SIDEBAR = "rgba(28,40,54,0.62)"
    D_CARD = "rgba(30,44,60,0.64)"
    D_RAISED = "rgba(255,255,255,0.12)"
    D_BORDER = "rgba(255,255,255,0.28)"
    D_TEXT = "#f4f8fc"
    D_MUTED = "#b3c3d4"
    D_FAINT = "#7e93a8"


# 主色固定为 Apple 系统蓝；旧配置里的其它颜色读到时统一迁移。
ACCENT_PRESETS_QT = {
    "系统蓝": ("#0a84ff", "#0060df", "rgba(10,132,255,0.18)", "rgba(10,132,255,0.32)"),
}


def apply_accent(hex_color: str) -> str:
    """把主色固定为 Apple 系统蓝，忽略旧配置颜色。返回生效色。"""
    color = str(hex_color or "").strip().lower()
    for accent, dark, soft, soft_dark in ACCENT_PRESETS_QT.values():
        if color == accent:
            T.ACCENT, T.ACCENT_DARK = accent, dark
            T.ACCENT_SOFT, T.ACCENT_SOFT_DARK = soft, soft_dark
            return accent
    accent, dark, soft, soft_dark = ACCENT_PRESETS_QT["系统蓝"]
    T.ACCENT, T.ACCENT_DARK = accent, dark
    T.ACCENT_SOFT, T.ACCENT_SOFT_DARK = soft, soft_dark
    return accent


_QSS_CACHE: dict = {}


def _qss(dark: bool = False) -> str:
    # 主题切换时直接复用预生成的样式表字符串，避免每次重拼
    if dark not in _QSS_CACHE:
        _QSS_CACHE[dark] = _qss_build(dark)
    return _QSS_CACHE[dark]


def _qss_build(dark: bool = False) -> str:
    sidebar = T.D_SIDEBAR if dark else T.SIDEBAR
    card = T.D_CARD if dark else T.CARD
    raised = T.D_RAISED if dark else T.RAISED
    border = T.D_BORDER if dark else T.BORDER
    text = T.D_TEXT if dark else T.TEXT
    muted = T.D_MUTED if dark else T.MUTED
    faint = T.D_FAINT if dark else T.FAINT
    soft = T.ACCENT_SOFT_DARK if dark else T.ACCENT_SOFT
    btn_bg = "rgba(255,255,255,0.16)" if dark else "rgba(255,255,255,0.68)"
    btn_hover = "rgba(255,255,255,0.26)" if dark else "rgba(255,255,255,0.86)"
    input_bg = "rgba(16,26,38,0.55)" if dark else "rgba(255,255,255,0.74)"
    return f"""
    QWidget {{ color: {text}; font-size: 13px; background: transparent; }}
    QMainWindow {{ background: transparent; }}
    #Root, #PageContainer, #TitleBar {{ background: transparent; }}
    #Sidebar, #LaunchPanel {{ background: transparent; border: none; }}
    QLabel#PageTitle {{ font-size: 22px; font-weight: 700; color: {text}; }}
    QLabel#PageSub {{ font-size: 12px; color: {muted}; }}
    QLabel#ContextLabel {{ font-size: 13px; color: {muted}; }}
    QLabel#CardTitle {{ font-size: 15px; font-weight: 700; color: {text}; }}
    QLabel#SectionLabel {{ font-size: 13px; font-weight: 600; color: {muted}; }}
    QLabel#Muted {{ color: {muted}; font-size: 12px; }}
    QLabel#FieldLabel {{ color: {muted}; font-size: 12px; }}
    QLabel#StatNum {{ font-size: 15px; font-weight: 600; color: {text}; }}
    QLabel#StatLab {{ font-size: 12px; color: {muted}; }}
    QFrame#Card {{ background: transparent; border: none; }}
    QFrame#Hairline {{ background: {border}; border: none; max-height: 1px; }}
    QPushButton {{ background: {btn_bg}; color: {text};
                   border: 1px solid {border}; border-radius: 16px;
                   padding: 7px 16px; font-size: 13px; }}
    QPushButton:hover {{ background: {btn_hover}; }}
    QPushButton:pressed {{ background: {soft}; }}
    QPushButton:focus {{ border-color: {T.ACCENT}; }}
    QPushButton:disabled {{ color: {faint}; }}
    QPushButton#Primary {{ background: rgba(10,132,255,0.82); color: #ffffff;
                           border: 1px solid rgba(255,255,255,0.55);
                           font-weight: 600; padding: 8px 22px; }}
    QPushButton#Primary:hover {{ background: rgba(10,132,255,0.95);
                                 color: #ffffff; }}
    QPushButton#Primary:pressed {{ background: {T.ACCENT_DARK}; }}
    QPushButton#Primary:disabled {{ background: {raised}; color: {faint};
                                    border-color: {border}; }}
    QPushButton#Danger {{ color: {T.DANGER}; }}
    QPushButton#Danger:hover {{ background: rgba(255,69,58,0.14);
                                border-color: {T.DANGER}; }}
    QPushButton#Ghost, QPushButton#Link {{ background: transparent;
        border: none; color: {T.ACCENT}; padding: 4px 6px; text-align: left; }}
    QPushButton#Ghost:hover, QPushButton#Link:hover {{
        background: transparent; text-decoration: underline; }}
    QLineEdit, QComboBox, QSpinBox {{
        background: {input_bg}; color: {text};
        border: 1px solid {border}; border-radius: 14px;
        padding: 7px 12px; font-size: 13px;
        selection-background-color: {soft}; }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
        border: 1px solid {T.ACCENT}; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QSpinBox::up-button, QSpinBox::down-button {{
        width: 20px; border: none; background: transparent; }}
    QComboBox QAbstractItemView {{ background: {card};
        color: {text}; border: 1px solid {border}; border-radius: 14px;
        padding: 4px; selection-background-color: {soft};
        selection-color: {text}; outline: none; }}
    QCheckBox {{ spacing: 8px; color: {text}; }}
    QCheckBox::indicator {{ width: 20px; height: 20px; border-radius: 10px;
        border: 1px solid {border}; background: {btn_bg}; }}
    QCheckBox::indicator:checked {{ background: {T.ACCENT};
        border-color: rgba(255,255,255,0.6); }}
    QListWidget {{ background: transparent; border: none; outline: none; }}
    QListWidget::item {{ padding: 8px 10px; border: none;
        color: {text}; border-radius: 14px; }}
    QListWidget::item:hover {{ background: {raised}; }}
    QListWidget::item:selected {{ background: {soft}; color: {text}; }}
    QPlainTextEdit {{ background: {input_bg}; color: {text};
        border: 1px solid {border}; border-radius: 14px; padding: 8px 12px;
        font-family: "Cascadia Code", "Consolas", "DejaVu Sans Mono", monospace;
        font-size: 12px; }}
    QPlainTextEdit#LogView {{ background: rgba(10,16,24,0.72);
                              color: #e8f0f8; border: none; }}
    QProgressBar {{ background: {raised}; border: 1px solid {border};
                    border-radius: 8px; height: 10px; text-align: center;
                    color: transparent; }}
    QProgressBar::chunk {{ border-radius: 7px; background: {T.ACCENT}; }}
    QSlider::groove:horizontal {{ height: 6px; background: {raised};
        border-radius: 3px; }}
    QSlider::sub-page:horizontal {{ height: 6px; background: {T.ACCENT};
        border-radius: 3px; }}
    QSlider::handle:horizontal {{ width: 22px; height: 22px; margin: -8px 0;
        border-radius: 11px; background: rgba(255,255,255,0.92);
        border: 1px solid {border}; }}
    QScrollArea {{ border: none; background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {faint}; border-radius: 5px;
                                   min-height: 36px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0; }}
    QToolTip {{ background: {card}; color: {text};
                border: 1px solid {border};
                border-radius: 10px; padding: 4px 8px; font-size: 12px; }}
    """


def _font(size: int = 13, bold: bool = False, serif: bool = False,
          tracking: float = 0) -> "QFont":
    f = QFont()
    if serif:
        f.setFamilies(["Georgia", "Noto Serif SC", "Songti SC",
                       "SimSun", "serif"])
    else:
        f.setFamilies(["Noto Sans SC", "Microsoft YaHei UI", "PingFang SC",
                       "Segoe UI", "sans-serif"])
    f.setPixelSize(size)
    f.setBold(bold)
    if tracking:
        f.setLetterSpacing(QFont.AbsoluteSpacing, tracking)
    return f


# ---------------------------------------------------------------- 自定义绘制
def _grass_pixmap(size: int = 32, night: bool = False) -> "QPixmap":
    """程序绘制的平面草方块（16x16 像素放大，nearest 质感）。"""
    img = QImage(16, 16, QImage.Format_ARGB32)
    rnd = random.Random(3)
    for y in range(16):
        for x in range(16):
            if y < 4 or (y < 6 and rnd.random() < .5):
                c = "#2c5430" if night else "#60a84a"
                if rnd.random() < .3:
                    c = "#224226" if night else "#4e8e3c"
            else:
                c = "#34281e" if night else "#7a5a3e"
                if rnd.random() < .3:
                    c = "#2a2018" if night else "#664a32"
            img.setPixelColor(x, y, QColor(c))
    return QPixmap.fromImage(img).scaled(
        size, size, Qt.IgnoreAspectRatio, Qt.FastTransformation)


# 方块纹理：16x16 像素程序绘制，nearest 放大（第二轮 unslop 的材质来源）
_BLOCK_PALETTES = {
    "dirt": ["#7a5a3e", "#6b4e34", "#86644a", "#5d4230"],
    "stone": ["#7d7d7d", "#737373", "#8a8a8a", "#696969"],
    "planks": ["#a0824f", "#97794a", "#ab8c5a", "#8c6f42"],
    "log": ["#6b5436", "#5d4830", "#78603e", "#524026"],
    "leaves": ["#3d6b2f", "#35602a", "#477a38", "#2c5224"],
    "sand": ["#dcd29e", "#d3c892", "#e6dcab", "#c9bc85"],
    "obsidian": ["#1a1426", "#150f20", "#211a30", "#0f0a18"],
    "bedrock": ["#565656", "#3a3a3a", "#6e6e6e", "#2b2b2b"],
    "iron_block": ["#d8d8d8", "#c9c9c9", "#e6e6e6", "#bababa"],
}


def _noise_fill(img, palette, seed, x0=0, y0=0, x1=16, y1=16):
    rnd = random.Random(seed)
    for y in range(y0, y1):
        for x in range(x0, x1):
            img.setPixelColor(x, y, QColor(rnd.choice(palette)))


def _block_image(kind: str, night: bool = False) -> "QImage":
    img = QImage(16, 16, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    rnd = random.Random(hash(kind) & 0xFFFF)
    if kind == "grass":
        for y in range(16):
            for x in range(16):
                if y < 4 or (y < 6 and rnd.random() < .5):
                    c = rnd.choice(["#5fae47", "#549c3f", "#6cba52"])
                else:
                    c = rnd.choice(_BLOCK_PALETTES["dirt"])
                img.setPixelColor(x, y, QColor(c))
    elif kind == "crafting":
        _noise_fill(img, _BLOCK_PALETTES["planks"], 11)
        for i in range(16):  # 工作台格线
            for j in (0, 5, 10, 15):
                img.setPixelColor(i, j, QColor("#6e5732"))
                img.setPixelColor(j, i, QColor("#6e5732"))
        for x, y in [(3, 3), (8, 2), (12, 3), (7, 8), (3, 12), (12, 12)]:
            img.setPixelColor(x, y, QColor("#5d4830"))
    elif kind == "chest":
        _noise_fill(img, ["#9a7434", "#8c682e", "#a67f3e"], 12)
        for i in range(16):
            for j in (0, 15):
                img.setPixelColor(i, j, QColor("#5d451c"))
                img.setPixelColor(j, i, QColor("#5d451c"))
            img.setPixelColor(i, 5, QColor("#5d451c"))
        for y in range(4, 9):  # 锁扣
            for x in range(7, 9):
                img.setPixelColor(x, y, QColor("#c8c8c8"))
        img.setPixelColor(7, 6, QColor("#555555"))
    elif kind == "furnace":
        _noise_fill(img, _BLOCK_PALETTES["stone"], 13)
        for i in range(16):
            img.setPixelColor(i, 0, QColor("#555555"))
            img.setPixelColor(i, 15, QColor("#555555"))
        for y in range(8, 13):  # 炉口
            for x in range(3, 13):
                img.setPixelColor(x, y, QColor("#1c1c1c"))
        for x, y in [(5, 11), (7, 10), (9, 11), (6, 12), (10, 12)]:
            img.setPixelColor(x, y, QColor("#e08a2e"))
        for x, y in [(7, 11), (9, 12)]:
            img.setPixelColor(x, y, QColor("#f5c542"))
    elif kind == "ender_pearl":
        for y in range(16):
            for x in range(16):
                d = (x - 7.5) ** 2 + (y - 7.5) ** 2
                if d <= 34:
                    c = "#1d7a6e" if d > 18 else "#27a08e"
                    if x < 7 and y < 7 and d > 6:
                        c = "#3fd0ba"
                    img.setPixelColor(x, y, QColor(c))
        for x, y in [(5, 5), (6, 4), (4, 6)]:
            img.setPixelColor(x, y, QColor("#d8fff6"))
    elif kind in ("coal_ore", "iron_ore", "gold_ore", "diamond_ore",
                  "redstone_ore"):
        _noise_fill(img, _BLOCK_PALETTES["stone"], 14)
        gem = {"coal_ore": "#232323", "iron_ore": "#d8af93",
               "gold_ore": "#f5d13c", "diamond_ore": "#5fe8dd",
               "redstone_ore": "#e02b1d"}[kind]
        for cx, cy in [(3, 4), (11, 3), (7, 9), (13, 12), (4, 13)]:
            for dx, dy in [(0, 0), (1, 0), (0, 1), (1, 1), (2, 1)]:
                img.setPixelColor(cx + dx, cy + dy, QColor(gem))
    elif kind == "tnt":
        _noise_fill(img, ["#c93a26", "#b93220", "#d8452e"], 15)
        for y in range(6, 10):
            for x in range(16):
                img.setPixelColor(x, y, QColor("#e8e0d0"))
        for x in (3, 7, 11):
            for y in (7, 8):
                img.setPixelColor(x, y, QColor("#2b2b2b"))
    elif kind == "bookshelf":
        _noise_fill(img, _BLOCK_PALETTES["planks"], 16)
        book = ["#a03a2e", "#2e5aa0", "#3f7a3a", "#c8a03a", "#6a3a8c"]
        for row_y in (2, 10):
            x = 1
            while x < 14:
                w = rnd.choice([2, 2, 3])
                c = rnd.choice(book)
                for dx in range(w):
                    for dy in range(5):
                        img.setPixelColor(x + dx, row_y + dy, QColor(c))
                x += w + 1
        for i in range(16):
            img.setPixelColor(i, 8, QColor("#6e5732"))
    elif kind == "enchanting":
        _noise_fill(img, _BLOCK_PALETTES["obsidian"], 17)
        for x in range(2, 14):
            for y in range(2, 6):
                img.setPixelColor(x, y, QColor("#b03060"))
        for x in range(3, 13):
            img.setPixelColor(x, 6, QColor("#e8e0d0"))
        img.setPixelColor(7, 8, QColor("#5fe8dd"))
        img.setPixelColor(8, 8, QColor("#5fe8dd"))
    elif kind in _BLOCK_PALETTES:
        _noise_fill(img, _BLOCK_PALETTES[kind], hash(kind) & 0xFF)
        if kind == "planks":
            for y in (3, 7, 11, 15):
                for x in range(16):
                    img.setPixelColor(x, y, QColor("#6e5732"))
        if kind == "log":
            for x in (2, 6, 10, 14):
                for y in range(16):
                    img.setPixelColor(x, y, QColor("#4a3826"))
    else:
        _noise_fill(img, _BLOCK_PALETTES["stone"], 18)
    if night:  # 夜里压暗一档，不换色相
        for y in range(16):
            for x in range(16):
                c = img.pixelColor(x, y)
                if c.alpha():
                    img.setPixelColor(x, y, c.darker(128))
    return img


def _block_pixmap(kind: str, size: int = 32,
                  night: bool = False) -> "QPixmap":
    return QPixmap.fromImage(_block_image(kind, night)).scaled(
        size, size, Qt.IgnoreAspectRatio, Qt.FastTransformation)


# 主页黄色标语：随机一句玩家话（游戏主菜单的闪烁标语，只换句不闪）
SPLASHES = ["挖矿记得带火把!", "今晚下矿吗?", "钻石在脚下!",
            "别直着往下挖!", "苦力怕在身后!", "先睡一觉再出门!",
            "带够吃的再下矿!", "附魔台在等你!", "红石大炮就绪!",
            "末影珍珠别乱扔!", "种田也很快乐!", "下界合金在招手!"]


class SplashWidget(QWidget):
    """黄色斜置标语，带深色投影；随机一句，静态不闪。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = random.choice(SPLASHES)
        self._dark = False
        self.setFixedHeight(30)

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(6, 22)
        p.rotate(-7)
        font = _font(17, bold=True)
        p.setFont(font)
        p.setPen(QColor(63, 52, 8, 220))
        p.drawText(2, 2, self._text)
        p.setPen(QColor("#f5d13c" if self._dark else "#c9920a"))
        p.drawText(0, 0, self._text)
        p.end()


class BlockIcon(QWidget):
    """小号方块图标（区块标题/列表行用）。"""

    def __init__(self, kind: str, size: int = 18, parent=None):
        super().__init__(parent)
        self.kind = kind
        self._size = size
        self._dark = False
        self.setFixedSize(size, size)

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        p.drawPixmap(0, 0, _block_pixmap(self.kind, self._size,
                                         self._dark))
        p.end()


class LogoWidget(QWidget):
    """草方块 Logo：平面像素方块，不发光。"""

    def __init__(self, size: int = 28, parent=None):
        super().__init__(parent)
        self._size = size
        self._dark = False
        self.setFixedSize(size, size)

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        p.drawPixmap(0, 0, _grass_pixmap(self._size, self._dark))
        p.end()


class AvatarWidget(QWidget):
    """像素皮肤头像（程序绘制的简单 Steve 式面孔）。"""

    _ROWS = ["hhhhhhhh", "hhhhhhhh", "hssssssh", "ssssssss",
             "swbbwbbs", "ssssssss", "ssnnnnss", "ssmmmmss"]
    _PAL = {"h": "#3a2a1c", "s": "#c6986e", "w": "#f5f5f5",
            "b": "#544aa0", "n": "#ac805c", "m": "#96684e"}

    def __init__(self, size: int = 34, parent=None):
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)

    def paintEvent(self, _ev):  # noqa: N802
        img = QImage(8, 8, QImage.Format_RGB32)
        for y, row in enumerate(self._ROWS):
            for x, ch in enumerate(row):
                img.setPixelColor(x, y, QColor(self._PAL[ch]))
        p = QPainter(self)
        p.drawPixmap(0, 0, QPixmap.fromImage(img).scaled(
            self._size, self._size, Qt.IgnoreAspectRatio,
            Qt.FastTransformation))
        p.end()

class IconWidget(QWidget):
    """极简线条图标（1.8px 圆头描边），避免廉价 Unicode 符号感。"""

    def __init__(self, kind: str, color: str = "#666c75", size: int = 18,
                 parent=None):
        super().__init__(parent)
        self.kind = kind
        self.color = QColor(color)
        self.setFixedSize(size, size)

    def set_color(self, color: str) -> None:
        self.color = QColor(color)
        self.update()

    def pixmap(self) -> "QPixmap":
        pix = QPixmap(self.width(), self.height())
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        self._draw(p)
        p.end()
        return pix

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        self._draw(p)
        p.end()

    def _draw(self, p) -> None:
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
            for r in (10.5, 7.0, 3.5):
                p.drawArc(int((12 - r) * u), int((18.5 - r) * u),
                          int(2 * r * u), int(2 * r * u),
                          45 * 16, 90 * 16)
            p.setBrush(QBrush(self.color))
            p.drawEllipse(*pt(10.9, 17.4), 2.2 * u, 2.2 * u)
            p.setBrush(Qt.NoBrush)
        elif k == "gear":
            p.save()
            p.translate(12 * u, 12 * u)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(self.color))
            for ang in range(0, 360, 45):
                p.save()
                p.rotate(ang)
                p.drawRoundedRect(int(-1.6 * u), int(-9.6 * u),
                                  int(3.2 * u), int(4.4 * u),
                                  1.2 * u, 1.2 * u)
                p.restore()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(self.color, 2.4 * u))
            p.drawEllipse(int(-5.4 * u), int(-5.4 * u),
                          int(10.8 * u), int(10.8 * u))
            p.restore()
            p.setPen(pen)
        elif k == "grid":
            for gx in (4.5, 13.5):
                for gy in (4.5, 13.5):
                    p.drawRoundedRect(gx * u, gy * u, 6 * u, 6 * u,
                                      1.2 * u, 1.2 * u)
        elif k == "wrench":
            line(14.5, 5.5, 18.5, 9.5)
            path = QPainterPath()
            path.arcTo(11 * u, 3 * u, 9 * u, 9 * u, 40, 250)
            p.drawPath(path)
            line(12.5, 11.5, 5, 19)
            line(5, 19, 8.5, 19.5)
        elif k == "moon":
            path = QPainterPath()
            path.moveTo(*pt(19, 14.5))
            path.arcTo(4 * u, 3 * u, 16 * u, 16 * u, -55, 250)
            path.cubicTo(*pt(10, 16), *pt(12.5, 9), *pt(19, 4.5))
            p.drawPath(path)
        else:
            p.drawEllipse(*pt(5, 5), 14 * u, 14 * u)


def _pixel_scene(pw: int, ph: int, night: bool = False,
                 seed: int = 7) -> "QImage":
    """程序绘制的方块地层剖面（山峦/草地/湖/树），浅深两版共用。"""
    rnd = random.Random(seed)
    img = QImage(pw, ph, QImage.Format_RGB32)
    horizon = int(ph * 0.62)
    sky_top = (16, 20, 38) if night else (168, 205, 228)
    sky_bot = (44, 52, 84) if night else (226, 238, 240)
    for y in range(ph):
        if y < horizon:
            t = min(y / max(horizon, 1), 1)
            c = tuple(int(sky_top[i] + (sky_bot[i] - sky_top[i]) * t)
                      for i in range(3))
        else:
            c = (60, 46, 32) if night else (110, 82, 56)
        for x in range(pw):
            img.setPixelColor(x, y, QColor(*c))
    if night:
        for _ in range(pw * ph // 90):
            img.setPixelColor(rnd.randrange(pw),
                              rnd.randrange(int(ph * 0.45)),
                              QColor(220, 224, 235))
        mx, my, mr = int(pw * .78), int(ph * .14), max(3, pw // 26)
        for dy in range(-mr, mr + 1):
            for dx in range(-mr, mr + 1):
                if dx * dx + dy * dy <= mr * mr and \
                        0 <= mx + dx < pw and 0 <= my + dy < ph:
                    img.setPixelColor(mx + dx, my + dy,
                                      QColor(232, 230, 218))
    else:
        sx, sy, sr = int(pw * .8), int(ph * .16), max(3, pw // 30)
        for dy in range(-sr, sr + 1):
            for dx in range(-sr, sr + 1):
                if 0 <= sx + dx < pw and 0 <= sy + dy < ph:
                    img.setPixelColor(sx + dx, sy + dy,
                                      QColor(248, 220, 130))
        for cx, cy, cw in [(pw * .12, ph * .12, pw * .2),
                           (pw * .45, ph * .08, pw * .26),
                           (pw * .62, ph * .22, pw * .16)]:
            for dy in range(3):
                for dx in range(int(cw)):
                    if dy == 0 and (dx < 2 or dx > cw - 3):
                        continue
                    img.setPixelColor(int(cx) + dx, int(cy) + dy,
                                      QColor(246, 248, 249))
    for layer, (base, amp, col) in enumerate([
            (horizon - ph * .16, ph * .13,
             (52, 62, 92) if night else (140, 168, 178)),
            (horizon - ph * .05, ph * .10,
             (36, 48, 66) if night else (104, 142, 128))]):
        heights, h = [], base
        for _x in range(pw):
            h += rnd.uniform(-1.6, 1.6)
            h = max(base - amp, min(base + amp * .4, h))
            heights.append(h)
        for _ in range(2):
            heights = [(heights[max(0, i - 1)] + heights[i] * 2 +
                        heights[min(pw - 1, i + 1)]) / 4
                       for i in range(pw)]
        for x in range(pw):
            for y in range(int(heights[x]), horizon + 2):
                snow = (not night and layer == 0 and y < heights[x] + 2)
                img.setPixelColor(x, y, QColor(238, 242, 244) if snow
                                  else QColor(*col))
    ground, g = [], horizon
    for _x in range(pw):
        g += rnd.uniform(-.9, .9)
        g = max(horizon - ph * .06, min(horizon + ph * .1, g))
        ground.append(g)
    for _ in range(2):
        ground = [(ground[max(0, i - 1)] + ground[i] * 2 +
                   ground[min(pw - 1, i + 1)]) / 4 for i in range(pw)]
    grass = (44, 84, 48) if night else (96, 168, 74)
    grass_d = (34, 66, 38) if night else (78, 142, 60)
    dirt = (52, 40, 30) if night else (122, 90, 62)
    dirt_d = (42, 32, 24) if night else (102, 74, 50)
    stone = (58, 58, 62) if night else (128, 128, 130)
    for x in range(pw):
        gy = int(ground[x])
        for y in range(gy, ph):
            depth = y - gy
            if depth < 2:
                c = grass if rnd.random() < .75 else grass_d
            elif depth < ph * .16:
                c = dirt if rnd.random() < .8 else dirt_d
            elif y > ph - 4:  # 基岩
                c = rnd.choice([(58, 58, 58), (38, 38, 38),
                                (84, 84, 84), (30, 30, 30)])
            else:
                c = stone if rnd.random() < .85 else dirt_d
                r = rnd.random()  # 矿石颗粒：煤/铁常见，钻石稀有
                if r < .012:
                    c = (35, 35, 35)
                elif r < .02:
                    c = (216, 175, 147)
                elif r < .024:
                    c = (245, 209, 60)
                elif r < .026:
                    c = (95, 232, 221)
            img.setPixelColor(x, y, QColor(*c))
    pond_x0, pond_x1 = int(pw * .58), int(pw * .82)
    pond_y = int(max(ground[pond_x0:pond_x1])) + 1
    water = (38, 62, 96) if night else (92, 156, 196)
    water_l = (70, 98, 132) if night else (140, 196, 222)
    for x in range(pond_x0, pond_x1):
        for y in range(pond_y, min(ph, pond_y + 3)):
            img.setPixelColor(x, y, QColor(*(water_l if (x + y) % 7 == 0
                                             else water)))
    leaf = (30, 62, 36) if night else (62, 128, 56)
    leaf_l = (42, 82, 46) if night else (84, 156, 70)
    trunk = (44, 34, 24) if night else (96, 72, 48)
    for tx in [pw * .08, pw * .2, pw * .34, pw * .48, pw * .9]:
        tx = int(tx)
        ty = int(ground[tx])
        th = max(4, ph // 9)
        for y in range(ty - th, ty):
            img.setPixelColor(tx, y, QColor(*trunk))
        r = max(2, pw // 40)
        for dy in range(-r - 2, r):
            for dx in range(-r, r + 1):
                if abs(dx) == r and dy < -r:
                    continue
                x, y = tx + dx, ty - th + dy
                if 0 <= x < pw and 0 <= y < ph:
                    img.setPixelColor(x, y, QColor(
                        *(leaf_l if rnd.random() < .35 else leaf)))
    if not night:
        for _ in range(pw // 2):
            x = rnd.randrange(pw)
            y = int(ground[x]) - 1
            if 0 <= y < ph:
                img.setPixelColor(x, y, QColor(*rnd.choice(
                    [(232, 200, 90), (226, 130, 140), (240, 240, 235),
                     grass_d])))
    return img


def _paint_glass(p, rect, radius: float, dark: bool,
                 tint=None, alpha: int = 0) -> None:
    """Liquid Glass 模拟：柔影 + 半透明填充 + 顶部高光 +
    渐变内发光描边（上亮下淡）+ 底部 rim light。"""
    p.setRenderHint(QPainter.Antialiasing)
    # 柔影
    for i, a in enumerate((26, 16, 8)):
        shadow = rect.adjusted(-i, 3 - i, i, 5 + i)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(10, 24, 40, a))
        p.drawRoundedRect(shadow, radius + i, radius + i)
    # 半透明填充（tint 为强调色玻璃）
    if tint is not None:
        fill = QColor(tint)
        fill.setAlpha(alpha or 205)
    elif dark:
        fill = QColor(34, 48, 64, alpha or 158)
    else:
        fill = QColor(255, 255, 255, alpha or 182)
    p.setPen(Qt.NoPen)
    p.setBrush(fill)
    p.drawRoundedRect(rect, radius, radius)
    # 顶部高光带
    grad = QLinearGradient(rect.left(), rect.top(),
                           rect.left(), rect.bottom())
    grad.setColorAt(0.0, QColor(255, 255, 255, 92 if not dark else 54))
    grad.setColorAt(0.38, QColor(255, 255, 255, 14))
    grad.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setBrush(grad)
    p.drawRoundedRect(rect, radius, radius)
    # 内发光描边：上/左亮，下/右淡
    edge = QLinearGradient(rect.left(), rect.top(),
                           rect.right(), rect.bottom())
    edge.setColorAt(0.0, QColor(255, 255, 255, 215 if not dark else 150))
    edge.setColorAt(0.5, QColor(255, 255, 255, 70 if not dark else 52))
    edge.setColorAt(1.0, QColor(255, 255, 255, 110 if not dark else 78))
    p.setPen(QPen(QBrush(edge), 1.2))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(rect.adjusted(0.6, 0.6, -0.6, -0.6),
                      radius, radius)


class GlassFrame(QFrame):
    """玻璃面板/卡片：自绘 Liquid Glass 材质。"""

    def __init__(self, radius: float = 20, parent=None):
        super().__init__(parent)
        self._radius = radius
        self._dark = False
        self._cache_key = None
        self._cache_pix = None

    def set_dark(self, dark: bool) -> None:
        if dark != self._dark:
            self._dark = dark
            self._cache_key = None
            self.update()

    def paintEvent(self, _ev):  # noqa: N802
        # 玻璃材质预渲染成 pixmap 缓存：同尺寸同主题只画一次，
        # 滚动/动画重绘时直接贴图，避免每帧重算渐变与柔影
        key = (self.width(), self.height(), self._dark)
        if key != self._cache_key or self._cache_pix is None:
            pix = QPixmap(max(self.width(), 1), max(self.height(), 1))
            pix.fill(Qt.transparent)
            pp = QPainter(pix)
            _paint_glass(pp, pix.rect().adjusted(2, 2, -3, -4),
                         self._radius, self._dark)
            pp.end()
            self._cache_key, self._cache_pix = key, pix
        p = QPainter(self)
        p.drawPixmap(0, 0, self._cache_pix)
        p.end()


class RootWidget(QWidget):
    """窗口底：Minecraft 像素风景全幅背景（白天/夜晚），
    玻璃控件浮于其上、透出色彩。低清预渲染平滑放大近似模糊。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dark = False
        self._scenes = {}
        self._scaled = {}

    def set_dark(self, dark: bool) -> None:
        if dark != self._dark:
            self._dark = dark
            self.update()

    def prewarm(self) -> None:
        """空闲时预生成另一主题背景，切换时不再现算。"""
        for dark in (False, True):
            if dark not in self._scenes:
                self._scenes[dark] = _pixel_scene(
                    320, 200, night=dark, seed=7)

    def paintEvent(self, _ev):  # noqa: N802
        if self._dark not in self._scenes:
            self._scenes[self._dark] = _pixel_scene(
                320, 200, night=self._dark, seed=7)
        key = (self._dark, self.width(), self.height())
        pix = self._scaled.get(key)
        if pix is None:
            # 缩放结果缓存：重绘只贴图，不再每帧平滑缩放整幅背景
            pix = QPixmap.fromImage(self._scenes[self._dark]).scaled(
                max(self.width(), 1), max(self.height(), 1),
                Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            veil = QPainter(pix)
            # 柔光罩保证玻璃上文字可读（浅色加厚，避免背景抢戏）
            veil.fillRect(pix.rect(), QColor(255, 255, 255, 108)
                          if not self._dark else QColor(6, 12, 20, 108))
            veil.end()
            self._scaled = {key: pix}
        p = QPainter(self)
        p.drawPixmap(0, 0, pix)
        p.end()


class PixelSceneWidget(QWidget):
    """主页唯一的色彩时刻：带框地层剖面，浅色白天 / 深色夜晚。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dark = False
        self._scenes = {}
        self.setMinimumHeight(200)

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def paintEvent(self, _ev):  # noqa: N802
        if self._dark not in self._scenes:
            self._scenes[self._dark] = _pixel_scene(
                152, 100, night=self._dark, seed=7)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        outer = self.rect().adjusted(0, 0, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(outer, 16, 16)
        p.save()
        p.setClipPath(path)
        p.drawImage(outer, self._scenes[self._dark])
        p.restore()
        p.setPen(QPen(QColor(T.D_BORDER if self._dark else T.BORDER), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.end()


class LaunchButton(QPushButton):
    """启动按钮： tinted Liquid Glass 胶囊（系统蓝玻璃+高光）。"""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(52)
        self.setMinimumWidth(240)
        self._dark = False
        self._hover_t = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_hover_value)
        self.setStyleSheet("QPushButton{background:transparent;border:none;}")

    def _on_hover_value(self, value) -> None:
        self._hover_t = float(value)
        self.update()

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def enterEvent(self, ev):  # noqa: N802
        self._anim.stop()
        self._anim.setStartValue(self._hover_t)
        self._anim.setEndValue(1.0)
        self._anim.start()
        super().enterEvent(ev)

    def leaveEvent(self, ev):  # noqa: N802
        self._anim.stop()
        self._anim.setStartValue(self._hover_t)
        self._anim.setEndValue(0.0)
        self._anim.start()
        super().leaveEvent(ev)

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        rect = self.rect().adjusted(2, 2, -3, -4)
        radius = rect.height() / 2
        if not self.isEnabled():
            _paint_glass(p, rect, radius, self._dark)
            fg = QColor(T.D_FAINT if self._dark else T.FAINT)
        else:
            tint = QColor(T.ACCENT).lighter(
                100 + int(16 * self._hover_t))
            if self.isDown():
                tint = tint.darker(108)
            _paint_glass(p, rect, radius, self._dark, tint=tint,
                         alpha=215)
            fg = QColor("#ffffff")
        if self.hasFocus():
            p.setPen(QPen(QColor(255, 255, 255, 220), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1),
                              radius, radius)
        p.setPen(fg)
        p.setFont(_font(16, bold=True))
        p.drawText(rect, Qt.AlignCenter, self.text())
        p.end()


class NavButton(QWidget):
    """Liquid Glass 顶栏导航项：选中为系统蓝玻璃胶囊。"""
    clicked = Signal(str)

    def __init__(self, key: str, icon: str, text: str, parent=None,
                 index: int = 1):
        super().__init__(parent)
        self.key = key
        self._icon = icon
        self._text = text
        self._dark = False
        self._selected = False
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(38)
        self.setMinimumWidth(100)
        self.label = QLabel(text)
        self.label.hide()
        self.sub = QLabel("")
        self.sub.hide()

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def set_selected(self, on: bool) -> None:
        self._selected = on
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
        rect = self.rect().adjusted(2, 2, -3, -3)
        if self._selected:
            _paint_glass(p, rect, 17, self._dark,
                         tint=QColor(T.ACCENT), alpha=205)
            fg = QColor("#ffffff")
        else:
            if self._hover:
                _paint_glass(p, rect, 17, self._dark, alpha=88)
            fg = QColor(T.D_TEXT if self._dark else T.TEXT)
        cache = getattr(self, "_icon_cache", None)
        if cache is None:
            cache = self._icon_cache = {}
        pix = cache.get(fg.name())
        if pix is None:
            pix = cache[fg.name()] = IconWidget(
                self._icon, fg.name(), 18).pixmap()
        p.drawPixmap(20, (self.height() - 18) // 2, pix)
        p.setPen(fg)
        p.setFont(_font(14, bold=self._selected))
        p.drawText(44, 0, self.width() - 44, self.height(),
                   Qt.AlignVCenter | Qt.AlignLeft, self._text)
        p.end()


class SideItem(QWidget):
    """玻璃侧栏分类行：选中为浅蓝玻璃胶囊。"""
    clicked = Signal(str)

    def __init__(self, key: str, icon: str, text: str, parent=None):
        super().__init__(parent)
        self.key = key
        self._icon = icon
        self._text = text
        self._dark = False
        self._selected = False
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(44)

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def set_selected(self, on: bool) -> None:
        self._selected = on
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
        rect = self.rect().adjusted(10, 3, -11, -4)
        if self._selected:
            _paint_glass(p, rect, 18, self._dark,
                         tint=QColor(T.ACCENT), alpha=150)
            fg = "#ffffff"
        else:
            if self._hover:
                _paint_glass(p, rect, 18, self._dark, alpha=80)
            fg = T.D_TEXT if self._dark else T.TEXT
        p.drawPixmap(24, (self.height() - 20) // 2,
                     IconWidget(self._icon, fg, 20).pixmap())
        p.setPen(QColor(fg))
        p.setFont(_font(14, bold=self._selected))
        p.drawText(56, 0, self.width() - 56, self.height(),
                   Qt.AlignVCenter | Qt.AlignLeft, self._text)
        p.end()


# ---------------------------------------------------------------- 基础控件
def _label(text: str, style: str = "", size: int = 13, bold: bool = False,
           color: str = "", serif: bool = False,
           tracking: float = 0) -> "QLabel":
    lab = QLabel(text)
    if style:
        lab.setObjectName(style)
    lab.setFont(_font(size, bold, serif=serif, tracking=tracking))
    css = f"font-size:{size}px;background:transparent;"
    if bold:
        css += "font-weight:600;"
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


def _card(title: str = "", subtitle: str = "",
          index: str = "") -> tuple:
    """返回 (section, content_layout)：透明区块 + 顶部发丝线。"""
    card = GlassFrame(20)
    card.setObjectName("Card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(20, 16, 20, 16)
    lay.setSpacing(10)
    if title:
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(_label(title, "CardTitle", 14, True))
        head.addStretch(1)
        lay.addLayout(head)
    if subtitle:
        lay.addWidget(_label(subtitle, "Muted", 12))
    return card, lay

def _field(label_text: str, widget) -> "QVBoxLayout":
    lay = QVBoxLayout()
    lay.setSpacing(4)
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


class Worker(QObject):
    """后台任务：fn(log, progress) 在 daemon 线程跑，结果回主线程。

    不用 QThread：版本列表等联网任务可能跑十几秒，用户这期间
    关窗口时 QThread 会因「Destroyed while thread is still
    running」直接 abort。daemon 线程随进程退出，不崩溃；
    信号仍由 Qt 队列投递回主线程。request_cancel 置取消标记，
    长任务（下载）通过 cancel_event/engine 协作取消。
    """
    done = Signal(object)
    failed = Signal(str)
    log_msg = Signal(str)
    progress = Signal(int, int, str)
    finished = Signal()

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn
        self.cancel_event = threading.Event()
        self._thread = None

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def request_cancel(self) -> None:
        self.cancel_event.set()

    def disconnect(self) -> None:  # noqa: A003 - 断开全部信号
        for sig in (self.done, self.failed, self.log_msg,
                    self.progress, self.finished):
            try:
                sig.disconnect()
            except Exception:
                pass

    def isRunning(self) -> bool:  # noqa: N802 - 兼容 QThread 式调用
        return bool(self._thread and self._thread.is_alive())

    def wait(self, timeout_ms: int = 0) -> bool:
        if self._thread is None:
            return True
        self._thread.join(timeout_ms / 1000 if timeout_ms else None)
        return not self._thread.is_alive()

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._run, name="aetheris-worker", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            result = self._fn(self.log_msg.emit,
                              lambda d, t, m="": self.progress.emit(d, t, m))
            self.done.emit(result)
        except Exception as exc:  # GUI 统一兜底
            self.failed.emit(str(exc) or exc.__class__.__name__)
        finally:
            self.finished.emit()


class Segmented(QWidget):
    """分段选择：PCL2 式胶囊，选中蓝底白字。"""
    changed = Signal(str)

    def __init__(self, items: list, parent=None):
        super().__init__(parent)
        self._dark = False
        self._buttons = {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        for key, text in items:
            b = QPushButton(text)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.select(k))
            self._buttons[key] = b
            lay.addWidget(b)
        lay.addStretch(1)
        self._current = ""
        if items:
            self.select(items[0][0], emit=False)

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        if self._current:
            self.select(self._current, emit=False)

    def select(self, key: str, emit: bool = True) -> None:
        self._current = key
        text = T.D_TEXT if self._dark else T.TEXT
        muted = T.D_MUTED if self._dark else T.MUTED
        for k, b in self._buttons.items():
            if k == key:
                b.setFont(_font(13, bold=True))
                b.setStyleSheet(
                    f"background:{T.ACCENT};color:#ffffff;border:none;"
                    "border-radius:13px;padding:5px 16px;")
            else:
                b.setFont(_font(13))
                b.setStyleSheet(
                    f"background:transparent;color:{muted};border:none;"
                    "border-radius:13px;padding:5px 16px;")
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

    def __init__(self, title: str, parent=None, detail_height: int = 76):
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
        self.list.setTextElideMode(Qt.ElideNone)
        self.list.setWordWrap(True)
        self.list.setMinimumHeight(96)
        self.list.setMaximumHeight(176)
        lay.addWidget(self.list, 1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(detail_height)
        self.detail.setPlaceholderText("详情")
        self.detail.hide()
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

    def selected(self, hint: bool = True):
        row = self.list.currentRow()
        if 0 <= row < len(self._items):
            return self._items[row]
        if hint:
            self.show_text("请先选中一项。")
        return None

    def show_text(self, text: str) -> None:
        self.detail.setPlainText(str(text))
        self.detail.setVisible(bool(str(text).strip()))


class ChatRowDelegate(QStyledItemDelegate):
    """PCL2 列表行：方块图标 + 标题 + 灰副标题，选中浅蓝底。"""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._win = window

    def paint(self, painter, option, index):
        dark = getattr(self._win, "_dark", False)
        selected = bool(option.state & QStyle.State_Selected)
        rect = option.rect.adjusted(0, 1, 0, -1)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        if selected:
            _paint_glass(painter, rect, 16, dark,
                         tint=QColor(T.ACCENT), alpha=88)
        icon = index.data(Qt.DecorationRole)
        if icon is not None and not icon.isNull():
            painter.drawPixmap(rect.left() + 10, rect.top() + 8,
                               icon.pixmap(40, 40))
        text = str(index.data(Qt.DisplayRole) or "")
        title, _, sub = text.partition("\n")
        fg = "#ffffff" if selected else (T.D_TEXT if dark else T.TEXT)
        muted = T.D_MUTED if dark else T.MUTED
        x = rect.left() + 62
        painter.setPen(QColor(fg))
        painter.setFont(_font(14))
        painter.drawText(x, rect.top() + 24, title)
        if sub:
            painter.setPen(QColor(muted))
            painter.setFont(_font(12))
            painter.drawText(x, rect.top() + 44, sub)
        painter.restore()

    def sizeHint(self, option, index):  # noqa: N802
        return QSize(0, 56)


# ---------------------------------------------------------------- 主窗口
# 一级导航照 PCL2：启动 / 下载 / 联机 / 设置 / 更多，17 页功能全保留
SECTIONS = [
    ("launch", "play", "启动", [("home", "主页"), ("launch", "启动设置")]),
    ("content", "download", "下载",
     [("download", "游戏下载"), ("modpack", "整合包"),
      ("mods", "Mod / 资源包"), ("datapacks", "数据包")]),
    ("online", "wifi", "联机", [("lan", "局域网联机"), ("servers", "服务器")]),
    ("settings", "gear", "设置",
     [("account", "账户"), ("options", "游戏设置"),
      ("performance", "性能 / 进程"), ("logs", "日志 / 清理"),
      ("crash", "崩溃分析"), ("update", "更新 / 快捷方式")]),
    ("instances", "grid", "更多",
     [("instances", "实例"), ("worlds", "存档 / 世界"),
      ("screenshots", "截图")]),
]
# 左侧分类栏分组（照 PCL2 下载页：灰色组名 + 图标行）
SECTION_GROUPS = {
    "content": [("Minecraft", ["download", "modpack"]),
                ("社区资源", ["mods", "datapacks"])],
    "online": [("联机", ["lan", "servers"])],
    "settings": [("设置", ["account", "options", "performance"]),
                 ("工具", ["logs", "crash", "update"])],
    "instances": [("我的游戏", ["instances", "worlds", "screenshots"])],
}
PAGE_ICONS = {
    "download": "cube", "modpack": "box", "mods": "puzzle",
    "datapacks": "layers", "lan": "wifi", "servers": "server",
    "account": "user", "options": "sliders", "performance": "gauge",
    "logs": "list", "crash": "alert", "update": "refresh",
    "instances": "box", "worlds": "world", "screenshots": "image",
}
class MemorySlider(QSlider):
    """内存滑杆：点轨道不跳到点击处，只步进一档，防误触。"""

    def mousePressEvent(self, ev):  # noqa: N802
        if ev.button() == Qt.LeftButton and self.width() > 0:
            ratio = (self.value() - self.minimum()) / max(
                self.maximum() - self.minimum(), 1)
            handle_x = ratio * self.width()
            x = ev.position().x()
            if abs(x - handle_x) > 16:
                step = 256 if x > handle_x else -256
                self.setValue(self.value() + step)
                ev.accept()
                return
        super().mousePressEvent(ev)


PAGE_TITLES = {
    "home": ("主页", "选好版本，点启动游戏进游戏"),
    "launch": ("启动设置", "版本、加载器、内存与账号"),
    "modpack": ("整合包", "一键安装 Modrinth / CurseForge 整合包"),
    "mods": ("Mod / 资源包", "装 Mod、换资源包和光影，也能在线下"),
    "datapacks": ("数据包", "按存档管理数据包"),
    "download": ("游戏下载", "下载源、并发与文件修复"),
    "instances": ("实例", "多实例切换、导入导出与版本隔离"),
    "worlds": ("存档 / 世界", "世界信息、玩家统计与备份恢复"),
    "screenshots": ("截图", "浏览与管理游戏截图"),
    "lan": ("局域网联机", "发现局域网世界，一键加入"),
    "servers": ("服务器", "常去的服务器，延迟一眼看清"),
    "account": ("账户", "Microsoft 正版与外置登录、皮肤披风"),
    "options": ("游戏设置", "编辑 options.txt 常用设置"),
    "logs": ("日志 / 清理", "查看日志、导出与垃圾清理"),
    "performance": ("性能 / 进程", "JVM 预设、内存推荐与进程管理"),
    "crash": ("崩溃分析", "游戏崩了别慌，先看这里怎么说"),
    "update": ("更新 / 快捷方式", "检查更新、桌面快捷方式与语言"),
}


class MainWindow(QMainWindow):
    def __init__(self, cfg: LauncherConfig | None = None):
        super().__init__()
        self.cfg = cfg or LauncherConfig.load()
        self.profile = None
        self.manifest = None
        self._workers = []
        self._closing = False
        self._launch_worker = None
        self._launch_engine = None
        self._java_info = None
        self._java_checked = False
        self._versions_loading = False
        self._section_containers = {}
        self._section_sidebars = {}
        self._stale_pages = set()
        self._sidebar_dark = {}
        self._theme_mode = str(getattr(self.cfg, "theme_mode", "system")
                               or "system").lower()
        if self._theme_mode not in ("system", "light", "dark"):
            self._theme_mode = "system"
        self._dark = self._resolve_dark()
        self.cfg.theme_accent = apply_accent(
            getattr(self.cfg, "theme_accent", ""))
        self.setWindowTitle("Aetheris 启动器")
        self.resize(1280, 800)
        self.setMinimumSize(1040, 660)
        # PCL2 式无边框窗口：蓝色标题栏自带导航与窗口按钮
        self.setWindowFlags(Qt.FramelessWindowHint)

        root = RootWidget()
        root.setObjectName("Root")
        self.root_widget = root
        self.setCentralWidget(root)
        shell = QVBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        shell.addWidget(self._build_titlebar())
        self.stack = QStackedWidget()
        shell.addWidget(self.stack, 1)

        self.pages = {}
        self._side_items = {}
        self._segmented = {}
        self._sub_index = {}
        self._inner_stacks = {}
        self._headings = {}
        self._build_pages()
        self._apply_theme()
        self.show_section("launch", "home")
        # 跟随系统：系统深浅变化时实时切换
        try:
            hints = QApplication.instance().styleHints()
            hints.colorSchemeChanged.connect(self._on_system_scheme)
        except Exception:
            pass
        self._refresh_versions_async()
        self._detect_java_async()
        # 空闲时预生成另一主题的背景与样式表，切换不再现算
        QTimer.singleShot(600, self._prewarm_theme)

    def closeEvent(self, ev):  # noqa: N802
        # 关窗不等待联网/下载线程：置取消标记、断开信号后直接关。
        # 后台是 daemon 线程，随进程退出，不会 QThread 式 abort。
        self._closing = True
        engine = getattr(self, "_launch_engine", None)
        if engine is not None:
            try:
                engine.cancel()
            except Exception:
                pass
        for worker in list(getattr(self, "_workers", [])):
            worker.request_cancel()
            for sig in (worker.done, worker.failed, worker.log_msg,
                        worker.progress, worker.finished):
                try:
                    sig.disconnect()
                except Exception:
                    pass
        super().closeEvent(ev)

    def _prewarm_theme(self) -> None:
        if getattr(self, "_closing", False):
            return
        try:
            self.root_widget.prewarm()
            _qss(False)
            _qss(True)
        except Exception:
            pass

    def _resolve_dark(self) -> bool:
        if self._theme_mode == "dark":
            return True
        if self._theme_mode == "light":
            return False
        try:
            scheme = QApplication.instance().styleHints().colorScheme()
            return str(scheme).lower().endswith("dark")
        except Exception:
            return False

    def _on_system_scheme(self, *_args) -> None:
        if self._theme_mode == "system":
            dark = self._resolve_dark()
            if dark != self._dark:
                self._dark = dark
                self._apply_theme(animated=True)

    # ---------------- 外壳 ----------------
    def _build_titlebar(self) -> QWidget:
        """Liquid Glass 浮动胶囊顶栏：玻璃条浮于风景背景之上。"""
        wrap = QWidget()
        self.titlebar_wrap = wrap
        wlay = QVBoxLayout(wrap)
        wlay.setContentsMargins(16, 14, 16, 4)
        wlay.setSpacing(0)
        bar = GlassFrame(27)
        bar.setObjectName("TitleBar")
        bar.setFixedHeight(56)
        self.titlebar = bar
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(18, 0, 12, 0)
        lay.setSpacing(6)
        self.logo_widget = LogoWidget(28)
        lay.addWidget(self.logo_widget)
        self.title_name = _label("Aetheris", "", 17, True)
        self.title_name.setWordWrap(False)
        lay.addWidget(self.title_name)
        lay.addStretch(1)
        self._nav = {}
        for i, (key, icon, text, _subs) in enumerate(SECTIONS, 1):
            btn = NavButton(key, icon, text, index=i)
            btn.clicked.connect(lambda k: self.show_section(k))
            self._nav[key] = btn
            lay.addWidget(btn)
        lay.addStretch(1)
        self.theme_btn = _btn("深色", "Link", self._toggle_theme)
        lay.addWidget(self.theme_btn)
        self._win_btns = []
        for glyph, tip, fn in [
                ("—", "最小化", self.showMinimized),
                ("▢", "最大化 / 还原", self._toggle_maximize),
                ("✕", "关闭", self.close)]:
            b = QPushButton(glyph)
            b.setToolTip(tip)
            b.setFixedSize(38, 38)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            self._win_btns.append(b)
            lay.addWidget(b)
        wlay.addWidget(bar)
        # 兼容旧引用
        self.eyebrow = _label("", "ContextLabel", 13)
        self.eyebrow.hide()
        self.page_title = self.eyebrow
        self.page_sub = _label("", "Muted", 12)
        self.page_sub.hide()
        self.login_pill = _label(f"v{__version__} · 未登录", "Muted", 12)
        self.login_pill.hide()
        return wrap

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def mousePressEvent(self, ev):  # noqa: N802
        # 标题栏拖动移动；窗口边缘拖动缩放（无边框窗口）
        if ev.button() == Qt.LeftButton and not self.isMaximized():
            pos = ev.position().toPoint()
            edge = 6
            edges = Qt.Edges()
            if pos.x() <= edge:
                edges |= Qt.LeftEdge
            if pos.x() >= self.width() - edge:
                edges |= Qt.RightEdge
            if pos.y() <= edge:
                edges |= Qt.TopEdge
            if pos.y() >= self.height() - edge:
                edges |= Qt.BottomEdge
            handle = self.windowHandle()
            if handle is not None:
                if edges:
                    handle.startSystemResize(edges)
                    ev.accept()
                    return
                if pos.y() < 74:
                    handle.startSystemMove()
                    ev.accept()
                    return
        super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev):  # noqa: N802
        if ev.position().toPoint().y() < 74:
            self._toggle_maximize()
            ev.accept()
            return
        super().mouseDoubleClickEvent(ev)

    def _apply_theme(self, animated: bool = False) -> None:
        """主题切换只重排当前可见区（顶栏+当前分区），其余分区
        标记过期、首次打开时再套新主题。此前全窗 setStyleSheet
        会重排 17 页全部控件，实测卡顿 300-750ms。切换不叠加
        淡入动画（动画期间每帧全量重绘玻璃，观感拖泥带水）。"""
        self.root_widget.set_dark(self._dark)
        wrap = getattr(self, "titlebar_wrap", None)
        if wrap is not None:
            wrap.setStyleSheet(_qss(self._dark))
            for cls in (GlassFrame,):
                for widget in wrap.findChildren(cls):
                    widget.set_dark(self._dark)
        for btn in self._nav.values():
            btn.set_dark(self._dark)
        if hasattr(self, "logo_widget"):
            self.logo_widget.set_dark(self._dark)
        if hasattr(self, "theme_btn"):
            self.theme_btn.setText("浅色" if self._dark else "深色")
            fg = T.D_TEXT if self._dark else T.TEXT
            self.theme_btn.setStyleSheet(
                "background:transparent;border:none;"
                f"color:{fg};padding:6px 8px;font-size:13px;")
            for b in getattr(self, "_win_btns", []):
                b.setStyleSheet(
                    "background:transparent;border:none;"
                    f"color:{fg};font-size:14px;border-radius:19px;")
            if hasattr(self, "title_name"):
                self.title_name.setStyleSheet(
                    f"font-size:17px;font-weight:700;color:{fg};"
                    "background:transparent;")
        current = getattr(self, "_current_page", "")
        for key in list(self.pages):
            if key == current:
                self._stale_pages.discard(key)
                self._theme_page(key)
            else:
                self._stale_pages.add(key)
        self._theme_sidebar(getattr(self, "_section", ""))
        self.update()

    def _page_widget(self, key: str):
        sec_idx = self._sub_index.get(key)
        if not sec_idx:
            return None
        section, idx = sec_idx
        inner = self._inner_stacks.get(section)
        return inner.widget(idx) if inner is not None else None

    def _theme_page(self, key: str) -> None:
        widget = self._page_widget(key)
        if widget is None:
            return
        widget.setStyleSheet(_qss(self._dark))
        for cls in (PixelSceneWidget, LaunchButton, BlockIcon,
                    SplashWidget, GlassFrame, Segmented):
            for child in widget.findChildren(cls):
                child.set_dark(self._dark)
        if hasattr(self, "theme_segmented") and \
                self.theme_segmented in widget.findChildren(Segmented):
            self.theme_segmented.select(self._theme_mode, emit=False)

    def _theme_sidebar(self, section: str) -> None:
        side = self._section_sidebars.get(section)
        if side is None or self._sidebar_dark.get(section) == self._dark:
            return
        self._sidebar_dark[section] = self._dark
        side.setStyleSheet(_qss(self._dark))
        for cls in (GlassFrame, SideItem):
            if isinstance(side, cls):
                side.set_dark(self._dark)
            for child in side.findChildren(cls):
                child.set_dark(self._dark)

    def _ensure_page_theme(self, key: str) -> None:
        section = self._sub_index.get(key, ("", 0))[0]
        self._theme_sidebar(section)
        if key in self._stale_pages:
            self._stale_pages.discard(key)
            self._theme_page(key)

    def _set_theme_mode(self, mode: str) -> None:
        mode = str(mode or "system").lower()
        if mode not in ("system", "light", "dark"):
            mode = "system"
        self._theme_mode = mode
        self.cfg.theme_mode = mode
        dark = self._resolve_dark()
        changed = dark != self._dark
        self._dark = dark
        self._apply_theme(animated=changed)
        try:
            self.cfg.save()
        except OSError:
            pass
        if hasattr(self, "update_status"):
            names = {"system": "跟随系统", "light": "浅色",
                     "dark": "深色"}
            self.update_status.setText(f"外观已保存：{names[mode]}")

    def _set_accent(self, hex_color: str) -> None:
        self.cfg.theme_accent = apply_accent(hex_color)
        self._apply_theme()
        try:
            self.cfg.save()
        except OSError:
            pass
        if hasattr(self, "update_status"):
            self.update_status.setText("点缀色已保存")

    def _toggle_theme(self) -> None:
        self._set_theme_mode("light" if self._dark else "dark")

    # ---------------- 页面容器 ----------------
    def _page_scroll(self, content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        wrap = QWidget()
        wrap.setObjectName("PageContainer")
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(16)
        lay.addWidget(content)
        lay.addStretch(1)
        scroll.setWidget(wrap)
        return scroll


    def show_section(self, section: str, page: str = "") -> None:
        subs = dict((k, s) for k, _i, _t, s in SECTIONS)[section]
        target = page or subs[0][0]
        for k, btn in self._nav.items():
            btn.set_selected(k == section)
        self._section = section
        self._show_page(target)

    def _show_page(self, key: str) -> None:
        self._current_page = key
        self._ensure_page_theme(key)
        title, _sub = PAGE_TITLES.get(key, (key, ""))
        section = self._sub_index.get(
            key, (getattr(self, "_section", ""), 0))[0]
        section_name = {k: text for k, _i, text, _s in SECTIONS}.get(
            section, "")
        self.eyebrow.setText(title if key == "home"
                             else f"{section_name} / {title}")
        for k, item in self._side_items.items():
            item.set_selected(k == key)
        page = self.pages[key]
        if key in self._sub_index:
            sec, idx = self._sub_index[key]
            self._inner_stacks[sec].setCurrentIndex(idx)
        self.stack.setCurrentWidget(page)
        # PCL2 式页面切换：短淡入
        eff = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", self)
        anim.setDuration(180)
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
            except Exception as exc:
                self.log(f"刷新页面失败：{exc}")

    def _section_page(self, section: str, builders: dict) -> None:
        """PCL2 页结构：左侧白色分类列表 + 右侧浅蓝底卡片内容。
        启动页例外：左侧是启动面板（在主页内），无分类栏。"""
        subs = dict((k, s) for k, _i, _t, s in SECTIONS)[section]
        container = QWidget()
        self._section_containers[section] = container
        container.setObjectName("PageContainer")
        lay = QHBoxLayout(container)
        lay.setContentsMargins(16, 10, 16, 16)
        lay.setSpacing(14)
        if section in SECTION_GROUPS:
            side = GlassFrame(24)
            self._section_sidebars[section] = side
            side.setObjectName("Sidebar")
            side.setFixedWidth(224)
            slay = QVBoxLayout(side)
            slay.setContentsMargins(6, 16, 6, 16)
            slay.setSpacing(2)
            labels = dict(subs)
            for group, keys in SECTION_GROUPS[section]:
                glab = _label(group, "Muted", 12)
                glab.setContentsMargins(22, 10, 0, 4)
                slay.addWidget(glab)
                for key in keys:
                    item = SideItem(key, PAGE_ICONS.get(key, "box"),
                                    labels[key])
                    item.clicked.connect(
                        lambda k, sec=section: self.show_section(sec, k))
                    self._side_items[key] = item
                    slay.addWidget(item)
            slay.addStretch(1)
            lay.addWidget(side)
        inner = QStackedWidget()
        lay.addWidget(inner, 1)
        self._inner_stacks[section] = inner
        for key, _text in subs:
            widget = builders[key]()
            if section == "launch" and key == "home":
                inner.addWidget(widget)  # 主页自带左右分栏，不滚动
            else:
                scroll = QScrollArea()
                scroll.setWidgetResizable(True)
                scroll.setHorizontalScrollBarPolicy(
                    Qt.ScrollBarAlwaysOff)
                wrap = QWidget()
                wrap.setObjectName("PageContainer")
                wlay = QVBoxLayout(wrap)
                wlay.setContentsMargins(4, 6, 4, 6)
                wlay.setSpacing(14)
                wlay.addWidget(widget)
                wlay.addStretch(1)
                scroll.setWidget(wrap)
                inner.addWidget(scroll)
            self.pages[key] = container
            self._sub_index[key] = (section, inner.count() - 1)
            self._stale_pages.add(key)
        self.stack.addWidget(container)

    # ---------------- 通用异步 ----------------
    def run_async(self, fn, on_done=None, on_fail=None, busy_btn=None):
        worker = Worker(fn, self)
        self._workers.append(worker)
        busy = []
        if busy_btn is not None:
            busy = list(busy_btn) if isinstance(
                busy_btn, (list, tuple)) else [busy_btn]
        sender = self.sender()
        if isinstance(sender, QPushButton) and sender not in busy:
            busy.append(sender)  # 防连点重复发起同一操作
        for btn in busy:
            btn.setEnabled(False)

        def _done(result):
            for btn in busy:
                btn.setEnabled(True)
            if on_done and not getattr(self, "_closing", False):
                on_done(result)

        def _fail(msg):
            for btn in busy:
                btn.setEnabled(True)
            if getattr(self, "_closing", False):
                return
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
        if getattr(self, "_closing", False):
            return
        text = str(message)
        if hasattr(self, "log_view"):
            self.log_view.appendPlainText(text)
        if hasattr(self, "status_line"):
            self.status_line.setText(text.splitlines()[0][:90] if text else "")
        if hasattr(self, "home_status"):
            self.home_status.setText(text.splitlines()[0][:60] if text else "")
        if text.startswith("游戏进程 PID") and hasattr(
                self, "home_cancel_btn"):
            self.home_cancel_btn.hide()  # 游戏已运行，取消下载无意义

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        if getattr(self, "_closing", False):
            return
        pct = int(done * 100 / total) if total else 0
        if hasattr(self, "progress_bar"):
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(pct)
        if hasattr(self, "home_progress"):
            self.home_progress.setRange(0, 100)
            self.home_progress.setValue(pct)
            self.home_progress.show()
        if msg:
            if hasattr(self, "status_line"):
                self.status_line.setText(msg[:90])
            if hasattr(self, "home_status"):
                self.home_status.setText(msg[:60])

    def collect_config(self) -> LauncherConfig:
        cfg = self.cfg
        if hasattr(self, "version_combo"):
            chosen = self.version_combo.currentText().strip()
            cfg.selected_version = "" if chosen in (
                "加载中…", "正在获取版本列表…") else chosen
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
        """PCL2 启动页：左侧白色启动面板 + 右侧浅蓝底白色卡片。"""
        page = QWidget()
        page.setObjectName("PageContainer")
        lay = QHBoxLayout(page)
        lay.setContentsMargins(16, 10, 16, 16)
        lay.setSpacing(14)

        # ---- 左侧玻璃启动面板 ----
        panel = GlassFrame(24)
        panel.setObjectName("LaunchPanel")
        panel.setFixedWidth(304)
        play = QVBoxLayout(panel)
        play.setContentsMargins(28, 30, 28, 24)
        play.setSpacing(0)
        self.account_avatar = AvatarWidget(72)
        self.account_avatar.setCursor(Qt.PointingHandCursor)
        self.account_avatar.mousePressEvent = lambda _e: \
            self.show_section("settings", "account")
        play.addWidget(self.account_avatar, alignment=Qt.AlignCenter)
        play.addSpacing(12)
        self.account_name = _label("未登录", "", 15, True)
        self.account_name.setAlignment(Qt.AlignCenter)
        play.addWidget(self.account_name)
        play.addSpacing(4)
        self.account_sub = _label("点击头像登录账号", "Muted", 12)
        self.account_sub.setAlignment(Qt.AlignCenter)
        play.addWidget(self.account_sub)
        play.addSpacing(14)
        login_row = QHBoxLayout()
        login_row.setSpacing(8)
        login_row.addWidget(_btn(
            "正版登录", "",
            lambda: self.show_section("settings", "account")), 1)
        login_row.addWidget(_btn(
            "外置登录", "",
            lambda: self.show_section("settings", "account")), 1)
        play.addLayout(login_row)
        play.addStretch(1)
        self.home_version_big = _label(
            self.cfg.selected_version or "未选择版本", "", 15, True)
        self.home_version_big.setWordWrap(False)
        self.home_version_big.setAlignment(Qt.AlignCenter)
        play.addWidget(self.home_version_big)
        play.addSpacing(4)
        self.home_meta_label = _label("", "Muted", 12)
        self.home_meta_label.setAlignment(Qt.AlignCenter)
        play.addWidget(self.home_meta_label)
        self.home_last_label = _label("", "Muted", 12)
        self.home_last_label.setAlignment(Qt.AlignCenter)
        play.addWidget(self.home_last_label)
        play.addSpacing(14)
        go = LaunchButton("启动游戏")
        go.clicked.connect(lambda: self.launch_async())
        self.home_launch_btn = go
        play.addWidget(go)
        play.addSpacing(10)
        duo = QHBoxLayout()
        duo.setSpacing(8)
        duo.addWidget(_btn(
            "版本选择", "",
            lambda: self.show_section("content", "download")), 1)
        duo.addWidget(_btn(
            "版本设置", "",
            lambda: self.show_section("launch", "launch")), 1)
        play.addLayout(duo)
        play.addSpacing(14)
        self.home_version_combo = AetherCombo()
        self.home_version_combo.setEditable(True)
        if self.cfg.selected_version:
            self.home_version_combo.addItem(self.cfg.selected_version)
        self.home_version_combo.currentTextChanged.connect(
            self._on_home_version_changed)
        play.addWidget(_label("选择版本", "FieldLabel", 12))
        play.addSpacing(4)
        play.addWidget(self.home_version_combo)
        play.addSpacing(10)
        self.home_status = _label("准备好了", "Muted", 12)
        self.home_status.setAlignment(Qt.AlignCenter)
        self.home_status.setWordWrap(True)
        play.addWidget(self.home_status)
        play.addSpacing(8)
        self.home_alert = _label("", "", 13, True)
        self.home_alert.setAlignment(Qt.AlignCenter)
        self.home_alert.setWordWrap(True)
        self.home_alert.hide()
        play.addWidget(self.home_alert)
        play.addSpacing(6)
        self.home_alert_btn = _btn("", "Primary",
                                   self._on_home_alert_action)
        self.home_alert_btn.hide()
        play.addWidget(self.home_alert_btn)
        self._home_alert_action = None
        play.addSpacing(6)
        self.home_progress = QProgressBar()
        self.home_progress.setRange(0, 100)
        self.home_progress.setValue(0)
        self.home_progress.hide()
        play.addWidget(self.home_progress)
        play.addSpacing(6)
        self.home_cancel_btn = _btn("取消下载", "Danger",
                                    self._cancel_launch)
        self.home_cancel_btn.hide()
        play.addWidget(self.home_cancel_btn)
        lay.addWidget(panel)

        # ---- 右侧卡片列 ----
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        wrap = QWidget()
        wrap.setObjectName("PageContainer")
        wlay = QVBoxLayout(wrap)
        wlay.setContentsMargins(4, 6, 4, 6)
        wlay.setSpacing(14)

        notice_card, nlay = _card("公告")
        self.notice_label = _label("暂无公告", "Muted", 12)
        nlay.addWidget(self.notice_label)
        notice_links = QHBoxLayout()
        notice_links.setSpacing(8)
        notice_links.addWidget(_btn(
            "刷新", "", lambda: self._refresh_home()))
        notice_links.addWidget(_btn(
            "联网获取公告", "",
            lambda: self._refresh_home(online=True)))
        notice_links.addStretch(1)
        nlay.addLayout(notice_links)
        wlay.addWidget(notice_card)

        recent_card, rlay = _card("最近游玩")
        self.recent_list = QListWidget()
        self.recent_list.setMaximumHeight(176)
        self.recent_list.setItemDelegate(
            ChatRowDelegate(self, self.recent_list))
        self.recent_list.setTextElideMode(Qt.ElideNone)
        self.recent_list.setWordWrap(True)
        self.recent_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff)
        rlay.addWidget(self.recent_list)
        self.recent_empty = _label(
            "还没启动过，点左侧「启动游戏」", "Muted", 12)
        rlay.addWidget(self.recent_empty)
        self.play_stats_label = _label("", "Muted", 12)
        rlay.addWidget(self.play_stats_label)
        wlay.addWidget(recent_card)

        ver_card, vlay = _card("已安装版本")
        self.installed_list = QListWidget()
        self.installed_list.setMaximumHeight(232)
        self.installed_list.itemClicked.connect(
            lambda item: self._select_version(
                item.data(Qt.UserRole) or item.text().splitlines()[0]))
        self.installed_list.setItemDelegate(
            ChatRowDelegate(self, self.installed_list))
        self.installed_list.setTextElideMode(Qt.ElideNone)
        self.installed_list.setWordWrap(True)
        self.installed_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff)
        vlay.addWidget(self.installed_list)
        self.installed_empty = _label(
            "还没装版本，去「下载」里下一个就能开玩", "Muted", 12)
        vlay.addWidget(self.installed_empty)
        ver_links = QHBoxLayout()
        ver_links.setSpacing(8)
        ver_links.addWidget(_btn(
            "下载新版本", "",
            lambda: self.show_section("content", "download")))
        ver_links.addWidget(_btn(
            "导入整合包", "",
            lambda: self.show_section("content", "modpack")))
        ver_links.addStretch(1)
        vlay.addLayout(ver_links)
        wlay.addWidget(ver_card)

        inst_card, ilay = _card("实例")
        self.home_instance_list = QListWidget()
        self.home_instance_list.setMaximumHeight(176)
        self.home_instance_list.setItemDelegate(
            ChatRowDelegate(self, self.home_instance_list))
        self.home_instance_list.setTextElideMode(Qt.ElideNone)
        self.home_instance_list.setWordWrap(True)
        self.home_instance_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff)
        ilay.addWidget(self.home_instance_list)
        self.instance_empty = _label(
            "还没有实例，导入一个整合包试试", "Muted", 12)
        ilay.addWidget(self.instance_empty)
        inst_links = QHBoxLayout()
        inst_links.setSpacing(8)
        inst_links.addWidget(_btn(
            "管理实例", "",
            lambda: self.show_section("instances", "instances")))
        inst_links.addWidget(_btn(
            "导入整合包", "",
            lambda: self.show_section("content", "modpack")))
        inst_links.addStretch(1)
        ilay.addLayout(inst_links)
        wlay.addWidget(inst_card)
        wlay.addStretch(1)
        scroll.setWidget(wrap)
        lay.addWidget(scroll, 1)
        self._sync_home_meta()
        return page

    def _show_home_alert(self, text: str, btn_text: str, action) -> None:
        """主页明确提示缺什么，并给一键引导按钮（不先下载）。"""
        self.show_section("launch", "home")
        if hasattr(self, "home_alert"):
            self.home_alert.setText(text)
            self.home_alert.show()
            self.home_alert_btn.setText(btn_text)
            self.home_alert_btn.show()
            self._home_alert_action = action
        if hasattr(self, "home_status"):
            self.home_status.setText(text)
        self.log(text)

    def _hide_home_alert(self) -> None:
        if hasattr(self, "home_alert"):
            self.home_alert.hide()
            self.home_alert_btn.hide()
            self._home_alert_action = None

    def _on_home_alert_action(self) -> None:
        action = getattr(self, "_home_alert_action", None)
        self._hide_home_alert()
        if action:
            action()

    def _cancel_launch(self) -> None:
        engine = getattr(self, "_launch_engine", None)
        if engine is not None:
            try:
                engine.cancel()
            except Exception:
                pass
        worker = getattr(self, "_launch_worker", None)
        if worker is not None:
            worker.request_cancel()
        if hasattr(self, "home_status"):
            self.home_status.setText("正在取消下载…")
        if hasattr(self, "home_cancel_btn"):
            self.home_cancel_btn.setEnabled(False)

    def _sync_home_meta(self) -> None:
        if not hasattr(self, "home_version_big"):
            return
        version = self.cfg.selected_version or "—"
        self.home_version_big.setText(version)
        loader = self.cfg.loader or "vanilla"
        loader_text = loader if loader == "vanilla" else (
            f"{loader} {self.cfg.loader_version}".strip())
        java = getattr(self, "_java_major", "") or "自动检测"
        self.home_meta_label.setText(
            f"{loader_text}   ·   内存 {self.cfg.memory_mb} MB"
            f"   ·   Java {java}")


    def _select_version(self, version: str) -> None:
        version = (version or "").strip()
        if not version or version in ("加载中…", "正在获取版本列表…"):
            return
        self._syncing_version = True
        try:
            for combo in (getattr(self, "home_version_combo", None),
                          getattr(self, "version_combo", None)):
                if combo is not None and combo.currentText() != version:
                    combo.setCurrentText(version)
        finally:
            self._syncing_version = False
        self.cfg.selected_version = version
        self._sync_home_meta()

    def _on_home_version_changed(self, text: str) -> None:
        if getattr(self, "_syncing_version", False):
            return
        self._select_version(text)

    def _refresh_home(self, online: bool = False) -> None:
        def work(log, _prog):
            from .experience import build_dashboard
            return build_dashboard(self.cfg, online_announcement=online)

        def done(dash):
            self.installed_list.clear()
            ordered = sorted(dash.installed_versions, reverse=True)
            if self.cfg.selected_version in ordered:
                ordered.remove(self.cfg.selected_version)
                ordered.insert(0, self.cfg.selected_version)
            for v in ordered:
                mark = "当前版本" if v == self.cfg.selected_version \
                    else "已安装"
                item = QListWidgetItem(
                    QIcon(_block_pixmap("grass", 36, self._dark)),
                    f"{v}\n{mark}")
                item.setSizeHint(QSize(0, 56))
                item.setData(Qt.UserRole, v)
                self.installed_list.addItem(item)
            has_versions = bool(dash.installed_versions)
            self.installed_list.setFixedHeight(
                min(56 * max(len(ordered), 1), 224))
            self.installed_list.setVisible(has_versions)
            self.installed_empty.setVisible(not has_versions)
            current = self.cfg.selected_version
            if current in ordered:
                self.installed_list.setCurrentRow(ordered.index(current))
            self.home_instance_list.clear()
            for card in dash.instances:
                mark = "（当前）" if card.get("active") else ""
                mods = card.get("mods") or 0
                text = (f"{card['name']}{mark} · "
                        f"{card.get('game_version') or '?'} · "
                        f"{card.get('loader') or 'vanilla'}"
                        + (f" · {mods} 个 Mod" if mods else ""))
                item = QListWidgetItem(
                    QIcon(_block_pixmap("chest", 36, self._dark)),
                    text.replace(" · ", "\n", 1))
                item.setToolTip(text)
                item.setSizeHint(QSize(0, 56))
                self.home_instance_list.addItem(item)
            has_instances = bool(dash.instances)
            self.home_instance_list.setFixedHeight(
                min(56 * max(len(dash.instances), 1), 168))
            self.home_instance_list.setVisible(has_instances)
            self.instance_empty.setVisible(not has_instances)
            self.recent_list.clear()
            for rec in dash.recent[:3]:
                when = rec.started_at[5:16].replace("T", " ")
                mins = int((rec.duration_seconds or 0) // 60)
                label = (f"{rec.instance or rec.version} · "
                         f"{when} · {rec.version}"
                         + (f" · {mins} 分钟" if mins else ""))
                item = QListWidgetItem(
                    QIcon(_block_pixmap("log", 36, self._dark)),
                    label.replace(" · ", "\n", 1))
                item.setToolTip(label)
                item.setSizeHint(QSize(0, 56))
                self.recent_list.addItem(item)
            self.recent_list.setFixedHeight(
                min(56 * max(len(dash.recent[:3]), 1), 168))
            self.recent_list.setVisible(bool(dash.recent))
            self.recent_empty.setVisible(not dash.recent)
            stats = dash.stats or {}
            launches = stats.get("total_launches", 0)
            if launches:
                hours = stats.get("total_play_seconds", 0) / 3600
                self.play_stats_label.setText(
                    f"一共启动 {launches} 次 · 玩了 {hours:.1f} 小时")
                last = dash.recent[0].started_at[:16].replace("T", " ") \
                    if dash.recent else ""
                self.home_last_label.setText(
                    f"上次玩到 {last} · 一共玩了 {hours:.0f} 小时"
                    if last else "")
            else:
                self.play_stats_label.setText("")
                self.home_last_label.setText(
                    f"账号 {self.profile.name}" if self.profile
                    else "还没登录账号")
            self.play_stats_label.setVisible(bool(launches))
            ann = dash.announcement
            if ann and ann.source != "none" and ann.body:
                self.notice_label.setText(f"{ann.title}\n{ann.body[:300]}")
            elif ann and ann.source != "none":
                self.notice_label.setText(ann.title)
            else:
                self.notice_label.setText("暂无公告")
            version = self.cfg.selected_version or (
                dash.installed_versions[0]
                if dash.installed_versions else "")
            if version:
                self._select_version(version)
            self._sync_home_meta()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.notice_label.setText(
                           f"刷新失败：{m}"))


    # ---------------- 启动设置 ----------------
    def _build_launch(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        back = QHBoxLayout()
        back.addWidget(_btn(
            "← 返回启动", "Link",
            lambda: self.show_section("launch", "home")))
        back.addStretch(1)
        lay.addLayout(back)
        cols = QHBoxLayout()
        cols.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(12)
        ver_card, vlay = _card("版本与加载器", "选择游戏版本与模组加载器")
        self.version_combo = AetherCombo()
        self.version_combo.setEditable(True)
        if self.cfg.selected_version:
            self.version_combo.addItem(self.cfg.selected_version)
        self.version_combo.currentTextChanged.connect(
            self._on_home_version_changed)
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
        right.setSpacing(12)
        set_card, slay = _card("设置")
        mem_head = QHBoxLayout()
        mem_head.addWidget(_label("分配内存", "FieldLabel", 12, True))
        mem_head.addStretch(1)
        self.memory_label = _label(f"{self.cfg.memory_mb} MB", "", 13, True)
        mem_head.addWidget(self.memory_label)
        slay.addLayout(mem_head)
        self.memory_slider = MemorySlider(Qt.Horizontal)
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
        self.install_btn.setMinimumHeight(48)
        act_row.addWidget(self.install_btn)
        self.launch_btn = LaunchButton("启动游戏")
        self.launch_btn.clicked.connect(lambda: self.launch_async())
        act_row.addWidget(self.launch_btn, 1)
        actlay.addLayout(act_row)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        actlay.addWidget(self.progress_bar)
        self.status_line = _label("就绪", "Muted", 12)
        self.status_line.setWordWrap(True)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("LogView")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(96)
        actlay.addWidget(self.log_view)
        right.addWidget(act_card, 1)
        cols.addLayout(right, 6)
        lay.addLayout(cols)
        return page

    def _on_memory(self, value: int) -> None:
        mb = int(round(value / 256) * 256)
        if mb != value:
            self.memory_slider.setValue(mb)
            return
        self.memory_label.setText(f"{mb} MB")
        # 改完即落盘（防抖 400ms），不再等下次 collect 才保存
        self.cfg.memory_mb = mb
        self._sync_home_meta()
        timer = getattr(self, "_memory_save_timer", None)
        if timer is None:
            timer = self._memory_save_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._save_cfg_quiet)
        timer.start(400)

    def _save_cfg_quiet(self) -> None:
        try:
            self.cfg.save()
        except OSError:
            pass

    def _browse_into(self, edit: QLineEdit) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "选择目录", edit.text() or str(Path.home()))
        if chosen:
            edit.setText(chosen)

    def _set_login_ui(self, profile) -> None:
        self.profile = profile
        self.login_pill.setText(f"v{__version__} · {profile.name}")
        self.account_name.setText(profile.name)
        self.account_sub.setText("Microsoft 正版 · 已登录")
        if hasattr(self, "home_last_label") and not getattr(
                self, "_has_history", False):
            self.home_last_label.setText(f"账号：{profile.name}")

    # ---------------- 版本 / Java / 登录 / 安装 / 启动 ----------------
    def _refresh_versions_async(self, force: bool = False) -> None:
        # 缓存先行：有缓存秒填下拉，后台再联网刷新；
        # 无缓存时下拉显示「加载中…」，不再空等十几秒无提示
        if not force and self.manifest is None:
            try:
                from .manifest import fetch_manifest
                cached = fetch_manifest(self.cfg.game_path, use_cache=True)
                self.manifest = cached
                self._apply_version_filter()
                self._sync_latest_versions()
            except Exception:
                pass
        if self.manifest is None:
            self._versions_loading = True
            for combo in (getattr(self, "home_version_combo", None),
                          getattr(self, "version_combo", None)):
                if combo is not None and not combo.currentText().strip():
                    combo.addItem("加载中…")
                    combo.setCurrentText("加载中…")
            if hasattr(self, "home_status"):
                self.home_status.setText("正在获取版本列表…")

        def work(log, _prog):
            from .manifest import fetch_manifest
            return fetch_manifest(
                self.cfg.game_path, max_age_seconds=0 if force else 3600,
                source=self.cfg.download_source)

        def done(manifest):
            self._versions_loading = False
            self.manifest = manifest
            self._apply_version_filter()
            self._sync_latest_versions()
            self.log(f"版本列表已更新：最新正式版 "
                     f"{manifest.latest_release}")
            if hasattr(self, "home_status"):
                # 状态行不被版本列表长文案长期占住
                self.home_status.setText("准备好了")

        def fail(msg):
            self._versions_loading = False
            if self.manifest is None:
                for combo in (getattr(self, "home_version_combo", None),
                              getattr(self, "version_combo", None)):
                    if combo is not None and \
                            combo.currentText() == "加载中…":
                        combo.clear()
                if hasattr(self, "home_status"):
                    self.home_status.setText(
                        "版本列表获取失败，检查网络后点「刷新版本列表」")
            self.log(f"版本列表获取失败：{msg}")

        self.run_async(work, on_done=done, on_fail=fail)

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
        if hasattr(self, "home_version_combo"):
            self._syncing_version = True
            try:
                self.home_version_combo.clear()
                self.home_version_combo.addItems(ids)
                if current in ids:
                    self.home_version_combo.setCurrentText(current)
            finally:
                self._syncing_version = False
        if current in ids:
            chosen = current
        elif self.cfg.selected_version in ids:
            chosen = self.cfg.selected_version
        elif ids:
            latest = (self.manifest.latest_snapshot
                      if self.snapshot_check.isChecked()
                      else self.manifest.latest_release)
            chosen = latest if latest in ids else ids[0]
        else:
            chosen = ""
        if chosen:
            self._syncing_version = True
            try:
                self.version_combo.setCurrentText(chosen)
                if hasattr(self, "home_version_combo"):
                    self.home_version_combo.setCurrentText(chosen)
            finally:
                self._syncing_version = False
            # 大字版本号与下拉同步，不再一个填了、一个显示「—」
            self.cfg.selected_version = chosen
            self._sync_home_meta()

    def _detect_java_async(self) -> None:
        def work(log, _prog):
            from .java_detect import find_java
            return find_java(self.cfg.java_path)

        def done(info):
            self._java_info = info
            self._java_checked = True
            text = (f"Java：{info.version}（{info.path}）" if info
                    else "Java：未检测到，请安装对应版本 Java（较新版本需要 21+）")
            if hasattr(self, "java_status"):
                self.java_status.setText(text)
            self._java_major = str(info.major) if info and info.major else ""
            self._sync_home_meta()

        self.run_async(work, on_done=done, on_fail=lambda _m: None)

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
        # 启动前检查（顺序：版本 → 登录 → Java），缺什么先提示
        # 并引导，绝不先静默下载几百 MB 再说没登录/没 Java
        if not version:
            self._show_home_alert(
                "还没选版本，先选一个版本再启动。",
                "去选版本",
                lambda: self.show_section("content", "download"))
            return
        profile = self.profile
        if profile is None:
            try:
                from .accounts import AccountStore
                account = AccountStore().active()
            except Exception:
                account = None
            if account is None:
                self._show_home_alert(
                    "还没登录账号，登录后才能启动游戏。",
                    "去登录",
                    lambda: self.show_section("settings", "account"))
                return
        required = None
        try:
            from .installer import (is_installed,
                                    load_installed_version_json)
            from .java_detect import required_java_major
            if is_installed(cfg.game_path, version):
                required = required_java_major(
                    load_installed_version_json(cfg.game_path, version))
        except Exception:
            required = None
        from .java_detect import find_java
        java = find_java(cfg.java_path, required_major=required)
        self._java_info, self._java_checked = java, True
        if java is None or (required and (java.major or 0) < required):
            need = f"Java {required}" if required else "Java"
            self._show_home_alert(
                f"没检测到可用的 {need}，装好 Java 后再启动。",
                "去下载 Java",
                lambda: self.show_section("launch", "launch"))
            return
        self._hide_home_alert()
        manifest = self.manifest
        holder: dict = {}
        buttons = [b for b in (getattr(self, "home_launch_btn", None),
                               getattr(self, "launch_btn", None))
                   if b is not None]
        for btn in buttons:
            btn.setText("正在准备…")
        if hasattr(self, "home_progress"):
            self.home_progress.setRange(0, 0)  # 不确定进度先转起来
            self.home_progress.show()
        if hasattr(self, "home_cancel_btn"):
            self.home_cancel_btn.setEnabled(True)
            self.home_cancel_btn.show()
        if hasattr(self, "home_status"):
            self.home_status.setText(f"正在准备 {version}…")

        def work(log, prog):
            from .installer import (install_version, is_installed,
                                    load_installed_version_json)
            from .java_detect import find_java, required_java_major
            from .launch import build_launch_command, launch_game
            if not is_installed(cfg.game_path, version):
                log(f"{version} 未安装，开始下载（主页可看进度/取消）…")
                install_version(
                    version, cfg.game_path, progress=prog,
                    manifest=manifest,
                    on_engine=lambda e: holder.__setitem__("engine", e)
                    or setattr(self, "_launch_engine", e))
            if holder.get("worker") is not None and \
                    holder["worker"].cancelled:
                log("已取消。")
                return None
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

        def _restore():
            for btn in buttons:
                btn.setText("启动游戏")
            if hasattr(self, "home_progress"):
                self.home_progress.hide()
            if hasattr(self, "home_cancel_btn"):
                self.home_cancel_btn.hide()
            self._launch_worker = None
            self._launch_engine = None

        def done(launch_profile):
            _restore()
            if launch_profile is not None:
                self._set_login_ui(launch_profile)
                if hasattr(self, "home_status"):
                    self.home_status.setText("准备好了")
            self._refresh_home()

        def fail(msg):
            _restore()
            cancelled = holder.get("worker") is not None and \
                holder["worker"].cancelled
            text = "已取消下载。" if cancelled else f"启动失败：{msg}"
            if hasattr(self, "home_status"):
                self.home_status.setText(text)
            self.log(text)

        worker = self.run_async(work, on_done=done, on_fail=fail,
                                busy_btn=buttons)
        holder["worker"] = worker
        self._launch_worker = worker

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
        lay.setSpacing(12)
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
        lay.setSpacing(12)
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
        self.modrinth_query.setPlaceholderText("搜索")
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
            [f"{'已启用' if i.enabled else '未启用'} · {i.name}"
             f"（{i.size // 1024} KB）" for i in items], items)
        if not items:
            self.mods_card.show_text("这里还空着，导入本地文件或去 Modrinth 下一个")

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
            [f"{'已启用' if i.enabled else '未启用'} · {i.name}"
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
            toggle_datapack(self.cfg.game_path, world, item.path)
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
            delete_datapack(self.cfg.game_path, world, item.path)
        except Exception as exc:
            self.dp_card.show_text(f"删除失败：{exc}")
        self._refresh_datapacks()

    # ---------------- 内容：下载 ----------------
    def _build_download(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        latest_card, llay = _card("最新版本")
        self.latest_list = QListWidget()
        self.latest_list.setFixedHeight(112)
        self.latest_list.setItemDelegate(
            ChatRowDelegate(self, self.latest_list))
        self.latest_list.setTextElideMode(Qt.ElideNone)
        self.latest_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff)
        self.latest_list.itemClicked.connect(
            lambda item: (self._select_version(
                item.data(Qt.UserRole) or ""),
                self.show_section("launch", "launch")))
        llay.addWidget(self.latest_list)
        self.latest_empty = _label("正在获取版本列表…", "Muted", 12)
        llay.addWidget(self.latest_empty)
        lay.addWidget(latest_card)
        # 全部版本：想装旧版本不用只靠主页下拉
        all_card, alay = _card("全部版本", "点任意版本去安装/启动")
        self.all_versions_search = QLineEdit()
        self.all_versions_search.setPlaceholderText("搜索版本号，如 1.20")
        self.all_versions_search.textChanged.connect(
            lambda _t: self._sync_all_versions())
        alay.addWidget(self.all_versions_search)
        self.all_versions_list = QListWidget()
        self.all_versions_list.setMaximumHeight(300)
        self.all_versions_list.setItemDelegate(
            ChatRowDelegate(self, self.all_versions_list))
        self.all_versions_list.setTextElideMode(Qt.ElideNone)
        self.all_versions_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff)
        self.all_versions_list.itemClicked.connect(
            lambda item: (self._select_version(
                item.data(Qt.UserRole) or ""),
                self.show_section("launch", "launch")))
        alay.addWidget(self.all_versions_list)
        self.all_versions_empty = _label(
            "正在获取版本列表…", "Muted", 12)
        alay.addWidget(self.all_versions_empty)
        lay.addWidget(all_card)
        self._sync_latest_versions()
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
        self.repair_dry = QCheckBox("修复前只检查不下载（dry-run）")
        clay.addWidget(self.repair_dry)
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

    def _sync_latest_versions(self) -> None:
        """PCL2 下载页「最新版本」卡：最新正式版 + 最新预览版。"""
        if not hasattr(self, "latest_list"):
            return
        self.latest_list.clear()
        manifest = self.manifest
        if not manifest:
            self.latest_list.hide()
            self.latest_empty.show()
            self._sync_all_versions()
            return
        for vid, kind, sub in [
                (manifest.latest_release, "grass", "最新正式版"),
                (manifest.latest_snapshot, "tnt", "最新预览版")]:
            if not vid:
                continue
            item = QListWidgetItem(
                QIcon(_block_pixmap(kind, 40, self._dark)),
                f"{vid}\n{sub}，点击去安装")
            item.setData(Qt.UserRole, vid)
            item.setSizeHint(QSize(0, 56))
            self.latest_list.addItem(item)
        self.latest_list.setFixedHeight(
            56 * max(self.latest_list.count(), 1))
        self.latest_list.show()
        self.latest_empty.hide()
        self._sync_all_versions()

    def _sync_all_versions(self) -> None:
        if not hasattr(self, "all_versions_list"):
            return
        self.all_versions_list.clear()
        manifest = self.manifest
        if not manifest:
            self.all_versions_list.hide()
            self.all_versions_empty.setText("正在获取版本列表…")
            self.all_versions_empty.show()
            return
        query = self.all_versions_search.text().strip().lower()
        show_snap = bool(getattr(self, "snapshot_check", None)
                         and self.snapshot_check.isChecked())
        icon = QIcon(_block_pixmap("grass", 36, self._dark))
        count = 0
        for entry in manifest.filter(show_snapshots=show_snap):
            if query and query not in entry.id.lower():
                continue
            kind = "正式版" if entry.type == "release" else "快照版"
            date = (entry.release_time or "")[:10]
            item = QListWidgetItem(
                icon, f"{entry.id}\n{kind}" + (f" · {date}" if date else ""))
            item.setData(Qt.UserRole, entry.id)
            item.setSizeHint(QSize(0, 52))
            self.all_versions_list.addItem(item)
            count += 1
        self.all_versions_list.setVisible(count > 0)
        self.all_versions_empty.setText(
            "" if count else "没有匹配的版本，换个关键词试试")
        self.all_versions_empty.setVisible(count == 0)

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
            report = repair_version(
                version, cfg.game_path, progress=prog,
                manifest=self.manifest, source=cfg.download_source,
                dry_run=bool(getattr(self, "repair_dry", None)
                             and self.repair_dry.isChecked()))
            return report.summary() if hasattr(report, "summary") else str(report)

        self.run_async(work, on_done=self.dl_card.show_text,
                       on_fail=lambda m: self.dl_card.show_text(f"修复失败：{m}"))

    # ---------------- 实例 ----------------
    def _build_instances(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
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
            [f"{'当前 · ' if active and i.name == active.name else ''}{i.name} — "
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
        lay.setSpacing(12)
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
        if QMessageBox.question(self, "删除备份",
                                f"删除备份 {Path(str(path)).name}？") \
                != QMessageBox.Yes:
            return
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
            return f"复制完成：{out.get('world', '')}"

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
            return f"重命名完成：{out.get('world', '')}"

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
            out = delete_world(self.cfg.game_path, name, confirm=True)
            return f"已删除（备份于 {out.get('backup_path', '')}）"

        self.run_async(work, on_done=lambda t: (self.world_card.show_text(t),
                                                self._refresh_worlds()),
                       on_fail=lambda m: self.world_card.show_text(f"删除失败：{m}"))

    # ---------------- 截图 ----------------
    def _build_screenshots(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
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
        shot = self.shot_card.selected(hint=False)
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
        lay.setSpacing(12)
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
        lay.setSpacing(12)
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
            self.server_card.show_text("请先选中要删除的服务器。")
            return
        if QMessageBox.question(self, "删除服务器",
                                f"删除服务器「{entry.name}」？") \
                != QMessageBox.Yes:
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
        lay.setSpacing(12)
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
        self.skin_variant = AetherCombo()
        self.skin_variant.addItems(["classic", "slim"])
        sklay.addLayout(_field("皮肤模型（classic 经典 / slim 纤细）",
                               self.skin_variant))
        self.cape_id = QLineEdit()
        self.cape_id.setPlaceholderText("披风 ID（查看皮肤信息可得）")
        sklay.addLayout(_row(self.cape_id,
                             _btn("启用披风", "", self._set_cape)))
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
            [f"{'当前 · ' if active and a.id == active.id else ''}{a.label()}"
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
            import json as _json
            store.tokens.save_refresh_token(_json.dumps({
                "access_token": session.access_token,
                "client_token": session.client_token}), acct.token_key)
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
            client.upload_skin_file(Path(path), self.skin_variant.currentText())
            return "皮肤已上传。"

        self.run_async(work, on_done=self.acct_card.show_text,
                       on_fail=lambda m: self.acct_card.show_text(f"上传失败：{m}"))

    def _skin_from_url(self) -> None:
        client = self._skin_client()
        url = self.skin_url.text().strip()
        if client is None or not url:
            return

        def work(log, _p):
            client.set_skin_url(url, self.skin_variant.currentText())
            return "皮肤已设置。"

        self.run_async(work, on_done=self.acct_card.show_text,
                       on_fail=lambda m: self.acct_card.show_text(f"设置失败：{m}"))

    def _set_cape(self) -> None:
        client = self._skin_client()
        cape_id = self.cape_id.text().strip()
        if client is None or not cape_id:
            if client is not None:
                self.acct_card.show_text("请先填披风 ID。")
            return

        def work(log, _p):
            client.set_cape(cape_id)
            return "披风已启用。"

        self.run_async(work, on_done=self.acct_card.show_text,
                       on_fail=lambda m: self.acct_card.show_text(
                           f"启用披风失败：{m}"))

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
        lay.setSpacing(12)
        card, clay = _card("游戏设置（options.txt）",
                           "保存前自动备份 options.txt.bak，可一键恢复")
        self.options_form = QVBoxLayout()
        self.options_form.setSpacing(8)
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
                widget = QCheckBox(spec.label)
                lab.setText("")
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
        from .options import set_options
        values = {}
        for key, (spec, widget) in self._option_widgets.items():
            if spec.type == "bool":
                values[key] = widget.isChecked()
            elif spec.choices:
                values[key] = widget.currentText()
            else:
                values[key] = widget.text().strip()
        try:
            changed = set_options(self.cfg.game_path, values)
        except Exception as exc:
            self.options_status.setText(
                f"保存失败（未写入任何更改）：{exc}")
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
        lay.setSpacing(12)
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
            self.clean_card.show_text(
                f"清理完成：删除 {len(result.get('deleted', []))} 项，"
                f"释放 {result.get('freed_bytes', 0)} 字节"
                if isinstance(result, dict) else f"清理完成：{result}")
            self._cleanup_items = []
            self._refresh_logs()

        self.run_async(work, on_done=done,
                       on_fail=lambda m: self.clean_card.show_text(f"清理失败：{m}"))

    # ---------------- 设置：性能 / 进程 ----------------
    def _build_performance(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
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
        total = mem.get("total_mb")
        self.perf_card.show_text(
            f"系统内存：{total} MB\n" if total else "系统内存：未知\n"
            f"推荐分配：{rec.get('recommended_mb')} MB"
            f"（{rec.get('reason', '')}，已应用到启动设置滑杆）")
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
        lay.setSpacing(12)
        card, clay = _card("版本更新", f"当前版本 v{__version__}")
        clay.addLayout(_row(_btn("检查更新", "Primary", self._check_update),
                            _btn("打开下载页", "", self._open_release)))
        self.update_status = _label("", "Muted", 12)
        clay.addWidget(self.update_status)
        lay.addWidget(card)
        card0, c0lay = _card("外观", "浅色或深色，可跟随系统")
        self.theme_segmented = Segmented([
            ("system", "跟随系统"), ("light", "浅色"),
            ("dark", "深色")])
        self.theme_segmented.set_dark(self._dark)
        self.theme_segmented.select(self._theme_mode, emit=False)
        self.theme_segmented.changed.connect(self._set_theme_mode)
        c0lay.addLayout(_field("主题模式", self.theme_segmented))
        lay.addWidget(card0)
        card2, c2lay = _card("桌面快捷方式与语言")
        self.shortcut_instance = QLineEdit()
        self.shortcut_instance.setPlaceholderText("实例名（可空）")
        self.shortcut_server = QLineEdit()
        self.shortcut_server.setPlaceholderText("服务器地址（可空）")
        c2lay.addLayout(_row(self.shortcut_instance,
                             self.shortcut_server))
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
            result = check_for_update(__version__, force=True)
            self._update_url = result.download_url()
            return result.summary()

        self.update_status.setText("正在检查更新…")
        self.run_async(work, on_done=self.update_status.setText,
                       on_fail=lambda m: self.update_status.setText(
                           f"检查失败：{m}"))

    def _open_release(self) -> None:
        webbrowser.open(getattr(self, "_update_url", "")
                        or "https://github.com/MistHowlJade/Aetheris/releases")

    def _create_shortcut(self) -> None:
        try:
            from .shortcuts import create_shortcut
            result = create_shortcut(
                instance=self.shortcut_instance.text().strip(),
                server=self.shortcut_server.text().strip())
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
        print("PySide6 不可用，请安装 PySide6-Essentials。", file=sys.stderr)
        return 1
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Aetheris")
    app.setFont(_font(13))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

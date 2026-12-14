"""Aetheris GUI（v0.18 界面大改）：左侧分组导航 + 以太主题卡片布局。

网络/安装/游戏都在后台线程，界面不卡死。页签内容逻辑不变，
仅重构外壳：侧栏导航代替顶部 Notebook，首页/启动页卡片化。
"""
from __future__ import annotations

import queue
import threading
import webbrowser
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import ttk
except Exception:  # pragma: no cover - 无 Tk 环境仅核心逻辑可用
    tk = None  # type: ignore
    ttk = None  # type: ignore

from .auth import AuthError, AuthProfile, MicrosoftAuth
from .config import LauncherConfig
from .installer import install_version, is_installed, load_installed_version_json
from .java_detect import find_java, required_java_major
from .launch import build_launch_command, launch_game
from .manifest import Manifest, fetch_manifest

BG = "#0c0e17"
PANEL = "#151827"
FG = "#eef0ff"
MUTED = "#9aa3c7"
ACCENT = "#7c5cff"
ACCENT_DARK = "#5f43d6"
ACCENT2 = "#38e1c6"

# 导航分组：(分组名, [(页面 key, 图标), ...])；key 对应 i18n tab_<key>
NAV_GROUPS = [
    ("游玩", [("home", "⌂"), ("launch", "▶"), ("lan", "◉"),
              ("servers", "▦")]),
    ("内容", [("modpack", "▣"), ("content", "❖"), ("datapacks", "▤"),
              ("screenshots", "▧")]),
    ("管理", [("instances", "⬢"), ("worlds", "⬣"), ("account", "●"),
              ("download", "⬇")]),
    ("工具", [("crash", "✚"), ("options", "⚙"), ("logs", "☰"),
              ("performance", "▲"), ("update", "↻")]),
]


def _lerp_color(c1: str, c2: str, t: float) -> str:
    rgb1 = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    rgb2 = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(
        f"{round(a + (b - a) * t):02x}" for a, b in zip(rgb1, rgb2))


class GradientButton(tk.Canvas if tk else object):
    """紫→青渐变大按钮（Canvas 自绘，圆角）。"""

    def __init__(self, master, text, command, width=230, height=54,
                 color1=ACCENT, color2=ACCENT2, font=None, bg=BG):
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, borderwidth=0,
                         cursor="hand2")
        self._text, self._command = text, command
        self._bw, self._bh = width, height
        self._c1, self._c2 = color1, color2
        self._font = font or ("TkDefaultFont", 14, "bold")
        self._state = "normal"
        self._hover = False
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self._draw()

    def configure(self, cnf=None, **kw):  # 兼容 _set_busy 的 state 切换
        if cnf and isinstance(cnf, dict):
            kw.update(cnf)
        state = kw.pop("state", None)
        if state is not None:
            self._state = state
            super().configure(cursor="hand2" if state == "normal" else "")
            self._draw()
        if kw:
            super().configure(**kw)

    config = configure

    def set_colors(self, color1, color2, bg):
        self._c1, self._c2 = color1, color2
        super().configure(bg=bg)
        self._draw()

    def _set_hover(self, hover):
        self._hover = hover
        self._draw()

    def _click(self, _event):
        if self._state == "normal" and self._command:
            self._command()

    def _draw(self):
        self.delete("all")
        w, h, r = self._bw, self._bh, 14
        disabled = self._state != "normal"
        c1 = "#3a3f55" if disabled else self._c1
        c2 = "#2c3044" if disabled else self._c2
        if self._hover and not disabled:
            c1 = _lerp_color(c1, "#ffffff", 0.14)
            c2 = _lerp_color(c2, "#ffffff", 0.14)
        # 横向渐变：逐列画线，再用圆角遮罩近似（四角画 bg 色弧）
        for x in range(w):
            color = _lerp_color(c1, c2, x / max(w - 1, 1))
            # 圆角：上下内缩
            inset = 0
            if x < r:
                inset = r - int((r * r - (r - x) ** 2) ** 0.5)
            elif x >= w - r:
                dx = x - (w - r - 1)
                inset = r - int((r * r - dx * dx) ** 0.5)
            self.create_line(x, inset, x, h - inset, fill=color)
        self.create_text(w / 2, h / 2, text=self._text,
                         fill="#8b93b8" if disabled else "white",
                         font=self._font)


class LauncherApp:
    def __init__(self, root) -> None:
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.root = root
        self.cfg = LauncherConfig.load()
        from .i18n import normalize_language, t as _t
        self._lang = normalize_language(getattr(self.cfg, "language", "zh"))
        self._t = lambda key, **kw: _t(key, self._lang, **kw)
        self.manifest: Manifest | None = None
        self.profile: AuthProfile | None = None
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self._pages: dict[str, object] = {}
        self._page_titles: dict[str, str] = {}
        self._nav_items: dict[str, dict] = {}
        self._current_page = ""
        self._font_family = self._pick_font()

        root.title(self._t("app_title"))
        root.geometry("1180x740")
        root.minsize(980, 620)
        root.configure(bg=BG)
        self._styles()
        self._build()
        self._poll_events()
        self.refresh_versions()
        self._detect_java_async()

    def _pick_font(self) -> str:
        try:
            from tkinter import font as tkfont
            families = set(tkfont.families(self.root))
        except Exception:
            return "TkDefaultFont"
        for name in ("Microsoft YaHei UI", "PingFang SC",
                     "Noto Sans CJK SC", "WenQuanYi Micro Hei",
                     "DejaVu Sans"):
            if name in families:
                return name
        return "TkDefaultFont"

    def _font(self, size=10, bold=False):
        return (self._font_family, size, "bold") if bold \
            else (self._font_family, size)

    # ---------- 样式 ----------
    def _styles(self) -> None:
        from . import experience
        palette = experience.Theme.from_config(self.cfg).palette()
        self._palette = palette
        bg, panel, fg = palette["bg"], palette["panel"], palette["fg"]
        style = self.ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(".", background=bg, foreground=fg,
                        font=self._font(10), borderwidth=0)
        style.configure("TFrame", background=bg)
        style.configure("Panel.TFrame", background=panel)
        style.configure("Card.TFrame", background=panel)
        style.configure("TLabel", background=bg, foreground=fg)
        style.configure("Card.TLabel", background=panel, foreground=fg)
        style.configure("Muted.TLabel", background=bg,
                        foreground=palette["muted"])
        style.configure("CardMuted.TLabel", background=panel,
                        foreground=palette["muted"])
        style.configure("Title.TLabel", background=bg, foreground=fg,
                        font=self._font(19, bold=True))
        style.configure("Heading.TLabel", background=bg, foreground=fg,
                        font=self._font(12, bold=True))
        style.configure("CardHeading.TLabel", background=panel,
                        foreground=fg, font=self._font(12, bold=True))
        style.configure("Section.TLabel", background=panel,
                        foreground=palette.get("accent2", ACCENT2),
                        font=self._font(9, bold=True))
        style.configure("Stat.TLabel", background=panel, foreground=fg,
                        font=self._font(13, bold=True))
        style.configure("TEntry", fieldbackground=palette["field"],
                        foreground=fg, insertcolor=fg, borderwidth=1,
                        bordercolor=palette.get("border", panel),
                        lightcolor=palette["field"],
                        darkcolor=palette["field"], padding=(8, 5))
        style.map("TEntry", bordercolor=[("focus", palette["accent"])])
        style.configure("TCombobox", fieldbackground=palette["field"],
                        foreground=fg, arrowcolor=palette["muted"],
                        background=palette["field"], borderwidth=1,
                        bordercolor=palette.get("border", panel),
                        lightcolor=palette["field"],
                        darkcolor=palette["field"], padding=(8, 4))
        style.map("TCombobox",
                  fieldbackground=[("readonly", palette["field"])],
                  foreground=[("readonly", fg)],
                  bordercolor=[("focus", palette["accent"])])
        style.configure("TCheckbutton", background=bg, foreground=fg,
                        indicatorbackground=palette["field"],
                        indicatorforeground=palette["accent"])
        style.configure("Card.TCheckbutton", background=panel,
                        foreground=fg,
                        indicatorbackground=palette["field"],
                        indicatorforeground=palette["accent"])
        style.configure("TRadiobutton", background=bg, foreground=fg,
                        indicatorbackground=palette["field"],
                        indicatorforeground=palette["accent"])
        style.configure("TButton", background=palette["button"],
                        foreground=fg, borderwidth=0, padding=(12, 7),
                        font=self._font(10))
        style.map("TButton",
                  background=[("active", palette["button_active"]),
                              ("disabled", palette["field"])],
                  foreground=[("disabled", palette["muted"])])
        style.configure("Accent.TButton", background=palette["accent"],
                        foreground="white", font=self._font(12, bold=True),
                        padding=(20, 11))
        style.map("Accent.TButton",
                  background=[("active", palette["accent_dark"]),
                              ("disabled", palette["field"])])
        style.configure("Ghost.TButton", background=panel,
                        foreground=palette.get("accent2", ACCENT2),
                        borderwidth=0, padding=(12, 7))
        style.map("Ghost.TButton",
                  background=[("active", palette["button"])])
        style.configure("Horizontal.TProgressbar",
                        background=palette["accent"],
                        troughcolor=palette["field"], borderwidth=0,
                        bordercolor=palette["panel"],
                        lightcolor=palette["field"],
                        darkcolor=palette["field"], thickness=8)
        style.configure("Horizontal.TScale",
                        background=palette["button_active"],
                        troughcolor=palette["field"],
                        bordercolor=panel, lightcolor=panel,
                        darkcolor=panel, sliderlength=16)
        style.configure("TScale", background=bg,
                        troughcolor=palette["field"])
        style.configure("Vertical.TScrollbar",
                        background=palette["button"],
                        troughcolor=bg, borderwidth=0, arrowsize=0,
                        width=8)
        style.configure("Horizontal.TScrollbar",
                        background=palette["button"],
                        troughcolor=bg, borderwidth=0, arrowsize=0,
                        width=8)
        style.configure("TSeparator", background=palette.get("border",
                                                             panel))
        style.configure("TNotebook", background=bg, borderwidth=0)
        style.configure("TNotebook.Tab", background=palette["button"],
                        foreground=fg, padding=(14, 6))
        style.map("TNotebook.Tab", background=[("selected", panel)])

    # ---------- 外壳：侧栏 + 顶栏 + 页面区 + 状态栏 ----------
    def _build(self) -> None:
        tk, ttk = self.tk, self.ttk
        root = self.root
        palette = self._palette
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)

        # 左侧导航栏
        self._sidebar = tk.Frame(root, width=198,
                                 bg=palette.get("sidebar", BG))
        self._sidebar.grid(row=0, column=0, sticky="nsew")
        self._sidebar.grid_propagate(False)
        self._build_sidebar_head()

        # 右侧主区
        main = ttk.Frame(root)
        main.grid(row=0, column=1, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)

        topbar = ttk.Frame(main)
        topbar.grid(row=0, column=0, sticky="ew", padx=22, pady=(16, 2))
        self._page_title = ttk.Label(topbar, text="",
                                     style="Title.TLabel")
        self._page_title.pack(side="left")
        self._login_badge = tk.Frame(
            topbar, bg=palette["panel"],
            highlightbackground=palette.get("border", PANEL),
            highlightthickness=1)
        self._login_badge.pack(side="right")
        self._login_dot = tk.Label(self._login_badge, text="●",
                                   bg=palette["panel"],
                                   fg=palette["muted"],
                                   font=self._font(8))
        self._login_dot.pack(side="left", padx=(10, 4), pady=5)
        self.login_status = tk.Label(
            self._login_badge, text=self._t("not_logged_in"),
            bg=palette["panel"], fg=palette["muted"],
            font=self._font(9))
        self.login_status.pack(side="left", padx=(0, 12), pady=5)

        # 页面宿主：各 _build_*_tab 以 notebook.add(tab, text=) 注册
        host = ttk.Frame(main)
        host.grid(row=1, column=0, sticky="nsew", padx=22, pady=(8, 6))
        host.columnconfigure(0, weight=1)
        host.rowconfigure(0, weight=1)
        self._host = host
        host.add = self._register_page  # type: ignore[attr-defined]

        # 底部状态栏
        statusbar = tk.Frame(main, bg=palette.get("sidebar", BG),
                             height=28)
        statusbar.grid(row=2, column=0, sticky="ew")
        statusbar.grid_propagate(False)
        from . import __version__
        self._status_left = tk.Label(
            statusbar, text="✦ Aetheris", bg=palette.get("sidebar", BG),
            fg=palette["muted"], font=self._font(9))
        self._status_left.pack(side="left", padx=14)
        self._status_right = tk.Label(
            statusbar, text=f"v{__version__}",
            bg=palette.get("sidebar", BG), fg=palette["muted"],
            font=self._font(9))
        self._status_right.pack(side="right", padx=14)
        self._statusbar = statusbar

        # 注册全部页面（内容逻辑不变）
        self._build_home_tab(host)
        self._build_launch_tab(host)
        self._build_content_tab(host)
        self._build_instances_tab(host)
        self._build_backup_tab(host)
        self._build_servers_tab(host)
        self._build_crash_tab(host)
        self._build_screenshots_tab(host)
        self._build_options_tab(host)
        self._build_datapacks_tab(host)
        self._build_modpack_tab(host)
        self._build_download_tab(host)
        self._build_account_tab(host)
        self._build_logs_tab(host)
        self._build_performance_tab(host)
        self._build_update_tab(host)
        self._build_lan_tab(host)

        self._build_nav()
        self.show_page("home")
        self._apply_theme()

    def _build_sidebar_head(self) -> None:
        tk = self.tk
        palette = self._palette
        sidebar_bg = palette.get("sidebar", BG)
        head = tk.Frame(self._sidebar, bg=sidebar_bg)
        head.pack(fill="x", padx=16, pady=(8, 0))
        self._logo = tk.Canvas(head, width=42, height=42, bg=sidebar_bg,
                               highlightthickness=0)
        self._logo.pack(side="left")
        self._draw_logo()
        name_box = tk.Frame(head, bg=sidebar_bg)
        name_box.pack(side="left", padx=(10, 0))
        self._brand_label = tk.Label(name_box, text="Aetheris",
                                     bg=sidebar_bg, fg=palette["fg"],
                                     font=self._font(16, bold=True))
        self._brand_label.pack(anchor="w")
        from . import __version__
        self._brand_sub = tk.Label(
            name_box, text=f"以太启动器 · v{__version__}",
            bg=sidebar_bg, fg=palette["muted"], font=self._font(8))
        self._brand_sub.pack(anchor="w")
        # 渐变分隔线
        self._logo_line = tk.Canvas(self._sidebar, height=2,
                                    bg=sidebar_bg,
                                    highlightthickness=0)
        self._logo_line.pack(fill="x", padx=16, pady=(6, 2))
        self._logo_line.bind("<Configure>",
                             lambda _e: self._draw_logo_line())

    def _draw_logo(self) -> None:
        """Canvas 绘制以太星芒：菱形 + 四芒星 + 中心光点。"""
        palette = self._palette
        c = self._logo
        c.configure(bg=palette.get("sidebar", BG))
        c.delete("all")
        accent, accent2 = palette["accent"], palette.get("accent2",
                                                         ACCENT2)
        # 外菱形（渐变感：左右两半不同色）
        c.create_polygon(21, 2, 40, 21, 21, 21, fill=accent, outline="")
        c.create_polygon(21, 2, 2, 21, 21, 21,
                         fill=_lerp_color(accent, accent2, 0.45),
                         outline="")
        c.create_polygon(2, 21, 21, 40, 21, 21, fill=accent2, outline="")
        c.create_polygon(40, 21, 21, 40, 21, 21,
                         fill=_lerp_color(accent, accent2, 0.7),
                         outline="")
        # 四芒星（深色镂空）
        c.create_polygon(21, 10, 23.5, 18.5, 32, 21, 23.5, 23.5,
                         21, 32, 18.5, 23.5, 10, 21, 18.5, 18.5,
                         fill=palette.get("sidebar", BG), outline="")
        c.create_oval(19, 19, 23, 23, fill="white", outline="")

    def _draw_logo_line(self) -> None:
        palette = self._palette
        c = self._logo_line
        width = max(c.winfo_width(), 2)
        c.configure(bg=palette.get("sidebar", BG))
        c.delete("all")
        for x in range(width):
            color = _lerp_color(palette["accent"],
                                palette.get("accent2", ACCENT2),
                                x / max(width - 1, 1))
            c.create_line(x, 0, x, 2, fill=color)

    def _register_page(self, frame, text="") -> None:
        key = ""
        for name in ("home", "launch", "content", "instances", "worlds",
                     "servers", "crash", "screenshots", "options",
                     "datapacks", "modpack", "download", "account",
                     "logs", "performance", "update", "lan"):
            if text == self._t(f"tab_{name}"):
                key = name
                break
        if not key:
            key = f"page{len(self._pages)}"
        frame.grid(row=0, column=0, sticky="nsew")
        frame.grid_remove()
        try:
            frame.configure(padding=(2, 2))
        except Exception:
            pass
        self._pages[key] = frame
        self._page_titles[key] = text or key

    def _build_nav(self) -> None:
        tk, ttk = self.tk, self.ttk
        palette = self._palette
        sidebar_bg = palette.get("sidebar", BG)
        canvas = tk.Canvas(self._sidebar, bg=sidebar_bg,
                           highlightthickness=0, borderwidth=0)
        canvas.pack(fill="both", expand=True, padx=(8, 4), pady=(0, 4))
        inner = tk.Frame(canvas, bg=sidebar_bg)
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: canvas.configure(
            scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(
            window, width=e.width))

        def _wheel(event):
            canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        canvas.bind("<MouseWheel>", _wheel)
        inner.bind("<MouseWheel>", _wheel)
        self._nav_canvas, self._nav_inner = canvas, inner

        for group_name, items in NAV_GROUPS:
            header = tk.Label(inner, text=group_name, bg=sidebar_bg,
                              fg=palette["muted"], font=self._font(8,
                                                                   bold=True),
                              anchor="w")
            header.pack(fill="x", padx=(12, 0), pady=(6, 2))
            header.bind("<MouseWheel>", _wheel)
            for key, icon in items:
                if key not in self._pages:
                    continue
                item = tk.Frame(inner, bg=sidebar_bg, cursor="hand2")
                item.pack(fill="x", pady=0)
                bar = tk.Frame(item, width=3, bg=sidebar_bg)
                bar.pack(side="left", fill="y")
                icon_label = tk.Label(item, text=icon, width=2,
                                      bg=sidebar_bg,
                                      fg=palette["muted"],
                                      font=self._font(10))
                icon_label.pack(side="left", padx=(8, 2), pady=3)
                text_label = tk.Label(
                    item, text=self._page_titles.get(key, key),
                    bg=sidebar_bg, fg=palette["muted"],
                    font=self._font(10), anchor="w")
                text_label.pack(side="left", pady=3)
                self._nav_items[key] = {"frame": item, "bar": bar,
                                        "icon": icon_label,
                                        "text": text_label}
                for widget in (item, bar, icon_label, text_label):
                    widget.bind("<Button-1>",
                                lambda _e, k=key: self.show_page(k))
                    widget.bind("<Enter>",
                                lambda _e, k=key: self._nav_hover(k,
                                                                  True))
                    widget.bind("<Leave>",
                                lambda _e, k=key: self._nav_hover(k,
                                                                  False))
                    widget.bind("<MouseWheel>", _wheel)

    def _nav_hover(self, key: str, hover: bool) -> None:
        if key == self._current_page:
            return
        palette = self._palette
        bg = palette.get("nav_hover", palette["panel"]) if hover \
            else palette.get("sidebar", BG)
        item = self._nav_items.get(key)
        if not item:
            return
        for part in ("frame", "icon", "text"):
            item[part].configure(bg=bg)
        item["bar"].configure(bg=bg)
        item["text"].configure(
            fg=palette["fg"] if hover else palette["muted"])

    def _refresh_nav(self) -> None:
        palette = self._palette
        sidebar_bg = palette.get("sidebar", BG)
        for key, item in self._nav_items.items():
            selected = key == self._current_page
            bg = palette.get("nav_active", palette["panel"]) \
                if selected else sidebar_bg
            item["frame"].configure(bg=bg)
            item["bar"].configure(
                bg=palette.get("accent2", ACCENT2) if selected
                else sidebar_bg)
            item["icon"].configure(
                bg=bg, fg=palette.get("accent2", ACCENT2) if selected
                else palette["muted"])
            item["text"].configure(
                bg=bg, fg=palette["fg"] if selected
                else palette["muted"],
                font=self._font(10, bold=selected))

    def show_page(self, key: str) -> None:
        if key not in self._pages:
            return
        for page_key, frame in self._pages.items():
            if page_key == key:
                frame.grid()
            else:
                frame.grid_remove()
        self._current_page = key
        self._page_title.configure(
            text=self._page_titles.get(key, key))
        self._refresh_nav()

    # ---------- 卡片助手 ----------
    def _card(self, parent, title: str = "", expand=False):
        """面板色卡片（描边），返回 (外框, 内容框)。"""
        tk, ttk = self.tk, self.ttk
        palette = self._palette
        outer = tk.Frame(parent, bg=palette["panel"],
                         highlightbackground=palette.get("border",
                                                         PANEL),
                         highlightthickness=1)
        inner = ttk.Frame(outer, style="Card.TFrame")
        inner.pack(fill="both", expand=True, padx=16, pady=10)
        if title:
            ttk.Label(inner, text=title,
                      style="CardHeading.TLabel").pack(anchor="w",
                                                       pady=(0, 6))
        return outer, inner

    def _card_label(self, parent, text="", muted=False, **kw):
        style = "CardMuted.TLabel" if muted else "Card.TLabel"
        return self.ttk.Label(parent, text=text, style=style, **kw)

    # ---------- 启动页 ----------
    def _build_launch_tab(self, host) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(host)
        host.add(tab, text=self._t("tab_launch"))
        tab.columnconfigure(0, weight=0)
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(0, weight=1)

        left = ttk.Frame(tab)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        right = ttk.Frame(tab)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)

        # 左卡 1：版本与加载器
        card, body = self._card(left, "版本与加载器")
        card.pack(fill="x", pady=(0, 10))
        self._card_label(body, self._t("game_version"),
                         muted=True).pack(anchor="w")
        self.version_var = tk.StringVar(value=self.cfg.selected_version)
        self.version_box = ttk.Combobox(body,
                                        textvariable=self.version_var,
                                        width=24, state="readonly")
        self.version_box.pack(anchor="w", fill="x", pady=(4, 6))
        self.snapshot_var = tk.BooleanVar(value=self.cfg.show_snapshots)
        ttk.Checkbutton(body, text=self._t("show_snapshots"),
                        style="Card.TCheckbutton",
                        variable=self.snapshot_var,
                        command=self._apply_version_filter).pack(
                            anchor="w", pady=(2, 0))
        ttk.Button(body, text=self._t("refresh_versions"),
                   command=lambda: self.refresh_versions(
                       force=True)).pack(anchor="w", pady=(6, 8))
        self.java_label = self._card_label(
            body, "Java：检测中…", muted=True, wraplength=230)
        self.java_label.pack(anchor="w", pady=(0, 6))
        java_row = ttk.Frame(body, style="Card.TFrame")
        java_row.pack(anchor="w", pady=(0, 10))
        self.java_major_var = tk.StringVar(value="21")
        ttk.Combobox(java_row, textvariable=self.java_major_var,
                     width=5, state="readonly",
                     values=["8", "17", "21"]).pack(side="left")
        ttk.Button(java_row, text=self._t("download_java"),
                   command=self.download_java_async).pack(
                       side="left", padx=(6, 0))
        self._card_label(body, self._t("mod_loader"),
                         muted=True).pack(anchor="w")
        self.loader_var = tk.StringVar(value=self.cfg.loader or "vanilla")
        ttk.Combobox(body, textvariable=self.loader_var, width=24,
                     state="readonly",
                     values=["vanilla", "fabric", "forge", "neoforge",
                             "quilt", "optifine",
                             "liteloader"]).pack(anchor="w", fill="x",
                                                 pady=(4, 4))
        self._card_label(body, self._t("loader_version_hint"),
                         muted=True).pack(anchor="w")
        self.loader_version_var = tk.StringVar(
            value=self.cfg.loader_version)
        ttk.Entry(body, textvariable=self.loader_version_var).pack(
            anchor="w", fill="x", pady=(2, 6))
        ttk.Button(body, text=self._t("install_loader"),
                   command=self.install_loader_async).pack(anchor="w")

        # 左卡 2：账号
        card2, body2 = self._card(left, self._t("ms_login"))
        card2.pack(fill="x")
        self._card_label(body2, "Azure Client ID（见 README）",
                         muted=True).pack(anchor="w", pady=(0, 2))
        self.client_id_var = tk.StringVar(value=self.cfg.client_id)
        ttk.Entry(body2, textvariable=self.client_id_var).pack(
            anchor="w", fill="x")
        ttk.Button(body2, text=self._t("login_ms"),
                   command=self.login_async).pack(anchor="w",
                                                  pady=(8, 5))
        self._card_label(
            body2,
            "未配置 Client ID 无法登录；不支持离线/盗版启动。",
            muted=True, wraplength=240).pack(anchor="w")

        # 右卡 1：设置
        card3, body3 = self._card(right, self._t("settings"))
        card3.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        mem_row = ttk.Frame(body3, style="Card.TFrame")
        mem_row.pack(fill="x", pady=(0, 2))
        self._card_label(mem_row, self._t("memory")).pack(side="left")
        self.memory_var = tk.IntVar(value=self.cfg.memory_mb)
        self.memory_label = self._card_label(
            mem_row, f"{self.cfg.memory_mb} MB")
        self.memory_label.pack(side="right")
        ttk.Scale(body3, from_=512, to=16384, variable=self.memory_var,
                  command=self._on_memory).pack(fill="x")
        self._card_label(body3, self._t("game_dir")).pack(
            anchor="w", pady=(12, 2))
        dir_row = ttk.Frame(body3, style="Card.TFrame")
        dir_row.pack(fill="x")
        self.game_dir_var = tk.StringVar(value=self.cfg.game_dir)
        ttk.Entry(dir_row, textvariable=self.game_dir_var).pack(
            side="left", fill="x", expand=True)
        ttk.Button(dir_row, text=self._t("browse"),
                   command=self._browse_dir).pack(side="left",
                                                  padx=(8, 0))
        self._card_label(body3, self._t("java_path")).pack(
            anchor="w", pady=(12, 2))
        self.java_var = tk.StringVar(value=self.cfg.java_path)
        ttk.Entry(body3, textvariable=self.java_var).pack(fill="x")
        self._card_label(body3, self._t("extra_jvm")).pack(
            anchor="w", pady=(12, 2))
        self.jvm_var = tk.StringVar(value=self.cfg.jvm_args)
        ttk.Entry(body3, textvariable=self.jvm_var).pack(fill="x")

        # 右卡 2：操作 + 进度 + 日志
        card4, body4 = self._card(right)
        card4.grid(row=1, column=0, sticky="nsew")
        body4.columnconfigure(0, weight=1)
        body4.rowconfigure(3, weight=1)
        btn_row = ttk.Frame(body4, style="Card.TFrame")
        btn_row.grid(row=0, column=0, sticky="ew")
        self.install_btn = ttk.Button(btn_row,
                                      text=self._t("install_repair"),
                                      command=self.install_async)
        self.install_btn.pack(side="left", pady=6)
        palette = self._palette
        self.launch_btn = GradientButton(
            btn_row, self._t("launch_game"), self.launch_async,
            color1=palette["accent"],
            color2=palette.get("accent2", ACCENT2),
            font=self._font(14, bold=True), bg=palette["panel"])
        self.launch_btn.pack(side="right")
        self.progress = ttk.Progressbar(body4, mode="determinate",
                                        maximum=100)
        self.progress.grid(row=1, column=0, sticky="ew", pady=(10, 4))
        self.progress_label = self._card_label(
            body4, self._t("ready"), muted=True)
        self.progress_label.grid(row=2, column=0, sticky="w")
        log_frame = ttk.Frame(body4, style="Card.TFrame")
        log_frame.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
        self.log_text = tk.Text(
            log_frame, height=8, bg=palette["log_bg"],
            fg=palette["log_fg"], insertbackground=palette["fg"],
            borderwidth=0, highlightthickness=0,
            font=("TkFixedFont", 9), state="disabled")
        scrollbar = ttk.Scrollbar(log_frame,
                                  command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    # ---------- 小工具 ----------
    def log(self, message: str) -> None:
        self.events.put(("log", message))

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.install_btn.configure(state=state)
        self.launch_btn.configure(state=state)

    def _poll_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "log":
                    self.log_text.configure(state="normal")
                    self.log_text.insert("end", str(payload) + "\n")
                    self.log_text.see("end")
                    self.log_text.configure(state="disabled")
                elif kind == "progress":
                    done, total, msg = payload
                    pct = int(done * 100 / total) if total else 0
                    self.progress.configure(value=pct)
                    self.progress_label.configure(text=f"{pct}%  {msg}")
                elif kind == "versions":
                    self.manifest = payload
                    self._apply_version_filter()
                elif kind == "login":
                    self.profile = payload
                    self.login_status.configure(text=f"已登录：{payload.name}")
                    self._login_dot.configure(
                        fg=self._palette.get("accent2", ACCENT2))
                elif kind == "java":
                    self.java_label.configure(text=payload)
                elif kind == "busy":
                    self._set_busy(payload)
                elif kind == "status":
                    self.progress_label.configure(text=str(payload))
                elif kind == "call":
                    payload()
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def _collect_config(self) -> LauncherConfig:
        cfg = self.cfg
        cfg.game_dir = self.game_dir_var.get().strip() or cfg.game_dir
        cfg.memory_mb = int(self.memory_var.get())
        cfg.java_path = self.java_var.get().strip()
        cfg.jvm_args = self.jvm_var.get().strip()
        cfg.client_id = self.client_id_var.get().strip()
        cfg.selected_version = self.version_var.get().strip()
        cfg.loader = self.loader_var.get().strip() or "vanilla"
        cfg.loader_version = self.loader_version_var.get().strip()
        cfg.show_snapshots = bool(self.snapshot_var.get())
        if hasattr(self, "source_var"):
            cfg.download_source = self.source_var.get().strip() or "official"
        if hasattr(self, "language_var"):
            cfg.language = self.language_var.get().strip() or "zh"
        if hasattr(self, "jvm_preset_var"):
            cfg.jvm_preset = self.jvm_preset_var.get().strip() or "default"
        if hasattr(self, "threads_var"):
            try:
                cfg.download_threads = int(self.threads_var.get())
            except Exception:
                pass
        cfg.validate()
        from .download import set_download_source
        set_download_source(cfg.download_source)
        try:
            cfg.save()
        except OSError as exc:
            self.log(f"保存配置失败：{exc}")
        return cfg

    def _on_memory(self, _value=None) -> None:
        # 滑杆吸附到 256MB 档位
        mb = int(round(self.memory_var.get() / 256) * 256)
        self.memory_var.set(mb)
        self.memory_label.configure(text=f"{mb} MB")

    def _browse_dir(self) -> None:
        from tkinter import filedialog
        chosen = filedialog.askdirectory(initialdir=self.game_dir_var.get() or None)
        if chosen:
            self.game_dir_var.set(chosen)

    def _apply_version_filter(self) -> None:
        if not self.manifest:
            return
        versions = self.manifest.filter(show_snapshots=self.snapshot_var.get())
        ids = [v.id for v in versions]
        # 已安装的加载器版本（fabric-loader-… / …-forge-…）也可选
        try:
            versions_dir = Path(self.game_dir_var.get()) / "versions"
            installed = sorted(
                p.name for p in versions_dir.iterdir()
                if p.is_dir() and (p / f"{p.name}.json").is_file())
            ids = [i for i in installed if i not in ids] + ids
        except OSError:
            pass
        self.version_box.configure(values=ids)
        current = self.version_var.get()
        if current not in ids and ids:
            latest = (self.manifest.latest_snapshot if self.snapshot_var.get()
                      else self.manifest.latest_release)
            self.version_var.set(latest if latest in ids else ids[0])

    def _run_async(self, fn) -> None:
        def wrapper() -> None:
            self.events.put(("busy", True))
            try:
                fn()
            except AuthError as exc:
                self.log(f"登录失败：{exc}")
            except Exception as exc:  # GUI 里统一兜底展示
                self.log(f"出错：{exc}")
            finally:
                self.events.put(("busy", False))
        threading.Thread(target=wrapper, daemon=True).start()

    # ---------- 功能 ----------
    def refresh_versions(self, force: bool = False) -> None:
        cfg = self._collect_config() if hasattr(self, "version_var") else self.cfg

        def work() -> None:
            manifest = fetch_manifest(cfg.game_path,
                                      max_age_seconds=0 if force else 3600,
                                      source=cfg.download_source)
            self.events.put(("versions", manifest))
            self.log(f"版本列表已更新：最新正式版 {manifest.latest_release}，"
                     f"最新快照 {manifest.latest_snapshot}")
        self._run_async(work)

    def _detect_java_async(self) -> None:
        def work() -> None:
            info = find_java(self.cfg.java_path)
            text = (f"Java：{info.version}\n{info.path}" if info
                    else "Java：未检测到，请安装对应版本 Java\n（较新版本需要 21+）")
            self.events.put(("java", text))
        threading.Thread(target=work, daemon=True).start()

    def login_async(self) -> None:
        cfg = self._collect_config()
        if not cfg.effective_client_id():
            self.log("未配置 Azure Client ID，无法登录。"
                     "请按 README 注册应用后填入 Client ID。")
            return

        def work() -> None:
            auth = MicrosoftAuth(cfg.effective_client_id())
            profile = None
            try:
                profile = auth.login_with_stored_refresh()
            except AuthError:
                profile = None
            if profile is None:
                def show_code(dc) -> None:
                    self.log(f"请在浏览器打开 {dc.verification_uri}，"
                             f"输入代码：{dc.user_code}（等待登录…）")
                    try:
                        webbrowser.open(dc.verification_uri)
                    except Exception:
                        pass
                profile = auth.login_with_device_code(show_code)
            self.events.put(("login", profile))
            self.log(f"登录成功：{profile.masked()}")
            if not auth.store.persistent:
                self.log("提示：未安装 keyring，登录状态不会保存，下次需重新登录。")
        self._run_async(work)

    def install_async(self) -> None:
        cfg = self._collect_config()
        version = cfg.selected_version
        if not version:
            self.log("请先选择版本。")
            return

        def work() -> None:
            self.log(f"开始安装 {version}（已存在文件自动跳过）…")
            result = install_version(
                version, cfg.game_path,
                progress=lambda d, t, m: self.events.put(("progress", (d, t, m))),
                manifest=self.manifest, workers=cfg.download_threads,
                source=cfg.download_source,
                on_engine=lambda e: setattr(self, "_engine", e))
            self.log(f"安装完成：新下载 {result.downloaded} 个，"
                     f"跳过 {result.skipped} 个。")
        self._run_async(work)

    def launch_async(self, server: str | None = None) -> None:
        cfg = self._collect_config()
        version = cfg.selected_version
        if not version:
            self.log("请先选择版本。")
            return
        profile = self.profile

        def work() -> None:
            if not is_installed(cfg.game_path, version):
                self.log(f"{version} 未安装，先自动下载…")
                install_version(
                    version, cfg.game_path,
                    progress=lambda d, t, m: self.events.put(("progress", (d, t, m))),
                    manifest=self.manifest)
            version_json = load_installed_version_json(cfg.game_path, version)
            required = required_java_major(version_json)
            java = find_java(cfg.java_path, required_major=required)
            if not java:
                self.log("未检测到 Java，请安装对应版本 Java 后重试，"
                         "或在设置中填写 Java 路径。")
                return
            if required and (java.major or 0) < required:
                self.log(f"警告：该版本需要 Java {required}+，当前为 {java.version}。")
            # 账户：已登录用当前 profile；否则按当前账户档案登录
            extra_jvm: list = []
            launch_profile = profile
            if launch_profile is None:
                from .accounts import AccountStore
                account = AccountStore().active()
                if account is None:
                    self.log("请先登录 Microsoft 正版账号，"
                             "或在账户页添加账户再启动。")
                    return
                from .cli import _login_account
                launch_profile, extra_jvm = _login_account(cfg, account)
                self.events.put(("login", launch_profile))
            elif launch_profile.user_type == "mojang":
                # 已外置登录：仍需 -javaagent 注入
                from . import authlib
                from .accounts import AccountStore
                account = AccountStore().active()
                if account is not None and account.kind == "authlib":
                    jar = authlib.download_authlib_injector(cfg.game_path)
                    extra_jvm = [authlib.javaagent_arg(
                        jar, account.server_url)]
            game_directory = None
            try:
                from . import isolation
                from .instances import InstanceStore
                active = InstanceStore().active()
                if active is not None and active.isolated:
                    report = isolation.ensure_isolation(active, cfg.game_path)
                    game_directory = isolation.isolation_root(
                        active, cfg.game_path)
                    self.log(f"版本隔离：实例「{active.name}」gameDir="
                             f"{game_directory}")
            except Exception as exc:
                self.log(f"隔离检查失败（按共享目录启动）：{exc}")
            command = build_launch_command(
                version_json, cfg, launch_profile, java.path, server=server,
                game_directory=game_directory, extra_jvm_args=extra_jvm,
                java_major=java.major)
            try:  # 启动前检查只提示不阻断
                from . import performance as _perf
                _report = _perf.prelaunch_check(
                    cfg, version, java_info=java,
                    account_detail=f"已登录：{launch_profile.name}")
                for _item in _report.warnings:
                    self.log(f"启动前检查 {_item.summary()}")
            except Exception:
                pass
            self.log(f"正在启动 Minecraft {version}（Java {java.version}）…")
            import time as _time
            started = _time.monotonic()
            started_epoch = _time.time()

            def _on_start(proc) -> None:
                self._game_process = proc
                self.log(f"游戏进程 PID {proc.pid}，可在「性能/进程」"
                         "页查看运行时间或强制结束。")
                self.events.put(("call", self.refresh_process_status))

            code = launch_game(
                command, game_directory or cfg.game_path,
                on_line=self.log, on_start=_on_start, version=version,
                instance="", account=launch_profile.name)
            self.log(f"游戏已退出，退出码 {code}。")
            self.events.put(("call", self.refresh_process_status))
            if code != 0:  # 崩溃后自动提示分析
                try:
                    from . import performance as _perf
                    hint = _perf.crash_hint(
                        game_directory or cfg.game_path, code,
                        since_epoch=started_epoch)
                    if hint:
                        self.log(hint)
                except Exception:
                    pass
            try:
                from . import experience
                from .instances import InstanceStore
                active = InstanceStore().active()
                experience.record_launch(
                    version,
                    instance=active.name if active else "",
                    account=launch_profile.name,
                    started_monotonic=started, exit_code=code)
                self.events.put(("call", self.refresh_home))
            except Exception:
                pass
        self._run_async(work)

    # ---------- v0.2：加载器与 Java 下载 ----------
    def _progress_cb(self, done, total, msg):
        self.events.put(("progress", (done, total, msg)))

    def install_loader_async(self) -> None:
        cfg = self._collect_config()
        loader, game_version = cfg.loader, cfg.selected_version
        loader_version = cfg.loader_version or None
        if loader == "vanilla":
            self.log("当前是原版，无需安装加载器；请先选择 fabric/forge/neoforge/quilt/optifine/liteloader。")
            return
        if not game_version or "-" in game_version and loader != "neoforge":
            self.log("请先在版本列表选择原版游戏版本（如 1.21.4）。")
            return

        def work() -> None:
            from . import modloaders
            if loader == "fabric":
                self.log(f"正在为 {game_version} 安装 Fabric…")
                result = modloaders.install_fabric(
                    cfg.game_path, game_version,
                    loader_version=loader_version, progress=self._progress_cb)
                self.log(f"Fabric 安装完成：{result.version_id}，"
                         "已自动选中该版本，可直接启动。")
                self.events.put(("call", lambda: (
                    self.version_var.set(result.version_id),
                    self._apply_version_filter(),
                    self.version_var.set(result.version_id))))
            elif loader == "quilt":
                self.log(f"正在为 {game_version} 安装 Quilt…")
                result = modloaders.install_quilt(
                    cfg.game_path, game_version,
                    loader_version=loader_version, progress=self._progress_cb)
                self.log(f"Quilt 安装完成：{result.version_id}，"
                         "已自动选中该版本，可直接启动。")
                self.events.put(("call", lambda: (
                    self.version_var.set(result.version_id),
                    self._apply_version_filter(),
                    self.version_var.set(result.version_id))))
            elif loader == "optifine":
                java = find_java(cfg.java_path)
                if java:
                    self.log(f"正在下载 OptiFine 并运行安装器（{game_version}，"
                             "来源 BMCLAPI 镜像，安装器窗口点 Install）…")
                    modloaders.install_optifine(
                        cfg.game_path, game_version, patch=loader_version,
                        java_path=java.path, mode="installer",
                        progress=self._progress_cb)
                    self.log("OptiFine 安装器运行完成，请在版本列表选择生成的 "
                             "OptiFine 版本启动。")
                else:
                    self.log("未检测到 Java，无法运行 OptiFine 安装器；"
                             "改为把 OptiFine jar 放进 mods/ 配合 Forge 使用…")
                    path = modloaders.install_optifine(
                        cfg.game_path, game_version, patch=loader_version,
                        mode="mods", progress=self._progress_cb)
                    self.log(f"OptiFine 已放入 mods/：{path.name}，"
                             "请用 Forge 版启动。")
                self.events.put(("call", self._apply_version_filter))
            elif loader == "liteloader":
                self.log(f"正在为 {game_version} 安装 LiteLoader（旧版）…")
                result = modloaders.install_liteloader(
                    cfg.game_path, game_version,
                    loader_version=loader_version, progress=self._progress_cb)
                self.log(f"LiteLoader 安装完成：{result.version_id}，"
                         "已自动选中该版本。")
                self.events.put(("call", lambda: (
                    self.version_var.set(result.version_id),
                    self._apply_version_filter(),
                    self.version_var.set(result.version_id))))
            elif loader == "forge":
                version = loader_version
                if not version:
                    options = modloaders.list_forge_versions(game_version)
                    if not options:
                        raise RuntimeError(f"没有找到 {game_version} 的 Forge 版本")
                    version = options[0]["version"]
                java = find_java(cfg.java_path)
                self.log(f"正在下载并运行 Forge {version} installer"
                         "（需要 Java，窗口可能弹出）…")
                modloaders.install_forge(
                    cfg.game_path, game_version, version,
                    java_path=java.path if java else cfg.java_path,
                    progress=self._progress_cb)
                self.log("Forge installer 运行完成，请在版本列表选择生成的 "
                         "forge 版本启动。")
                self.events.put(("call", self._apply_version_filter))
            elif loader == "neoforge":
                version = loader_version
                if not version:
                    options = modloaders.list_neoforge_versions(game_version)
                    if not options:
                        raise RuntimeError(
                            f"没有找到 {game_version} 的 NeoForge 版本")
                    version = options[-1]  # 列表升序，取最新
                java = find_java(cfg.java_path)
                self.log(f"正在下载并运行 NeoForge {version} installer…")
                modloaders.install_neoforge(
                    cfg.game_path, version,
                    java_path=java.path if java else cfg.java_path,
                    progress=self._progress_cb)
                self.log("NeoForge installer 运行完成，请在版本列表选择生成的 "
                         "neoforge 版本启动。")
                self.events.put(("call", self._apply_version_filter))
        self._run_async(work)

    def download_java_async(self) -> None:
        cfg = self._collect_config()
        major = int(self.java_major_var.get())

        def work() -> None:
            from .java_download import download_java
            self.log(f"正在下载 Temurin JRE {major}（约 40-60 MB）…")

            def byte_progress(done, total, msg):
                if total:
                    self.events.put(("progress", (done, total, msg)))
            java_path = download_java(major, cfg.game_path / "runtimes",
                                      progress=byte_progress)
            cfg.java_path = str(java_path)
            cfg.save()
            self.events.put(("call", lambda: self.java_var.set(str(java_path))))
            self.log(f"Java {major} 已就绪并设为默认：{java_path}")
            self._detect_java_async()
        self._run_async(work)

    # ---------- v0.2：内容管理页签 ----------
    _KIND_LABELS = {"Mod": "mods", "资源包": "resourcepacks",
                    "光影包": "shaderpacks"}

    # ---------- v0.12：首页 / 主题 / 日志清理 ----------
    def _build_home_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        from . import experience
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_home"))
        tab.columnconfigure(0, weight=1)
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(1, weight=1)

        # 顶部横幅卡：公告 + 统计 + 快捷启动
        hero, hero_body = self._card(tab)
        hero.grid(row=0, column=0, columnspan=2, sticky="ew",
                  pady=(0, 12))
        self.home_bg_label = ttk.Label(hero_body, style="Card.TLabel")
        self.home_bg_label.pack(fill="x")
        ttk.Label(hero_body, text="✦ 公告", style="Section.TLabel").pack(
            anchor="w")
        self.home_announcement = self._card_label(
            hero_body, "公告加载中…", muted=True, wraplength=820,
            justify="left")
        self.home_announcement.pack(anchor="w", pady=(4, 8))
        hero_row = ttk.Frame(hero_body, style="Card.TFrame")
        hero_row.pack(fill="x")
        self.home_stats = ttk.Label(hero_row, text="",
                                    style="Stat.TLabel")
        self.home_stats.pack(side="left")
        ttk.Button(hero_row, text="▶ 前往启动",
                   style="Accent.TButton",
                   command=lambda: self.show_page("launch")).pack(
                       side="right")

        # 中排：最近游玩 / 实例 卡片
        card_l, body_l = self._card(tab, "最近游玩")
        card_l.grid(row=1, column=0, sticky="nsew", padx=(0, 6),
                    pady=(0, 12))
        self.home_recent = tk.Listbox(
            body_l, height=7, bg=self._palette["log_bg"],
            fg=self._palette["fg"], borderwidth=0,
            highlightthickness=0, selectbackground=self._palette["accent"],
            font=self._font(10), activestyle="none")
        self.home_recent.pack(fill="both", expand=True)
        card_r, body_r = self._card(tab, self._t("tab_instances"))
        card_r.grid(row=1, column=1, sticky="nsew", padx=(6, 0),
                    pady=(0, 12))
        self.home_instances = tk.Listbox(
            body_r, height=7, bg=self._palette["log_bg"],
            fg=self._palette["fg"], borderwidth=0,
            highlightthickness=0, selectbackground=self._palette["accent"],
            font=self._font(10), activestyle="none")
        self.home_instances.pack(fill="both", expand=True)

        # 底排：已装版本 + 主题设置卡
        card_b, body_b = self._card(tab)
        card_b.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.home_versions = self._card_label(
            body_b, "", muted=True, wraplength=820)
        self.home_versions.pack(anchor="w", pady=(0, 10))
        theme = experience.Theme.from_config(self.cfg)
        trow = ttk.Frame(body_b, style="Card.TFrame")
        trow.pack(fill="x")
        self._card_label(trow, "主题").pack(side="left")
        self.theme_mode_var = tk.StringVar(value=theme.mode)
        ttk.Combobox(trow, textvariable=self.theme_mode_var, width=8,
                     state="readonly",
                     values=["dark", "light"]).pack(side="left",
                                                    padx=(6, 10))
        self._card_label(trow, "强调色").pack(side="left")
        self.theme_accent_var = tk.StringVar(value=theme.accent)
        ttk.Combobox(
            trow, textvariable=self.theme_accent_var, width=13,
            values=list(experience.ACCENT_PRESETS.values())
            + list(experience.ACCENT_PRESETS.keys())).pack(
                side="left", padx=(6, 10))
        self._card_label(trow, "背景图").pack(side="left")
        self.theme_bg_var = tk.StringVar(value=theme.background_image)
        ttk.Entry(trow, textvariable=self.theme_bg_var,
                  width=22).pack(side="left", padx=(6, 4))
        ttk.Button(trow, text=self._t("browse"),
                   command=self._browse_background).pack(side="left")
        ttk.Button(trow, text="应用主题",
                   command=self.apply_theme_from_ui).pack(
                       side="left", padx=(8, 0))
        brow = ttk.Frame(body_b, style="Card.TFrame")
        brow.pack(fill="x", pady=(10, 0))
        ttk.Button(brow, text="刷新首页",
                   command=lambda: self.refresh_home()).pack(side="left")
        ttk.Button(brow, text="联网获取公告（GitHub Release）",
                   command=lambda: self.refresh_home(online=True)).pack(
                       side="left", padx=(8, 0))
        self._card_label(
            brow, "背景图 PNG/GIF；公告读 NOTICE.md。",
            muted=True).pack(side="left", padx=(12, 0))
        self.refresh_home()

    def refresh_home(self, online: bool = False) -> None:
        cfg = self._collect_config() if hasattr(self, "version_var") \
            else self.cfg

        def work() -> None:
            from . import experience
            dashboard = experience.build_dashboard(
                cfg, online_announcement=online)
            self.events.put(("call", lambda: self._show_dashboard(
                dashboard)))
        self._run_async(work)

    def _show_dashboard(self, dashboard) -> None:
        ann = dashboard.announcement
        self.home_announcement.configure(
            text=f"公告（{ann.source}）：{ann.title}"
                 + (f"\n{ann.body[:400]}" if ann.body else ""))
        self.home_stats.configure(
            text=f"启动 {dashboard.stats.get('total_launches', 0)} 次，"
                 f"累计游玩约 "
                 f"{dashboard.stats.get('total_play_hours', 0)} 小时"
                 f"（平均单次 "
                 f"{dashboard.stats.get('average_minutes', 0)} 分钟）")
        self.home_recent.delete(0, "end")
        for record in dashboard.recent:
            self.home_recent.insert("end", record.summary())
        if not dashboard.recent:
            self.home_recent.insert("end", "（暂无启动记录）")
        self.home_instances.delete(0, "end")
        for card in dashboard.instances:
            self.home_instances.insert(
                "end",
                f"{card['name']}{'（当前）' if card['active'] else ''}  "
                f"{card['game_version'] or '?'}  {card['loader']}  "
                f"Mod {card['mods']} 个"
                + (f"  游玩 {card.get('play_hours', 0)} 小时"
                   if card.get("play_seconds") else ""))
        if not dashboard.instances:
            self.home_instances.insert("end", "（暂无实例）")
        self.home_versions.configure(
            text="已安装版本：" + ("、".join(dashboard.installed_versions)
                                   or "（无）"))
        self._apply_background_image()

    def _browse_background(self) -> None:
        from tkinter import filedialog
        chosen = filedialog.askopenfilename(
            title="选择背景图（PNG/GIF）",
            filetypes=[("图片", "*.png *.gif")])
        if chosen:
            self.theme_bg_var.set(chosen)

    def apply_theme_from_ui(self) -> None:
        from . import experience
        theme = experience.Theme(
            mode=self.theme_mode_var.get(),
            accent=self.theme_accent_var.get(),
            background_image=self.theme_bg_var.get()).validate()
        self.theme_accent_var.set(theme.accent)
        theme.apply_to_config(self.cfg)
        try:
            self.cfg.save()
        except OSError as exc:
            self.log(f"保存主题失败：{exc}")
            return
        self._apply_theme()
        self.log(f"主题已应用：{theme.mode}，强调色 {theme.accent}"
                 + (f"，背景图 {theme.background_image}"
                    if theme.background_image else ""))

    def _apply_theme(self) -> None:
        """按当前配置主题刷新 ttk 样式 + 原生 Listbox/Text 配色。"""
        from . import experience
        palette = experience.Theme.from_config(self.cfg).palette()
        self._palette = palette
        self.root.configure(bg=palette["bg"])
        self._styles()
        stack = [self.root]
        while stack:
            widget = stack.pop()
            stack.extend(widget.winfo_children())
            if isinstance(widget, (self.tk.Listbox, self.tk.Text)):
                try:
                    widget.configure(
                        bg=palette["log_bg"], fg=palette["log_fg"],
                        insertbackground=palette["fg"],
                        highlightthickness=0, borderwidth=0,
                        selectbackground=palette["accent"],
                        selectforeground="white")
                except Exception:
                    pass
        self._refresh_shell_theme()
        self._apply_background_image()

    def _refresh_shell_theme(self) -> None:
        palette = self._palette
        sidebar_bg = palette.get('sidebar', palette['bg'])
        for widget in (getattr(self, '_sidebar', None),
                       getattr(self, '_statusbar', None)):
            if widget is not None:
                widget.configure(bg=sidebar_bg)
        stack = [self._sidebar] if hasattr(self, '_sidebar') else []
        while stack:
            widget = stack.pop()
            stack.extend(widget.winfo_children())
            if isinstance(widget, (self.tk.Frame, self.tk.Label,
                                   self.tk.Canvas)):
                try:
                    widget.configure(bg=sidebar_bg)
                except Exception:
                    pass
        if hasattr(self, '_brand_label'):
            self._brand_label.configure(fg=palette['fg'])
            self._brand_sub.configure(fg=palette['muted'])
            self._draw_logo()
            self._draw_logo_line()
        if hasattr(self, '_login_badge'):
            self._login_badge.configure(
                bg=palette['panel'],
                highlightbackground=palette.get('border',
                                                palette['panel']))
            self._login_dot.configure(bg=palette['panel'])
            self.login_status.configure(bg=palette['panel'],
                                        fg=palette['muted'])
        if hasattr(self, '_status_left'):
            for label in (self._status_left, self._status_right):
                label.configure(bg=sidebar_bg, fg=palette['muted'])
        if hasattr(self, 'launch_btn') and hasattr(
                self.launch_btn, 'set_colors'):
            self.launch_btn.set_colors(
                palette['accent'], palette.get('accent2', ACCENT2),
                palette['panel'])
        self._refresh_nav()

    def _apply_background_image(self) -> None:
        if not hasattr(self, "home_bg_label"):
            return
        from . import experience
        path = experience.Theme.from_config(self.cfg).background_path()
        self._bg_image = None
        if path is None:
            self.home_bg_label.configure(image="", text="")
            return
        try:
            image = self.tk.PhotoImage(file=str(path))
            while image.width() > 880 and image.width() > 1:
                image = image.subsample(2, 2)
            self._bg_image = image
            self.home_bg_label.configure(image=image, text="")
        except Exception as exc:
            self.home_bg_label.configure(
                image="", text=f"背景图无法加载（仅支持 PNG/GIF）：{exc}")

    def _build_logs_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_logs"))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        ttk.Button(row, text="刷新日志列表",
                   command=self.refresh_logs).pack(side="left")
        ttk.Label(row, text="关键词").pack(side="left", padx=(12, 4))
        self.log_keyword_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.log_keyword_var, width=18).pack(
            side="left")
        ttk.Label(row, text="级别").pack(side="left", padx=(10, 4))
        self.log_level_var = tk.StringVar(value="")
        ttk.Combobox(row, textvariable=self.log_level_var, width=9,
                     state="readonly",
                     values=["", "ERROR", "WARN", "INFO"]).pack(side="left")
        ttk.Button(row, text="查看选中",
                   command=self.view_log).pack(side="left", padx=(10, 0))
        ttk.Button(row, text="导出脱敏…",
                   command=self.export_log_ui).pack(side="left", padx=(6, 0))
        self.log_list = tk.Listbox(tab, height=7, bg=BG, fg=FG,
                                   borderwidth=0, highlightthickness=0)
        self.log_list.pack(fill="x")
        self._log_files: list = []
        frame = ttk.Frame(tab)
        frame.pack(fill="both", expand=True, pady=(6, 6))
        self.log_view = tk.Text(frame, height=9, bg=BG,
                                fg="#c9d1d9", borderwidth=0,
                                font=("TkFixedFont", 9), state="disabled")
        scrollbar = ttk.Scrollbar(frame, command=self.log_view.yview)
        self.log_view.configure(yscrollcommand=scrollbar.set)
        self.log_view.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        crow = ttk.Frame(tab)
        crow.pack(fill="x", pady=(2, 6))
        ttk.Label(crow, text="垃圾清理：早于").pack(side="left")
        self.cleanup_days_var = tk.IntVar(value=30)
        ttk.Spinbox(crow, textvariable=self.cleanup_days_var, from_=0,
                    to=3650, width=6).pack(side="left", padx=(4, 4))
        ttk.Label(crow, text="天").pack(side="left")
        ttk.Button(crow, text="扫描",
                   command=self.scan_cleanup_ui).pack(
                       side="left", padx=(10, 0))
        ttk.Button(crow, text="全选",
                   command=lambda: self.cleanup_list.select_set(
                       0, "end")).pack(side="left", padx=(6, 0))
        ttk.Button(crow, text="清理选中…",
                   command=self.clean_selected_ui).pack(
                       side="left", padx=(6, 0))
        self.cleanup_status = ttk.Label(
            crow, text="仅旧日志/崩溃报告/.part/缓存，存档不受影响",
            style="Muted.TLabel")
        self.cleanup_status.pack(side="left", padx=(12, 0))
        self.cleanup_list = tk.Listbox(
            tab, height=6, bg=BG, fg=FG, borderwidth=0,
            highlightthickness=0, selectmode="extended")
        self.cleanup_list.pack(fill="x", pady=(0, 8))
        self._cleanup_items: list = []
        self.refresh_logs()

    def refresh_logs(self) -> None:
        cfg = self._collect_config() if hasattr(self, "version_var") \
            else self.cfg
        from . import experience
        self._log_files = experience.list_logs(cfg.game_path)
        self.log_list.delete(0, "end")
        for entry in self._log_files:
            self.log_list.insert("end", entry.summary())
        if not self._log_files:
            self.log_list.insert("end", "（暂无日志）")

    def _selected_log(self):
        sel = self.log_list.curselection()
        return self._log_files[sel[0]] if sel and self._log_files else None

    def view_log(self) -> None:
        entry = self._selected_log()
        if entry is None:
            self.log("请先选择日志文件。")
            return
        from . import experience
        try:
            lines = experience.read_log(
                entry.path, tail_lines=500,
                keyword=self.log_keyword_var.get().strip(),
                level=self.log_level_var.get())
        except RuntimeError as exc:
            self.log(str(exc))
            return
        self.log_view.configure(state="normal")
        self.log_view.delete("1.0", "end")
        self.log_view.insert("end", "\n".join(lines) or "（无匹配行）")
        self.log_view.configure(state="disabled")

    def export_log_ui(self) -> None:
        entry = self._selected_log()
        if entry is None:
            self.log("请先选择日志文件。")
            return
        from tkinter import filedialog
        chosen = filedialog.asksaveasfilename(
            title="导出脱敏日志", defaultextension=".log",
            initialfile="aetheris-log-export.log")
        if not chosen:
            return
        from . import experience
        info = experience.export_log(
            entry.path, chosen,
            keyword=self.log_keyword_var.get().strip(),
            level=self.log_level_var.get())
        self.log(f"已导出脱敏日志：{info['path']}（{info['lines']} 行）")

    def scan_cleanup_ui(self) -> None:
        cfg = self._collect_config()
        from . import experience
        scan = experience.scan_cleanup(
            cfg.game_path, older_than_days=float(
                self.cleanup_days_var.get()))
        self._cleanup_items = scan.items
        self.cleanup_list.delete(0, "end")
        for item in scan.items:
            self.cleanup_list.insert("end", item.summary())
        self.cleanup_status.configure(text=scan.summary().splitlines()[0])
        self.log(scan.summary())

    def clean_selected_ui(self) -> None:
        sel = self.cleanup_list.curselection()
        if not sel:
            self.log("请先扫描并勾选（多选）要清理的项。")
            return
        from tkinter import messagebox
        items = [self._cleanup_items[i] for i in sel]
        total = sum(item.size for item in items)
        from .experience import human_size
        if not messagebox.askyesno(
                "确认清理",
                f"删除选中的 {len(items)} 项（{human_size(total)}）？\n"
                "仅限旧日志/崩溃报告/.part/缓存，存档与版本文件不受影响。"):
            return
        cfg = self._collect_config()
        from . import experience
        result = experience.clean_items(
            [item.path for item in items], cfg.game_path)
        self.log(f"已清理 {len(result['deleted'])} 项，释放 "
                 f"{human_size(result['freed_bytes'])}"
                 + (f"；拒绝 {len(result['refused'])} 项"
                    if result["refused"] else ""))
        self.scan_cleanup_ui()
        self.refresh_logs()

    def refresh_download_tasks(self) -> None:
        from . import experience
        batches = experience.DownloadTaskRegistry().batches()
        self.download_task_list.delete(0, "end")
        engine = getattr(self, "_engine", None)
        if engine is not None:
            try:
                snapshot = engine.snapshot()
                self.download_task_list.insert(
                    "end", f"[进行中] {snapshot.describe()}")
                for task in engine.tasks()[:50]:
                    self.download_task_list.insert(
                        "end", f"    [{task.status}] {task.label}")
            except Exception:
                pass
        for batch in batches:
            self.download_task_list.insert("end", batch.summary())
        if not batches and engine is None:
            self.download_task_list.insert(
                "end", "（暂无下载任务记录，安装/修复后自动记录）")

    def _clear_download_tasks(self) -> None:
        from . import experience
        experience.DownloadTaskRegistry().clear()
        self.refresh_download_tasks()
        self.log("下载任务记录已清空。")

    def _build_content_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_content"))
        top = ttk.Frame(tab)
        top.pack(fill="x", pady=(8, 6))
        self.content_kind_var = tk.StringVar(value="Mod")
        ttk.Combobox(top, textvariable=self.content_kind_var, width=10,
                     state="readonly",
                     values=list(self._KIND_LABELS)).pack(side="left")
        for text, cmd in (("刷新", self.refresh_content),
                          ("导入本地文件…", self.import_content_async),
                          ("启用/禁用", self.toggle_content),
                          ("删除", self.delete_content),
                          ("检查依赖", self.check_mods_async)):
            ttk.Button(top, text=text, command=cmd).pack(side="left",
                                                         padx=(8, 0))
        self.content_list = tk.Listbox(tab, height=9, bg=BG, fg=FG,
                                       borderwidth=0, highlightthickness=0)
        self.content_list.pack(fill="both", expand=True)
        self._content_items: list = []

        search_row = ttk.Frame(tab)
        search_row.pack(fill="x", pady=(10, 6))
        ttk.Label(search_row, text="Modrinth 搜索").pack(side="left")
        self.modrinth_query_var = tk.StringVar()
        ttk.Entry(search_row, textvariable=self.modrinth_query_var).pack(
            side="left", fill="x", expand=True, padx=(8, 8))
        ttk.Button(search_row, text="搜索",
                   command=self.search_modrinth_async).pack(side="left")
        ttk.Button(search_row, text="下载选中",
                   command=self.download_modrinth_async).pack(side="left",
                                                              padx=(8, 0))
        self.modrinth_list = tk.Listbox(tab, height=7, bg=BG, fg=FG,
                                        borderwidth=0, highlightthickness=0)
        self.modrinth_list.pack(fill="both", expand=True)
        self._modrinth_hits: list = []
        self.refresh_content()

    def _content_kind(self) -> str:
        return self._KIND_LABELS[self.content_kind_var.get()]

    def refresh_content(self) -> None:
        from .content import list_content
        cfg = self._collect_config()
        self._content_items = list_content(cfg.game_path, self._content_kind())
        self.content_list.delete(0, "end")
        for item in self._content_items:
            state = "启用" if item.enabled else "禁用"
            self.content_list.insert(
                "end", f"[{state}] {item.name}  ({item.size / 1024:.0f} KB)")

    def _selected_content(self):
        sel = self.content_list.curselection()
        return self._content_items[sel[0]] if sel else None

    def import_content_async(self) -> None:
        from tkinter import filedialog
        kind = self._content_kind()
        ext = "*.jar" if kind == "mods" else "*.zip"
        chosen = filedialog.askopenfilename(filetypes=[("内容文件", ext)])
        if not chosen:
            return
        cfg = self._collect_config()

        def work() -> None:
            from .content import import_content
            dest = import_content(cfg.game_path, kind, Path(chosen))
            self.log(f"已导入：{dest.name}")
            self.events.put(("call", self.refresh_content))
        self._run_async(work)

    def toggle_content(self) -> None:
        item = self._selected_content()
        if item is None:
            self.log("请先在列表中选择一个文件。")
            return
        from .content import toggle_content
        try:
            dest = toggle_content(item.path)
            self.log(f"已{'禁用' if dest.name.endswith('.disabled') else '启用'}："
                     f"{item.name}")
        except Exception as exc:
            self.log(f"出错：{exc}")
        self.refresh_content()

    def delete_content(self) -> None:
        item = self._selected_content()
        if item is None:
            self.log("请先在列表中选择一个文件。")
            return
        from tkinter import messagebox
        if not messagebox.askyesno("删除", f"确定删除 {item.name}？"):
            return
        from .content import delete_content
        delete_content(item.path)
        self.log(f"已删除：{item.name}")
        self.refresh_content()

    def search_modrinth_async(self) -> None:
        cfg = self._collect_config()
        query = self.modrinth_query_var.get().strip()
        if not query:
            self.log("请输入搜索关键词。")
            return
        kind = self._content_kind()
        project_type = {"mods": "mod", "resourcepacks": "resourcepack",
                        "shaderpacks": "shader"}[kind]
        game_version = cfg.selected_version
        # 加载器版本 id 里提取游戏版本不靠谱，仅原版 id 时传版本过滤
        if "-" in game_version:
            game_version = None
        loader = cfg.loader if cfg.loader != "vanilla" else None

        def work() -> None:
            from .content import search_modrinth
            hits = search_modrinth(query, game_version=game_version,
                                   loader=loader, project_type=project_type)
            self._modrinth_hits = hits

            def show() -> None:
                self.modrinth_list.delete(0, "end")
                for hit in hits:
                    self.modrinth_list.insert(
                        "end", f"{hit['title']}  ({hit['slug']})  "
                               f"下载量 {hit.get('downloads', 0)}")
                if not hits:
                    self.log("Modrinth 没有找到匹配项目（试试放宽版本/加载器）。")
            self.events.put(("call", show))
        self._run_async(work)

    def download_modrinth_async(self) -> None:
        sel = self.modrinth_list.curselection()
        if not sel:
            self.log("请先搜索并选择一个项目。")
            return
        hit = self._modrinth_hits[sel[0]]
        cfg = self._collect_config()
        game_version = cfg.selected_version
        if "-" in game_version:
            game_version = None
        loader = cfg.loader if cfg.loader != "vanilla" else None
        kind = self._content_kind()

        def work() -> None:
            from .content import download_modrinth
            dest = download_modrinth(hit, cfg.game_path,
                                     game_version=game_version, loader=loader,
                                     kind=kind)
            self.log(f"下载完成：{dest.name}（重启游戏后生效）")
            self.events.put(("call", self.refresh_content))
        self._run_async(work)

    # ---------- v0.2：实例页签 ----------
    def _build_instances_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_instances"))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        ttk.Label(row, text="实例名称").pack(side="left")
        self.instance_name_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.instance_name_var, width=24).pack(
            side="left", padx=(8, 8))
        for text, cmd in (("保存当前设置为实例", self.save_instance),
                          ("切换到选中实例", self.use_instance),
                          ("删除选中", self.delete_instance),
                          ("刷新", self.refresh_instances)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        ttk.Label(tab, text="实例保存游戏版本、加载器、内存与游戏目录，"
                            "切换后自动应用到「启动」页。",
                  style="Muted.TLabel").pack(anchor="w")
        iso_row = ttk.Frame(tab)
        iso_row.pack(fill="x", pady=(6, 0))
        self.instance_isolated_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            iso_row, text="版本隔离（独立 mods/saves/config/resourcepacks/shaderpacks）",
            variable=self.instance_isolated_var).pack(side="left")
        self.instance_migrate_var = tk.StringVar(value="none")
        ttk.Combobox(iso_row, textvariable=self.instance_migrate_var,
                     width=10, state="readonly",
                     values=["none", "copy", "move"]).pack(side="left", padx=(8, 4))
        ttk.Button(iso_row, text="应用隔离到选中实例",
                   command=self.apply_isolation).pack(side="left")
        io_row = ttk.Frame(tab)
        io_row.pack(fill="x", pady=(6, 0))
        ttk.Label(io_row, text="导入/导出：").pack(side="left")
        for text, cmd in (
                ("导入实例（目录）…", self.import_instance_dir),
                ("导入实例（zip）…", self.import_instance_zip),
                ("导出选中为 mrpack…", self.export_instance_mrpack),
                ("导出启动脚本…", self.export_instance_script)):
            ttk.Button(io_row, text=text, command=cmd).pack(
                side="left", padx=(6, 0))
        ttk.Label(tab, text="导入支持 PCL2 / HMCL / Prism / MultiMC / "
                            "普通 .minecraft；导出 mrpack 为 overrides "
                            "方式，脚本只含 token 占位符。",
                  style="Muted.TLabel").pack(anchor="w", pady=(4, 0))
        self.instance_list = tk.Listbox(tab, height=12, bg=BG, fg=FG,
                                        borderwidth=0, highlightthickness=0)
        self.instance_list.pack(fill="both", expand=True, pady=(6, 0))
        self._instances: list = []
        self.refresh_instances()

    def refresh_instances(self) -> None:
        from .instances import InstanceStore
        store = InstanceStore()
        active = store.active()
        self._instances = store.list()
        self.instance_list.delete(0, "end")
        for inst in self._instances:
            mark = "（当前）" if active and active.name == inst.name else ""
            iso = "  隔离" if getattr(inst, "isolated", False) else ""
            self.instance_list.insert(
                "end", f"{inst.name}{mark}  {inst.game_version}  "
                       f"{inst.loader}  {inst.memory_mb} MB{iso}")

    def save_instance(self) -> None:
        name = self.instance_name_var.get().strip()
        if not name:
            self.log("请先填写实例名称。")
            return
        cfg = self._collect_config()
        from .instances import Instance, InstanceStore
        store = InstanceStore()
        store.add(Instance(name=name, game_version=cfg.selected_version,
                           loader=cfg.loader,
                           loader_version=cfg.loader_version,
                           game_dir="", memory_mb=cfg.memory_mb,
                           java_path=cfg.java_path, jvm_args=cfg.jvm_args,
                           isolated=bool(self.instance_isolated_var.get())),
                  overwrite=True)
        self.log(f"实例已保存：{name}")
        self.refresh_instances()

    def _selected_instance(self):
        sel = self.instance_list.curselection()
        return self._instances[sel[0]] if sel else None

    def use_instance(self) -> None:
        inst = self._selected_instance()
        if inst is None:
            self.log("请先选择一个实例。")
            return
        from .instances import InstanceStore
        InstanceStore().set_active(inst.name)
        self.version_var.set(inst.version_id())
        self.loader_var.set(inst.loader)
        self.loader_version_var.set(inst.loader_version)
        self.memory_var.set(inst.memory_mb)
        self._on_memory()
        if inst.game_dir:
            self.game_dir_var.set(inst.game_dir)
        if inst.java_path:
            self.java_var.set(inst.java_path)
        self.jvm_var.set(inst.jvm_args)
        self._collect_config()
        self.log(f"已切换到实例：{inst.name}")
        self.refresh_instances()
        self.refresh_content()
        self.refresh_backup()

    def apply_isolation(self) -> None:
        inst = self._selected_instance()
        if inst is None:
            self.log("请先选择一个实例。")
            return
        cfg = self._collect_config()
        migrate = self.instance_migrate_var.get()

        def work() -> None:
            from . import isolation
            from .instances import InstanceStore
            store = InstanceStore()
            current = store.get(inst.name)
            current.isolated = bool(self.instance_isolated_var.get())
            store.update(current)
            report = isolation.ensure_isolation(
                current, cfg.game_path, migrate=migrate)
            self.log(report.summary())
            self.events.put(("call", self.refresh_instances))
        self._run_async(work)

    # ---------- v0.11：实例导入/导出 ----------
    def _import_instance_from(self, path: str) -> None:
        cfg = self._collect_config()

        def work() -> None:
            from . import porting
            candidates = porting.detect_import_source(path) \
                if not path.lower().endswith(".zip") else None
            if candidates:
                for i, candidate in enumerate(candidates):
                    self.log(f"识别到候选 {i}：{candidate.summary()}")
                if len(candidates) > 1:
                    self.log("多个候选时 GUI 默认导入第 0 个；"
                             "其余请用 CLI instances import --index N。")
            result = porting.import_instance(
                path, cfg.game_path, overwrite=False)
            self.log(result.summary())
            self.events.put(("call", self.refresh_instances))
        self._run_async(work)

    def import_instance_dir(self) -> None:
        from tkinter import filedialog
        chosen = filedialog.askdirectory(
            title="选择 PCL2/HMCL/Prism/.minecraft 目录")
        if chosen:
            self._import_instance_from(chosen)

    def import_instance_zip(self) -> None:
        from tkinter import filedialog
        chosen = filedialog.askopenfilename(
            title="选择实例 zip", filetypes=[("zip", "*.zip")])
        if chosen:
            self._import_instance_from(chosen)

    def export_instance_mrpack(self) -> None:
        inst = self._selected_instance()
        if inst is None:
            self.log("请先选择要导出的实例。")
            return
        from tkinter import filedialog
        chosen = filedialog.asksaveasfilename(
            title="导出 mrpack", defaultextension=".mrpack",
            initialfile=f"{inst.name}.mrpack",
            filetypes=[("Modrinth 整合包", "*.mrpack")])
        if not chosen:
            return
        cfg = self._collect_config()

        def work() -> None:
            from . import porting
            info = porting.export_mrpack(inst, cfg.game_path, chosen)
            self.log(f"已导出 mrpack：{info['path']}"
                     f"（overrides 文件 {info['files']} 个）")
            self.log(f"说明：{info['note']}")
        self._run_async(work)

    def export_instance_script(self) -> None:
        inst = self._selected_instance()
        if inst is None:
            self.log("请先选择要导出的实例。")
            return
        from tkinter import filedialog
        chosen = filedialog.asksaveasfilename(
            title="导出启动脚本（.bat 或 .sh）",
            initialfile=f"launch-{inst.name}.bat",
            filetypes=[("Windows 脚本", "*.bat"), ("Shell 脚本", "*.sh")])
        if not chosen:
            return
        cfg = self._collect_config()

        def work() -> None:
            from . import porting
            info = porting.export_launch_script(inst, cfg.game_path, chosen)
            self.log(f"已导出启动脚本：{info['path']}")
            self.log(f"说明：{info['note']}")
        self._run_async(work)

    def delete_instance(self) -> None:
        inst = self._selected_instance()
        if inst is None:
            self.log("请先选择一个实例。")
            return
        from .instances import InstanceStore
        InstanceStore().remove(inst.name)
        self.log(f"实例已删除：{inst.name}")
        self.refresh_instances()

    # ---------- v0.2：存档备份页签 ----------
    def _build_backup_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_worlds"))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        for text, cmd in (("备份选中世界", self.backup_world_async),
                          ("恢复选中备份", self.restore_backup_async),
                          ("删除选中备份", self.delete_backup),
                          ("刷新", self.refresh_backup)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        row2 = ttk.Frame(tab)
        row2.pack(fill="x", pady=(0, 6))
        for text, cmd in (("世界信息（种子/版本）", self.show_world_info),
                          ("玩家统计", self.show_world_stats),
                          ("复制世界", self.copy_world_gui),
                          ("重命名", self.rename_world_gui),
                          ("删除世界", self.delete_world_gui)):
            ttk.Button(row2, text=text, command=cmd).pack(side="left",
                                                          padx=(0, 8))
        ttk.Label(tab, text="世界存档（saves，含版本/模式/种子）").pack(
            anchor="w")
        self.world_list = tk.Listbox(tab, height=6, bg=BG, fg=FG,
                                     borderwidth=0, highlightthickness=0)
        self.world_list.pack(fill="both", expand=True)
        self.world_list.bind(
            "<<ListboxSelect>>", lambda _e: self.show_world_info())
        ttk.Label(tab, text="世界信息 / 玩家统计").pack(anchor="w",
                                                        pady=(8, 0))
        self.world_info_text = tk.Text(
            tab, height=7, bg=BG, fg="#c9d1d9",
            insertbackground=FG, borderwidth=0,
            font=("TkFixedFont", 9), state="disabled")
        self.world_info_text.pack(fill="both", expand=True)
        ttk.Label(tab, text="备份（backups，恢复前会自动备份当前世界）").pack(
            anchor="w", pady=(8, 0))
        self.backup_list = tk.Listbox(tab, height=5, bg=BG, fg=FG,
                                      borderwidth=0, highlightthickness=0)
        self.backup_list.pack(fill="both", expand=True)
        self._worlds: list = []
        self._backups: list = []
        self.refresh_backup()

    def _selected_world(self) -> str | None:
        sel = self.world_list.curselection()
        if not sel:
            self.log("请先选择一个世界。")
            return None
        return self._worlds[sel[0]]["name"]

    def _show_world_text(self, text: str) -> None:
        self.world_info_text.configure(state="normal")
        self.world_info_text.delete("1.0", "end")
        self.world_info_text.insert("end", text)
        self.world_info_text.configure(state="disabled")

    def show_world_info(self) -> None:
        sel = self.world_list.curselection()
        if not sel:
            return
        world = self._worlds[sel[0]]["name"]
        cfg = self._collect_config()
        try:
            from . import worlds
            self._show_world_text(
                worlds.world_info(cfg.game_path, world).summary())
        except Exception as exc:
            self._show_world_text(f"世界「{world}」level.dat 解析失败：{exc}")

    def show_world_stats(self) -> None:
        world = self._selected_world()
        if not world:
            return
        cfg = self._collect_config()
        try:
            from . import worlds
            self._show_world_text(worlds.format_player_stats(
                worlds.player_stats(cfg.game_path, world)))
        except Exception as exc:
            self._show_world_text(f"玩家统计读取失败：{exc}")

    def copy_world_gui(self) -> None:
        world = self._selected_world()
        if not world:
            return
        from tkinter import simpledialog
        new_name = simpledialog.askstring(
            "复制世界", f"把「{world}」复制为：",
            initialvalue=f"{world} 副本", parent=self.root)
        if not new_name:
            return
        cfg = self._collect_config()

        def work() -> None:
            from . import worlds
            result = worlds.copy_world(cfg.game_path, world, new_name)
            self.log(f"已复制世界：{result['source']} → {result['world']}")
            self.events.put(("call", self.refresh_backup))
        self._run_async(work)

    def rename_world_gui(self) -> None:
        world = self._selected_world()
        if not world:
            return
        from tkinter import simpledialog
        new_name = simpledialog.askstring(
            "重命名世界", f"把「{world}」重命名为：",
            initialvalue=world, parent=self.root)
        if not new_name or new_name == world:
            return
        cfg = self._collect_config()

        def work() -> None:
            from . import worlds
            result = worlds.rename_world(cfg.game_path, world, new_name)
            self.log(f"已重命名世界：{result['source']} → {result['world']}"
                     + ("" if result["level_name_updated"]
                        else "（level.dat 世界名同步失败）"))
            self.events.put(("call", self.refresh_backup))
        self._run_async(work)

    def delete_world_gui(self) -> None:
        world = self._selected_world()
        if not world:
            return
        from tkinter import messagebox
        if not messagebox.askyesno(
                "删除世界",
                f"确定删除世界「{world}」吗？\n"
                "删除前会自动 zip 备份到 backups/，可从备份恢复。"):
            return
        cfg = self._collect_config()

        def work() -> None:
            from . import worlds
            result = worlds.delete_world(
                cfg.game_path, world, confirm=True, backup_first=True)
            self.log(f"已删除世界 {result['world']}，"
                     f"备份：{result['backup_path']}")
            self.events.put(("call", self.refresh_backup))
        self._run_async(work)

    def refresh_backup(self) -> None:
        from .backup import list_backups, list_worlds
        cfg = self._collect_config()
        self._worlds = list_worlds(cfg.game_path)
        self._backups = list_backups(cfg.game_path)
        self.world_list.delete(0, "end")
        for world in self._worlds:
            line = f"{world['name']}  ({world['size'] / 1048576:.1f} MB)"
            try:
                from . import worlds
                info = worlds.world_info(cfg.game_path, world["name"])
                line += (f"  {info.version_name or '?'}"
                         f"  {info.game_type_label}"
                         + (f"  种子 {info.seed}"
                            if info.seed is not None else ""))
            except Exception:
                line += "  （level.dat 无法解析）"
            self.world_list.insert("end", line)
        self.backup_list.delete(0, "end")
        for item in self._backups:
            self.backup_list.insert(
                "end", f"{item['name']}  ({item['size'] / 1048576:.1f} MB)")

    def backup_world_async(self) -> None:
        sel = self.world_list.curselection()
        if not sel:
            self.log("请先选择一个世界。")
            return
        world = self._worlds[sel[0]]["name"]
        cfg = self._collect_config()

        def work() -> None:
            from .backup import backup_world
            path = backup_world(cfg.game_path, world)
            self.log(f"备份完成：{path.name}")
            self.events.put(("call", self.refresh_backup))
        self._run_async(work)

    def restore_backup_async(self) -> None:
        sel = self.backup_list.curselection()
        if not sel:
            self.log("请先选择一个备份。")
            return
        item = self._backups[sel[0]]
        from tkinter import messagebox
        if not messagebox.askyesno(
                "恢复备份",
                f"用 {item['name']} 覆盖当前世界？\n"
                "覆盖前会自动备份当前世界。"):
            return
        cfg = self._collect_config()

        def work() -> None:
            from .backup import restore_backup
            path = restore_backup(cfg.game_path, item["path"], overwrite=True)
            self.log(f"恢复完成：{path}")
            self.events.put(("call", self.refresh_backup))
        self._run_async(work)

    def delete_backup(self) -> None:
        sel = self.backup_list.curselection()
        if not sel:
            self.log("请先选择一个备份。")
            return
        from .backup import delete_backup
        delete_backup(self._backups[sel[0]]["path"])
        self.log("备份已删除。")
        self.refresh_backup()

    # ---------- 服务器列表 / 延迟页签 ----------
    def _build_servers_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_servers"))
        form = ttk.Frame(tab)
        form.pack(fill="x", pady=(8, 6))
        ttk.Label(form, text="名称").pack(side="left")
        self.server_name_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.server_name_var, width=18).pack(
            side="left", padx=(4, 10))
        ttk.Label(form, text="地址 host[:port]").pack(side="left")
        self.server_addr_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.server_addr_var, width=30).pack(
            side="left", padx=(4, 10))
        ttk.Button(form, text="添加收藏",
                   command=self.add_server).pack(side="left")
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(0, 6))
        for text, cmd in (("检测全部延迟", self.ping_servers_async),
                          ("一键加入选中服务器", self.join_server),
                          ("删除选中", self.delete_server),
                          ("刷新", self.refresh_servers)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        self.server_list = tk.Listbox(tab, height=14, bg=BG, fg=FG,
                                      borderwidth=0, highlightthickness=0)
        self.server_list.pack(fill="both", expand=True)
        self._server_entries: list = []
        self.refresh_servers()

    def refresh_servers(self, statuses=None) -> None:
        from .servers import ServerStore
        self._server_entries = ServerStore().list()
        self.server_list.delete(0, "end")
        if not self._server_entries:
            self.server_list.insert("end", "（暂无收藏，在上方填写名称和地址添加）")
            return
        for i, entry in enumerate(self._server_entries):
            line = (f"[{entry.group}] " if getattr(entry, "group", "") else "") + f"{entry.name}    {entry.address}"
            if statuses and i < len(statuses):
                st = statuses[i]
                if st.online:
                    latency = (f"{st.latency_ms:.0f} ms"
                               if st.latency_ms is not None else "延迟未知")
                    players = (f"  玩家 {st.players_online}/{st.players_max}"
                               if st.players_online is not None else "")
                    motd = st.motd.splitlines()[0] if st.motd else ""
                    line += f"    ● 在线 {latency}{players}  {st.version_name}  {motd}"
                else:
                    line += f"    ○ 离线：{st.error}"
            self.server_list.insert("end", line)

    def _selected_server(self):
        sel = self.server_list.curselection()
        if not sel or sel[0] >= len(self._server_entries):
            self.log("请先选择一个收藏服务器。")
            return None
        return self._server_entries[sel[0]]

    def add_server(self) -> None:
        from .servers import ServerError, ServerStore
        try:
            entry = ServerStore().add(self.server_name_var.get(),
                                      self.server_addr_var.get(),
                                      overwrite=True)
        except ServerError as exc:
            self.log(f"添加服务器失败：{exc}")
            return
        self.log(f"已收藏服务器：{entry.name}（{entry.address}）")
        self.server_name_var.set("")
        self.server_addr_var.set("")
        self.refresh_servers()

    def delete_server(self) -> None:
        entry = self._selected_server()
        if entry is None:
            return
        from .servers import ServerStore
        ServerStore().remove(entry.name)
        self.log(f"已删除收藏服务器：{entry.name}")
        self.refresh_servers()

    def ping_servers_async(self) -> None:
        from .servers import ServerStore, ping_many
        entries = ServerStore().list()
        if not entries:
            self.log("暂无收藏服务器。")
            return

        def work() -> None:
            self.log(f"正在检测 {len(entries)} 个服务器延迟…")
            statuses = ping_many([e.address for e in entries])
            for entry, status in zip(entries, statuses):
                self.log(f"{entry.name}：{status.summary()}")
            self.events.put(("call", lambda: self.refresh_servers(statuses)))
        self._run_async(work)

    def join_server(self) -> None:
        entry = self._selected_server()
        if entry is None:
            return
        self.log(f"准备加入服务器 {entry.name}（{entry.address}）…")
        self.launch_async(server=entry.address)

    # ---------- 崩溃日志分析页签 ----------
    def _build_crash_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_crash"))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        for text, cmd in (("分析最新崩溃", self.analyze_latest_crash),
                          ("分析选中日志", self.analyze_selected_crash),
                          ("刷新列表", self.refresh_crash_files)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        ttk.Label(row, text="本地规则分析，不上传日志；证据自动隐藏 token",
                  style="Muted.TLabel").pack(side="left", padx=(8, 0))
        self.crash_list = tk.Listbox(tab, height=7, bg=BG, fg=FG,
                                     borderwidth=0, highlightthickness=0)
        self.crash_list.pack(fill="x", pady=(0, 6))
        self.crash_list.bind("<Double-Button-1>",
                             lambda _e: self.analyze_selected_crash())
        frame = ttk.Frame(tab)
        frame.pack(fill="both", expand=True)
        self.crash_text = tk.Text(frame, bg=BG, fg="#c9d1d9",
                                  insertbackground=FG, borderwidth=0,
                                  font=("TkFixedFont", 9), wrap="word",
                                  state="disabled")
        scrollbar = ttk.Scrollbar(frame, command=self.crash_text.yview)
        self.crash_text.configure(yscrollcommand=scrollbar.set)
        self.crash_text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self._crash_files: list = []
        self.refresh_crash_files()

    def _game_path(self) -> Path:
        return Path(self.game_dir_var.get()).expanduser()

    def refresh_crash_files(self) -> None:
        from .crash import list_crash_files
        self._crash_files = list_crash_files(self._game_path())
        self.crash_list.delete(0, "end")
        if not self._crash_files:
            self.crash_list.insert(
                "end", "（没找到崩溃报告或日志，确认游戏目录后点刷新）")
            return
        for item in self._crash_files:
            self.crash_list.insert("end", item.label())

    def _show_crash_report(self, text: str) -> None:
        self.crash_text.configure(state="normal")
        self.crash_text.delete("1.0", "end")
        self.crash_text.insert("end", text)
        self.crash_text.configure(state="disabled")

    def analyze_latest_crash(self) -> None:
        from .crash import CrashError, analyze_latest, format_report
        try:
            report = analyze_latest(self._game_path())
        except CrashError as exc:
            self._show_crash_report(str(exc))
            return
        self.refresh_crash_files()
        self._show_crash_report(format_report(report))
        self.log("已分析最新崩溃日志（见「崩溃分析」页签）。")

    def analyze_selected_crash(self) -> None:
        sel = self.crash_list.curselection()
        if not sel or sel[0] >= len(self._crash_files):
            self.log("请先选择一个日志文件。")
            return
        from .crash import CrashError, analyze_file, format_report
        item = self._crash_files[sel[0]]
        try:
            report = analyze_file(item.path)
        except CrashError as exc:
            self._show_crash_report(str(exc))
            return
        self._show_crash_report(format_report(report))


    # ---------- 截图页签 ----------
    def _build_screenshots_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_screenshots"))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        for text, cmd in (("刷新", self.refresh_screenshots),
                          ("删除选中", self.delete_screenshot),
                          ("打开截图目录", self.open_screenshots_dir)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        body = ttk.Frame(tab)
        body.pack(fill="both", expand=True)
        self.screenshot_list = tk.Listbox(body, bg=BG, fg=FG,
                                          borderwidth=0,
                                          highlightthickness=0)
        self.screenshot_list.pack(side="left", fill="both", expand=True)
        self.screenshot_list.bind("<<ListboxSelect>>",
                                  lambda _e: self._show_screenshot_detail())
        side = ttk.Frame(body)
        side.pack(side="left", fill="y", padx=(12, 0))
        self.screenshot_detail = ttk.Label(
            side, text="选择一张截图查看详情", style="Muted.TLabel",
            wraplength=300, justify="left")
        self.screenshot_detail.pack(anchor="w")
        self.screenshot_preview = ttk.Label(side, text="")
        self.screenshot_preview.pack(anchor="w", pady=(8, 0))
        self._screenshots: list = []
        self._screenshot_photo = None
        self.refresh_screenshots()

    def refresh_screenshots(self) -> None:
        from .screenshots import list_screenshots
        cfg = self._collect_config()
        self._screenshots = list_screenshots(cfg.game_path)
        self.screenshot_list.delete(0, "end")
        if not self._screenshots:
            self.screenshot_list.insert(
                "end", "（暂无截图，游戏里按 F2 截图后点刷新）")
            self.screenshot_detail.configure(text="选择一张截图查看详情")
            self.screenshot_preview.configure(image="", text="")
            self._screenshot_photo = None
            return
        for item in self._screenshots:
            self.screenshot_list.insert("end", item.label())

    def _selected_screenshot(self):
        sel = self.screenshot_list.curselection()
        if not sel or sel[0] >= len(self._screenshots):
            return None
        return self._screenshots[sel[0]]

    def _show_screenshot_detail(self) -> None:
        from .screenshots import format_size
        item = self._selected_screenshot()
        if item is None:
            return
        self.screenshot_detail.configure(
            text=f"{item.name}\n尺寸：{item.dimensions}\n"
                 f"大小：{format_size(item.size)}\n"
                 f"时间：{item.modified_text()}")
        # 预览：Tk PhotoImage 原生支持 PNG；JPEG/损坏图容错只显详情
        self._screenshot_photo = None
        self.screenshot_preview.configure(image="", text="")
        if item.format != "png":
            self.screenshot_preview.configure(
                text="（JPEG 暂不支持预览，点「打开截图目录」查看）")
            return
        try:
            photo = self.tk.PhotoImage(file=str(item.path))
            factor = 1
            while (photo.width() // (factor + 1) >= 320
                   or photo.height() // (factor + 1) >= 240):
                factor += 1
                if factor > 16:
                    break
            if factor > 1:
                photo = photo.subsample(factor, factor)
            self._screenshot_photo = photo
            self.screenshot_preview.configure(image=photo, text="")
        except Exception as exc:
            self.screenshot_preview.configure(text=f"（预览失败：{exc}）")

    def delete_screenshot(self) -> None:
        item = self._selected_screenshot()
        if item is None:
            self.log("请先选择一张截图。")
            return
        from tkinter import messagebox
        if not messagebox.askyesno("删除截图", f"确定删除 {item.name}？"):
            return
        from .screenshots import delete_screenshot
        try:
            delete_screenshot(self._collect_config().game_path, item.path)
        except Exception as exc:
            self.log(f"删除截图失败：{exc}")
            return
        self.log(f"已删除截图：{item.name}")
        self.refresh_screenshots()

    def open_screenshots_dir(self) -> None:
        from .screenshots import open_screenshots_dir
        try:
            directory = open_screenshots_dir(
                self._collect_config().game_path)
            self.log(f"已打开截图目录：{directory}")
        except Exception as exc:
            self.log(f"打开截图目录失败：{exc}")

    # ---------- 游戏设置页签 ----------
    def _build_options_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        from .options import KNOWN_OPTIONS
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_options"))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        for text, cmd in (("重新载入", self.refresh_options),
                          ("保存设置", self.save_options),
                          ("恢复备份", self.restore_options_backup)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        self.options_status = ttk.Label(row, text="", style="Muted.TLabel")
        self.options_status.pack(side="left", padx=(8, 0))
        ttk.Label(tab, text="修改 options.txt 常用设置；保存前自动备份为 "
                            "options.txt.bak，未知键原样保留。"
                            "建议在游戏关闭时修改。",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 6))
        form = ttk.Frame(tab)
        form.pack(fill="both", expand=True)
        self._option_vars: dict = {}
        self._option_specs = list(KNOWN_OPTIONS)
        # 两列排布，25 项设置一屏放得下
        per_column = (len(self._option_specs) + 1) // 2
        for index, spec in enumerate(self._option_specs):
            column, row_index = divmod(index, per_column)
            base_col = column * 2
            label_text = spec.label
            if spec.description:
                label_text += f"（{spec.description}）"
            ttk.Label(form, text=label_text, wraplength=190).grid(
                row=row_index, column=base_col, sticky="w",
                padx=(0 if column == 0 else 24, 8), pady=2)
            if spec.type == "bool":
                var = tk.BooleanVar(value=spec.default == "true")
                widget = ttk.Checkbutton(form, variable=var)
            elif spec.type == "enum":
                var = tk.StringVar(value=spec.default)
                widget = ttk.Combobox(
                    form, textvariable=var, width=14,
                    state="normal" if spec.key == "lang" else "readonly",
                    values=list(spec.choices))
            else:
                var = tk.StringVar(value=spec.default)
                widget = ttk.Entry(form, textvariable=var, width=14)
            self._option_vars[spec.key] = var
            widget.grid(row=row_index, column=base_col + 1,
                        sticky="w", pady=2)
        self._options_loaded: dict = {}
        self.refresh_options()

    def refresh_options(self) -> None:
        from .options import backup_path, load_options, options_path
        cfg = self._collect_config()
        options = load_options(cfg.game_path)
        self._options_loaded = {}
        for spec in self._option_specs:
            raw = options.get(spec.key)
            self._options_loaded[spec.key] = raw
            var = self._option_vars[spec.key]
            if spec.type == "bool":
                var.set((raw or spec.default).strip().strip("\"").lower()
                        in ("true", "1", "yes", "on"))
            else:
                var.set(raw if raw is not None else spec.default)
        path = options_path(cfg.game_path)
        backup = backup_path(cfg.game_path)
        hint = "有备份可恢复" if backup.is_file() else "暂无备份"
        exists = "" if path.is_file() else "（文件不存在，保存时新建）"
        self.options_status.configure(text=f"{path}{exists}；{hint}")

    def save_options(self) -> None:
        from .options import load_options, validate_value
        cfg = self._collect_config()
        options = load_options(cfg.game_path)
        changed = []
        try:
            for spec in self._option_specs:
                var = self._option_vars[spec.key]
                formatted = validate_value(spec.key, var.get())
                loaded = self._options_loaded.get(spec.key)
                if loaded is None:
                    # 未设置的键保持默认显示时不写入，避免无谓改动文件
                    if formatted == validate_value(spec.key, spec.default):
                        continue
                elif formatted == validate_value(spec.key, loaded):
                    continue
                options.set(spec.key, formatted)
                changed.append(spec.key)
        except ValueError as exc:
            self.log(f"游戏设置校验失败，未保存：{exc}")
            return
        if not changed:
            self.log("游戏设置没有改动。")
            return
        try:
            made_backup = options.save()
        except OSError as exc:
            self.log(f"保存游戏设置失败：{exc}")
            return
        self.log(f"游戏设置已保存（{len(changed)} 项："
                 f"{'、'.join(changed)}）"
                 + (f"，原文件备份：{made_backup.name}"
                    if made_backup else ""))
        self.refresh_options()

    def restore_options_backup(self) -> None:
        from .options import backup_path, restore_backup
        cfg = self._collect_config()
        if not backup_path(cfg.game_path).is_file():
            self.log("没有 options.txt.bak 备份可恢复"
                     "（保存过一次设置后才会生成）。")
            return
        from tkinter import messagebox
        if not messagebox.askyesno(
                "恢复设置备份",
                "用 options.txt.bak 覆盖当前 options.txt？"):
            return
        try:
            path = restore_backup(cfg.game_path)
        except Exception as exc:
            self.log(f"恢复设置备份失败：{exc}")
            return
        self.log(f"已恢复设置备份：{path}")
        self.refresh_options()


    def check_mods_async(self) -> None:
        if self._content_kind() != "mods":
            self.log("依赖检查针对 Mod，请先把类型切到「Mod」。")
            return
        cfg = self._collect_config()
        game_version = cfg.selected_version
        if "-" in game_version:    # 加载器版本 id 不是游戏版本
            game_version = None

        def work() -> None:
            from .modcheck import check_mods, format_report
            report = check_mods(cfg.game_path,
                                minecraft_version=game_version)
            for line in format_report(report).splitlines():
                self.log(line)
        self._run_async(work)

    # ---------- 数据包页签 ----------
    def _build_datapacks_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_datapacks"))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        ttk.Label(row, text="世界").pack(side="left")
        self.datapack_world_var = tk.StringVar()
        self.datapack_world_box = ttk.Combobox(
            row, textvariable=self.datapack_world_var, width=24,
            state="readonly")
        self.datapack_world_box.pack(side="left", padx=(6, 8))
        self.datapack_world_box.bind(
            "<<ComboboxSelected>>",
            lambda _e: self.refresh_datapacks())
        for text, cmd in (("刷新", self.refresh_datapack_worlds),
                          ("导入数据包…", self.import_datapack_async),
                          ("启用/禁用", self.toggle_datapack),
                          ("删除", self.delete_datapack)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        ttk.Label(tab, text="数据包按世界存放（saves/<世界>/datapacks），"
                            "导入后进世界可用 /datapack list 查看。",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 6))
        self.datapack_list = tk.Listbox(tab, height=14, bg=BG, fg=FG,
                                        borderwidth=0,
                                        highlightthickness=0)
        self.datapack_list.pack(fill="both", expand=True)
        self._datapacks: list = []
        self.refresh_datapack_worlds()

    def refresh_datapack_worlds(self) -> None:
        from .datapacks import list_worlds
        cfg = self._collect_config()
        names = [w["name"] for w in list_worlds(cfg.game_path)]
        self.datapack_world_box.configure(values=names)
        if self.datapack_world_var.get() not in names:
            self.datapack_world_var.set(names[0] if names else "")
        self.refresh_datapacks()

    def refresh_datapacks(self) -> None:
        from .datapacks import list_datapacks
        world = self.datapack_world_var.get()
        self.datapack_list.delete(0, "end")
        self._datapacks = []
        if not world:
            self.datapack_list.insert(
                "end", "（暂无世界存档，先进游戏创建一个世界）")
            return
        cfg = self._collect_config()
        try:
            self._datapacks = list_datapacks(cfg.game_path, world)
        except Exception as exc:
            self.datapack_list.insert("end", f"（读取失败：{exc}）")
            return
        if not self._datapacks:
            self.datapack_list.insert(
                "end", f"（世界「{world}」暂无数据包，点「导入数据包…」添加）")
            return
        for item in self._datapacks:
            self.datapack_list.insert("end", item.label())

    def _selected_datapack(self):
        sel = self.datapack_list.curselection()
        if not sel or sel[0] >= len(self._datapacks):
            self.log("请先选择一个数据包。")
            return None
        return self._datapacks[sel[0]]

    def import_datapack_async(self) -> None:
        world = self.datapack_world_var.get()
        if not world:
            self.log("暂无世界存档，无法导入数据包。")
            return
        from tkinter import filedialog
        chosen = filedialog.askopenfilename(
            filetypes=[("数据包 zip", "*.zip")])
        if not chosen:
            return
        cfg = self._collect_config()

        def work() -> None:
            from .datapacks import import_datapack
            dest = import_datapack(cfg.game_path, world, Path(chosen))
            self.log(f"已导入数据包到世界「{world}」：{dest.name}")
            self.events.put(("call", self.refresh_datapacks))
        self._run_async(work)

    def toggle_datapack(self) -> None:
        item = self._selected_datapack()
        if item is None:
            return
        from .datapacks import toggle_datapack
        try:
            dest = toggle_datapack(self._collect_config().game_path,
                                   item.world, item)
            self.log(f"已{'禁用' if dest.name.endswith('.disabled') else '启用'}"
                     f"数据包：{item.name}")
        except Exception as exc:
            self.log(f"出错：{exc}")
        self.refresh_datapacks()

    def delete_datapack(self) -> None:
        item = self._selected_datapack()
        if item is None:
            return
        from tkinter import messagebox
        if not messagebox.askyesno(
                "删除数据包",
                f"确定删除世界「{item.world}」的数据包 {item.name}？"):
            return
        from .datapacks import delete_datapack
        try:
            delete_datapack(self._collect_config().game_path,
                            item.world, item)
            self.log(f"已删除数据包：{item.name}")
        except Exception as exc:
            self.log(f"出错：{exc}")
        self.refresh_datapacks()

    # ---------- v0.7：整合包页签 ----------
    def _build_modpack_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_modpack"))
        ttk.Label(tab, text="一键安装整合包（Modrinth .mrpack / "
                            "CurseForge zip / 普通 .minecraft 结构 zip）",
                  style="Muted.TLabel").pack(anchor="w", pady=(8, 6))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(0, 6))
        self.modpack_path_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.modpack_path_var).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text="选择文件…",
                   command=self._browse_modpack).pack(side="left", padx=(6, 0))
        row2 = ttk.Frame(tab)
        row2.pack(fill="x", pady=(0, 6))
        ttk.Label(row2, text="实例名（留空用整合包名）").pack(side="left")
        self.modpack_name_var = tk.StringVar()
        ttk.Entry(row2, textvariable=self.modpack_name_var, width=24).pack(
            side="left", padx=(6, 12))
        self.modpack_no_loader_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row2, text="不自动装游戏/加载器",
                        variable=self.modpack_no_loader_var).pack(side="left")
        row3 = ttk.Frame(tab)
        row3.pack(fill="x", pady=(0, 6))
        ttk.Button(row3, text="查看信息",
                   command=self.modpack_info_async).pack(side="left")
        ttk.Button(row3, text="一键安装整合包", style="Accent.TButton",
                   command=self.modpack_install_async).pack(
                       side="left", padx=(8, 0))
        ttk.Label(tab, text="CurseForge 整合包无直链时需 API key"
                            "（环境变量 CURSEFORGE_API_KEY），否则生成"
                            "待下载清单 pending-downloads.json。",
                  style="Muted.TLabel", wraplength=760).pack(
                      anchor="w", pady=(0, 6))
        self.modpack_text = tk.Text(tab, height=12, bg=BG,
                                    fg="#c9d1d9", borderwidth=0,
                                    font=("TkFixedFont", 9),
                                    state="disabled")
        self.modpack_text.pack(fill="both", expand=True)

    def _browse_modpack(self) -> None:
        from tkinter import filedialog
        chosen = filedialog.askopenfilename(filetypes=[
            ("整合包", "*.mrpack *.zip"), ("所有文件", "*.*")])
        if chosen:
            self.modpack_path_var.set(chosen)
            self.modpack_info_async()

    def _modpack_show(self, text: str) -> None:
        def show() -> None:
            self.modpack_text.configure(state="normal")
            self.modpack_text.delete("1.0", "end")
            self.modpack_text.insert("end", text)
            self.modpack_text.configure(state="disabled")
        self.events.put(("call", show))

    def modpack_info_async(self) -> None:
        path = self.modpack_path_var.get().strip()
        if not path:
            self.log("请先选择整合包文件。")
            return

        def work() -> None:
            from . import modpack as mp
            info = mp.parse_modpack(Path(path))
            client = info.client_files()
            lines = [
                f"格式：{info.format}",
                f"名称：{info.name}  版本：{info.version or '未知'}",
                f"Minecraft：{info.minecraft_version or '未知'}  "
                f"加载器：{info.loader} {info.loader_version}",
                f"文件：共 {len(info.files)} 个（客户端需 {len(client)} 个，"
                f"可直链下载 {sum(1 for f in client if f.downloads)} 个）",
            ]
            if info.summary:
                lines.append(f"简介：{info.summary}")
            if info.overrides_dirs:
                lines.append(f"overrides：{', '.join(info.overrides_dirs)}")
            self._modpack_show("\n".join(lines))
        self._run_async(work)

    def modpack_install_async(self) -> None:
        path = self.modpack_path_var.get().strip()
        if not path:
            self.log("请先选择整合包文件。")
            return
        cfg = self._collect_config()
        name = self.modpack_name_var.get().strip() or None
        no_loader = bool(self.modpack_no_loader_var.get())

        def work() -> None:
            from . import modpack as mp
            self.log(f"开始安装整合包：{path}")
            java = find_java(cfg.java_path)
            result = mp.install_modpack(
                Path(path), cfg.game_path, instance_name=name,
                install_loader=not no_loader,
                java_path=java.path if java else cfg.java_path,
                memory_mb=cfg.memory_mb, workers=cfg.download_threads,
                source=cfg.download_source,
                curseforge_api_key=mp.curseforge_api_key_from_env(),
                progress=self._progress_cb,
                on_engine=lambda e: setattr(self, "_engine", e))
            self._modpack_show(result.summary())
            self.log(result.summary())
            self.events.put(("call", self._apply_version_filter))
        self._run_async(work)

    # ---------- v0.8：下载管理页签 ----------
    def _build_download_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_download"))
        ttk.Label(tab, text="下载源与并发（安装版本/整合包/修复共用；"
                            "中断后 .part 自动断点续传）",
                  style="Muted.TLabel").pack(anchor="w", pady=(8, 8))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(0, 6))
        ttk.Label(row, text="下载源").pack(side="left")
        self.source_var = tk.StringVar(value=self.cfg.download_source)
        ttk.Combobox(row, textvariable=self.source_var, width=16,
                     state="readonly",
                     values=["official", "bmclapi"]).pack(
                         side="left", padx=(6, 12))
        ttk.Label(row, text="official=官方，bmclapi=BMCLAPI 镜像"
                            "（国内加速；登录/Modrinth 等不走镜像）",
                  style="Muted.TLabel").pack(side="left")
        row2 = ttk.Frame(tab)
        row2.pack(fill="x", pady=(0, 6))
        ttk.Label(row2, text="并发线程").pack(side="left")
        self.threads_var = tk.IntVar(value=self.cfg.download_threads)
        ttk.Spinbox(row2, textvariable=self.threads_var, from_=1, to=64,
                    width=6).pack(side="left", padx=(6, 12))
        ttk.Button(row2, text="保存下载设置",
                   command=self._save_download_settings).pack(side="left")
        row3 = ttk.Frame(tab)
        row3.pack(fill="x", pady=(10, 6))
        ttk.Label(row3, text="文件补全与修复（按启动页所选版本校验 "
                             "client/libraries/assets）").pack(side="left")
        row4 = ttk.Frame(tab)
        row4.pack(fill="x", pady=(0, 6))
        self.repair_dry_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row4, text="只检查不下载（dry-run）",
                        variable=self.repair_dry_var).pack(side="left")
        ttk.Button(row4, text="检查 / 修复版本文件",
                   command=self.repair_async).pack(side="left", padx=(12, 0))
        row5 = ttk.Frame(tab)
        row5.pack(fill="x", pady=(10, 6))
        ttk.Label(row5, text="当前下载任务控制：").pack(side="left")
        ttk.Button(row5, text="暂停", command=self._engine_pause).pack(
            side="left", padx=(6, 0))
        ttk.Button(row5, text="继续", command=self._engine_resume).pack(
            side="left", padx=(6, 0))
        ttk.Button(row5, text="取消", command=self._engine_cancel).pack(
            side="left", padx=(6, 0))
        self.download_status = ttk.Label(
            tab, text="就绪（进度见启动页进度条与日志）",
            style="Muted.TLabel", wraplength=760)
        self.download_status.pack(anchor="w", pady=(8, 0))
        trow = ttk.Frame(tab)
        trow.pack(fill="x", pady=(12, 6))
        ttk.Label(trow, text="下载任务记录（批次状态）").pack(side="left")
        ttk.Button(trow, text="刷新",
                   command=self.refresh_download_tasks).pack(
                       side="left", padx=(10, 0))
        ttk.Button(trow, text="清空记录",
                   command=self._clear_download_tasks).pack(
                       side="left", padx=(6, 0))
        self.download_task_list = tk.Listbox(
            tab, height=9, bg=BG, fg=FG, borderwidth=0,
            highlightthickness=0)
        self.download_task_list.pack(fill="both", expand=True,
                                     pady=(0, 8))
        self._engine = None
        self.refresh_download_tasks()

    def _save_download_settings(self) -> None:
        cfg = self._collect_config()
        self.log(f"下载设置已保存：源={cfg.download_source}，"
                 f"并发线程={cfg.download_threads}")

    def _engine_pause(self) -> None:
        if getattr(self, "_engine", None) is not None:
            self._engine.pause()
            self.log("下载已暂停（点「继续」恢复）。")
        else:
            self.log("当前没有进行中的下载任务。")

    def _engine_resume(self) -> None:
        if getattr(self, "_engine", None) is not None:
            self._engine.resume()
            self.log("下载已继续。")

    def _engine_cancel(self) -> None:
        if getattr(self, "_engine", None) is not None:
            self._engine.cancel()
            self.log("正在取消下载（.part 保留，可续传）。")

    def repair_async(self) -> None:
        cfg = self._collect_config()
        version = cfg.selected_version
        if not version:
            self.log("请先在启动页选择版本。")
            return
        dry_run = bool(self.repair_dry_var.get())

        def work() -> None:
            from .installer import repair_version
            self.log(f"{'检查' if dry_run else '修复'}版本 {version} 文件…")
            report = repair_version(
                version, cfg.game_path, progress=self._progress_cb,
                dry_run=dry_run, workers=cfg.download_threads,
                source=cfg.download_source,
                on_engine=lambda e: setattr(self, "_engine", e))
            self.log(report.summary())
            for entry in report.needs_repair[:20]:
                label = "缺失" if entry.status == "missing" else "损坏/不符"
                self.log(f"  [{label}] "
                         f"{entry.item.label or entry.item.dest.name}")
            if dry_run and report.needs_repair:
                self.log("dry-run 未下载；取消勾选后点按钮即可自动修复。")
        self._run_async(work)

    # ---------- v0.10：账户 / 皮肤 / 外置登录页签 ----------
    def _build_account_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_account"))
        ttk.Label(tab, text="多账户档案（token 只存系统 keyring，"
                            "无 keyring 不持久化；密码不保存）",
                  style="Muted.TLabel").pack(anchor="w", pady=(8, 6))
        self.account_list = tk.Listbox(tab, height=6, bg=BG, fg=FG,
                                       borderwidth=0, highlightthickness=0)
        self.account_list.pack(fill="x")
        self._accounts: list = []
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(6, 10))
        for text, cmd in (("切换到选中账户", self.use_account),
                          ("删除选中", self.delete_account),
                          ("添加 Microsoft 账户", self.add_microsoft_account),
                          ("刷新", self.refresh_accounts)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        ttk.Label(tab, text="外置登录（authlib-injector / Yggdrasil，"
                            "服务器地址自填，仅合法服务器）").pack(anchor="w")
        form = ttk.Frame(tab)
        form.pack(fill="x", pady=(4, 10))
        ttk.Label(form, text=self._t("tab_servers")).grid(row=0, column=0, sticky="w")
        self.authlib_server_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.authlib_server_var,
                  width=52).grid(row=0, column=1, sticky="w", padx=(6, 0))
        ttk.Label(form, text="用户名").grid(row=1, column=0, sticky="w")
        self.authlib_user_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.authlib_user_var,
                  width=32).grid(row=1, column=1, sticky="w", padx=(6, 0))
        ttk.Label(form, text="密码").grid(row=2, column=0, sticky="w")
        self.authlib_pass_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.authlib_pass_var, width=32,
                  show="*").grid(row=2, column=1, sticky="w", padx=(6, 0))
        ttk.Button(form, text="添加外置登录账户",
                   command=self.add_authlib_account).grid(
                       row=3, column=1, sticky="w", padx=(6, 0), pady=(6, 0))
        ttk.Label(tab, text="皮肤 / 披风（需 Microsoft 正版登录；"
                            "外置账户请到其服务器网站修改）").pack(anchor="w")
        skin_row = ttk.Frame(tab)
        skin_row.pack(fill="x", pady=(4, 6))
        self.skin_preview_label = ttk.Label(skin_row, text="（无预览）",
                                            style="Muted.TLabel")
        self.skin_preview_label.pack(side="left", padx=(0, 12))
        self._skin_image = None
        btns = ttk.Frame(skin_row)
        btns.pack(side="left", fill="x", expand=True)
        for text, cmd in (("查看皮肤/披风+预览", self.show_skin_async),
                          ("上传皮肤文件…", self.upload_skin_async),
                          ("重置默认皮肤", self.reset_skin_async),
                          ("隐藏披风", self.hide_cape_async)):
            ttk.Button(btns, text=text, command=cmd).pack(
                side="left", padx=(0, 8))
        url_row = ttk.Frame(tab)
        url_row.pack(fill="x", pady=(0, 6))
        ttk.Label(url_row, text="皮肤 URL").pack(side="left")
        self.skin_url_var = tk.StringVar()
        ttk.Entry(url_row, textvariable=self.skin_url_var).pack(
            side="left", fill="x", expand=True, padx=(6, 6))
        self.skin_variant_var = tk.StringVar(value="classic")
        ttk.Combobox(url_row, textvariable=self.skin_variant_var, width=10,
                     state="readonly",
                     values=["classic", "slim"]).pack(side="left")
        ttk.Button(url_row, text="用 URL 换皮肤",
                   command=self.skin_url_async).pack(side="left", padx=(6, 0))
        cape_row = ttk.Frame(tab)
        cape_row.pack(fill="x")
        ttk.Label(cape_row, text="披风").pack(side="left")
        self.cape_var = tk.StringVar()
        self.cape_box = ttk.Combobox(cape_row, textvariable=self.cape_var,
                                     width=44, state="readonly")
        self.cape_box.pack(side="left", padx=(6, 6))
        self._capes: list = []
        ttk.Button(cape_row, text="切换披风",
                   command=self.set_cape_async).pack(side="left")
        self.refresh_accounts()

    def refresh_accounts(self) -> None:
        from .accounts import AccountStore
        store = AccountStore()
        active = store.active()
        self._accounts = store.list()
        self.account_list.delete(0, "end")
        for account in self._accounts:
            mark = "（当前）" if active and active.id == account.id else ""
            self.account_list.insert("end", f"{account.label()}{mark}")

    def _selected_account(self):
        sel = self.account_list.curselection()
        return self._accounts[sel[0]] if sel else None

    def use_account(self) -> None:
        account = self._selected_account()
        if account is None:
            self.log("请先选择一个账户。")
            return
        from .accounts import AccountStore
        AccountStore().set_active(account.id)
        self.log(f"当前账户：{account.label()}（启动时按此账户登录）")
        self.refresh_accounts()

    def delete_account(self) -> None:
        account = self._selected_account()
        if account is None:
            self.log("请先选择一个账户。")
            return
        from .accounts import AccountStore
        AccountStore().remove(account.id)
        self.log(f"账户已删除（keyring token 一并清除）：{account.label()}")
        self.refresh_accounts()

    def add_microsoft_account(self) -> None:
        cfg = self._collect_config()
        if not cfg.effective_client_id():
            self.log("未配置 Azure Client ID，无法登录 Microsoft 账户。")
            return

        def work() -> None:
            from .accounts import Account, AccountStore
            auth = MicrosoftAuth(cfg.effective_client_id())

            def show_code(dc) -> None:
                self.log(f"请在浏览器打开 {dc.verification_uri}，"
                         f"输入代码：{dc.user_code}（等待登录…）")
                try:
                    webbrowser.open(dc.verification_uri)
                except Exception:
                    pass
            profile = auth.login_with_device_code(show_code)
            account = AccountStore().add(Account(
                kind="microsoft", display_name=profile.name,
                uuid=profile.uuid))
            self.events.put(("login", profile))
            self.log(f"Microsoft 账户已添加：{account.label()}")
            self.events.put(("call", self.refresh_accounts))
        self._run_async(work)

    def add_authlib_account(self) -> None:
        server = self.authlib_server_var.get().strip()
        username = self.authlib_user_var.get().strip()
        password = self.authlib_pass_var.get()
        self.authlib_pass_var.set("")  # 密码用完即清，不留在界面/内存变量
        if not server or not username or not password:
            self.log("请填写外置登录服务器、用户名和密码。")
            return

        def work() -> None:
            import json as _json
            from . import authlib
            from .accounts import Account, AccountStore
            client = authlib.YggdrasilClient(server)
            self.log(client.fetch_metadata().summary())
            session = client.authenticate(username, password)
            profile = session.to_auth_profile()
            store = AccountStore()
            account = store.add(Account(
                kind="authlib", display_name=profile.name,
                uuid=profile.uuid, username=username,
                server_url=client.server_url))
            saved = store.tokens.save_refresh_token(_json.dumps({
                "access_token": session.access_token,
                "client_token": session.client_token}),
                key=account.token_key)
            self.events.put(("login", profile))
            self.log(f"外置登录账户已添加：{account.label()}"
                     + ("" if saved else "（无 keyring，token 不保存）"))
            self.events.put(("call", self.refresh_accounts))
        self._run_async(work)

    def _skin_client_or_log(self):
        if self.profile is None or self.profile.user_type != "msa":
            self.log("皮肤/披风需要 Microsoft 正版登录："
                     "请先在启动页登录，或在账户页添加 Microsoft 账户。")
            return None
        from .accounts import SkinClient
        return SkinClient(self.profile.access_token)

    def _show_skin_info(self, info) -> None:
        skin = info.get("active_skin")
        cape = info.get("active_cape")
        self.log(f"角色 {info['name']}：皮肤 "
                 f"{skin['variant'] if skin else '默认'}，披风 "
                 f"{(cape['alias'] or cape['id']) if cape else '无'}")
        self._capes = info.get("capes") or []

        def apply_capes() -> None:
            self.cape_box.configure(values=[
                f"{c['alias'] or c['id']}" for c in self._capes])
            if cape:
                self.cape_var.set(cape["alias"] or cape["id"])
        self.events.put(("call", apply_capes))

    def show_skin_async(self) -> None:
        client = self._skin_client_or_log()
        if client is None:
            return

        def work() -> None:
            info = client.get_profile()
            self._show_skin_info(info)
            skin = info.get("active_skin")
            if skin and skin["url"]:
                data = client.download_preview(skin["url"])

                def apply_preview() -> None:
                    import base64
                    image = self.tk.PhotoImage(
                        data=base64.b64encode(data).decode())
                    # 皮肤图 64x64 放大 2 倍便于看
                    self._skin_image = image.zoom(2, 2)
                    self.skin_preview_label.configure(
                        image=self._skin_image, text="")
                self.events.put(("call", apply_preview))
        self._run_async(work)

    def upload_skin_async(self) -> None:
        client = self._skin_client_or_log()
        if client is None:
            return
        from tkinter import filedialog
        chosen = filedialog.askopenfilename(
            title="选择皮肤 PNG", filetypes=[("PNG 图片", "*.png")])
        if not chosen:
            return
        variant = self.skin_variant_var.get()

        def work() -> None:
            info = client.upload_skin_file(chosen, variant)
            self._show_skin_info(info)
            self.log("皮肤已更换。")
        self._run_async(work)

    def skin_url_async(self) -> None:
        client = self._skin_client_or_log()
        if client is None:
            return
        url = self.skin_url_var.get().strip()
        variant = self.skin_variant_var.get()

        def work() -> None:
            info = client.set_skin_url(url, variant)
            self._show_skin_info(info)
            self.log("皮肤已更换。")
        self._run_async(work)

    def reset_skin_async(self) -> None:
        client = self._skin_client_or_log()
        if client is None:
            return
        self._run_async(lambda: (self._show_skin_info(client.reset_skin()),
                                 self.log("皮肤已重置为默认。")))

    def hide_cape_async(self) -> None:
        client = self._skin_client_or_log()
        if client is None:
            return
        self._run_async(lambda: (self._show_skin_info(client.hide_cape()),
                                 self.log("披风已隐藏。")))

    def set_cape_async(self) -> None:
        client = self._skin_client_or_log()
        if client is None:
            return
        chosen = self.cape_var.get()
        cape = next((c for c in self._capes
                     if chosen in (c["alias"], c["id"])), None)
        if cape is None:
            self.log("请先点「查看皮肤/披风+预览」加载披风列表再选择。")
            return
        self._run_async(lambda: (self._show_skin_info(
            client.set_cape(cape["id"])), self.log("披风已切换。")))



    # ---------- v0.14：JVM 性能 / 进程管理 ----------
    def _build_performance_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        from . import performance
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_performance"))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        ttk.Label(row, text="JVM 参数预设").pack(side="left")
        self.jvm_preset_var = tk.StringVar(
            value=performance.normalize_preset(
                getattr(self.cfg, "jvm_preset", "default")))
        ttk.Combobox(row, textvariable=self.jvm_preset_var, width=16,
                     state="readonly",
                     values=list(performance.PRESETS.keys())).pack(
                         side="left", padx=(8, 8))
        ttk.Button(row, text="应用预设", command=self.apply_jvm_preset).pack(
            side="left", padx=(0, 8))
        ttk.Button(row, text="内存推荐", command=self.show_memory_rec).pack(
            side="left", padx=(0, 8))
        ttk.Button(row, text="应用推荐内存",
                   command=self.apply_memory_rec).pack(side="left")
        self.perf_label = ttk.Label(tab, text="", style="Muted.TLabel",
                                    wraplength=860, justify="left")
        self.perf_label.pack(anchor="w", pady=(0, 6))
        row2 = ttk.Frame(tab)
        row2.pack(fill="x", pady=(0, 6))
        ttk.Button(row2, text="启动前检查",
                   command=self.run_prelaunch_check).pack(
                       side="left", padx=(0, 8))
        ttk.Button(row2, text="刷新进程/时长",
                   command=self.refresh_process_status).pack(
                       side="left", padx=(0, 8))
        ttk.Button(row2, text="强制结束游戏",
                   command=self.kill_game_gui).pack(side="left")
        self.process_label = ttk.Label(tab, text="游戏进程：未运行",
                                       wraplength=860, justify="left")
        self.process_label.pack(anchor="w", pady=(0, 6))
        self.perf_text = tk.Text(
            tab, height=16, bg=BG, fg="#c9d1d9",
            insertbackground=FG, borderwidth=0,
            font=("TkFixedFont", 9), state="disabled")
        self.perf_text.pack(fill="both", expand=True)
        self._game_process = None
        self._show_perf_text(self._preset_text())
        self.refresh_process_status()

    def _preset_text(self) -> str:
        from . import performance
        cfg = self._collect_config() if hasattr(self, "version_var") \
            else self.cfg
        java = find_java(cfg.java_path)
        summary = performance.preset_summary(
            self.jvm_preset_var.get(), java.major if java else None,
            cfg.memory_mb)
        lines = [f"预设 {summary['preset']}（{summary['label']}）："
                 f"{summary['description']}",
                 f"分配内存 {cfg.memory_mb} MB"
                 + (f"，Java {java.version}" if java else "，未检测到 Java"),
                 "参数：" + (" ".join(summary["args"]) or "（无额外参数）")]
        lines += [f"提示：{w}" for w in summary["warnings"]]
        return "\n".join(lines)

    def _show_perf_text(self, text: str) -> None:
        if not hasattr(self, "perf_text"):
            return
        self.perf_text.configure(state="normal")
        self.perf_text.delete("1.0", "end")
        self.perf_text.insert("end", text)
        self.perf_text.configure(state="disabled")

    def apply_jvm_preset(self) -> None:
        cfg = self._collect_config()  # 内含 jvm_preset 落盘
        self._show_perf_text(self._preset_text())
        self.log(f"JVM 预设已应用：{cfg.jvm_preset}，下次启动生效。")

    def _memory_rec(self) -> dict:
        from . import performance
        cfg = self._collect_config()
        mem = performance.system_memory()
        return performance.recommend_memory(
            mem.get("total_mb"), mem.get("available_mb"),
            performance.count_mods(cfg.game_path))

    def show_memory_rec(self) -> None:
        rec = self._memory_rec()
        self.perf_label.configure(
            text=f"系统内存总 {rec['total_mb'] or '未知'} MB / "
                 f"可用 {rec['available_mb'] or '未知'} MB，"
                 f"Mod {rec['mod_count']} 个。{rec['reason']}")

    def apply_memory_rec(self) -> None:
        rec = self._memory_rec()
        self.memory_var.set(rec["recommended_mb"])
        self._on_memory()
        self._collect_config()
        self.show_memory_rec()
        self.log(f"已应用推荐内存 {rec['recommended_mb']} MB。")

    def run_prelaunch_check(self) -> None:
        cfg = self._collect_config()
        version = cfg.selected_version

        def work() -> None:
            from . import performance
            report = performance.prelaunch_check(cfg, version)
            self.events.put(("call", lambda: self._show_perf_text(
                report.summary() + "\n\n" + self._preset_text())))
        self._run_async(work)

    def refresh_process_status(self) -> None:
        if not hasattr(self, "process_label"):
            return
        from . import performance
        proc = getattr(self, "_game_process", None)
        if proc is not None and proc.running:
            text = f"游戏进程：{proc.summary()}"
        else:
            records = performance.ProcessRegistry().records()
            text = ("游戏进程：" + "；".join(r.summary() for r in records)
                    if records else "游戏进程：未运行")
        self.process_label.configure(text=text)
        self._show_perf_text(
            performance.format_playtime(performance.playtime_summary())
            + "\n\n" + self._preset_text())

    def kill_game_gui(self) -> None:
        proc = getattr(self, "_game_process", None)
        from . import performance
        records = performance.ProcessRegistry().records()
        if (proc is None or not proc.running) and not records:
            self.log("没有正在运行的游戏进程。")
            return
        from tkinter import messagebox
        target = proc.summary() if proc is not None and proc.running \
            else records[0].summary()
        if not messagebox.askyesno(
                "强制结束游戏",
                f"确定强制结束游戏进程吗？未保存的进度可能丢失。\n{target}"):
            return

        def work() -> None:
            if proc is not None and proc.running:
                code = proc.terminate(force=True)
                self.log(f"游戏进程已强制结束（退出码 {code}）。")
            else:
                result = performance.ProcessRegistry().kill(
                    records[0].pid, force=True, confirm=True)
                self.log(result["detail"])
            self.events.put(("call", self.refresh_process_status))
        threading.Thread(target=work, daemon=True).start()

    # ---------- v0.15 更新 / 快捷方式 / 语言页签 ----------
    def _build_update_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        from . import __version__
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_update"))
        ttk.Label(tab, text=self._t("current_version",
                                    version=__version__)).pack(
            anchor="w", pady=(8, 6))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(0, 6))
        ttk.Button(row, text=self._t("check_update"),
                   command=self.check_update_async).pack(side="left",
                                                         padx=(0, 8))
        ttk.Button(row, text=self._t("open_download"),
                   command=self.open_update_page).pack(side="left")
        self.update_text = tk.Text(tab, height=10, bg=BG,
                                   fg="#c9d1d9", borderwidth=0,
                                   font=("TkFixedFont", 9),
                                   state="disabled")
        self.update_text.pack(fill="x", pady=(0, 10))
        self._update_url = ""
        form = ttk.Frame(tab)
        form.pack(fill="x", pady=(0, 6))
        ttk.Label(form, text="实例（留空=启动器本身）").pack(side="left")
        self.shortcut_instance_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.shortcut_instance_var,
                  width=20).pack(side="left", padx=(4, 10))
        ttk.Label(form, text="服务器（可选）").pack(side="left")
        self.shortcut_server_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.shortcut_server_var,
                  width=24).pack(side="left", padx=(4, 10))
        ttk.Button(form, text=self._t("create_shortcut"),
                   command=self.create_shortcut_gui).pack(side="left")
        lang_row = ttk.Frame(tab)
        lang_row.pack(fill="x", pady=(10, 6))
        ttk.Label(lang_row, text=self._t("language")).pack(side="left")
        self.language_var = tk.StringVar(value=self._lang)
        ttk.Combobox(lang_row, textvariable=self.language_var, width=10,
                     state="readonly", values=["zh", "en"]).pack(
            side="left", padx=(8, 8))
        ttk.Button(lang_row, text=self._t("apply_language"),
                   command=self.apply_language_gui).pack(side="left")
        ttk.Label(tab, text=self._t("coverage_note"),
                  style="Muted.TLabel", wraplength=860,
                  justify="left").pack(anchor="w", pady=(6, 0))

    def _show_update_text(self, text: str) -> None:
        self.update_text.configure(state="normal")
        self.update_text.delete("1.0", "end")
        self.update_text.insert("end", text)
        self.update_text.configure(state="disabled")

    def check_update_async(self) -> None:
        def work() -> None:
            from . import updater
            result = updater.check_for_update(force=True)
            self._update_url = result.download_url()
            self.events.put(("call", lambda: self._show_update_text(
                result.summary(self._lang))))
            self.log(result.summary(self._lang).splitlines()[1]
                     if result.release else
                     self._t("update_failed", error=result.error))
        self._run_async(work)

    def open_update_page(self) -> None:
        from . import updater
        webbrowser.open(self._update_url or updater.RELEASES_PAGE)

    def create_shortcut_gui(self) -> None:
        from . import shortcuts
        instance = self.shortcut_instance_var.get().strip()
        server = self.shortcut_server_var.get().strip()
        name = f"Aetheris 启动器-{instance}" if instance else "Aetheris 启动器"
        try:
            result = shortcuts.create_shortcut(
                name=name, instance=instance, server=server,
                overwrite=True)
        except shortcuts.ShortcutError as exc:
            self.log(f"创建快捷方式失败：{exc}")
            return
        self.log(result.summary())

    def apply_language_gui(self) -> None:
        cfg = self._collect_config()
        self.log(f"界面语言已设为 {cfg.language}，重启启动器后生效。"
                 + self._t("coverage_note"))

    # ---------- v0.16 联机页签 ----------
    def _build_lan_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=self._t("tab_lan"))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        ttk.Button(row, text=self._t("lan_discover"),
                   command=self.discover_lan_async).pack(side="left",
                                                         padx=(0, 8))
        ttk.Button(row, text=self._t("lan_join"),
                   command=self.join_lan_world).pack(side="left",
                                                     padx=(0, 8))
        ttk.Button(row, text="P2P 联机说明（未实现）",
                   command=self.show_p2p_info).pack(side="left")
        self.lan_list = tk.Listbox(tab, height=8, bg=BG, fg=FG,
                                   borderwidth=0, highlightthickness=0)
        self.lan_list.pack(fill="x", pady=(0, 10))
        self._lan_worlds: list = []
        form = ttk.Frame(tab)
        form.pack(fill="x", pady=(0, 6))
        ttk.Label(form, text=self._t("direct_connect")).pack(side="left")
        self.direct_addr_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.direct_addr_var,
                  width=34).pack(side="left", padx=(6, 8))
        ttk.Button(form, text=self._t("ping"),
                   command=self.direct_connect_async).pack(side="left",
                                                           padx=(0, 8))
        ttk.Button(form, text=self._t("join_server"),
                   command=self.join_direct).pack(side="left")
        self.lan_text = tk.Text(tab, height=12, bg=BG,
                                fg="#c9d1d9", borderwidth=0,
                                font=("TkFixedFont", 9), state="disabled")
        self.lan_text.pack(fill="both", expand=True)

    def _show_lan_text(self, text: str) -> None:
        self.lan_text.configure(state="normal")
        self.lan_text.delete("1.0", "end")
        self.lan_text.insert("end", text)
        self.lan_text.configure(state="disabled")

    def discover_lan_async(self) -> None:
        def work() -> None:
            from . import lan
            try:
                worlds = lan.discover_lan_worlds(timeout=4.0)
            except lan.LanError as exc:
                self.events.put(("call", lambda: self._show_lan_text(
                    str(exc))))
                return
            def show() -> None:
                self._lan_worlds = worlds
                self.lan_list.delete(0, "end")
                for world in worlds:
                    self.lan_list.insert("end", world.summary())
                self._show_lan_text(
                    "\n".join(w.summary() for w in worlds)
                    if worlds else self._t("lan_none"))
            self.events.put(("call", show))
        self._run_async(work)

    def join_lan_world(self) -> None:
        sel = self.lan_list.curselection()
        if not sel or sel[0] >= len(self._lan_worlds):
            self.log("请先发现并选择一个局域网世界。")
            return
        world = self._lan_worlds[sel[0]]
        self.log(f"准备加入局域网世界 {world.summary()}…")
        self.launch_async(server=world.address)

    def direct_connect_async(self) -> None:
        address = self.direct_addr_var.get().strip()
        if not address:
            self.log("请先输入服务器地址。")
            return
        version = self.version_var.get().strip()
        def work() -> None:
            from . import lan
            try:
                result = lan.direct_connect(address,
                                            game_version=version)
                text = result.summary()
            except Exception as exc:
                text = f"直连检测失败：{exc}"
            self.events.put(("call", lambda: self._show_lan_text(text)))
        self._run_async(work)

    def join_direct(self) -> None:
        address = self.direct_addr_var.get().strip()
        if not address:
            self.log("请先输入服务器地址。")
            return
        self.launch_async(server=address)

    def show_p2p_info(self) -> None:
        from . import lan
        self._show_lan_text(lan.P2P_FEASIBILITY)



def main() -> int:
    import tkinter as tk
    root = tk.Tk()
    LauncherApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

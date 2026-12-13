"""Tkinter 深色主题 GUI。网络/安装/游戏都在后台线程，界面不卡死。"""
from __future__ import annotations

import queue
import threading
import webbrowser
from pathlib import Path

from .auth import AuthError, AuthProfile, MicrosoftAuth
from .config import LauncherConfig
from .installer import install_version, is_installed, load_installed_version_json
from .java_detect import find_java, required_java_major
from .launch import build_launch_command, launch_game
from .manifest import Manifest, fetch_manifest

BG = "#1b1e24"
PANEL = "#23272f"
FG = "#e8eaf0"
MUTED = "#9aa3b2"
ACCENT = "#4caf50"
ACCENT_DARK = "#388e3c"


class LauncherApp:
    def __init__(self, root) -> None:
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.root = root
        self.cfg = LauncherConfig.load()
        self.manifest: Manifest | None = None
        self.profile: AuthProfile | None = None
        self.events: queue.Queue = queue.Queue()
        self.busy = False

        root.title("云杉启动器")
        root.geometry("920x640")
        root.minsize(760, 520)
        root.configure(bg=BG)
        self._styles()
        self._build()
        self._poll_events()
        self.refresh_versions()
        self._detect_java_async()

    # ---------- 样式与布局 ----------
    def _styles(self) -> None:
        style = self.ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(".", background=BG, foreground=FG, font=("TkDefaultFont", 10))
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=FG)
        style.configure("Muted.TLabel", background=BG, foreground=MUTED)
        style.configure("Title.TLabel", background=BG, foreground=FG,
                        font=("TkDefaultFont", 18, "bold"))
        style.configure("TEntry", fieldbackground="#2e333d", foreground=FG,
                        insertcolor=FG, borderwidth=0)
        style.configure("TCombobox", fieldbackground="#2e333d", foreground=FG,
                        arrowcolor=FG, borderwidth=0)
        style.configure("TCheckbutton", background=BG, foreground=FG)
        style.configure("TButton", background="#2e333d", foreground=FG,
                        borderwidth=0, padding=(10, 6))
        style.map("TButton", background=[("active", "#3a404c"),
                                         ("disabled", "#262a31")])
        style.configure("Accent.TButton", background=ACCENT, foreground="white",
                        font=("TkDefaultFont", 12, "bold"), padding=(18, 10))
        style.map("Accent.TButton", background=[("active", ACCENT_DARK),
                                                ("disabled", "#2e4a30")])
        style.configure("Horizontal.TProgressbar", background=ACCENT,
                        troughcolor="#2e333d", borderwidth=0)
        style.configure("Horizontal.TScale", background=BG, troughcolor="#2e333d")
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background="#2e333d", foreground=FG,
                        padding=(14, 6))
        style.map("TNotebook.Tab", background=[("selected", PANEL)])

    def _build(self) -> None:
        tk, ttk = self.tk, self.ttk
        root = self.root
        header = ttk.Frame(root)
        header.pack(fill="x", padx=16, pady=(14, 4))
        ttk.Label(header, text="⛏  云杉启动器", style="Title.TLabel").pack(side="left")
        self.login_status = ttk.Label(header, text="未登录", style="Muted.TLabel")
        self.login_status.pack(side="right")

        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True, padx=16, pady=8)
        tab_launch = ttk.Frame(notebook)
        notebook.add(tab_launch, text="启动")
        body = ttk.Frame(tab_launch)
        body.pack(fill="both", expand=True, pady=8)
        left = ttk.Frame(body)
        left.pack(side="left", fill="y", padx=(0, 14))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        # 左：版本
        ttk.Label(left, text="游戏版本").pack(anchor="w")
        self.version_var = tk.StringVar(value=self.cfg.selected_version)
        self.version_box = ttk.Combobox(left, textvariable=self.version_var,
                                        width=26, state="readonly")
        self.version_box.pack(anchor="w", pady=(4, 6))
        self.snapshot_var = tk.BooleanVar(value=self.cfg.show_snapshots)
        ttk.Checkbutton(left, text="显示快照版", variable=self.snapshot_var,
                        command=self._apply_version_filter).pack(anchor="w")
        ttk.Button(left, text="刷新版本列表",
                   command=lambda: self.refresh_versions(force=True)).pack(
                       anchor="w", pady=(6, 14))
        self.java_label = ttk.Label(left, text="Java：检测中…", style="Muted.TLabel",
                                    wraplength=210)
        self.java_label.pack(anchor="w", pady=(0, 8))
        java_row = ttk.Frame(left)
        java_row.pack(anchor="w", pady=(0, 14))
        self.java_major_var = tk.StringVar(value="21")
        ttk.Combobox(java_row, textvariable=self.java_major_var, width=5,
                     state="readonly",
                     values=["8", "17", "21"]).pack(side="left")
        ttk.Button(java_row, text="下载 Java",
                   command=self.download_java_async).pack(side="left",
                                                          padx=(6, 0))

        # 左：加载器
        ttk.Label(left, text="模组加载器").pack(anchor="w")
        self.loader_var = tk.StringVar(value=self.cfg.loader or "vanilla")
        ttk.Combobox(left, textvariable=self.loader_var, width=26,
                     state="readonly",
                     values=["vanilla", "fabric", "forge",
                             "neoforge"]).pack(anchor="w", pady=(4, 4))
        ttk.Label(left, text="加载器版本（留空自动选推荐版）",
                  style="Muted.TLabel").pack(anchor="w")
        self.loader_version_var = tk.StringVar(value=self.cfg.loader_version)
        ttk.Entry(left, textvariable=self.loader_version_var,
                  width=28).pack(anchor="w", pady=(2, 6))
        ttk.Button(left, text="安装加载器",
                   command=self.install_loader_async).pack(anchor="w",
                                                           pady=(0, 14))

        # 左：登录
        ttk.Label(left, text="Microsoft 正版登录").pack(anchor="w")
        ttk.Label(left, text="Azure Client ID（见 README）",
                  style="Muted.TLabel").pack(anchor="w", pady=(6, 2))
        self.client_id_var = tk.StringVar(value=self.cfg.client_id)
        ttk.Entry(left, textvariable=self.client_id_var, width=28).pack(anchor="w")
        ttk.Button(left, text="登录 Microsoft 账号",
                   command=self.login_async).pack(anchor="w", pady=(8, 4))
        ttk.Label(left, text="未配置 Client ID 时无法登录；\n本启动器不支持离线/盗版启动。",
                  style="Muted.TLabel", wraplength=210).pack(anchor="w")

        # 右：设置
        ttk.Label(right, text="设置").pack(anchor="w")
        mem_row = ttk.Frame(right)
        mem_row.pack(fill="x", pady=(6, 2))
        ttk.Label(mem_row, text="分配内存").pack(side="left")
        self.memory_var = tk.IntVar(value=self.cfg.memory_mb)
        self.memory_label = ttk.Label(mem_row, text=f"{self.cfg.memory_mb} MB")
        self.memory_label.pack(side="right")
        scale = ttk.Scale(right, from_=512, to=16384, variable=self.memory_var,
                          command=self._on_memory)
        scale.pack(fill="x")

        ttk.Label(right, text="游戏目录").pack(anchor="w", pady=(10, 2))
        dir_row = ttk.Frame(right)
        dir_row.pack(fill="x")
        self.game_dir_var = tk.StringVar(value=self.cfg.game_dir)
        ttk.Entry(dir_row, textvariable=self.game_dir_var).pack(
            side="left", fill="x", expand=True)
        ttk.Button(dir_row, text="浏览…", command=self._browse_dir).pack(
            side="left", padx=(6, 0))

        ttk.Label(right, text="Java 路径（留空自动检测）").pack(anchor="w", pady=(10, 2))
        self.java_var = tk.StringVar(value=self.cfg.java_path)
        ttk.Entry(right, textvariable=self.java_var).pack(fill="x")

        ttk.Label(right, text="额外 JVM 参数（可选）").pack(anchor="w", pady=(10, 2))
        self.jvm_var = tk.StringVar(value=self.cfg.jvm_args)
        ttk.Entry(right, textvariable=self.jvm_var).pack(fill="x")

        btn_row = ttk.Frame(right)
        btn_row.pack(fill="x", pady=(16, 8))
        self.install_btn = ttk.Button(btn_row, text="下载 / 修复版本",
                                      command=self.install_async)
        self.install_btn.pack(side="left")
        self.launch_btn = ttk.Button(btn_row, text="▶  启动游戏",
                                     style="Accent.TButton",
                                     command=self.launch_async)
        self.launch_btn.pack(side="right")

        self.progress = ttk.Progressbar(right, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(4, 4))
        self.progress_label = ttk.Label(right, text="就绪", style="Muted.TLabel")
        self.progress_label.pack(anchor="w")

        ttk.Label(right, text="日志").pack(anchor="w", pady=(10, 2))
        log_frame = ttk.Frame(right)
        log_frame.pack(fill="both", expand=True)
        self.log_text = tk.Text(log_frame, height=10, bg="#14171c", fg="#c9d1d9",
                                insertbackground=FG, borderwidth=0,
                                font=("TkFixedFont", 9), state="disabled")
        scrollbar = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self._build_content_tab(notebook)
        self._build_instances_tab(notebook)
        self._build_backup_tab(notebook)
        self._build_servers_tab(notebook)
        self._build_crash_tab(notebook)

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
        cfg.validate()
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
                                      max_age_seconds=0 if force else 3600)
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
                manifest=self.manifest)
            self.log(f"安装完成：新下载 {result.downloaded} 个，"
                     f"跳过 {result.skipped} 个。")
        self._run_async(work)

    def launch_async(self, server: str | None = None) -> None:
        cfg = self._collect_config()
        version = cfg.selected_version
        if not version:
            self.log("请先选择版本。")
            return
        if self.profile is None:
            self.log("请先登录 Microsoft 正版账号再启动。")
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
            command = build_launch_command(version_json, cfg, profile,
                                           java.path, server=server)
            self.log(f"正在启动 Minecraft {version}（Java {java.version}）…")
            code = launch_game(command, cfg.game_path, on_line=self.log)
            self.log(f"游戏已退出，退出码 {code}。")
        self._run_async(work)

    # ---------- v0.2：加载器与 Java 下载 ----------
    def _progress_cb(self, done, total, msg):
        self.events.put(("progress", (done, total, msg)))

    def install_loader_async(self) -> None:
        cfg = self._collect_config()
        loader, game_version = cfg.loader, cfg.selected_version
        loader_version = cfg.loader_version or None
        if loader == "vanilla":
            self.log("当前是原版，无需安装加载器；请先选择 fabric/forge/neoforge。")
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

    def _build_content_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text="Mod / 资源包")
        top = ttk.Frame(tab)
        top.pack(fill="x", pady=(8, 6))
        self.content_kind_var = tk.StringVar(value="Mod")
        ttk.Combobox(top, textvariable=self.content_kind_var, width=10,
                     state="readonly",
                     values=list(self._KIND_LABELS)).pack(side="left")
        for text, cmd in (("刷新", self.refresh_content),
                          ("导入本地文件…", self.import_content_async),
                          ("启用/禁用", self.toggle_content),
                          ("删除", self.delete_content)):
            ttk.Button(top, text=text, command=cmd).pack(side="left",
                                                         padx=(8, 0))
        self.content_list = tk.Listbox(tab, height=9, bg="#14171c", fg=FG,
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
        self.modrinth_list = tk.Listbox(tab, height=7, bg="#14171c", fg=FG,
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
        notebook.add(tab, text="实例")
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
        self.instance_list = tk.Listbox(tab, height=12, bg="#14171c", fg=FG,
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
            self.instance_list.insert(
                "end", f"{inst.name}{mark}  {inst.game_version}  "
                       f"{inst.loader}  {inst.memory_mb} MB")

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
                           game_dir=cfg.game_dir, memory_mb=cfg.memory_mb,
                           java_path=cfg.java_path, jvm_args=cfg.jvm_args),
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
        notebook.add(tab, text="存档备份")
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        for text, cmd in (("备份选中世界", self.backup_world_async),
                          ("恢复选中备份", self.restore_backup_async),
                          ("删除选中备份", self.delete_backup),
                          ("刷新", self.refresh_backup)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        ttk.Label(tab, text="世界存档（saves）").pack(anchor="w")
        self.world_list = tk.Listbox(tab, height=7, bg="#14171c", fg=FG,
                                     borderwidth=0, highlightthickness=0)
        self.world_list.pack(fill="both", expand=True)
        ttk.Label(tab, text="备份（backups，恢复前会自动备份当前世界）").pack(
            anchor="w", pady=(8, 0))
        self.backup_list = tk.Listbox(tab, height=7, bg="#14171c", fg=FG,
                                      borderwidth=0, highlightthickness=0)
        self.backup_list.pack(fill="both", expand=True)
        self._worlds: list = []
        self._backups: list = []
        self.refresh_backup()

    def refresh_backup(self) -> None:
        from .backup import list_backups, list_worlds
        cfg = self._collect_config()
        self._worlds = list_worlds(cfg.game_path)
        self._backups = list_backups(cfg.game_path)
        self.world_list.delete(0, "end")
        for world in self._worlds:
            self.world_list.insert(
                "end", f"{world['name']}  ({world['size'] / 1048576:.1f} MB)")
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
        notebook.add(tab, text="服务器")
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
        self.server_list = tk.Listbox(tab, height=14, bg="#14171c", fg=FG,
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
            line = f"{entry.name}    {entry.address}"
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
        notebook.add(tab, text="崩溃分析")
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        for text, cmd in (("分析最新崩溃", self.analyze_latest_crash),
                          ("分析选中日志", self.analyze_selected_crash),
                          ("刷新列表", self.refresh_crash_files)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        ttk.Label(row, text="本地规则分析，不上传日志；证据自动隐藏 token",
                  style="Muted.TLabel").pack(side="left", padx=(8, 0))
        self.crash_list = tk.Listbox(tab, height=7, bg="#14171c", fg=FG,
                                     borderwidth=0, highlightthickness=0)
        self.crash_list.pack(fill="x", pady=(0, 6))
        self.crash_list.bind("<Double-Button-1>",
                             lambda _e: self.analyze_selected_crash())
        frame = ttk.Frame(tab)
        frame.pack(fill="both", expand=True)
        self.crash_text = tk.Text(frame, bg="#14171c", fg="#c9d1d9",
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


def main() -> int:
    import tkinter as tk
    root = tk.Tk()
    LauncherApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

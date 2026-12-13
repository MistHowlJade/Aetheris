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
                             "neoforge", "quilt", "optifine",
                             "liteloader"]).pack(anchor="w", pady=(4, 4))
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
        self._build_screenshots_tab(notebook)
        self._build_options_tab(notebook)
        self._build_datapacks_tab(notebook)
        self._build_modpack_tab(notebook)
        self._build_download_tab(notebook)
        self._build_account_tab(notebook)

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
        if hasattr(self, "source_var"):
            cfg.download_source = self.source_var.get().strip() or "official"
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
                game_directory=game_directory, extra_jvm_args=extra_jvm)
            self.log(f"正在启动 Minecraft {version}（Java {java.version}）…")
            code = launch_game(command, game_directory or cfg.game_path,
                               on_line=self.log)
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
                          ("删除", self.delete_content),
                          ("检查依赖", self.check_mods_async)):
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


    # ---------- 截图页签 ----------
    def _build_screenshots_tab(self, notebook) -> None:
        tk, ttk = self.tk, self.ttk
        tab = ttk.Frame(notebook)
        notebook.add(tab, text="截图")
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 6))
        for text, cmd in (("刷新", self.refresh_screenshots),
                          ("删除选中", self.delete_screenshot),
                          ("打开截图目录", self.open_screenshots_dir)):
            ttk.Button(row, text=text, command=cmd).pack(side="left",
                                                         padx=(0, 8))
        body = ttk.Frame(tab)
        body.pack(fill="both", expand=True)
        self.screenshot_list = tk.Listbox(body, bg="#14171c", fg=FG,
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
        notebook.add(tab, text="游戏设置")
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
        notebook.add(tab, text="数据包")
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
        self.datapack_list = tk.Listbox(tab, height=14, bg="#14171c", fg=FG,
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
        notebook.add(tab, text="整合包")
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
        self.modpack_text = tk.Text(tab, height=12, bg="#14171c",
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
        notebook.add(tab, text="下载")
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
        self._engine = None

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
        notebook.add(tab, text="账户")
        ttk.Label(tab, text="多账户档案（token 只存系统 keyring，"
                            "无 keyring 不持久化；密码不保存）",
                  style="Muted.TLabel").pack(anchor="w", pady=(8, 6))
        self.account_list = tk.Listbox(tab, height=6, bg="#14171c", fg=FG,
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
        ttk.Label(form, text="服务器").grid(row=0, column=0, sticky="w")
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


def main() -> int:
    import tkinter as tk
    root = tk.Tk()
    LauncherApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

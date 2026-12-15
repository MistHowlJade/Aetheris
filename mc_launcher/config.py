"""配置持久化：JSON 文件，不保存任何 token / 密码。"""
from __future__ import annotations

import json
import os
import platform
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path


def default_game_dir() -> Path:
    """各平台默认 .minecraft 目录。"""
    system = platform.system()
    if system == "Windows":
        base = Path(os.environ.get("APPDATA", Path.home()))
        return base / ".minecraft"
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "minecraft"
    return Path.home() / ".minecraft"


def default_config_path() -> Path:
    """启动器自身配置位置（与游戏目录分开）。

    显式设置 XDG_CONFIG_HOME 时全平台优先采用（便于测试隔离与
    高级用户自定位置）；未设置时用各平台惯例目录。accounts /
    instances / servers 等存储都派生自此路径的父目录，一并生效。
    """
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg:
        base = Path(xdg).expanduser()
    else:
        system = platform.system()
        if system == "Windows":
            base = Path(os.environ.get("APPDATA", Path.home()))
        elif system == "Darwin":
            base = Path.home() / "Library" / "Application Support"
        else:
            base = Path.home() / ".config"
    return base / "mc-launcher" / "config.json"


@dataclass
class LauncherConfig:
    game_dir: str = field(default_factory=lambda: str(default_game_dir()))
    memory_mb: int = 2048
    jvm_args: str = ""                 # 额外 JVM 参数，空格分隔
    java_path: str = ""                # 留空 = 自动检测
    client_id: str = ""                # Azure 应用 Client ID（非机密，可公开）
    selected_version: str = ""
    loader: str = "vanilla"            # vanilla/fabric/forge/neoforge
    loader_version: str = ""
    show_snapshots: bool = False
    download_source: str = "official"  # official / bmclapi（BMCLAPI 镜像）
    download_threads: int = 8          # 并发下载线程数 1-64
    window_width: int = 854
    window_height: int = 480
    theme_mode: str = "system"         # system / light / dark（D4/D5）
    theme_accent: str = "#3e8c46"      # 强调色 #rrggbb
    theme_background: str = ""         # 自定义背景图路径（PNG/GIF）
    jvm_preset: str = "default"        # default/g1gc/zgc/low-memory（v0.14）
    language: str = "zh"               # zh/en 界面语言（v0.15，覆盖见 i18n）

    def validate(self) -> "LauncherConfig":
        def _int(value, default, lo, hi=None):
            try:
                value = int(value)
            except (TypeError, ValueError):
                value = default
            return max(lo, min(value, hi)) if hi else max(lo, value)
        for name in ("game_dir", "jvm_args", "java_path", "client_id",
                     "selected_version", "loader", "loader_version"):
            value = getattr(self, name)
            setattr(self, name, value if isinstance(value, str) else "")
        if not self.game_dir:
            self.game_dir = str(default_game_dir())
        self.show_snapshots = self.show_snapshots is True
        self.memory_mb = _int(self.memory_mb, 2048, 512, 65536)
        self.window_width = _int(self.window_width, 854, 320)
        self.window_height = _int(self.window_height, 480, 240)
        source = str(self.download_source or "official").strip().lower()
        self.download_source = "bmclapi" if source in (
            "bmclapi", "bmcl", "mirror") else "official"
        self.download_threads = _int(self.download_threads, 8, 1, 64)
        mode = str(self.theme_mode or "system").strip().lower()
        self.theme_mode = mode if mode in ("system", "light", "dark") \
            else "system"
        accent = str(self.theme_accent or "").strip()
        self.theme_accent = accent.lower() if re.match(
            r"^#[0-9a-fA-F]{6}$", accent) else "#3e8c46"
        self.theme_background = str(self.theme_background or "").strip()
        from .performance import normalize_preset
        self.jvm_preset = normalize_preset(self.jvm_preset)
        from .i18n import normalize_language
        self.language = normalize_language(self.language)
        return self

    @property
    def game_path(self) -> Path:
        return Path(self.game_dir).expanduser()

    def effective_client_id(self) -> str:
        """环境变量优先，方便 CI / 高级用户注入。"""
        return (os.environ.get("MC_LAUNCHER_CLIENT_ID") or self.client_id or "").strip()

    def save(self, path: Path | None = None) -> Path:
        path = Path(path) if path else default_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.validate()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(path)
        return path

    @classmethod
    def load(cls, path: Path | None = None) -> "LauncherConfig":
        path = Path(path) if path else default_config_path()
        if not path.is_file():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        cfg = cls(**{k: v for k, v in data.items() if k in known})
        return cfg.validate()


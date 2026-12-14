"""英文 i18n 基础（v0.15）：语言配置 zh/en + 核心界面字符串表。

诚实标注覆盖范围：当前覆盖 GUI 全部页签标题、启动页主要标签/按钮、
更新/联机页签主要文案与 CLI 新增命令（update/shortcut/language/lan）
的主要输出；其余历史页签内部文案与多数 CLI 输出仍为简体中文，
后续批次逐步迁移。缺失 key 回退中文，再回退 key 本身，不抛错。
"""
from __future__ import annotations

LANGUAGES = {"zh": "简体中文", "en": "English"}
DEFAULT_LANGUAGE = "zh"
COVERAGE_NOTE_ZH = ("覆盖范围：GUI 页签标题、启动页主要标签/按钮、"
                    "更新/联机页与 CLI update/shortcut/language/lan "
                    "主要输出；其余历史文案仍为简体中文。")
COVERAGE_NOTE_EN = ("Coverage: GUI tab titles, main Launch-page labels/"
                    "buttons, Update/LAN tabs and main CLI output of "
                    "update/shortcut/language/lan; other legacy text "
                    "remains Simplified Chinese.")

_STRINGS: dict[str, dict[str, str]] = {
    "zh": {
        "app_title": "Aetheris 启动器",
        "tab_home": "首页", "tab_launch": "启动",
        "tab_content": "Mod / 资源包", "tab_instances": "实例",
        "tab_worlds": "存档/世界", "tab_servers": "服务器",
        "tab_crash": "崩溃分析", "tab_screenshots": "截图",
        "tab_options": "游戏设置", "tab_datapacks": "数据包",
        "tab_modpack": "整合包", "tab_download": "下载",
        "tab_account": "账户", "tab_logs": "日志 / 清理",
        "tab_performance": "性能/进程", "tab_update": "更新/快捷方式",
        "tab_lan": "联机",
        "not_logged_in": "未登录", "ready": "就绪",
        "game_version": "游戏版本", "show_snapshots": "显示快照版",
        "refresh_versions": "刷新版本列表", "download_java": "下载 Java",
        "mod_loader": "模组加载器",
        "loader_version_hint": "加载器版本（留空自动选推荐版）",
        "install_loader": "安装加载器",
        "ms_login": "Microsoft 正版登录",
        "login_ms": "登录 Microsoft 账号",
        "settings": "设置", "memory": "分配内存",
        "game_dir": "游戏目录", "browse": "浏览…",
        "java_path": "Java 路径（留空自动检测）",
        "extra_jvm": "额外 JVM 参数（可选）",
        "install_repair": "下载 / 修复版本",
        "launch_game": "▶  启动游戏", "log": "日志",
        "check_update": "检查更新", "open_download": "打开下载页",
        "current_version": "当前版本：{version}",
        "update_available": "发现新版本 {version}，请到 Release 页下载后手动替换（本启动器不会自动替换运行中的程序）。",
        "up_to_date": "已是最新版本（{version}）。",
        "update_failed": "检查更新失败（离线或无发布）：{error}",
        "create_shortcut": "创建桌面快捷方式",
        "shortcut_created": "快捷方式已创建：{path}",
        "language": "界面语言", "apply_language": "应用语言（重启生效）",
        "lan_discover": "发现局域网世界", "lan_join": "加入选中世界",
        "lan_none": "未发现局域网世界（确认对方已在同一局域网开放单人世界，且防火墙允许 UDP 4445 组播）。",
        "direct_connect": "直连助手", "ping": "检测延迟",
        "join_server": "一键加入",
        "coverage_note": COVERAGE_NOTE_ZH,
    },
    "en": {
        "app_title": "Aetheris",
        "tab_home": "Home", "tab_launch": "Launch",
        "tab_content": "Mods / Packs", "tab_instances": "Instances",
        "tab_worlds": "Worlds", "tab_servers": "Servers",
        "tab_crash": "Crash Analysis", "tab_screenshots": "Screenshots",
        "tab_options": "Game Settings", "tab_datapacks": "Data Packs",
        "tab_modpack": "Modpacks", "tab_download": "Downloads",
        "tab_account": "Account", "tab_logs": "Logs / Cleanup",
        "tab_performance": "Performance", "tab_update": "Update / Shortcuts",
        "tab_lan": "Multiplayer",
        "not_logged_in": "Not signed in", "ready": "Ready",
        "game_version": "Game version", "show_snapshots": "Show snapshots",
        "refresh_versions": "Refresh versions",
        "download_java": "Download Java",
        "mod_loader": "Mod loader",
        "loader_version_hint": "Loader version (blank = recommended)",
        "install_loader": "Install loader",
        "ms_login": "Microsoft sign-in (genuine account)",
        "login_ms": "Sign in with Microsoft",
        "settings": "Settings", "memory": "Allocated memory",
        "game_dir": "Game directory", "browse": "Browse…",
        "java_path": "Java path (blank = auto-detect)",
        "extra_jvm": "Extra JVM arguments (optional)",
        "install_repair": "Download / repair version",
        "launch_game": "▶  Launch game", "log": "Log",
        "check_update": "Check for updates",
        "open_download": "Open download page",
        "current_version": "Current version: {version}",
        "update_available": "Version {version} is available. Download it from the Release page and replace manually (this launcher never replaces itself while running).",
        "up_to_date": "You are up to date ({version}).",
        "update_failed": "Update check failed (offline or no release): {error}",
        "create_shortcut": "Create desktop shortcut",
        "shortcut_created": "Shortcut created: {path}",
        "language": "Interface language",
        "apply_language": "Apply language (restart to take effect)",
        "lan_discover": "Discover LAN worlds",
        "lan_join": "Join selected world",
        "lan_none": "No LAN worlds found (make sure the host opened a single-player world to LAN on the same network and UDP 4445 multicast is allowed).",
        "direct_connect": "Direct connect", "ping": "Ping",
        "join_server": "Join",
        "coverage_note": COVERAGE_NOTE_EN,
    },
}


def normalize_language(value) -> str:
    text = str(value or "").strip().lower().replace("_", "-")
    if text in ("en", "en-us", "en-gb", "english"):
        return "en"
    return "zh"  # zh / zh-cn / 未知一律回退中文（默认语言）


def t(key: str, language: str = DEFAULT_LANGUAGE, **fmt) -> str:
    lang = normalize_language(language)
    text = _STRINGS.get(lang, {}).get(key) \
        or _STRINGS["zh"].get(key) or key
    if fmt:
        try:
            return text.format(**fmt)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def keys() -> list[str]:
    return sorted(_STRINGS["zh"])


def coverage() -> dict:
    """各语言字符串数与缺失 key（诚实报告覆盖范围）。"""
    zh_keys = set(_STRINGS["zh"])
    result = {}
    for lang, table in _STRINGS.items():
        result[lang] = {"strings": len(table),
                        "missing": sorted(zh_keys - set(table))}
    result["note_zh"] = COVERAGE_NOTE_ZH
    result["note_en"] = COVERAGE_NOTE_EN
    return result

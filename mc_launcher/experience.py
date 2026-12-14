"""界面与体验（v0.12）：首页仪表盘数据、启动历史、主题、下载任务
记录、日志查看与垃圾清理核心逻辑（GUI/CLI 共用，全部本地处理）。

- 启动历史 history.json：版本/实例/账户名/时间/退出码/时长，不含 token。
- 公告：优先本地 NOTICE 文件，其次 GitHub Release 摘要（可注入 fetcher，
  带缓存与离线诚实回退）。
- 主题：深色/浅色/强调色/自定义背景图路径，持久化在 LauncherConfig。
- 下载任务记录 download-tasks.json：引擎批次汇总+任务状态（限量保留）。
- 日志：launcher/game/crash 日志列表、过滤/搜索/导出，导出先脱敏。
- 清理：只扫描已知安全类别（旧日志/崩溃报告/.part/缓存目录），
  删除前校验路径在游戏目录内且属可清理类别，防误删存档/版本文件。
"""
from __future__ import annotations

import gzip
import json
import os
import re
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import LauncherConfig, default_config_path
from .crash import redact_text

GITHUB_LATEST_RELEASE_URL = (
    "https://api.github.com/repos/MistHowlJade/Aetheris"
    "/releases/latest")
_NOTICE_NAMES = ("NOTICE.md", "NOTICE.txt", "NOTICE", "announcement.md",
                 "announcement.txt")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
ACCENT_PRESETS = {
    "草方块绿": "#3e8c46", "启动器蓝": "#3578c8", "石墨灰": "#5f6b76",
    "砖红": "#b4553f", "落日橙": "#d9822b",
}
DEFAULT_ACCENT = "#3e8c46"


def state_dir() -> Path:
    """启动器状态文件目录（history/download-tasks/公告缓存）。
    环境变量 SPRUCE_STATE_DIR 可覆盖（测试/便携模式）。"""
    override = os.environ.get("SPRUCE_STATE_DIR")
    return Path(override).expanduser() if override \
        else default_config_path().parent


def _recording_disabled() -> bool:
    return os.environ.get("SPRUCE_NO_STATE_RECORD") == "1"


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(
        timespec="seconds")


def _load_json_list(path: Path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    tmp.replace(path)


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" \
                else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


# ------------------------------------------------------------ 启动历史
@dataclass
class LaunchRecord:
    version: str = ""
    instance: str = ""
    account: str = ""
    started_at: str = ""
    finished_at: str = ""
    exit_code: int | None = None
    duration_seconds: float | None = None

    def summary(self) -> str:
        when = self.started_at[:16].replace("T", " ")
        parts = [when, self.instance or self.version or "?"]
        if self.instance and self.version:
            parts.append(self.version)
        if self.duration_seconds is not None:
            minutes = int(self.duration_seconds // 60)
            parts.append(f"游玩 {minutes} 分钟" if minutes
                         else f"游玩 {int(self.duration_seconds)} 秒")
        if self.exit_code not in (None, 0):
            parts.append(f"退出码 {self.exit_code}")
        return "  ".join(parts)


class LaunchHistory:
    """启动记录持久化（最新在前，限量保留）。"""

    def __init__(self, path: str | Path | None = None, limit: int = 200):
        self.path = Path(path) if path else state_dir() / "history.json"
        self.limit = limit

    def records(self) -> list[LaunchRecord]:
        known = set(LaunchRecord.__dataclass_fields__)  # type: ignore
        return [LaunchRecord(**{k: v for k, v in item.items()
                                if k in known})
                for item in _load_json_list(self.path)
                if isinstance(item, dict)]

    def record(self, version: str = "", instance: str = "",
               account: str = "", started_at: str = "",
               finished_at: str = "", exit_code: int | None = None,
               duration_seconds: float | None = None) -> LaunchRecord:
        entry = LaunchRecord(
            version=version, instance=instance, account=account,
            started_at=started_at or _now_iso(),
            finished_at=finished_at, exit_code=exit_code,
            duration_seconds=duration_seconds)
        if not _recording_disabled():
            items = [asdict(entry)] + [asdict(r) for r in self.records()]
            _save_json(self.path, items[:self.limit])
        return entry

    def recent(self, limit: int = 10) -> list[LaunchRecord]:
        return self.records()[:limit]

    def last_played(self) -> dict:
        """{实例名或版本: 最近启动时间}。"""
        out: dict[str, str] = {}
        for entry in self.records():
            for key in (entry.instance, entry.version):
                if key and key not in out:
                    out[key] = entry.started_at
        return out

    def stats(self) -> dict:
        records = self.records()
        total_seconds = sum(r.duration_seconds or 0 for r in records)
        return {"total_launches": len(records),
                "total_play_seconds": total_seconds,
                "total_play_hours": round(total_seconds / 3600, 2),
                "average_minutes": round(
                    total_seconds / len(records) / 60, 1) if records else 0,
                "last": records[0].summary() if records else ""}

    def play_seconds_by(self, key: str) -> dict:
        """按 instance/version/account 汇总游玩秒数（首页卡片用）。"""
        out: dict[str, float] = {}
        for record in self.records():
            name = getattr(record, key, "")
            if name:
                out[name] = out.get(name, 0.0) + \
                    (record.duration_seconds or 0)
        return out


def record_launch(version: str, instance: str = "", account: str = "",
                  started_monotonic: float | None = None,
                  exit_code: int | None = None,
                  history: LaunchHistory | None = None) -> LaunchRecord:
    """启动结束时记一笔（时长由 monotonic 差计算）；失败不影响游戏。"""
    duration = None
    if started_monotonic is not None:
        duration = max(0.0, time.monotonic() - started_monotonic)
    try:
        return (history or LaunchHistory()).record(
            version=version, instance=instance, account=account,
            finished_at=_now_iso(), exit_code=exit_code,
            duration_seconds=duration)
    except OSError:
        return LaunchRecord(version=version, instance=instance)


# ------------------------------------------------------------ 主题
@dataclass
class Theme:
    mode: str = "system"               # system / light / dark
    accent: str = "#3e8c46"
    background_image: str = ""

    def validate(self) -> "Theme":
        mode = str(self.mode or "system").strip().lower()
        self.mode = mode if mode in ("system", "light", "dark") else "system"
        accent = str(self.accent or "").strip()
        if accent in ACCENT_PRESETS:
            accent = ACCENT_PRESETS[accent]
        self.accent = accent.lower() if _HEX_RE.match(accent) else "#3e8c46"
        self.background_image = str(self.background_image or "").strip()
        return self

    @classmethod
    def from_config(cls, cfg: LauncherConfig) -> "Theme":
        accent = getattr(cfg, "theme_accent", "#3e8c46")
        if str(accent).lower() in ("#7c5cff", "#6d5df0", "#38e1c6",
                                   "#4caf50", "#3a9c4e"):
            accent = "#3e8c46"  # 旧默认色迁移为草方块绿
        return cls(mode=getattr(cfg, "theme_mode", "system"),
                   accent=accent,
                   background_image=getattr(cfg, "theme_background", "")
                   ).validate()

    def apply_to_config(self, cfg: LauncherConfig) -> LauncherConfig:
        self.validate()
        cfg.theme_mode = self.mode
        cfg.theme_accent = self.accent
        cfg.theme_background = self.background_image
        return cfg

    def palette(self) -> dict:
        """GUI 配色（暖中性浅/深两版；system 按浅色给 Tk fallback）。"""
        if self.mode in ("light", "system"):
            base = {"bg": "#f7f4ee", "panel": "#fdfbf7", "fg": "#1f1b16",
                    "muted": "#5e554a", "field": "#fdfbf7",
                    "log_bg": "#fdfbf7", "log_fg": "#2a2a26",
                    "button": "#efe9df", "button_active": "#e3ddd0",
                    "sidebar": "#f1ece2", "border": "#e3ddd0",
                    "nav_hover": "#efe9df", "nav_active": "#e7efe4",
                    "accent2": "#3e8c46"}
        else:
            base = {"bg": "#161513", "panel": "#1c1a18",
                    "fg": "#efe9de", "muted": "#aaa398",
                    "field": "#1c1a18", "log_bg": "#12110f",
                    "log_fg": "#efe9de", "button": "#262421",
                    "button_active": "#33302a", "sidebar": "#12110f",
                    "border": "#33302a", "nav_hover": "#262421",
                    "nav_active": "#26382b", "accent2": "#6ec460"}
        base["accent"] = self.accent
        base["accent_dark"] = _darken(self.accent)
        return base

    def background_path(self) -> Path | None:
        if not self.background_image:
            return None
        path = Path(self.background_image).expanduser()
        return path if path.is_file() else None


def _darken(hex_color: str, factor: float = 0.78) -> str:
    match = _HEX_RE.match(hex_color or "")
    if not match:
        return "#388e3c"
    rgb = [int(hex_color[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{int(c * factor):02x}" for c in rgb)


# ------------------------------------------------------------ 公告
@dataclass
class Announcement:
    title: str
    body: str
    source: str          # local / github-release / cache / none
    url: str = ""

    def summary(self) -> str:
        return f"{self.title}\n{self.body}".strip()


def local_announcement(search_dirs: list[Path]) -> Announcement | None:
    for directory in search_dirs:
        for name in _NOTICE_NAMES:
            path = Path(directory) / name
            if path.is_file():
                try:
                    text = path.read_text(
                        encoding="utf-8", errors="replace").strip()
                except OSError:
                    continue
                if text:
                    lines = text.splitlines()
                    title = lines[0].lstrip("# ").strip() or "公告"
                    return Announcement(
                        title=title, body="\n".join(lines[1:]).strip(),
                        source="local")
    return None


def _fetch_github_release(url: str, timeout: float = 8.0) -> dict:
    request = urllib.request.Request(
        url, headers={"User-Agent": "aetheris",
                      "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def github_announcement(fetcher=None, cache_path: Path | None = None,
                        max_age_seconds: float = 6 * 3600) -> Announcement:
    """GitHub 最新 Release 摘要；优先新鲜缓存，联网失败回退旧缓存，
    都没有则诚实返回 none（不编造公告）。"""
    cache = Path(cache_path) if cache_path else \
        state_dir() / "announcement-cache.json"
    cached = None
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("title"):
            cached = data
            if time.time() - float(data.get("fetched_at") or 0) \
                    < max_age_seconds:
                return Announcement(title=data["title"],
                                    body=data.get("body", ""),
                                    source="cache",
                                    url=data.get("url", ""))
    except (OSError, json.JSONDecodeError, ValueError):
        cached = None
    try:
        release = (fetcher or _fetch_github_release)(
            GITHUB_LATEST_RELEASE_URL)
        title = str(release.get("name") or release.get("tag_name")
                    or "最新发布")
        body = str(release.get("body") or "").strip()
        url = str(release.get("html_url") or "")
        if not _recording_disabled():
            try:
                _save_json(cache, {"title": title, "body": body[:2000],
                                   "url": url, "fetched_at": time.time()})
            except OSError:
                pass
        return Announcement(title=title, body=body[:2000],
                            source="github-release", url=url)
    except Exception:
        if cached:
            return Announcement(title=cached["title"],
                                body=cached.get("body", ""),
                                source="cache", url=cached.get("url", ""))
        return Announcement(title="暂无公告",
                            body="本地无 NOTICE 文件，GitHub Release "
                                 "摘要获取失败（离线或无发布）。",
                            source="none")


def get_announcement(game_dir: str | Path, online: bool = False,
                     fetcher=None) -> Announcement:
    local = local_announcement(
        [Path(game_dir).expanduser(), state_dir(), Path.cwd()])
    if local:
        return local
    if online:
        return github_announcement(fetcher=fetcher)
    return Announcement(
        title="暂无公告",
        body="在游戏目录放 NOTICE.md 可显示本地公告；"
             "或联网获取 GitHub Release 摘要。",
        source="none")


# ------------------------------------------------------------ 首页仪表盘
@dataclass
class Dashboard:
    instances: list = field(default_factory=list)   # 卡片 dict 列表
    installed_versions: list = field(default_factory=list)
    recent: list = field(default_factory=list)      # LaunchRecord 列表
    stats: dict = field(default_factory=dict)
    announcement: Announcement | None = None

    def to_dict(self) -> dict:
        return {"instances": self.instances,
                "installed_versions": self.installed_versions,
                "recent": [asdict(r) for r in self.recent],
                "stats": self.stats,
                "announcement": asdict(self.announcement)
                if self.announcement else None}

    def summary(self) -> str:
        lines = ["== 首页 =="]
        if self.announcement:
            lines.append(f"公告（{self.announcement.source}）："
                         f"{self.announcement.title}")
            if self.announcement.body:
                lines.append(self.announcement.body[:500])
        lines.append(f"启动次数：{self.stats.get('total_launches', 0)}，"
                     f"累计游玩约 "
                     f"{int(self.stats.get('total_play_seconds', 0) // 60)} 分钟")
        lines.append("-- 最近游玩 --")
        lines += [r.summary() for r in self.recent] or ["（暂无记录）"]
        lines.append("-- 实例 --")
        for card in self.instances:
            lines.append(
                f"{card['name']}{'（当前）' if card['active'] else ''}  "
                f"{card['game_version'] or '?'}  {card['loader']}  "
                f"Mod {card['mods']} 个"
                + (f"  游玩 {card.get('play_hours', 0)} 小时"
                   if card.get("play_seconds") else "")
                + (f"  上次 {card['last_played'][:16].replace('T', ' ')}"
                   if card["last_played"] else ""))
        if not self.instances:
            lines.append("（暂无实例）")
        lines.append("-- 已安装版本 --")
        lines.append("、".join(self.installed_versions) or "（无）")
        return "\n".join(lines)


def _count_mods(root: Path) -> int:
    mods = root / "mods"
    if not mods.is_dir():
        return 0
    return sum(1 for p in mods.iterdir()
               if p.is_file() and p.suffix.lower() in (".jar", ".zip"))


def build_dashboard(cfg: LauncherConfig, online_announcement: bool = False,
                    fetcher=None, history: LaunchHistory | None = None,
                    store=None) -> Dashboard:
    from .instances import InstanceStore
    from .porting import instance_content_root
    store = store if store is not None else InstanceStore()
    history = history or LaunchHistory()
    last_played = history.last_played()
    play_by_instance = history.play_seconds_by("instance")
    active = store.active()
    cards = []
    for inst in store.list():
        root = instance_content_root(inst, cfg.game_path)
        cards.append({
            "name": inst.name, "game_version": inst.game_version,
            "loader": inst.loader, "loader_version": inst.loader_version,
            "memory_mb": inst.memory_mb, "isolated": inst.isolated,
            "active": bool(active and active.name == inst.name),
            "mods": _count_mods(root),
            "last_played": last_played.get(inst.name, ""),
            "play_seconds": play_by_instance.get(inst.name, 0.0),
            "play_hours": round(
                play_by_instance.get(inst.name, 0.0) / 3600, 2),
        })
    versions_dir = cfg.game_path / "versions"
    installed = sorted(
        p.name for p in versions_dir.iterdir()
        if p.is_dir() and (p / f"{p.name}.json").is_file()
    ) if versions_dir.is_dir() else []
    return Dashboard(
        instances=cards, installed_versions=installed,
        recent=history.recent(10), stats=history.stats(),
        announcement=get_announcement(
            cfg.game_path, online=online_announcement, fetcher=fetcher))


# ------------------------------------------------------------ 下载任务记录
@dataclass
class DownloadBatchRecord:
    label: str = ""
    started_at: str = ""
    finished_at: str = ""
    total: int = 0
    done: int = 0
    skipped: int = 0
    failed: int = 0
    cancelled: int = 0
    bytes_downloaded: int = 0
    tasks: list = field(default_factory=list)  # {label,status,error,size}

    @property
    def status(self) -> str:
        if self.failed:
            return "部分失败"
        if self.cancelled:
            return "已取消"
        return "完成"

    def summary(self) -> str:
        when = self.started_at[:16].replace("T", " ")
        return (f"{when}  {self.label or '下载'}  [{self.status}]  "
                f"{self.done + self.skipped}/{self.total} 个文件"
                + (f"，失败 {self.failed}" if self.failed else "")
                + f"，{human_size(self.bytes_downloaded)}")


class DownloadTaskRegistry:
    """下载批次记录（最新在前，限量；单批任务明细限量防文件膨胀）。"""

    def __init__(self, path: str | Path | None = None, limit: int = 50,
                 task_limit: int = 200):
        self.path = Path(path) if path else \
            state_dir() / "download-tasks.json"
        self.limit, self.task_limit = limit, task_limit

    def batches(self) -> list[DownloadBatchRecord]:
        known = set(DownloadBatchRecord.__dataclass_fields__)  # type: ignore
        return [DownloadBatchRecord(**{k: v for k, v in item.items()
                                       if k in known})
                for item in _load_json_list(self.path)
                if isinstance(item, dict)]

    def record_engine_result(self, label: str, result,
                             started_at: str = "") -> DownloadBatchRecord:
        tasks = list(getattr(result, "tasks", []) or [])
        batch = DownloadBatchRecord(
            label=label, started_at=started_at or _now_iso(),
            finished_at=_now_iso(), total=len(tasks),
            done=sum(1 for t in tasks if t.status == "done"),
            skipped=sum(1 for t in tasks if t.status == "skipped"),
            failed=sum(1 for t in tasks if t.status == "failed"),
            cancelled=sum(1 for t in tasks if t.status == "cancelled"),
            bytes_downloaded=sum(getattr(t, "downloaded", 0) or 0
                                 for t in tasks),
            tasks=[{"label": t.label, "status": t.status,
                    "error": (t.error or "")[:200],
                    "size": t.size} for t in tasks[:self.task_limit]])
        if not _recording_disabled() and tasks:
            try:
                items = [asdict(batch)] + [asdict(b)
                                           for b in self.batches()]
                _save_json(self.path, items[:self.limit])
            except OSError:
                pass
        return batch

    def clear(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass


# ------------------------------------------------------------ 日志查看
@dataclass
class LogFile:
    path: str
    kind: str            # launcher / game / crash / jvm
    size: int = 0
    modified_at: str = ""

    def summary(self) -> str:
        return (f"[{self.kind}] {Path(self.path).name}  "
                f"{human_size(self.size)}  "
                f"{self.modified_at[:16].replace('T', ' ')}")


def list_logs(game_dir: str | Path, limit: int = 100) -> list[LogFile]:
    game_dir = Path(game_dir).expanduser()
    found: list[LogFile] = []

    def add(path: Path, kind: str) -> None:
        try:
            stat = path.stat()
        except OSError:
            return
        found.append(LogFile(
            path=str(path), kind=kind, size=stat.st_size,
            modified_at=datetime.fromtimestamp(
                stat.st_mtime).astimezone().isoformat(timespec="seconds")))

    logs_dir = game_dir / "logs"
    if logs_dir.is_dir():
        for path in logs_dir.iterdir():
            if not path.is_file():
                continue
            if path.name.startswith("mc-launcher"):
                add(path, "launcher")
            elif path.suffix in (".log", ".gz") or \
                    path.name.endswith(".log.gz"):
                add(path, "game")
    crash_dir = game_dir / "crash-reports"
    if crash_dir.is_dir():
        for path in crash_dir.iterdir():
            if path.is_file():
                add(path, "crash")
    if game_dir.is_dir():
        for path in game_dir.glob("hs_err_pid*.log"):
            add(path, "jvm")
    found.sort(key=lambda item: item.modified_at, reverse=True)
    return found[:limit]


def read_log(path: str | Path, tail_lines: int = 500,
             keyword: str = "", level: str = "") -> list[str]:
    """读日志（支持 .gz），按关键词/级别过滤，返回脱敏后的行。"""
    path = Path(path).expanduser()
    try:
        if path.suffix == ".gz":
            with gzip.open(path, "rt", encoding="utf-8",
                           errors="replace") as fh:
                lines = fh.read().splitlines()
        else:
            lines = path.read_text(encoding="utf-8",
                                   errors="replace").splitlines()
    except OSError as exc:
        raise RuntimeError(f"无法读取日志 {path}：{exc}") from exc
    if level:
        pattern = re.compile(rf"\b{re.escape(level.upper())}\b")
        lines = [line for line in lines if pattern.search(line.upper())]
    if keyword:
        lines = [line for line in lines
                 if keyword.lower() in line.lower()]
    if tail_lines and tail_lines > 0:
        lines = lines[-tail_lines:]
    return [redact_text(line) for line in lines]


def export_log(path: str | Path, out_path: str | Path,
               keyword: str = "", level: str = "",
               tail_lines: int = 0) -> dict:
    lines = read_log(path, tail_lines=tail_lines, keyword=keyword,
                     level=level)
    out = Path(out_path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    header = (f"# Aetheris 启动器日志导出（已脱敏）\n# 来源：{path}\n"
              f"# 导出时间：{_now_iso()}"
              + (f"\n# 过滤：keyword={keyword} level={level}"
                 if keyword or level else "") + "\n")
    out.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return {"path": str(out), "lines": len(lines)}


# ------------------------------------------------------------ 垃圾清理
_CLEANUP_RULES = (
    # (类别, 相对目录, 文件名判断, 说明)
    ("old-logs", "logs", lambda n: n.endswith(".log.gz")
     or re.match(r"^\d{4}-\d{2}-\d{2}-\d+\.log(\.gz)?$", n),
     "旧游戏日志（归档/按日期）"),
    ("crash-reports", "crash-reports", lambda n: True, "崩溃报告"),
    ("jvm-crash", ".", lambda n: n.startswith("hs_err_pid")
     and n.endswith(".log"), "JVM 崩溃日志"),
    ("partial-downloads", ".", lambda n: n.endswith(".part"),
     "未完成的下载残片（.part，删除后需重新下载）"),
)
_CACHE_DIRS = (".cache", "webcache", "cache")


@dataclass
class CleanupItem:
    path: str
    category: str
    size: int = 0
    modified_at: str = ""
    description: str = ""

    def summary(self) -> str:
        return (f"[{self.category}] {self.path}  {human_size(self.size)}"
                f"  {self.description}")


@dataclass
class CleanupScan:
    items: list = field(default_factory=list)
    total_size: int = 0

    def by_category(self) -> dict:
        out: dict[str, dict] = {}
        for item in self.items:
            entry = out.setdefault(item.category,
                                   {"count": 0, "size": 0})
            entry["count"] += 1
            entry["size"] += item.size
        return out

    def summary(self) -> str:
        lines = [f"可清理 {len(self.items)} 项，共 "
                 f"{human_size(self.total_size)}"]
        for category, entry in sorted(self.by_category().items()):
            lines.append(f"  {category}：{entry['count']} 项，"
                         f"{human_size(entry['size'])}")
        return "\n".join(lines)


def _is_old(path: Path, older_than_days: float, now: float) -> bool:
    if older_than_days <= 0:
        return True
    try:
        return now - path.stat().st_mtime >= older_than_days * 86400
    except OSError:
        return False


def scan_cleanup(game_dir: str | Path,
                 older_than_days: float = 30) -> CleanupScan:
    """扫描可清理项：只含已知安全类别，绝不含 saves/versions/mods/
    options.txt/latest.log。"""
    game_dir = Path(game_dir).expanduser()
    now = time.time()
    items: list[CleanupItem] = []

    def add(path: Path, category: str, description: str) -> None:
        if path.is_symlink() or not path.is_file():
            return
        if not _is_old(path, older_than_days, now):
            return
        try:
            stat = path.stat()
        except OSError:
            return
        items.append(CleanupItem(
            path=str(path), category=category, size=stat.st_size,
            modified_at=datetime.fromtimestamp(
                stat.st_mtime).astimezone().isoformat(timespec="seconds"),
            description=description))

    for category, rel_dir, matcher, description in _CLEANUP_RULES:
        directory = game_dir if rel_dir == "." else game_dir / rel_dir
        if not directory.is_dir():
            continue
        if category == "partial-downloads":
            candidates = [p for p in game_dir.rglob("*.part")
                          if "saves" not in p.parts]
        else:
            candidates = [p for p in directory.iterdir() if p.is_file()]
        for path in candidates:
            if path.name in ("latest.log", "mc-launcher-latest.log"):
                continue
            if matcher(path.name):
                add(path, category, description)
    for cache_name in _CACHE_DIRS:
        cache_dir = game_dir / cache_name
        if cache_dir.is_dir() and not cache_dir.is_symlink():
            for path in cache_dir.rglob("*"):
                if path.is_file():
                    add(path, "cache", f"缓存目录 {cache_name}/")
    items.sort(key=lambda item: item.size, reverse=True)
    return CleanupScan(items=items,
                       total_size=sum(i.size for i in items))


def _cleanup_allowed(path: Path, game_dir: Path) -> bool:
    """删除前复核：必须在游戏目录内、属可清理类别、非符号链接。"""
    try:
        resolved = path.resolve()
        base = game_dir.resolve()
    except OSError:
        return False
    if base not in resolved.parents and resolved != base:
        return False
    if path.is_symlink() or not path.is_file():
        return False
    rel_parts = resolved.relative_to(base).parts
    if any(part in ("saves", "versions", "mods", "resourcepacks",
                    "shaderpacks", "libraries", "assets")
           for part in rel_parts):
        return False
    name = path.name
    if name in ("latest.log", "mc-launcher-latest.log", "options.txt",
                "servers.dat"):
        return False
    if name.endswith(".part"):
        return True
    if rel_parts[0] in _CACHE_DIRS:
        return True
    if rel_parts[0] == "crash-reports":
        return True
    if name.startswith("hs_err_pid") and name.endswith(".log"):
        return True
    if rel_parts[0] == "logs" and (name.endswith(".log.gz")
                                   or re.match(
                                       r"^\d{4}-\d{2}-\d{2}-\d+\.log",
                                       name)):
        return True
    return False


def clean_items(paths: list[str | Path], game_dir: str | Path) -> dict:
    """删除勾选项（逐项复核类别，拒绝越界/受保护路径）。"""
    game_dir = Path(game_dir).expanduser()
    deleted, refused, freed = [], [], 0
    for raw in paths:
        path = Path(raw).expanduser()
        if not _cleanup_allowed(path, game_dir):
            refused.append(str(path))
            continue
        try:
            size = path.stat().st_size
            path.unlink()
            deleted.append(str(path))
            freed += size
        except OSError:
            refused.append(str(path))
    return {"deleted": deleted, "refused": refused, "freed_bytes": freed}

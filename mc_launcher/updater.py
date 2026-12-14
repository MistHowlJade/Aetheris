"""启动器自更新检查（v0.15）。

查 GitHub Release API（MistHowlJade/Spruce-Launcher 最新发布），
比较版本、展示下载链接与更新日志，带缓存与离线回退。

诚实说明：只做「检查 + 给下载链接」，**不自动下载替换运行中的
程序**（跨平台自替换涉及签名/权限/回滚，手动下载 Release 产物
替换更安全，与 PCL2/HMCL 的自动更新仍有差距，见 ROADMAP）。
"""
from __future__ import annotations

import json
import os
import platform
import re
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import __version__
from .config import default_config_path

REPO = "MistHowlJade/Spruce-Launcher"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
NO_AUTO_REPLACE_NOTE = ("说明：本启动器只检查更新并给出下载链接，"
                        "不会自动替换运行中的程序；请下载新版产物后"
                        "手动替换（源码版 git pull / 解压覆盖）。")


class UpdateError(RuntimeError):
    pass


# ------------------------------------------------------------ 版本比较
def parse_version(text: str) -> tuple | None:
    """'v0.15.0' / '0.15' / 'v0.2.0-build.8' / '0.16.0-beta.1' → 可比元组。

    -build.N 是 CI 构建号（同一版本），比较时忽略；
    其他预发布后缀（beta/rc/alpha）排在正式版之前。
    无法解析返回 None。"""
    raw = str(text or "").strip().lower().lstrip("v")
    if not raw:
        return None
    raw = raw.split("+", 1)[0]
    main, _, suffix = raw.partition("-")
    parts = main.split(".")
    if not parts or not all(p.isdigit() for p in parts):
        return None
    numbers = tuple(int(p) for p in parts)
    numbers = numbers + (0,) * max(0, 3 - len(numbers))
    if not suffix or suffix.startswith("build"):
        return numbers + (1, "")          # 正式版
    return numbers + (0, suffix)          # 预发布 < 正式版


def compare_versions(a: str, b: str) -> int:
    """a<b 返回 -1，相等 0，a>b 返回 1；无法解析时按字符串比。"""
    pa, pb = parse_version(a), parse_version(b)
    if pa is None or pb is None:
        return (str(a) > str(b)) - (str(a) < str(b))
    return (pa > pb) - (pa < pb)


def is_newer(latest: str, current: str) -> bool:
    return compare_versions(latest, current) > 0


# ------------------------------------------------------------ Release
@dataclass
class ReleaseAsset:
    name: str
    url: str
    size: int = 0


@dataclass
class ReleaseInfo:
    tag: str
    version: str                 # tag 去掉 v 前缀
    name: str = ""
    body: str = ""               # 更新日志（截断保存）
    html_url: str = ""
    published_at: str = ""
    prerelease: bool = False
    assets: list = field(default_factory=list)  # list[ReleaseAsset]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ReleaseInfo":
        data = dict(data or {})
        assets = [ReleaseAsset(**{k: v for k, v in a.items()
                                  if k in ("name", "url", "size")})
                  for a in data.pop("assets", []) if isinstance(a, dict)]
        known = {f for f in cls.__dataclass_fields__}  # type: ignore
        return cls(assets=assets,
                   **{k: v for k, v in data.items() if k in known})


def parse_release(payload: dict) -> ReleaseInfo:
    if not isinstance(payload, dict) or not payload.get("tag_name"):
        raise UpdateError("GitHub Release 响应缺少 tag_name（可能尚无发布）")
    tag = str(payload["tag_name"])
    assets = []
    for item in payload.get("assets") or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("browser_download_url") or "")
        if url:
            assets.append(ReleaseAsset(
                name=str(item.get("name") or url.rsplit("/", 1)[-1]),
                url=url, size=int(item.get("size") or 0)))
    return ReleaseInfo(
        tag=tag, version=tag.lstrip("vV"),
        name=str(payload.get("name") or tag),
        body=str(payload.get("body") or "").strip()[:4000],
        html_url=str(payload.get("html_url") or RELEASES_PAGE),
        published_at=str(payload.get("published_at") or ""),
        prerelease=bool(payload.get("prerelease")), assets=assets)


_PLATFORM_KEYS = {
    "windows": ("windows", "win64", "win32", ".exe", ".msi"),
    "darwin": ("macos", "mac", "darwin", ".dmg"),
    "linux": ("linux", ".appimage", ".deb", ".tar.gz"),
}


def pick_asset(release: ReleaseInfo, system: str | None = None):
    """按当前平台挑最合适的下载产物；挑不到返回 None（用 Release 页）。"""
    system = (system or platform.system()).lower()
    keys = _PLATFORM_KEYS.get(system, ())
    for asset in release.assets:
        name = asset.name.lower()
        if any(k in name for k in keys):
            return asset
    return None


@dataclass
class UpdateCheck:
    current_version: str
    latest_version: str = ""
    update_available: bool = False
    source: str = "none"         # online / cache / none
    error: str = ""
    release: ReleaseInfo | None = None
    checked_at: float = 0.0
    note: str = NO_AUTO_REPLACE_NOTE

    def download_url(self, system: str | None = None) -> str:
        if self.release is None:
            return RELEASES_PAGE
        asset = pick_asset(self.release, system)
        return asset.url if asset else (self.release.html_url
                                        or RELEASES_PAGE)

    def summary(self, language: str = "zh") -> str:
        from .i18n import t
        lines = [t("current_version", language,
                   version=self.current_version)]
        if self.source == "none" or self.release is None:
            lines.append(t("update_failed", language,
                           error=self.error or "无可用发布信息"))
        elif self.update_available:
            lines.append(t("update_available", language,
                           version=self.latest_version))
            lines.append(f"下载：{self.download_url()}")
            if self.release.body:
                lines.append("更新日志：\n" + self.release.body)
        else:
            lines.append(t("up_to_date", language,
                           version=self.latest_version
                           or self.current_version))
        if self.source == "cache":
            lines.append("（离线回退：以上为上次联网检查的缓存结果）")
        lines.append(self.note)
        return "\n".join(lines)

    def to_dict(self) -> dict:
        data = asdict(self)
        return data


def default_cache_path() -> Path:
    override = os.environ.get("SPRUCE_STATE_DIR")
    base = Path(override).expanduser() if override \
        else default_config_path().parent
    return base / "update-cache.json"


def _fetch_latest(url: str, timeout: float = 8.0) -> dict:
    request = urllib.request.Request(url, headers={
        "User-Agent": f"spruce-launcher/{__version__}",
        "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def _load_cache(cache: Path):
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
        release = ReleaseInfo.from_dict(data["release"])
        return release, float(data.get("fetched_at") or 0)
    except (OSError, json.JSONDecodeError, KeyError, TypeError,
            ValueError):
        return None, 0.0


def check_for_update(current_version: str = __version__, fetcher=None,
                     cache_path: Path | None = None,
                     max_age_seconds: float = 6 * 3600,
                     force: bool = False,
                     timeout: float = 8.0) -> UpdateCheck:
    """检查更新：新鲜缓存直接用；联网失败回退旧缓存；都没有诚实报错。"""
    cache = Path(cache_path) if cache_path else default_cache_path()
    cached, fetched_at = _load_cache(cache)
    now = time.time()

    def build(release, source, error=""):
        return UpdateCheck(
            current_version=current_version,
            latest_version=release.version if release else "",
            update_available=bool(release) and is_newer(
                release.version, current_version),
            source=source, error=error, release=release, checked_at=now)

    if cached and not force and now - fetched_at < max_age_seconds:
        return build(cached, "cache")
    try:
        payload = (fetcher or (lambda url: _fetch_latest(url, timeout)))(
            LATEST_RELEASE_API)
        release = parse_release(payload)
    except Exception as exc:  # 离线/限流/无发布：回退缓存，不编造
        if cached:
            return build(cached, "cache", error=str(exc))
        return build(None, "none", error=str(exc))
    # 显式指定 cache_path 时照常写（测试/调用方意图明确）；
    # 默认路径在 SPRUCE_NO_STATE_RECORD=1 时不写真实状态
    if cache_path is not None or \
            os.environ.get("SPRUCE_NO_STATE_RECORD") != "1":
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp")
            tmp.write_text(json.dumps(
                {"release": release.to_dict(), "fetched_at": now},
                ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(cache)
        except OSError:
            pass
    return build(release, "online")

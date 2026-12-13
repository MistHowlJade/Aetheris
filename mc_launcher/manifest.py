"""Mojang 官方版本清单（version_manifest_v2）获取、缓存与解析。"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from .download import fetch_json

MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"


@dataclass
class VersionEntry:
    id: str
    type: str            # release / snapshot / old_beta / old_alpha
    url: str
    sha1: str = ""
    release_time: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> "VersionEntry":
        return cls(id=d["id"], type=d.get("type", "release"), url=d["url"],
                   sha1=d.get("sha1", ""), release_time=d.get("releaseTime", ""))


@dataclass
class Manifest:
    latest_release: str
    latest_snapshot: str
    versions: list[VersionEntry]

    @classmethod
    def from_dict(cls, data: dict) -> "Manifest":
        latest = data.get("latest", {})
        return cls(
            latest_release=latest.get("release", ""),
            latest_snapshot=latest.get("snapshot", ""),
            versions=[VersionEntry.from_dict(v) for v in data.get("versions", [])],
        )

    def filter(self, show_snapshots: bool = False) -> list[VersionEntry]:
        if show_snapshots:
            return [v for v in self.versions
                    if v.type in ("release", "snapshot")]
        return [v for v in self.versions if v.type == "release"]

    def get(self, version_id: str) -> VersionEntry | None:
        for v in self.versions:
            if v.id == version_id:
                return v
        return None


def cache_path(game_dir: Path) -> Path:
    return Path(game_dir) / "mc-launcher-cache" / "version_manifest_v2.json"


def fetch_manifest(game_dir: Path | None = None, use_cache: bool = False,
                   max_age_seconds: float = 3600,
                   source: str | None = None) -> Manifest:
    """优先联网拉取并写缓存；use_cache 或联网失败时回退到缓存。"""
    cache = cache_path(game_dir) if game_dir else None
    if use_cache and cache and cache.is_file():
        return Manifest.from_dict(json.loads(cache.read_text(encoding="utf-8")))
    if (cache and cache.is_file() and max_age_seconds > 0
            and time.time() - cache.stat().st_mtime < max_age_seconds):
        try:
            return Manifest.from_dict(json.loads(cache.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError, KeyError):
            pass
    try:
        data = fetch_json(MANIFEST_URL, source=source)
    except Exception:
        if cache and cache.is_file():   # 离线时用旧缓存兜底
            return Manifest.from_dict(json.loads(cache.read_text(encoding="utf-8")))
        raise
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data), encoding="utf-8")
    return Manifest.from_dict(data)

"""版本安装：version JSON / client.jar / libraries / natives / assets。

全部文件来自 Mojang 官方地址，带 SHA1 校验，已存在且校验通过则跳过。
"""
from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .download import download_file, file_ok
from .manifest import Manifest, fetch_manifest
from .rules import current_platform, evaluate_rules

ASSETS_BASE = "https://resources.download.minecraft.net"

# progress(done_items, total_items, message)
InstallProgress = Callable[[int, int, str], None]


@dataclass
class DownloadItem:
    url: str
    dest: Path
    sha1: str | None = None
    size: int | None = None
    label: str = ""


@dataclass
class InstallResult:
    version_id: str
    version_json: dict
    downloaded: int = 0
    skipped: int = 0
    natives_dir: Path | None = None


def version_dir(game_dir: Path, version_id: str) -> Path:
    return Path(game_dir) / "versions" / version_id


def client_jar_path(game_dir: Path, version_id: str) -> Path:
    return version_dir(game_dir, version_id) / f"{version_id}.jar"


def library_dest(game_dir: Path, artifact: dict) -> Path:
    return Path(game_dir) / "libraries" / artifact["path"]


def native_classifier(library: dict, os_name: str, arch: str) -> str | None:
    """libraries[].natives 映射，如 {"windows": "natives-windows-${arch}"}。"""
    natives = library.get("natives") or {}
    template = natives.get(os_name)
    if not template:
        return None
    return template.replace("${arch}", "64" if arch in ("x86_64", "arm64") else "32")


def asset_object_relpath(hash_: str) -> str:
    return f"{hash_[:2]}/{hash_}"


def asset_object_url(hash_: str) -> str:
    return f"{ASSETS_BASE}/{asset_object_relpath(hash_)}"


def collect_library_items(version_json: dict, game_dir: Path,
                          os_name: str | None = None,
                          arch: str | None = None) -> tuple[list[DownloadItem], list[DownloadItem]]:
    """返回 (普通 libraries, natives jars)。按 rules 过滤当前平台。"""
    os_name, arch = (os_name, arch) if os_name and arch else current_platform()
    libs: list[DownloadItem] = []
    natives: list[DownloadItem] = []
    for lib in version_json.get("libraries", []):
        if not evaluate_rules(lib.get("rules"), os_name, arch):
            continue
        downloads = lib.get("downloads") or {}
        artifact = downloads.get("artifact")
        if artifact and artifact.get("url"):
            libs.append(DownloadItem(
                url=artifact["url"], dest=library_dest(game_dir, artifact),
                sha1=artifact.get("sha1"), size=artifact.get("size"),
                label=lib.get("name", artifact.get("path", ""))))
        classifier = native_classifier(lib, os_name, arch)
        if classifier:
            cls = (downloads.get("classifiers") or {}).get(classifier)
            if cls and cls.get("url"):
                natives.append(DownloadItem(
                    url=cls["url"], dest=library_dest(game_dir, cls),
                    sha1=cls.get("sha1"), size=cls.get("size"),
                    label=f"{lib.get('name', '')} ({classifier})"))
    return libs, natives


def extract_natives(native_jars: list[Path], natives_dir: Path,
                    exclude: list[str] | None = None) -> int:
    """把 natives jar 解压到 natives_dir（跳过 META-INF 与签名文件）。"""
    natives_dir.mkdir(parents=True, exist_ok=True)
    exclude = exclude or []
    count = 0
    for jar in native_jars:
        if not jar.is_file():
            continue
        with zipfile.ZipFile(jar) as zf:
            for name in zf.namelist():
                if name.endswith("/") or name.startswith("META-INF/"):
                    continue
                if any(name.startswith(e) for e in exclude):
                    continue
                target = natives_dir / Path(name).name
                target.write_bytes(zf.read(name))
                count += 1
    return count


def _run_items(items: list[DownloadItem], done: int, total: int,
               progress: InstallProgress | None,
               result: InstallResult) -> int:
    for item in items:
        existed = file_ok(item.dest, item.sha1, item.size)
        download_file(item.url, item.dest, sha1=item.sha1, size=item.size)
        if existed:
            result.skipped += 1
        else:
            result.downloaded += 1
        done += 1
        if progress:
            progress(done, total, item.label or item.dest.name)
    return done


def install_version(version_id: str, game_dir: Path,
                    progress: InstallProgress | None = None,
                    manifest: Manifest | None = None,
                    include_assets: bool = True) -> InstallResult:
    """完整安装一个版本（已下载文件会跳过，可重复执行做修复）。"""
    game_dir = Path(game_dir)
    manifest = manifest or fetch_manifest(game_dir)
    entry = manifest.get(version_id)
    if entry is None:
        raise ValueError(f"官方版本清单中没有版本：{version_id}")

    vdir = version_dir(game_dir, version_id)
    vdir.mkdir(parents=True, exist_ok=True)
    json_path = vdir / f"{version_id}.json"
    download_file(entry.url, json_path, sha1=entry.sha1 or None)
    version_json = json.loads(json_path.read_text(encoding="utf-8"))
    result = InstallResult(version_id=version_id, version_json=version_json)

    libs, native_items = collect_library_items(version_json, game_dir)

    asset_items: list[DownloadItem] = []
    asset_index = version_json.get("assetIndex") or {}
    if include_assets and asset_index.get("url"):
        index_path = game_dir / "assets" / "indexes" / f"{asset_index['id']}.json"
        download_file(asset_index["url"], index_path,
                      sha1=asset_index.get("sha1"), size=asset_index.get("size"))
        index_data = json.loads(index_path.read_text(encoding="utf-8"))
        seen_hashes: set[str] = set()
        for obj in (index_data.get("objects") or {}).values():
            h = obj["hash"]
            if h in seen_hashes:
                continue
            seen_hashes.add(h)
            asset_items.append(DownloadItem(
                url=asset_object_url(h),
                dest=game_dir / "assets" / "objects" / asset_object_relpath(h),
                sha1=h, size=obj.get("size"), label=f"assets {h[:8]}"))

    client = (version_json.get("downloads") or {}).get("client") or {}
    items: list[DownloadItem] = []
    if client.get("url"):
        items.append(DownloadItem(
            url=client["url"], dest=client_jar_path(game_dir, version_id),
            sha1=client.get("sha1"), size=client.get("size"),
            label=f"{version_id}.jar"))
    items += libs

    total = len(items) + len(native_items) + len(asset_items) + 1
    done = _run_items(items, 0, total, progress, result)
    done = _run_items(native_items, done, total, progress, result)
    done = _run_items(asset_items, done, total, progress, result)

    natives_dir = vdir / "natives"
    excludes: list[str] = []
    for lib in version_json.get("libraries", []):
        excludes += ((lib.get("extract") or {}).get("exclude") or [])
    extract_natives([i.dest for i in native_items], natives_dir, excludes)
    result.natives_dir = natives_dir
    if progress:
        progress(total, total, "安装完成")
    return result


def load_installed_version_json(game_dir: Path, version_id: str) -> dict | None:
    path = version_dir(game_dir, version_id) / f"{version_id}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def is_installed(game_dir: Path, version_id: str) -> bool:
    return (client_jar_path(game_dir, version_id).is_file()
            and load_installed_version_json(game_dir, version_id) is not None)

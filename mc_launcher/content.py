"""Mod / 资源包 / 光影管理，以及 Modrinth 搜索与下载（标准库 only）。"""
from __future__ import annotations

import json
import shutil
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Union

from .download import download_file, fetch_json

# kind -> 允许的扩展名（小写，含点）
CONTENT_KINDS: dict[str, tuple[str, ...]] = {
    "mods": (".jar",),
    "resourcepacks": (".zip",),
    "shaderpacks": (".zip",),
}

DISABLED_SUFFIX = ".disabled"

MODRINTH_API = "https://api.modrinth.com/v2"

# Modrinth project_type -> 本地 content kind
_MODRINTH_KIND_MAP = {
    "mod": "mods",
    "resourcepack": "resourcepacks",
    "shader": "shaderpacks",
    # 容忍直接传本地 kind 名
    "mods": "mods",
    "resourcepacks": "resourcepacks",
    "shaderpacks": "shaderpacks",
}


def _validate_kind(kind: str) -> str:
    if kind not in CONTENT_KINDS:
        raise ValueError(
            f"未知的内容类型：{kind!r}（应为 {', '.join(CONTENT_KINDS)}）")
    return kind


def content_dir(game_dir: Union[str, Path], kind: str) -> Path:
    """返回 game_dir 下对应内容目录，如 <game_dir>/mods。"""
    _validate_kind(kind)
    return Path(game_dir).expanduser() / kind


@dataclass
class ContentItem:
    name: str          # 展示名：文件名去掉 .disabled 后缀
    path: Path
    kind: str
    enabled: bool
    size: int = 0


def _matches_kind(filename: str, kind: str) -> bool:
    lower = filename.lower()
    if lower.endswith(DISABLED_SUFFIX):
        lower = lower[: -len(DISABLED_SUFFIX)]
    return any(lower.endswith(ext) for ext in CONTENT_KINDS[kind])


def list_content(game_dir: Union[str, Path], kind: str) -> list[ContentItem]:
    """列出某类内容（含 *.disabled 变体），按展示名排序；目录不存在返回 []。"""
    directory = content_dir(game_dir, kind)
    if not directory.is_dir():
        return []
    items: list[ContentItem] = []
    for path in directory.iterdir():
        if not path.is_file() or not _matches_kind(path.name, kind):
            continue
        enabled = not path.name.lower().endswith(DISABLED_SUFFIX)
        name = path.name if enabled else path.name[: -len(DISABLED_SUFFIX)]
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        items.append(ContentItem(name=name, path=path, kind=kind,
                                 enabled=enabled, size=size))
    items.sort(key=lambda item: item.name.lower())
    return items


def _unique_dest(directory: Path, filename: str) -> Path:
    """重名时加 (1)(2)… 后缀，不覆盖已有文件。

    foo.jar -> foo (1).jar；foo.jar.disabled -> foo (1).jar.disabled
    """
    dest = directory / filename
    if not dest.exists():
        return dest
    disabled = filename.lower().endswith(DISABLED_SUFFIX)
    base = filename[: -len(DISABLED_SUFFIX)] if disabled else filename
    stem, dot, ext = base.rpartition(".")
    if not dot:  # 无扩展名（理论上不会发生，扩展名已校验）
        stem, ext = base, ""
    suffix = ("." + ext if ext else "") + (DISABLED_SUFFIX if disabled else "")
    index = 1
    while True:
        candidate = directory / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def import_content(game_dir: Union[str, Path], kind: str,
                   source: Union[str, Path]) -> Path:
    """把本地文件复制进对应内容目录，返回目标路径。

    源扩展名须与 kind 匹配（允许带 .disabled 后缀，导入后保持禁用状态）；
    重名时自动加 (1)(2) 后缀，不覆盖。
    """
    directory = content_dir(game_dir, kind)
    source = Path(source).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"要导入的文件不存在：{source}")
    if not _matches_kind(source.name, kind):
        allowed = "、".join(CONTENT_KINDS[kind])
        raise ValueError(
            f"文件扩展名与类型不匹配：{source.name}（{kind} 只接受 {allowed}）")
    directory.mkdir(parents=True, exist_ok=True)
    dest = _unique_dest(directory, source.name)
    shutil.copy2(source, dest)
    return dest


def _as_path(item_or_path: Union[ContentItem, str, Path]) -> Path:
    if isinstance(item_or_path, ContentItem):
        return Path(item_or_path.path)
    return Path(item_or_path)


def set_enabled(item_or_path: Union[ContentItem, str, Path],
                enabled: bool) -> Path:
    """启用/禁用：重命名加/去 .disabled 后缀，返回新路径。

    已是目标状态时原样返回；目标文件已存在时抛 FileExistsError。
    """
    path = _as_path(item_or_path)
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")
    is_disabled = path.name.lower().endswith(DISABLED_SUFFIX)
    if enabled and not is_disabled:
        return path
    if not enabled and is_disabled:
        return path
    if enabled:
        target = path.with_name(path.name[: -len(DISABLED_SUFFIX)])
    else:
        target = path.with_name(path.name + DISABLED_SUFFIX)
    if target.exists():
        raise FileExistsError(f"目标文件已存在，无法重命名：{target.name}")
    path.rename(target)
    return target


def toggle_content(item_or_path: Union[ContentItem, str, Path]) -> Path:
    """切换启用/禁用状态，返回新路径。"""
    path = _as_path(item_or_path)
    enabled = not path.name.lower().endswith(DISABLED_SUFFIX)
    return set_enabled(path, not enabled)


def delete_content(path: Union[ContentItem, str, Path]) -> None:
    """删除一个内容文件；拒绝删除目录。"""
    target = _as_path(path)
    if target.is_dir():
        raise IsADirectoryError(f"拒绝删除目录：{target}")
    if not target.is_file():
        raise FileNotFoundError(f"文件不存在：{target}")
    target.unlink()


# ---------------------------------------------------------------- Modrinth

def modrinth_kind(project_type: str) -> str:
    """Modrinth project_type -> 本地 kind：mod->mods 等。"""
    try:
        return _MODRINTH_KIND_MAP[(project_type or "").strip().lower()]
    except KeyError:
        raise ValueError(f"不支持的 Modrinth 项目类型：{project_type!r}") from None


def parse_modrinth_search(data) -> list[dict]:
    """把 /search 响应精简为 [{slug,title,description,downloads,
    project_id,latest_version}]。纯函数，便于测试。"""
    hits: Iterable = []
    if isinstance(data, dict):
        hits = data.get("hits") or []
    elif isinstance(data, list):
        hits = data
    result = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        result.append({
            "slug": hit.get("slug", ""),
            "title": hit.get("title", ""),
            "description": hit.get("description", ""),
            "downloads": hit.get("downloads", 0),
            "project_id": hit.get("project_id") or hit.get("id", ""),
            "latest_version": hit.get("latest_version", ""),
            # 保留 project_type，download_modrinth 据此决定落到哪个目录
            "project_type": hit.get("project_type", ""),
        })
    return result


def search_modrinth(query: str, game_version: str | None = None,
                    loader: str | None = None, project_type: str = "mod",
                    limit: int = 20) -> list[dict]:
    """搜索 Modrinth 项目。loader 为 vanilla/空时不加 loader 过滤。"""
    facets: list[list[str]] = [[f"project_type:{project_type}"]]
    if game_version:
        facets.append([f"versions:{game_version}"])
    if loader and loader.lower() != "vanilla":
        facets.append([f"categories:{loader.lower()}"])
    params = {
        "query": query or "",
        "limit": max(1, min(int(limit), 100)),
        "facets": json.dumps(facets),
    }
    url = f"{MODRINTH_API}/search?" + urllib.parse.urlencode(params)
    return parse_modrinth_search(fetch_json(url))


def parse_modrinth_versions(data) -> list[dict]:
    """把 /project/{id}/version 响应精简。纯函数，便于测试。"""
    versions: Iterable = data if isinstance(data, list) else []
    result = []
    for version in versions:
        if not isinstance(version, dict):
            continue
        files = []
        for file_info in version.get("files") or []:
            if not isinstance(file_info, dict):
                continue
            files.append({
                "filename": file_info.get("filename", ""),
                "url": file_info.get("url", ""),
                "primary": bool(file_info.get("primary")),
                "size": file_info.get("size"),
                "hashes": dict(file_info.get("hashes") or {}),
            })
        result.append({
            "id": version.get("id", ""),
            "version_number": version.get("version_number", ""),
            "game_versions": list(version.get("game_versions") or []),
            "loaders": list(version.get("loaders") or []),
            "files": files,
        })
    return result


def get_modrinth_versions(project_id_or_slug: str,
                          game_version: str | None = None,
                          loader: str | None = None) -> list[dict]:
    """列出项目版本（Modrinth 返回顺序为新到旧），可按游戏版本/加载器过滤。"""
    project = urllib.parse.quote(str(project_id_or_slug), safe="")
    params: dict[str, str] = {}
    if game_version:
        params["game_versions"] = json.dumps([game_version])
    if loader and loader.lower() != "vanilla":
        params["loaders"] = json.dumps([loader.lower()])
    url = f"{MODRINTH_API}/project/{project}/version"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return parse_modrinth_versions(fetch_json(url))


def pick_primary_file(version: dict) -> dict | None:
    """取版本主文件：primary 优先，否则第一个；无文件返回 None。"""
    files = (version or {}).get("files") or []
    for file_info in files:
        if file_info.get("primary"):
            return file_info
    return files[0] if files else None


def download_modrinth(project, game_dir: Union[str, Path],
                      game_version: str | None = None,
                      loader: str | None = None, kind: str = "mods",
                      progress: Callable | None = None) -> Path:
    """下载项目最新兼容版本的主文件到内容目录，返回文件路径。

    project 可为搜索结果 dict（含 slug/project_id/project_type）或 slug/id 字符串。
    若 dict 带 project_type 且映射出的 kind 不是 mods（如资源包/光影），
    优先按 project_type 落目录，避免资源包被下进 mods/。
    无兼容版本时抛 RuntimeError。
    """
    if isinstance(project, dict):
        project_id = (project.get("project_id") or project.get("slug")
                      or project.get("id") or "")
        project_type = project.get("project_type") or ""
        if project_type:
            try:
                mapped = modrinth_kind(project_type)
            except ValueError:
                mapped = kind
            if mapped != "mods":
                kind = mapped
    else:
        project_id = str(project)
    if not project_id:
        raise ValueError("缺少 Modrinth 项目标识（slug 或 project_id）")
    _validate_kind(kind)

    versions = get_modrinth_versions(project_id, game_version, loader)
    chosen_file = None
    for version in versions:  # 新到旧，取第一个有可用文件的版本
        chosen_file = pick_primary_file(version)
        if chosen_file and chosen_file.get("url"):
            break
        chosen_file = None
    if not chosen_file:
        raise RuntimeError(
            f"没有找到与游戏版本 {game_version or '（不限）'}"
            f" / 加载器 {loader or '（不限）'} 兼容的版本：{project_id}")

    filename = Path(chosen_file.get("filename") or "").name
    if not filename:
        filename = Path(urllib.parse.urlparse(chosen_file["url"]).path).name
    if not filename:
        raise RuntimeError(f"Modrinth 返回的文件缺少文件名：{project_id}")
    directory = content_dir(game_dir, kind)
    directory.mkdir(parents=True, exist_ok=True)
    hashes = chosen_file.get("hashes") or {}
    return download_file(chosen_file["url"], directory / filename,
                         sha1=hashes.get("sha1"),
                         size=chosen_file.get("size"),
                         progress=progress)

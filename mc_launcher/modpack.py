"""整合包一键安装 / 导入（v0.7）。

支持三种本地整合包格式（自动识别）：
1. Modrinth ``.mrpack``：解析 ``modrinth.index.json``，按 files 列表
   下载（sha1/sha512 校验、env client/server 过滤），解压
   ``overrides/`` 与 ``client-overrides/``（防路径穿越），按
   dependencies 记录 Minecraft / Fabric / Forge / Quilt / NeoForge
   版本并尽量调用现有安装逻辑自动装加载器，创建实例。
2. CurseForge 整合包 zip：解析 ``manifest.json``（files 的
   projectID/fileID、minecraft 版本与 modLoaders、overrides 目录）。
   CurseForge 官方 API 需要 API key：无 key 且文件无直链字段时不
   瞎猜下载地址，而是生成待下载清单（pending-downloads.json）并
   明确提示；manifest 条目若带 downloadUrl/url 直链则直接下载。
3. 普通 ``.minecraft`` 结构 zip：含 mods/、config/、resourcepacks/
   等目录（或顶层单目录包裹），整体解压到实例游戏目录（防穿越，
   跳过 .jar 游戏本体与危险路径）。

下载走 download.DownloadEngine（并发/续传/镜像源）；downloader 可
注入（测试 mock），签名同 download_file。
"""
from __future__ import annotations

import json
import os
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .download import DownloadEngine, DownloadError, download_file, file_ok
from .instances import Instance, InstanceStore, sanitize_name

# progress(done_items, total_items, message)
ModpackProgress = Callable[[int, int, str], None]

MRPACK_INDEX = "modrinth.index.json"
CF_MANIFEST = "manifest.json"
PENDING_FILE = "pending-downloads.json"
PACK_INFO_FILE = "modpack.json"

# Modrinth dependencies 键 -> 内部加载器名
_DEPENDENCY_LOADERS = {
    "fabric-loader": "fabric",
    "forge": "forge",
    "quilt-loader": "quilt",
    "neoforge": "neoforge",
}

# 普通 zip 里认为是 .minecraft 结构的标志目录/文件
_MINECRAFT_MARKERS = ("mods/", "config/", "resourcepacks/", "shaderpacks/",
                      "saves/", "options.txt", "versions/", "libraries/",
                      "assets/", "datapacks/", "kubejs/", "scripts/")


class ModpackError(RuntimeError):
    pass


@dataclass
class ModpackFile:
    path: str                      # 相对实例游戏目录的路径
    downloads: list[str] = field(default_factory=list)
    sha1: str | None = None
    sha512: str | None = None
    size: int | None = None
    env_client: str = "required"   # required/optional/unsupported
    env_server: str = "required"
    project_id: int | None = None  # CurseForge
    file_id: int | None = None     # CurseForge
    required: bool = True

    def to_dict(self) -> dict:
        return {"path": self.path, "downloads": list(self.downloads),
                "sha1": self.sha1, "sha512": self.sha512,
                "size": self.size, "env_client": self.env_client,
                "env_server": self.env_server,
                "project_id": self.project_id, "file_id": self.file_id,
                "required": self.required}


@dataclass
class ModpackInfo:
    format: str                    # mrpack / curseforge / minecraft-zip
    name: str = ""
    version: str = ""
    summary: str = ""
    author: str = ""
    minecraft_version: str = ""
    loader: str = "vanilla"        # vanilla/fabric/forge/quilt/neoforge
    loader_version: str = ""
    files: list[ModpackFile] = field(default_factory=list)
    overrides_dirs: list[str] = field(default_factory=list)
    raw_dependencies: dict = field(default_factory=dict)

    def client_files(self) -> list[ModpackFile]:
        """客户端需要的文件（env.client != unsupported）。"""
        return [f for f in self.files if f.env_client != "unsupported"]

    def to_dict(self) -> dict:
        return {"format": self.format, "name": self.name,
                "version": self.version, "summary": self.summary,
                "author": self.author,
                "minecraft_version": self.minecraft_version,
                "loader": self.loader,
                "loader_version": self.loader_version,
                "files": [f.to_dict() for f in self.files],
                "overrides_dirs": list(self.overrides_dirs),
                "dependencies": dict(self.raw_dependencies)}


@dataclass
class ModpackInstallResult:
    info: ModpackInfo
    instance: Instance
    game_dir: Path
    downloaded: int = 0
    skipped: int = 0
    extracted: int = 0             # overrides/普通 zip 解压文件数
    pending: list[ModpackFile] = field(default_factory=list)
    loader_installed: bool = False
    loader_note: str = ""
    pending_path: Path | None = None

    def summary(self) -> str:
        text = (f"整合包「{self.info.name or self.instance.name}」"
                f"（{self.info.format}）已安装到实例 "
                f"「{self.instance.name}」：{self.game_dir}\n"
                f"游戏版本 {self.info.minecraft_version or '未知'}，"
                f"加载器 {self.info.loader}"
                f"{' ' + self.info.loader_version if self.info.loader_version else ''}；"
                f"下载 {self.downloaded} 个文件（跳过已存在 "
                f"{self.skipped}），解压 {self.extracted} 个文件。")
        if self.loader_note:
            text += f"\n{self.loader_note}"
        if self.pending:
            text += (f"\n⚠ {len(self.pending)} 个文件未能自动下载"
                     f"（见 {self.pending_path}），需手动补齐后放入对应目录。")
        return text


# ------------------------------------------------------------ 安全路径

def safe_join(base: Path, relative: str) -> Path:
    """把整合包内相对路径安全拼到 base 下，防路径穿越/绝对路径。

    拒绝：绝对路径、盘符、``..`` 段、空路径。返回 base 内的 Path。
    """
    rel = str(relative or "").replace("\\", "/").strip()
    if not rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise ModpackError(f"不安全的整合包路径：{relative!r}")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ModpackError(f"不安全的整合包路径：{relative!r}")
    base_resolved = Path(base).resolve()
    target = base_resolved.joinpath(*parts)
    if target != base_resolved and base_resolved not in target.parents:
        raise ModpackError(f"路径穿越被拒绝：{relative!r}")
    return target


def _is_safe_member(name: str) -> bool:
    rel = str(name or "").replace("\\", "/")
    if not rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        return False
    return ".." not in rel.split("/")


# ------------------------------------------------------------ 格式识别

def detect_format(path: Path) -> str:
    """识别整合包格式：mrpack / curseforge / minecraft-zip。"""
    path = Path(path)
    if not path.is_file():
        raise ModpackError(f"整合包文件不存在：{path}")
    if not zipfile.is_zipfile(path):
        raise ModpackError(f"不是有效的 zip/mrpack 文件：{path.name}")
    with zipfile.ZipFile(path) as zf:
        names = [n.replace("\\", "/") for n in zf.namelist()]
    if MRPACK_INDEX in names:
        return "mrpack"
    if CF_MANIFEST in names:
        # 也有普通 zip 恰好带 manifest.json：校验像不像 CF 清单
        try:
            info = _parse_curseforge(path)
            if info.minecraft_version or info.files:
                return "curseforge"
        except ModpackError:
            pass
    prefix = _common_prefix(names)
    stripped = [n[len(prefix):] for n in names]
    if any(n.startswith(_MINECRAFT_MARKERS) or n in
           ("options.txt",) for n in stripped):
        return "minecraft-zip"
    if path.suffix.lower() == ".mrpack":
        raise ModpackError(
            f"{path.name} 缺少 {MRPACK_INDEX}，不是有效的 Modrinth 整合包")
    raise ModpackError(
        f"无法识别整合包格式：{path.name}（既无 {MRPACK_INDEX}，"
        f"也无 CurseForge {CF_MANIFEST}，且不像 .minecraft 结构 zip）")


def _common_prefix(names: list[str]) -> str:
    """所有文件共享的顶层目录前缀（如 "MyPack/"），无则 ""。

    仅当顶层只有一个目录且其下像 .minecraft 结构时才剥离，
    避免把 mods/ 本身当包裹目录剥掉。
    """
    tops = {n.split("/")[0] for n in names if n and not n.endswith("/")}
    if len(tops) != 1:
        return ""
    top = next(iter(tops))
    if top + "/" in _MINECRAFT_MARKERS or top in ("overrides",):
        return ""
    prefix = top + "/"
    stripped = [n[len(prefix):] for n in names if n.startswith(prefix)]
    if any(n.startswith(_MINECRAFT_MARKERS) for n in stripped):
        return prefix
    return ""


# ------------------------------------------------------------ 解析

def parse_modpack(path: Path) -> ModpackInfo:
    """解析整合包元数据（不下载、不解压）。"""
    path = Path(path)
    fmt = detect_format(path)
    if fmt == "mrpack":
        return _parse_mrpack(path)
    if fmt == "curseforge":
        return _parse_curseforge(path)
    return _parse_minecraft_zip(path)


def _read_json_member(zf: zipfile.ZipFile, name: str) -> dict:
    try:
        data = json.loads(zf.read(name).decode("utf-8"))
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModpackError(f"整合包内 {name} 解析失败：{exc}") from exc
    if not isinstance(data, dict):
        raise ModpackError(f"整合包内 {name} 不是 JSON 对象")
    return data


def _parse_mrpack(path: Path) -> ModpackInfo:
    with zipfile.ZipFile(path) as zf:
        index = _read_json_member(zf, MRPACK_INDEX)
        names = [n.replace("\\", "/") for n in zf.namelist()]
    if index.get("formatVersion") not in (1, None):
        raise ModpackError(
            f"不支持的 mrpack formatVersion：{index.get('formatVersion')}")
    if index.get("game") not in ("minecraft", None):
        raise ModpackError(f"不是 Minecraft 整合包：game={index.get('game')}")
    dependencies = index.get("dependencies") or {}
    info = ModpackInfo(
        format="mrpack",
        name=str(index.get("name") or path.stem),
        version=str(index.get("versionId") or ""),
        summary=str(index.get("summary") or ""),
        minecraft_version=str(dependencies.get("minecraft") or ""),
        raw_dependencies={str(k): str(v) for k, v in dependencies.items()},
    )
    for key, loader in _DEPENDENCY_LOADERS.items():
        if dependencies.get(key):
            info.loader = loader
            info.loader_version = str(dependencies[key])
            break
    for entry in index.get("files") or []:
        if not isinstance(entry, dict) or not entry.get("path"):
            continue
        hashes = entry.get("hashes") or {}
        env = entry.get("env") or {}
        info.files.append(ModpackFile(
            path=str(entry["path"]),
            downloads=[str(u) for u in entry.get("downloads") or []],
            sha1=hashes.get("sha1"), sha512=hashes.get("sha512"),
            size=entry.get("fileSize"),
            env_client=str(env.get("client") or "required"),
            env_server=str(env.get("server") or "required"),
        ))
    for prefix in ("overrides/", "client-overrides/"):
        if any(n.startswith(prefix) and not n.endswith("/") for n in names):
            info.overrides_dirs.append(prefix.rstrip("/"))
    return info


def _parse_curseforge(path: Path) -> ModpackInfo:
    with zipfile.ZipFile(path) as zf:
        manifest = _read_json_member(zf, CF_MANIFEST)
        names = [n.replace("\\", "/") for n in zf.namelist()]
    minecraft = manifest.get("minecraft") or {}
    info = ModpackInfo(
        format="curseforge",
        name=str(manifest.get("name") or path.stem),
        version=str(manifest.get("version") or ""),
        author=str(manifest.get("author") or ""),
        minecraft_version=str(minecraft.get("version") or ""),
    )
    for loader_entry in minecraft.get("modLoaders") or []:
        if not isinstance(loader_entry, dict):
            continue
        loader_id = str(loader_entry.get("id") or "")
        # 形如 forge-47.2.0 / fabric-0.15.0 / quilt-0.19.0 / neoforge-21.1.0
        match = re.match(r"^(forge|fabric|quilt|neoforge)-(.+)$", loader_id)
        if match:
            info.loader, info.loader_version = match.group(1), match.group(2)
            if loader_entry.get("primary"):
                break
    for entry in manifest.get("files") or []:
        if not isinstance(entry, dict):
            continue
        project_id = entry.get("projectID")
        file_id = entry.get("fileID")
        direct = entry.get("downloadUrl") or entry.get("url") or ""
        filename = str(entry.get("fileName") or entry.get("filename") or "")
        if not filename:
            filename = (f"project-{project_id}-file-{file_id}.jar"
                        if project_id and file_id else "unknown.jar")
        info.files.append(ModpackFile(
            path=f"mods/{Path(filename).name}",
            downloads=[str(direct)] if direct else [],
            project_id=int(project_id) if str(project_id).isdigit() else None,
            file_id=int(file_id) if str(file_id).isdigit() else None,
            required=bool(entry.get("required", True)),
        ))
    overrides = str(manifest.get("overrides") or "overrides")
    if any(n.startswith(overrides.rstrip("/") + "/")
           and not n.endswith("/") for n in names):
        info.overrides_dirs.append(overrides.rstrip("/"))
    info.raw_dependencies = {
        "minecraft": info.minecraft_version,
        **({info.loader: info.loader_version} if info.loader_version else {}),
    }
    return info


def _parse_minecraft_zip(path: Path) -> ModpackInfo:
    with zipfile.ZipFile(path) as zf:
        names = [n.replace("\\", "/") for n in zf.namelist()
                 if not n.endswith("/")]
    prefix = _common_prefix(names)
    info = ModpackInfo(format="minecraft-zip", name=path.stem)
    # 尝试从 versions/<id>/<id>.json 猜游戏版本
    for name in names:
        match = re.match(r"(?:.*/)?versions/([^/]+)/\1\.json$", name)
        if match:
            info.minecraft_version = match.group(1)
            break
    info.overrides_dirs = [prefix.rstrip("/")] if prefix else []
    return info


# ------------------------------------------------------------ 解压

def extract_overrides(pack_path: Path, game_dir: Path,
                      prefixes: list[str]) -> int:
    """把 overrides/client-overrides 内容解压到 game_dir（防穿越）。

    返回解压文件数。不安全路径条目直接抛 ModpackError（不静默跳过，
    避免用户以为装全了）。符号链接条目按普通文件处理（不创建链接）。
    """
    count = 0
    with zipfile.ZipFile(pack_path) as zf:
        for member in zf.infolist():
            name = member.filename.replace("\\", "/")
            if name.endswith("/"):
                continue
            for prefix in prefixes:
                marker = prefix.rstrip("/") + "/"
                if name.startswith(marker):
                    relative = name[len(marker):]
                    if not relative:
                        break
                    target = safe_join(game_dir, relative)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(member))
                    count += 1
                    break
    return count


def extract_minecraft_zip(pack_path: Path, game_dir: Path) -> int:
    """普通 .minecraft 结构 zip 整体解压到 game_dir（防穿越）。

    跳过启动器自身文件与 .part 残留；其余原样落盘（含 mods/config/
    saves 等）。顶层单目录包裹时自动剥离。
    """
    with zipfile.ZipFile(pack_path) as zf:
        names = [n.replace("\\", "/") for n in zf.namelist()
                 if not n.endswith("/")]
        prefix = _common_prefix(names)
        count = 0
        for member in zf.infolist():
            name = member.filename.replace("\\", "/")
            if name.endswith("/") or not name.startswith(prefix):
                continue
            relative = name[len(prefix):]
            if not relative or relative.endswith(".part"):
                continue
            if Path(relative).name in (PENDING_FILE, PACK_INFO_FILE) \
                    and "/" not in relative:
                continue
            target = safe_join(game_dir, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(member))
            count += 1
    return count


# ------------------------------------------------------------ 安装

def _default_loader_installer(info: ModpackInfo, game_dir: Path,
                              java_path: str,
                              progress: ModpackProgress | None,
                              source: str | None) -> tuple[bool, str]:
    """尽量调用现有安装逻辑自动装游戏版本+加载器，返回 (成功, 说明)。"""
    from . import modloaders
    from .installer import install_version
    game_version = info.minecraft_version
    if not game_version:
        return False, "整合包未声明 Minecraft 版本，已跳过自动安装游戏本体。"
    try:
        if info.loader == "fabric":
            modloaders.install_fabric(
                game_dir, game_version,
                loader_version=info.loader_version or None,
                progress=progress)
            return True, f"已自动安装 Minecraft {game_version} + Fabric {info.loader_version}。"
        if info.loader == "forge" and info.loader_version:
            modloaders.install_forge(
                game_dir, game_version, info.loader_version,
                java_path=java_path or None)
            return True, f"已自动安装 Minecraft {game_version} + Forge {info.loader_version}。"
        if info.loader == "neoforge" and info.loader_version:
            modloaders.install_neoforge(
                game_dir, info.loader_version, java_path=java_path or None)
            return True, f"已自动安装 NeoForge {info.loader_version}。"
        if info.loader == "quilt":
            install_version(game_version, game_dir, progress=progress,
                            source=source)
            return False, (f"已安装 Minecraft {game_version} 原版；Quilt "
                           f"{info.loader_version} 暂无自动安装逻辑"
                           "（见 ROADMAP），请手动安装 Quilt 后再启动。")
        install_version(game_version, game_dir, progress=progress,
                        source=source)
        return True, f"已自动安装 Minecraft {game_version} 原版。"
    except Exception as exc:
        return False, (f"自动安装游戏/加载器失败（整合包文件已就位）：{exc}。"
                       "可稍后在启动页手动安装对应版本与加载器。")


def install_modpack(pack_path: Path, base_game_dir: Path,
                    instance_name: str | None = None,
                    instance_store: InstanceStore | None = None,
                    install_loader: bool = True,
                    java_path: str = "",
                    memory_mb: int = 4096,
                    workers: int = 8,
                    source: str | None = None,
                    curseforge_api_key: str | None = None,
                    progress: ModpackProgress | None = None,
                    downloader: Callable | None = None,
                    loader_installer: Callable | None = None,
                    on_engine: Callable | None = None
                    ) -> ModpackInstallResult:
    """安装整合包：创建实例 -> 下载 files -> 解压 overrides -> 装加载器。

    - downloader 注入时逐个调用 downloader(url, dest, sha1=, sha512=,
      size=)（测试 mock）；否则用 DownloadEngine 并发下载，多下载源
      依次尝试（主源失败自动换备用 URL）。
    - CurseForge 无直链文件：有 curseforge_api_key 时走官方 API 拿
      downloadUrl（api.curseforge.com，需 key）；无 key 则生成
      pending-downloads.json 待下载清单并在结果里明确列出。
    - loader_installer 注入时用它替代默认自动安装（测试 mock），
      签名 (info, game_dir, java_path, progress, source)->(bool, str)。
    """
    pack_path = Path(pack_path)
    base_game_dir = Path(base_game_dir)
    info = parse_modpack(pack_path)
    name = (instance_name or info.name or pack_path.stem).strip()
    if not name:
        name = "整合包实例"

    store = instance_store if instance_store is not None else InstanceStore()
    existing = store.get(name)
    instance = Instance(
        name=name, game_version=info.minecraft_version,
        loader=info.loader if info.loader in
        ("vanilla", "fabric", "forge", "neoforge", "quilt") else "vanilla",
        loader_version=info.loader_version, memory_mb=memory_mb,
        game_dir=str(existing.effective_game_dir(base_game_dir))
        if existing else "")
    store.add(instance, overwrite=True)
    game_dir = instance.effective_game_dir(base_game_dir)
    game_dir.mkdir(parents=True, exist_ok=True)
    result = ModpackInstallResult(info=info, instance=instance,
                                  game_dir=game_dir)

    if info.format == "minecraft-zip":
        result.extracted = extract_minecraft_zip(pack_path, game_dir)
    else:
        client_files = info.client_files()
        downloadable: list[ModpackFile] = []
        for entry in client_files:
            if entry.downloads:
                downloadable.append(entry)
            elif info.format == "curseforge" and curseforge_api_key \
                    and entry.project_id and entry.file_id:
                url = _curseforge_download_url(
                    entry.project_id, entry.file_id, curseforge_api_key)
                if url:
                    entry.downloads = [url]
                    downloadable.append(entry)
                else:
                    result.pending.append(entry)
            else:
                result.pending.append(entry)
        _download_pack_files(downloadable, game_dir, result,
                             workers=workers, source=source,
                             progress=progress, downloader=downloader,
                             on_engine=on_engine)
        if info.overrides_dirs:
            result.extracted = extract_overrides(
                pack_path, game_dir, info.overrides_dirs)

    if result.pending:
        result.pending_path = game_dir / PENDING_FILE
        payload = {
            "note": ("以下文件未能自动下载。CurseForge 整合包需 API key "
                     "才能通过官方 API 获取下载地址；请手动下载后按 "
                     "path 放入实例目录，或配置 API key 后重新导入。"),
            "pack": info.name, "format": info.format,
            "files": [f.to_dict() for f in result.pending],
        }
        result.pending_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8")

    (game_dir / PACK_INFO_FILE).write_text(
        json.dumps(info.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8")

    if install_loader:
        installer = loader_installer or _default_loader_installer
        ok, note = installer(info, game_dir, java_path, progress, source)
        result.loader_installed = bool(ok)
        result.loader_note = note
    else:
        result.loader_note = (
            f"已记录依赖：Minecraft {info.minecraft_version or '未知'} / "
            f"{info.loader} {info.loader_version}（未自动安装）。")
    return result


def _download_pack_files(files: list[ModpackFile], game_dir: Path,
                         result: ModpackInstallResult,
                         workers: int, source: str | None,
                         progress: ModpackProgress | None,
                         downloader: Callable | None,
                         on_engine: Callable | None = None) -> None:
    total = len(files)
    if downloader is not None:
        for index, entry in enumerate(files, start=1):
            dest = safe_join(game_dir, entry.path)
            existed = file_ok(dest, entry.sha1, entry.size,
                              sha512=entry.sha512)
            last_error: Exception | None = None
            for url in entry.downloads:
                try:
                    downloader(url, dest, sha1=entry.sha1,
                               sha512=entry.sha512, size=entry.size)
                    last_error = None
                    break
                except Exception as exc:  # 换备用下载源
                    last_error = exc
            if last_error is not None:
                raise ModpackError(
                    f"下载整合包文件失败 {entry.path}：{last_error}")
            if existed:
                result.skipped += 1
            else:
                result.downloaded += 1
            if progress:
                progress(index, total, entry.path)
        return

    # 引擎并发：先用第一个下载源，失败的再逐个换备用源重试
    engine = DownloadEngine(
        workers=workers, source=source,
        on_progress=(lambda snap: progress(
            snap.done_tasks, total, snap.describe())) if progress else None)
    if on_engine:
        on_engine(engine)
    for entry in files:
        engine.add(entry.downloads[0], safe_join(game_dir, entry.path),
                   sha1=entry.sha1, sha512=entry.sha512, size=entry.size,
                   label=entry.path)
    outcome = engine.run()
    result.downloaded += outcome.downloaded
    result.skipped += outcome.skipped
    failed_paths = {t.label for t in outcome.failed + outcome.cancelled}
    for entry in files:
        if entry.path not in failed_paths:
            continue
        dest = safe_join(game_dir, entry.path)
        last_error: Exception | None = None
        for url in entry.downloads[1:]:
            try:
                download_file(url, dest, sha1=entry.sha1,
                              sha512=entry.sha512, size=entry.size,
                              source=source)
                last_error = None
                result.downloaded += 1
                break
            except Exception as exc:
                last_error = exc
        if last_error is not None or len(entry.downloads) < 2:
            raise ModpackError(
                f"下载整合包文件失败 {entry.path}（所有下载源均失败，"
                "可重试，.part 会断点续传）")
    if progress:
        progress(total, total, "整合包文件下载完成")


def _curseforge_download_url(project_id: int, file_id: int,
                             api_key: str) -> str | None:
    """CurseForge 官方 API 取文件直链（需要用户自己的 API key）。"""
    import urllib.request
    from .download import USER_AGENT
    url = (f"https://api.curseforge.com/v1/mods/{project_id}"
           f"/files/{file_id}/download-url")
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "x-api-key": api_key,
                      "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    value = (data or {}).get("data")
    return str(value) if value else None


def curseforge_api_key_from_env() -> str | None:
    return os.environ.get("CURSEFORGE_API_KEY") or None

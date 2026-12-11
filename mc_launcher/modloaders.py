"""模组加载器支持：Fabric / Forge / NeoForge（标准库 only）。

Fabric：从 Fabric Meta 拿 loader profile（inheritsFrom 原版），与原版
version JSON 合并成一份独立 JSON 落盘，libraries 转成 Mojang 形式
（downloads.artifact{path,url}），这样 installer.collect_library_items /
launch.build_classpath 无需改动即可包含它们。client jar 与 natives 复用
原版的拷贝。

Forge / NeoForge：下载官方 installer jar 后用 Java 运行
``--installClient <game_dir>``。installer 会自行在 versions/ 下生成
版本 JSON 与 libraries，装完后在版本列表里选对应的 forge/neoforge
版本启动即可（本模块不负责合并 Forge 的 version JSON）。
注意：Forge/NeoForge installer 的真实运行未在无 Java 环境验证过，
需要用户机器上有可用 Java（或先用 java_download 下载 Temurin JRE）。

progress 回调约定：
- install_fabric：与 installer.install_version 一致，
  progress(done_items, total_items, message)（条目计数；
  先报原版安装阶段，再报 Fabric libraries 阶段，计数各自从头算）。
- download_*_installer / install_forge / install_neoforge：与
  download.download_file 一致，progress(done_bytes, total_bytes|None, message)。
"""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable

from .download import USER_AGENT, download_file, fetch_json
from .installer import (InstallProgress, InstallResult, client_jar_path,
                        install_version, version_dir)

FABRIC_META = "https://meta.fabricmc.net/v2"
FORGE_PROMOTIONS = ("https://files.minecraftforge.net/net/minecraftforge/"
                    "forge/promotions_slim.json")
FORGE_MAVEN = "https://maven.minecraftforge.net"
NEOFORGE_MAVEN = "https://maven.neoforged.net/releases"
NEOFORGE_METADATA = (f"{NEOFORGE_MAVEN}/net/neoforged/neoforge/"
                     "maven-metadata.xml")

# download_file 风格的字节进度回调
ByteProgress = Callable[[int, "int | None", str], None]


def _fetch_text(url: str, timeout: float = 30.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


# ---------------------------------------------------------------- Fabric

def list_fabric_loaders(game_version: str | None = None) -> list[dict]:
    """列出 Fabric loader 版本，每条至少含 version / stable。

    无 game_version 时 GET /versions/loader（扁平列表）；
    有时 GET /versions/loader/{game}，其条目形如
    {"loader": {"version": ..., "stable": ...}, "intermediary": {...}}，
    这里统一拍平成含 version/stable 的 dict。
    """
    url = f"{FABRIC_META}/versions/loader"
    if game_version:
        url += f"/{game_version}"
    data = fetch_json(url)
    loaders: list[dict] = []
    for item in data or []:
        if not isinstance(item, dict):
            continue
        loader = item.get("loader")
        if isinstance(loader, dict):  # /versions/loader/{game} 的形状
            entry = dict(loader)
            if isinstance(item.get("intermediary"), dict):
                entry.setdefault("intermediary", item["intermediary"])
        else:
            entry = dict(item)
        if entry.get("version"):
            entry["stable"] = bool(entry.get("stable"))
            loaders.append(entry)
    return loaders


def get_fabric_profile(game_version: str, loader_version: str) -> dict:
    """GET Fabric loader profile JSON（inheritsFrom 原版版本）。"""
    url = (f"{FABRIC_META}/versions/loader/{game_version}/"
           f"{loader_version}/profile/json")
    return fetch_json(url)


def fabric_version_id(game_version: str, loader_version: str) -> str:
    return f"fabric-loader-{loader_version}-{game_version}"


def maven_path(name: str) -> str:
    """Maven 坐标转仓库相对路径。

    ``group:artifact:version[:classifier][@ext]`` ->
    ``group/路径/artifact/version/artifact-version[-classifier].jar``
    """
    coord, _, ext = (name or "").partition("@")
    parts = coord.split(":")
    if len(parts) not in (3, 4) or not all(parts):
        raise ValueError(f"无法解析 Maven 坐标：{name!r}")
    group, artifact, version = parts[:3]
    classifier = parts[3] if len(parts) == 4 else ""
    filename = f"{artifact}-{version}"
    if classifier:
        filename += f"-{classifier}"
    filename += f".{ext or 'jar'}"
    return "/".join([*group.split("."), artifact, version, filename])


def fabric_library_to_mojang(lib: dict) -> dict:
    """把 Fabric 形式的 library（name + url 基址）转成 Mojang 形式。

    已带 downloads.artifact 的原样返回（拷贝）；只有 name+url 的补上
    downloads.artifact{path,url}（profile 里若有 sha1/size 一并带上），
    这样 collect_library_items 才能把它算进 classpath。
    """
    out = copy.deepcopy(lib)
    downloads = out.get("downloads") or {}
    if (downloads.get("artifact") or {}).get("url"):
        return out
    name, base_url = out.get("name"), out.get("url")
    if not name or not base_url:
        return out
    path = maven_path(name)
    artifact: dict = {"path": path,
                      "url": base_url.rstrip("/") + "/" + path}
    if out.get("sha1"):
        artifact["sha1"] = out["sha1"]
    if out.get("size"):
        artifact["size"] = out["size"]
    downloads["artifact"] = artifact
    out["downloads"] = downloads
    return out


def merge_version_json(parent: dict, child: dict) -> dict:
    """合并 inheritsFrom 关系：child 覆盖 parent，得到独立 version JSON。

    - 普通字段 child 覆盖 parent（mainClass/id/type 因此用 child 的）；
      child 缺失（或为空）的 downloads/assetIndex/javaVersion 继承 parent。
    - libraries：child 在前、parent 在后，按 name 去重保留 child
      （无 name 的条目全部保留）。
    - arguments.jvm / arguments.game：parent 在前、child 在后拼接；
      某一侧缺失时用另一侧。
    - 合并结果去掉 inheritsFrom（已是独立 JSON）。
    纯函数：不修改入参。
    """
    parent = copy.deepcopy(parent or {})
    child = copy.deepcopy(child or {})
    merged = {**parent, **child}
    merged.pop("inheritsFrom", None)

    for key in ("downloads", "assetIndex", "javaVersion"):
        if not merged.get(key) and parent.get(key):
            merged[key] = parent[key]

    seen_names: set[str] = set()
    libraries: list[dict] = []
    for lib in [*(child.get("libraries") or []),
                *(parent.get("libraries") or [])]:
        name = lib.get("name") if isinstance(lib, dict) else None
        if name:
            if name in seen_names:
                continue
            seen_names.add(name)
        libraries.append(lib)
    if libraries or "libraries" in parent or "libraries" in child:
        merged["libraries"] = libraries

    parent_args = parent.get("arguments") or {}
    child_args = child.get("arguments") or {}
    if parent_args or child_args:
        arguments: dict = {**parent_args, **child_args}
        for key in ("jvm", "game"):
            combined = [*(parent_args.get(key) or []),
                        *(child_args.get(key) or [])]
            if combined:
                arguments[key] = combined
        merged["arguments"] = arguments
    return merged


def _loader_from_profile_id(profile: dict, game_version: str) -> str | None:
    prefix, suffix = "fabric-loader-", f"-{game_version}"
    pid = str(profile.get("id") or "")
    if pid.startswith(prefix) and pid.endswith(suffix) and len(pid) > len(prefix) + len(suffix):
        return pid[len(prefix):-len(suffix)]
    return None


def install_fabric(game_dir: Path, game_version: str,
                   loader_version: str | None = None,
                   progress: InstallProgress | None = None,
                   profile: dict | None = None,
                   parent_json: dict | None = None) -> InstallResult:
    """安装 Fabric 版：确保原版已装 -> 下载 Fabric libraries -> 写合并 JSON。

    loader_version 为空时取最新 stable（无 stable 则取最新一条）。
    profile / parent_json 可注入（测试用）：注入 parent_json 时跳过联网
    安装原版、只做合并，但 Fabric libraries 仍会下载（为空则不下载），
    且原版 client jar / natives 需已存在于 game_dir 以便拷贝复用。
    """
    game_dir = Path(game_dir)

    if loader_version is None and profile is not None:
        loader_version = _loader_from_profile_id(profile, game_version)
    if loader_version is None:
        loaders = list_fabric_loaders(game_version)
        if not loaders:
            raise RuntimeError(
                f"Fabric Meta 没有适用于 {game_version} 的 loader 版本")
        chosen = next((l for l in loaders if l.get("stable")), loaders[0])
        loader_version = str(chosen["version"])
    fabric_id = fabric_version_id(game_version, loader_version)

    if parent_json is None:
        parent_json = install_version(
            game_version, game_dir, progress=progress).version_json
    if profile is None:
        profile = get_fabric_profile(game_version, loader_version)

    child = copy.deepcopy(profile)
    child["id"] = fabric_id
    child["libraries"] = [fabric_library_to_mojang(lib)
                          for lib in profile.get("libraries") or []]
    merged = merge_version_json(parent_json, child)

    result = InstallResult(version_id=fabric_id, version_json=merged)

    # 下载 Fabric libraries（无 sha1 校验；已存在则 download_file 自动跳过）
    fabric_libs = [lib for lib in child["libraries"]
                   if ((lib.get("downloads") or {}).get("artifact") or {})
                   .get("url")]
    total = len(fabric_libs)
    for index, lib in enumerate(fabric_libs, start=1):
        artifact = lib["downloads"]["artifact"]
        dest = game_dir / "libraries" / artifact["path"]
        existed = dest.is_file()
        download_file(artifact["url"], dest)
        if existed:
            result.skipped += 1
        else:
            result.downloaded += 1
        if progress:
            progress(index, total, lib.get("name") or dest.name)

    fabric_dir = version_dir(game_dir, fabric_id)
    fabric_dir.mkdir(parents=True, exist_ok=True)
    (fabric_dir / f"{fabric_id}.json").write_text(
        json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")

    # client jar：build_classpath 按 version_id 拼 jar 路径，拷贝原版 jar
    fabric_jar = client_jar_path(game_dir, fabric_id)
    if not fabric_jar.is_file():
        vanilla_jar = client_jar_path(game_dir, game_version)
        if not vanilla_jar.is_file():
            raise RuntimeError(
                f"原版 client jar 不存在：{vanilla_jar}，"
                f"请先安装原版 {game_version} 再装 Fabric")
        shutil.copy2(vanilla_jar, fabric_jar)

    # natives 复用原版
    natives_dir = fabric_dir / "natives"
    vanilla_natives = version_dir(game_dir, game_version) / "natives"
    if vanilla_natives.is_dir():
        shutil.copytree(vanilla_natives, natives_dir, dirs_exist_ok=True)
    else:
        natives_dir.mkdir(parents=True, exist_ok=True)
    result.natives_dir = natives_dir
    return result


# ------------------------------------------------- Forge / NeoForge 通用

def download_installer_jar(url: str, dest: Path,
                           progress: ByteProgress | None = None) -> Path:
    """下载 installer jar 到 dest（通用，Forge/NeoForge 共用）。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    return download_file(url, dest, progress=progress)


def run_installer_jar(installer_jar: Path, game_dir: Path,
                      java_path: str | Path | None) -> int:
    """用 Java 运行 installer 的 --installClient，转发输出，返回退出码。

    java_path 为空或不存在时抛 RuntimeError（中文提示先装/下载 Java）。
    installer 会自行生成版本 JSON，装完后在版本列表选对应版本启动。
    """
    java = str(java_path or "").strip()
    if not java or (not Path(java).is_file() and shutil.which(java) is None):
        raise RuntimeError(
            "未找到可用的 Java，无法运行安装器："
            "请先安装 Java，或用启动器的 Java 下载功能下载 Temurin JRE，"
            "再重试安装 Forge/NeoForge。")
    installer_jar = Path(installer_jar)
    if not installer_jar.is_file():
        raise RuntimeError(f"安装器文件不存在：{installer_jar}，请先下载安装器")
    game_dir = Path(game_dir)
    game_dir.mkdir(parents=True, exist_ok=True)
    # Forge installer 在没有 launcher_profiles.json 时会报错/警告，
    # 缺失时补一个最小空文件（已有则绝不覆盖）。
    profiles = game_dir / "launcher_profiles.json"
    if not profiles.exists():
        profiles.write_text(json.dumps({"profiles": {}}, ensure_ascii=False),
                            encoding="utf-8")
    command = [java, "-jar", str(installer_jar),
               "--installClient", str(game_dir)]
    proc = subprocess.Popen(command, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace")
    assert proc.stdout is not None
    for line in proc.stdout:
        print(line, end="")
    return proc.wait()


def _check_java_before_download(java_path: str | Path | None) -> None:
    java = str(java_path or "").strip()
    if not java or (not Path(java).is_file() and shutil.which(java) is None):
        raise RuntimeError(
            "未找到可用的 Java，无法运行安装器："
            "请先安装 Java，或用启动器的 Java 下载功能下载 Temurin JRE，"
            "再重试安装 Forge/NeoForge。")


# ----------------------------------------------------------------- Forge

def parse_forge_promos(data: dict, game_version: str) -> list[dict]:
    """解析 promotions_slim.json，纯函数。

    返回 [{"version": ..., "kind": "recommended"|"latest"}, ...]，
    recommended 在前；同版本两者都有时只保留 recommended 一条。
    data 可以是完整 JSON（含 "promos"）或 promos 字典本身。
    """
    promos = (data or {}).get("promos", data) or {}
    out: list[dict] = []
    seen: set[str] = set()
    for kind in ("recommended", "latest"):
        version = promos.get(f"{game_version}-{kind}")
        if version and str(version) not in seen:
            seen.add(str(version))
            out.append({"version": str(version), "kind": kind})
    return out


def list_forge_versions(game_version: str) -> list[dict]:
    """某游戏版本的 Forge 推荐/最新版，见 parse_forge_promos 返回格式。"""
    return parse_forge_promos(fetch_json(FORGE_PROMOTIONS), game_version)


def forge_installer_url(game_version: str, forge_version: str) -> str:
    coord = f"{game_version}-{forge_version}"
    return (f"{FORGE_MAVEN}/net/minecraftforge/forge/{coord}/"
            f"forge-{coord}-installer.jar")


def download_forge_installer(game_dir: Path, game_version: str,
                             forge_version: str,
                             progress: ByteProgress | None = None) -> Path:
    """下载 Forge installer 到 game_dir/installers/，返回其路径。"""
    dest = (Path(game_dir) / "installers" /
            f"forge-{game_version}-{forge_version}-installer.jar")
    return download_installer_jar(
        forge_installer_url(game_version, forge_version), dest, progress)


def run_forge_installer(installer_jar: Path, game_dir: Path,
                        java_path: str | Path | None) -> int:
    """运行 Forge installer（--installClient），返回退出码。

    installer 会自行生成版本 JSON 与 libraries，装完后在版本列表里
    选 forge 版本启动；未在无 Java 环境验证，java_path 无效时直接报错。
    """
    return run_installer_jar(installer_jar, game_dir, java_path)


def install_forge(game_dir: Path, game_version: str, forge_version: str,
                  java_path: str | Path | None,
                  progress: ByteProgress | None = None) -> Path:
    """下载并运行 Forge installer，返回 installer jar 路径。

    退出码非 0 抛 RuntimeError。装完后在版本列表选 forge 版本启动。
    """
    _check_java_before_download(java_path)  # 先确认 Java，免得白下载
    jar = download_forge_installer(game_dir, game_version, forge_version,
                                   progress)
    code = run_forge_installer(jar, game_dir, java_path)
    if code != 0:
        raise RuntimeError(
            f"Forge 安装器运行失败（退出码 {code}），"
            "请查看上方安装器输出排查原因。")
    return jar


# -------------------------------------------------------------- NeoForge

def _neoforge_prefix(game_version: str) -> str:
    """游戏版本 -> NeoForge 版本前缀：1.21.1 -> "21.1."，1.21 -> "21.0."。"""
    parts = [p for p in str(game_version).split(".") if p != ""]
    try:
        numbers = [int(p) for p in parts]
    except ValueError:
        raise ValueError(f"无法解析游戏版本号：{game_version!r}") from None
    if not numbers:
        raise ValueError(f"无法解析游戏版本号：{game_version!r}")
    if numbers[0] == 1:  # 1.x[.y] -> x.y（无 y 时补 0）
        minor = numbers[1] if len(numbers) > 1 else 0
        patch = numbers[2] if len(numbers) > 2 else 0
        return f"{minor}.{patch}."
    # 新式版本号（如 26.1）直接对应 NeoForge 的 26.1.*
    minor = numbers[1] if len(numbers) > 1 else 0
    return f"{numbers[0]}.{minor}."


def parse_maven_metadata(xml_text: str,
                         game_version: str | None = None) -> list[str]:
    """解析 maven-metadata.xml 的 <versions>，纯函数。

    给 game_version 时按 NeoForge 命名规则过滤（见 _neoforge_prefix）；
    返回顺序与 metadata 一致（旧 -> 新，取最新用 [-1]）。
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"解析 maven-metadata.xml 失败：{exc}") from exc
    versions = [(el.text or "").strip()
                for el in root.iter("version") if (el.text or "").strip()]
    if game_version:
        prefix = _neoforge_prefix(game_version)
        versions = [v for v in versions if v.startswith(prefix)]
    return versions


def list_neoforge_versions(game_version: str) -> list[str]:
    """某游戏版本可用的 NeoForge 版本列表（旧 -> 新）。"""
    return parse_maven_metadata(_fetch_text(NEOFORGE_METADATA), game_version)


def neoforge_installer_url(version: str) -> str:
    return (f"{NEOFORGE_MAVEN}/net/neoforged/neoforge/{version}/"
            f"neoforge-{version}-installer.jar")


def download_neoforge_installer(game_dir: Path, version: str,
                                progress: ByteProgress | None = None) -> Path:
    """下载 NeoForge installer 到 game_dir/installers/，返回其路径。"""
    dest = Path(game_dir) / "installers" / f"neoforge-{version}-installer.jar"
    return download_installer_jar(neoforge_installer_url(version), dest,
                                  progress)


def run_neoforge_installer(installer_jar: Path, game_dir: Path,
                           java_path: str | Path | None) -> int:
    """运行 NeoForge installer（--installClient），返回退出码。

    installer 会自行生成版本 JSON，装完后在版本列表选 neoforge 版本启动。
    """
    return run_installer_jar(installer_jar, game_dir, java_path)


def install_neoforge(game_dir: Path, version: str,
                     java_path: str | Path | None,
                     progress: ByteProgress | None = None) -> Path:
    """下载并运行 NeoForge installer，返回 installer jar 路径。

    退出码非 0 抛 RuntimeError。装完后在版本列表选 neoforge 版本启动。
    """
    _check_java_before_download(java_path)
    jar = download_neoforge_installer(game_dir, version, progress)
    code = run_neoforge_installer(jar, game_dir, java_path)
    if code != 0:
        raise RuntimeError(
            f"NeoForge 安装器运行失败（退出码 {code}），"
            "请查看上方安装器输出排查原因。")
    return jar

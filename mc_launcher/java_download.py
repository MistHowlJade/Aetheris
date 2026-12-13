"""自动下载 Java 运行时：Eclipse Temurin JRE（Adoptium API，标准库 only）。

download_java 把 JRE 下载到 runtimes_dir 并安全解压，返回 bin/java
可执行文件路径，可直接填进配置的 java_path。已下载过则直接返回（幂等）。
progress 为 download.download_file 的字节进度回调：
progress(done_bytes, total_bytes|None, message)。
"""
from __future__ import annotations

import os
import platform
import stat
import tarfile
import zipfile
from pathlib import Path
from typing import Callable

from .download import download_file

SUPPORTED = (8, 17, 21)
ADOPTIUM_API = "https://api.adoptium.net/v3"

ByteProgress = Callable[[int, "int | None", str], None]


def adoptium_os(system: str | None = None) -> str:
    """当前/给定系统 -> Adoptium 的 os 名：windows / mac / linux。"""
    name = (system or platform.system()).strip().lower()
    if name.startswith("win"):
        return "windows"
    if name in ("darwin", "mac", "macos", "osx"):
        return "mac"
    if name.startswith("linux"):
        return "linux"
    raise ValueError(f"不支持的操作系统：{system!r}（仅支持 Windows/macOS/Linux）")


def adoptium_arch(machine: str | None = None) -> str:
    """当前/给定架构 -> Adoptium 的 arch 名：x64 / aarch64（arm64 同义）。"""
    name = (machine or platform.machine()).strip().lower()
    if name in ("amd64", "x86_64", "x64"):
        return "x64"
    if name in ("arm64", "aarch64"):
        return "aarch64"
    if name in ("i386", "i686", "x86"):
        return "x86"
    raise ValueError(f"不支持的 CPU 架构：{machine!r}")


def archive_ext(os_name: str | None = None) -> str:
    """该平台 Temurin 包的扩展名：windows 为 zip，其余 tar.gz。"""
    return "zip" if adoptium_os(os_name) == "windows" else "tar.gz"


def java_download_url(major: int, os_name: str | None = None,
                      arch: str | None = None) -> str:
    """Adoptium 最新 GA 版 Temurin JRE 直链（跟随重定向到实际文件）。"""
    if major not in SUPPORTED:
        raise ValueError(
            f"不支持的 Java 版本：{major}，"
            f"可选版本：{'、'.join(str(m) for m in SUPPORTED)}")
    os_part = adoptium_os(os_name)
    arch_part = adoptium_arch(arch)
    return (f"{ADOPTIUM_API}/binary/latest/{major}/ga/{os_part}/{arch_part}"
            "/jre/hotspot/normal/eclipse")


def _is_within(base: Path, target: Path) -> bool:
    return target == base or base in target.parents


def _check_member_path(dest_resolved: Path, member_name: str) -> Path:
    """校验归档成员路径不逃逸 dest，返回其目标路径（不合规抛 ValueError）。"""
    if not member_name or member_name in (".", "./"):
        return dest_resolved
    # 绝对路径（POSIX / Windows 盘符）一律拒绝
    if member_name.startswith(("/", "\\")) or (
            len(member_name) > 1 and member_name[1] == ":"):
        raise ValueError(f"拒绝解压：归档含绝对路径成员 {member_name!r}")
    target = (dest_resolved / member_name).resolve()
    if not _is_within(dest_resolved, target):
        raise ValueError(
            f"拒绝解压：归档成员 {member_name!r} 试图写到目标目录之外"
            "（路径穿越），已中止。")
    return target


def safe_extract(archive: Path, dest: Path) -> Path:
    """安全解压 zip / tar.gz / tgz / tar 到 dest，防路径穿越。

    先校验全部成员再解压：成员路径 resolve 后必须在 dest 内；tar 的
    符号/硬链接目标不许指向 dest 外或用绝对路径；设备/FIFO 等特殊
    文件拒绝；zip 中的符号链接条目拒绝。
    返回解压根目录：只有一个顶层目录时返回它，否则返回 dest。
    """
    archive = Path(archive)
    dest = Path(dest)
    if not archive.is_file():
        raise FileNotFoundError(f"归档文件不存在：{archive}")
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()
    name_lower = archive.name.lower()

    if name_lower.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                _check_member_path(dest_resolved, info.filename)
                mode = info.external_attr >> 16
                if mode and stat.S_ISLNK(mode):
                    raise ValueError(
                        f"拒绝解压：归档含符号链接成员 {info.filename!r}")
            zf.extractall(dest_resolved)
    elif name_lower.endswith((".tar.gz", ".tgz", ".tar")):
        with tarfile.open(archive, "r:*") as tf:
            for member in tf.getmembers():
                target = _check_member_path(dest_resolved, member.name)
                if member.issym() or member.islnk():
                    link = member.linkname or ""
                    if os.path.isabs(link) or (
                            len(link) > 1 and link[1] == ":"):
                        raise ValueError(
                            f"拒绝解压：链接成员 {member.name!r} "
                            f"指向绝对路径 {link!r}")
                    # 符号链接相对其所在目录，硬链接相对归档根
                    base = (target.parent if member.issym()
                            else dest_resolved)
                    link_target = (base / link).resolve()
                    if not _is_within(dest_resolved, link_target):
                        raise ValueError(
                            f"拒绝解压：链接成员 {member.name!r} "
                            f"指向目标目录之外 {link!r}，已中止。")
                elif not (member.isfile() or member.isdir()):
                    raise ValueError(
                        f"拒绝解压：归档含特殊文件成员 {member.name!r}")
            try:
                tf.extractall(dest_resolved, filter="data")
            except TypeError:  # 极旧 Python 无 filter 参数（已手工校验过）
                tf.extractall(dest_resolved)
    else:
        raise ValueError(f"不支持的归档格式：{archive.name}（仅支持 zip / tar.gz）")

    entries = [p for p in dest_resolved.iterdir()
               if p.resolve() != archive.resolve()]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return dest_resolved


def _find_java_under(root: Path) -> Path | None:
    """在 root 下找 bin/java(.exe)（mac 的 Contents/Home/bin/java 也覆盖）。"""
    if not root.is_dir():
        return None
    candidates = [p for p in [*root.rglob("java"), *root.rglob("java.exe")]
                  if p.is_file() and p.parent.name == "bin"]
    if not candidates:
        return None
    # 层级浅的优先（真正的 JRE 根），同层按路径排序保证确定性
    candidates.sort(key=lambda p: (len(p.parts), str(p)))
    # 统一返回 resolve 后的绝对路径：macOS /var->/private/var、
    # Windows 短路径名（RUNNER~1）展开后与 download_java 返回值一致
    return candidates[0].resolve()


def find_downloaded_java(runtimes_dir: Path, major: int) -> Path | None:
    """找之前 download_java 下载好的 Java，没下载过返回 None。"""
    return _find_java_under(Path(runtimes_dir) / f"temurin-{major}")


def download_java(major: int, runtimes_dir: Path,
                  progress: ByteProgress | None = None,
                  os_name: str | None = None,
                  arch: str | None = None) -> Path:
    """下载并解压 Temurin JRE，返回 java 可执行文件路径。

    归档保存在 runtimes_dir/temurin-{major}-{os}-{arch}.<ext>，
    解压到 runtimes_dir/temurin-{major}/。已下载且 java 存在时
    直接返回，不重复下载（幂等）。
    """
    url = java_download_url(major, os_name, arch)  # 顺带校验 major/平台
    os_part, arch_part = adoptium_os(os_name), adoptium_arch(arch)
    runtimes_dir = Path(runtimes_dir)

    existing = find_downloaded_java(runtimes_dir, major)
    if existing is not None:
        _ensure_executable(existing, os_part)
        return existing

    runtimes_dir.mkdir(parents=True, exist_ok=True)
    archive = (runtimes_dir /
               f"temurin-{major}-{os_part}-{arch_part}.{archive_ext(os_part)}")
    download_file(url, archive, progress=progress)

    extract_dest = runtimes_dir / f"temurin-{major}"
    root = safe_extract(archive, extract_dest)
    java = _find_java_under(root) or _find_java_under(extract_dest)
    if java is None:
        raise RuntimeError(
            f"Java {major} 解压后未找到 bin/java 可执行文件"
            f"（解压目录：{extract_dest}），下载包可能不完整，"
            "请删除该目录后重试。")
    _ensure_executable(java, os_part)
    return java


def _ensure_executable(java: Path, os_part: str) -> None:
    if os_part != "windows" and os.name != "nt":
        try:
            java.chmod(java.stat().st_mode | 0o111)
        except OSError:
            pass


# 供集成方按需清理下载缓存时参考（不自动删除归档，避免重复下载）
def java_archive_path(runtimes_dir: Path, major: int,
                      os_name: str | None = None,
                      arch: str | None = None) -> Path:
    os_part, arch_part = adoptium_os(os_name), adoptium_arch(arch)
    return (Path(runtimes_dir) /
            f"temurin-{major}-{os_part}-{arch_part}.{archive_ext(os_part)}")


__all__ = ["SUPPORTED", "adoptium_os", "adoptium_arch", "archive_ext",
           "java_download_url", "safe_extract", "download_java",
           "find_downloaded_java", "java_archive_path"]

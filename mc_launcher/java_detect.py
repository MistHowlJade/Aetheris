"""Java 运行时检测：配置路径 -> JAVA_HOME -> PATH -> 常见安装路径。"""
from __future__ import annotations

import glob
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class JavaInfo:
    path: str
    version: str = ""        # 原始版本字符串，如 21.0.3 / 1.8.0_402
    major: int | None = None


def parse_java_version(output: str) -> tuple[str, int | None]:
    """从 `java -version` 输出解析版本。旧式 1.8 -> major 8。"""
    m = re.search(r'version "([^"]+)"', output) or re.search(r"\b(\d+(?:\.\d+)+)\b", output)
    if not m:
        return "", None
    ver = m.group(1)
    parts = ver.split(".")
    try:
        major = int(parts[1]) if parts[0] == "1" and len(parts) > 1 else int(parts[0])
    except ValueError:
        major = None
    return ver, major


def probe_java(path: str) -> JavaInfo | None:
    try:
        proc = subprocess.run([path, "-version"], capture_output=True,
                              text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    ver, major = parse_java_version(proc.stderr + proc.stdout)
    if major is None and proc.returncode != 0:
        return None
    return JavaInfo(path=path, version=ver, major=major)


def _exe() -> str:
    return "java.exe" if platform.system() == "Windows" else "java"


def candidate_paths(configured: str = "") -> list[str]:
    seen: list[str] = []

    def add(p: str | Path | None) -> None:
        if p and str(p) not in seen:
            seen.append(str(p))

    if configured:
        add(Path(configured).expanduser())
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        add(Path(java_home) / "bin" / _exe())
    add(shutil.which("java"))
    system = platform.system()
    patterns: list[str] = []
    if system == "Windows":
        patterns = [
            r"C:\Program Files\Java\*\bin\java.exe",
            r"C:\Program Files\Eclipse Adoptium\*\bin\java.exe",
            r"C:\Program Files\Microsoft\jdk-*\bin\java.exe",
        ]
    elif system == "Darwin":
        patterns = [
            "/Library/Java/JavaVirtualMachines/*/Contents/Home/bin/java",
            str(Path.home() / "Library/Java/JavaVirtualMachines/*/Contents/Home/bin/java"),
            "/opt/homebrew/opt/openjdk*/bin/java",
            "/usr/local/opt/openjdk*/bin/java",
        ]
    else:
        patterns = [
            "/usr/lib/jvm/*/bin/java",
            "/usr/java/*/bin/java",
            str(Path.home() / ".sdkman/candidates/java/*/bin/java"),
        ]
    for pat in patterns:
        for hit in sorted(glob.glob(pat), reverse=True):
            add(hit)
    return seen


def find_java(configured: str = "",
              required_major: int | None = None) -> JavaInfo | None:
    """找一个可用的 Java；指定 required_major 时优先满足版本者。"""
    fallback: JavaInfo | None = None
    for cand in candidate_paths(configured):
        if not Path(cand).is_file() and shutil.which(cand) is None:
            continue
        info = probe_java(cand)
        if info is None:
            continue
        if required_major is None or (info.major or 0) >= required_major:
            return info
        fallback = fallback or info
    return fallback


def required_java_major(version_json: dict) -> int | None:
    jv = version_json.get("javaVersion") or {}
    major = jv.get("majorVersion")
    return int(major) if major else None

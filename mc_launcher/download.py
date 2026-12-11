"""带 SHA1 校验的下载工具（标准库 urllib）。"""
from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path
from typing import Callable

# progress(done_bytes, total_bytes_or_None, message)
ProgressCallback = Callable[[int, "int | None", str], None]

USER_AGENT = "spruce-launcher/0.2.0"


def sha1_of(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def file_ok(path: Path, sha1: str | None = None, size: int | None = None) -> bool:
    if not path.is_file():
        return False
    if size is not None and path.stat().st_size != size:
        return False
    if sha1 and sha1_of(path).lower() != sha1.lower():
        return False
    return True


class DownloadError(RuntimeError):
    pass


def download_file(url: str, dest: Path, sha1: str | None = None,
                  size: int | None = None,
                  progress: ProgressCallback | None = None,
                  timeout: float = 60.0) -> Path:
    """下载到 dest；已存在且校验通过则跳过。校验失败抛 DownloadError。"""
    dest = Path(dest)
    if file_ok(dest, sha1, size):
        if progress:
            progress(size or dest.stat().st_size, size, f"跳过（已存在）{dest.name}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    done = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, \
                open(tmp, "wb") as out:
            total = size
            if total is None:
                length = resp.headers.get("Content-Length")
                total = int(length) if length and length.isdigit() else None
            while True:
                chunk = resp.read(1024 * 128)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total, f"下载 {dest.name}")
    except Exception as exc:  # 网络错误统一包装，便于 GUI 展示
        tmp.unlink(missing_ok=True)
        raise DownloadError(f"下载失败 {url}：{exc}") from exc
    if sha1 and sha1_of(tmp).lower() != sha1.lower():
        tmp.unlink(missing_ok=True)
        raise DownloadError(f"SHA1 校验失败：{dest.name}（文件可能损坏或被篡改）")
    tmp.replace(dest)
    return dest


def fetch_json(url: str, timeout: float = 30.0) -> dict:
    import json
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

"""截图管理：列出 / 删除 / 打开 <游戏目录>/screenshots（标准库 only）。

PNG / JPEG 尺寸只读文件头解析，不引入图片库；删除严格限制在
screenshots 目录的直接子文件内，防路径穿越与符号链接逃逸。
"""
from __future__ import annotations

import os
import platform
import struct
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Union

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg")

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# JPEG SOF 标记（不含 DHT C4 / JPG C8 / DAC CC），其段内含尺寸
_JPEG_SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                     0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
# 无长度字段的独立标记：TEM、RST0-7、SOI、EOI
_JPEG_STANDALONE = {0x01, 0xD8, 0xD9} | set(range(0xD0, 0xD8))


def screenshots_dir(game_dir: Union[str, Path]) -> Path:
    """返回 <game_dir>/screenshots。"""
    return Path(game_dir).expanduser() / "screenshots"


def parse_png_size(data: bytes) -> tuple[int, int] | None:
    """从 PNG 文件头解析 (宽, 高)；不是 PNG / 头不完整返回 None。"""
    if len(data) < 24 or not data.startswith(_PNG_SIGNATURE):
        return None
    # IHDR 必须是第一个 chunk：长度(4) + 类型 "IHDR"(4) + 宽(4) + 高(4)
    if data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    if width <= 0 or height <= 0:
        return None
    return width, height


def parse_jpeg_size(data: bytes) -> tuple[int, int] | None:
    """从 JPEG 段结构解析 (宽, 高)；找不到 SOF 段返回 None。"""
    if len(data) < 4 or data[0] != 0xFF or data[1] != 0xD8:  # SOI
        return None
    pos = 2
    size = len(data)
    while pos + 1 < size:
        if data[pos] != 0xFF:  # 段间填充/垃圾字节，逐字节找下一个标记
            pos += 1
            continue
        marker = data[pos + 1]
        if marker == 0xFF:  # 填充字节
            pos += 1
            continue
        if marker == 0x00:  # 转义的 FF（熵编码数据里），跳过
            pos += 2
            continue
        if marker in _JPEG_STANDALONE:
            if marker == 0xD9:  # EOI，还没找到 SOF
                return None
            pos += 2
            continue
        if pos + 4 > size:
            return None
        seg_len = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if seg_len < 2:
            return None
        if marker in _JPEG_SOF_MARKERS:
            # 段内容：精度(1) + 高(2) + 宽(2)
            if seg_len < 7 or pos + 9 > size:
                return None
            height, width = struct.unpack(">HH", data[pos + 5:pos + 9])
            if width <= 0 or height <= 0:
                return None
            return width, height
        if marker == 0xDA:  # SOS：压缩数据开始，之前没 SOF 就是坏文件
            return None
        pos += 2 + seg_len
    return None


def image_size(path: Union[str, Path]) -> tuple[int, int, str] | None:
    """读文件头解析图片尺寸，返回 (宽, 高, "png"/"jpeg") 或 None。

    只读前 256KB（SOF 段通常在文件开头附近），大图不整读。
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(262144)
    except OSError:
        return None
    png = parse_png_size(head)
    if png:
        return png[0], png[1], "png"
    jpeg = parse_jpeg_size(head)
    if jpeg:
        return jpeg[0], jpeg[1], "jpeg"
    return None


@dataclass
class Screenshot:
    name: str
    path: Path
    size: int = 0
    modified: float = 0.0
    width: int | None = None
    height: int | None = None
    format: str = ""            # "png" / "jpeg" / ""（解析不了）

    @property
    def dimensions(self) -> str:
        if self.width and self.height:
            return f"{self.width}×{self.height}"
        return "尺寸未知"

    def modified_text(self) -> str:
        if not self.modified:
            return "时间未知"
        return datetime.fromtimestamp(self.modified).strftime("%Y-%m-%d %H:%M")

    def label(self) -> str:
        return (f"{self.name}  {self.dimensions}  "
                f"{format_size(self.size)}  {self.modified_text()}")

    def to_dict(self) -> dict:
        return {"name": self.name, "path": str(self.path), "size": self.size,
                "modified": self.modified, "width": self.width,
                "height": self.height, "format": self.format}


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1048576:.1f} MB"


def list_screenshots(game_dir: Union[str, Path]) -> list[Screenshot]:
    """列出 screenshots 下的图片，按修改时间倒序（新在前）。

    目录不存在返回 []；只收 png/jpg/jpeg（不分大小写）的直接子文件。
    """
    directory = screenshots_dir(game_dir)
    if not directory.is_dir():
        return []
    items: list[Screenshot] = []
    for path in directory.iterdir():
        if path.suffix.lower() not in IMAGE_EXTENSIONS or not path.is_file():
            continue
        try:
            stat = path.stat()
            size, modified = stat.st_size, stat.st_mtime
        except OSError:
            size, modified = 0, 0.0
        dims = image_size(path)
        items.append(Screenshot(
            name=path.name, path=path, size=size, modified=modified,
            width=dims[0] if dims else None,
            height=dims[1] if dims else None,
            format=dims[2] if dims else ""))
    items.sort(key=lambda s: (-s.modified, s.name.lower()))
    return items


def find_screenshot(game_dir: Union[str, Path],
                    name: str) -> Screenshot | None:
    """按名称查找截图：精确文件名优先，其次不带扩展名的名字。"""
    wanted = str(name or "").strip()
    if not wanted:
        return None
    items = list_screenshots(game_dir)
    for item in items:
        if item.name == wanted:
            return item
    lowered = wanted.lower()
    for item in items:
        if item.name.lower() == lowered or item.path.stem.lower() == lowered:
            return item
    return None


def delete_screenshot(game_dir: Union[str, Path],
                      name_or_path: Union[Screenshot, str, Path]) -> Path:
    """删除一张截图，返回被删路径。

    安全限制：目标解析后必须是 screenshots 目录的直接子文件，
    且扩展名为图片格式；含 ../、绝对路径指向别处、符号链接
    指向目录外，一律拒绝（ValueError）。
    """
    directory = screenshots_dir(game_dir)
    if isinstance(name_or_path, Screenshot):
        candidate = Path(name_or_path.path)
    else:
        raw = Path(str(name_or_path)).expanduser()
        # 只给文件名时在 screenshots 里找；给了路径则按路径校验
        candidate = raw if (raw.is_absolute() or len(raw.parts) > 1) \
            else directory / raw
    if candidate.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValueError(f"只允许删除图片文件（png/jpg/jpeg）：{candidate.name}")
    resolved_dir = directory.resolve()
    resolved = candidate.resolve()
    if resolved.parent != resolved_dir:
        raise ValueError(f"拒绝删除 screenshots 目录外的文件：{name_or_path}")
    if not resolved.is_file():
        raise FileNotFoundError(f"截图不存在：{candidate.name}")
    resolved.unlink()
    return resolved


def open_dir_command(path: Union[str, Path],
                     system: str | None = None) -> list[str]:
    """构造跨平台「打开目录」命令（纯函数，便于测试）。

    system 缺省取 platform.system()：Windows→explorer，
    macOS(Darwin)→open，其余（Linux 等）→xdg-open。
    """
    target = str(Path(path).expanduser())
    system = system or platform.system()
    if system == "Windows":
        return ["explorer", target]
    if system == "Darwin":
        return ["open", target]
    return ["xdg-open", target]


def open_screenshots_dir(game_dir: Union[str, Path],
                         runner: Callable[[list[str]], object] | None = None,
                         system: str | None = None) -> Path:
    """在系统文件管理器打开 screenshots 目录（不存在先创建）。

    runner 可注入（接收命令列表），缺省用 subprocess.Popen 启动；
    Windows 的 explorer 退出码不可靠，所以不等待、不查退出码。
    返回打开的目录路径。
    """
    directory = screenshots_dir(game_dir)
    directory.mkdir(parents=True, exist_ok=True)
    command = open_dir_command(directory, system=system)
    if runner is not None:
        runner(command)
    elif os.name == "nt" and hasattr(os, "startfile"):  # Windows 更稳
        os.startfile(str(directory))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(command, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    return directory

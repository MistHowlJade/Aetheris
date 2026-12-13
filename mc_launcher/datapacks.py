"""数据包管理：saves/<世界>/datapacks 下的 zip / 文件夹数据包。

数据包是按世界存放的（与 mods/resourcepacks 不同），所以所有操作
都要先选世界。启用/禁用沿用 .disabled 后缀约定；删除与导入严格
限制在目标世界的 datapacks 目录内，防路径穿越。
"""
from __future__ import annotations

import json
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Union

from .backup import list_worlds  # 世界列表复用备份模块（含 level.dat 校验）
from .content import DISABLED_SUFFIX

__all__ = ["list_worlds", "DatapackItem", "datapacks_dir",
           "list_datapacks", "find_datapack", "import_datapack",
           "set_datapack_enabled", "toggle_datapack", "delete_datapack"]


def _validate_world_name(world_name: str) -> str:
    name = str(world_name or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError(f"非法的世界名称：{world_name!r}")
    return name


def world_dir(game_dir: Union[str, Path], world: str) -> Path:
    return Path(game_dir).expanduser() / "saves" / _validate_world_name(world)


def datapacks_dir(game_dir: Union[str, Path], world: str) -> Path:
    """返回 saves/<world>/datapacks（不要求目录已存在）。"""
    return world_dir(game_dir, world) / "datapacks"


@dataclass
class DatapackItem:
    name: str               # 展示名：去掉 .disabled 后缀
    path: Path
    world: str
    enabled: bool
    size: int = 0
    is_dir: bool = False    # 文件夹形式的数据包
    pack_format: int | None = None
    description: str = ""

    def label(self) -> str:
        state = "启用" if self.enabled else "禁用"
        kind = "文件夹" if self.is_dir else f"{self.size / 1024:.0f} KB"
        extra = f"  {self.description}" if self.description else ""
        return f"[{state}] {self.name}  ({kind}){extra}"

    def to_dict(self) -> dict:
        return {"name": self.name, "path": str(self.path),
                "world": self.world, "enabled": self.enabled,
                "size": self.size, "is_dir": self.is_dir,
                "pack_format": self.pack_format,
                "description": self.description}


def _parse_pack_mcmeta(text: str) -> tuple[int | None, str]:
    """解析 pack.mcmeta：返回 (pack_format, 描述纯文本)，容错。"""
    try:
        data = json.loads(text)
        pack = data.get("pack") or {}
    except (ValueError, AttributeError):
        return None, ""
    pack_format = pack.get("pack_format")
    if not isinstance(pack_format, int):
        pack_format = None
    description = pack.get("description", "")
    if isinstance(description, dict):      # 聊天组件 {"text": "..."}
        description = description.get("text", "")
    elif isinstance(description, list):
        description = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in description)
    return pack_format, str(description).strip()


def _read_mcmeta(path: Path, is_dir: bool) -> tuple[int | None, str]:
    try:
        if is_dir:
            meta = path / "pack.mcmeta"
            if meta.is_file():
                return _parse_pack_mcmeta(
                    meta.read_text(encoding="utf-8", errors="replace"))
        elif zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                if "pack.mcmeta" in archive.namelist():
                    return _parse_pack_mcmeta(
                        archive.read("pack.mcmeta").decode(
                            "utf-8", errors="replace"))
    except (OSError, zipfile.BadZipFile, KeyError):
        pass
    return None, ""


def _dir_size(path: Path) -> int:
    total = 0
    for file_path in path.rglob("*"):
        if file_path.is_file():
            try:
                total += file_path.stat().st_size
            except OSError:
                pass
    return total


def list_datapacks(game_dir: Union[str, Path],
                   world: str) -> list[DatapackItem]:
    """列出某世界的数据包（zip 与含 pack.mcmeta 的文件夹，含禁用变体）。

    世界目录不存在抛 FileNotFoundError；datapacks 目录不存在返回 []。
    按展示名排序。
    """
    wdir = world_dir(game_dir, world)
    if not wdir.is_dir():
        raise FileNotFoundError(f"世界不存在：{wdir}")
    directory = wdir / "datapacks"
    if not directory.is_dir():
        return []
    items: list[DatapackItem] = []
    for path in directory.iterdir():
        enabled = not path.name.lower().endswith(DISABLED_SUFFIX)
        name = path.name if enabled else path.name[: -len(DISABLED_SUFFIX)]
        if path.is_dir():
            if not (path / "pack.mcmeta").is_file():
                continue
            size = _dir_size(path)
            is_dir = True
        elif path.is_file() and name.lower().endswith(".zip"):
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            is_dir = False
        else:
            continue
        pack_format, description = _read_mcmeta(path, is_dir)
        items.append(DatapackItem(
            name=name, path=path, world=_validate_world_name(world),
            enabled=enabled, size=size, is_dir=is_dir,
            pack_format=pack_format, description=description))
    items.sort(key=lambda item: item.name.lower())
    return items


def find_datapack(game_dir: Union[str, Path], world: str,
                  name: str) -> DatapackItem | None:
    """按展示名或实际文件名查找数据包。"""
    wanted = str(name or "").strip()
    for item in list_datapacks(game_dir, world):
        if item.name == wanted or item.path.name == wanted:
            return item
    lowered = wanted.lower()
    for item in list_datapacks(game_dir, world):
        if item.name.lower() == lowered:
            return item
    return None


def _unique_dest(directory: Path, filename: str) -> Path:
    dest = directory / filename
    if not dest.exists():
        return dest
    stem, dot, ext = filename.rpartition(".")
    suffix = "." + ext if dot else ""
    index = 1
    while True:
        candidate = directory / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def import_datapack(game_dir: Union[str, Path], world: str,
                    source: Union[str, Path]) -> Path:
    """把数据包 zip 导入某世界的 datapacks，返回目标路径。

    校验：世界存在、源是 .zip 且根目录含 pack.mcmeta
    （游戏只认这种结构）；重名自动加 (1)(2) 后缀不覆盖。
    """
    wdir = world_dir(game_dir, world)
    if not wdir.is_dir():
        raise FileNotFoundError(f"世界不存在：{wdir}")
    source = Path(source).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"要导入的文件不存在：{source}")
    if source.suffix.lower() != ".zip" or not zipfile.is_zipfile(source):
        raise ValueError(f"数据包应为 .zip 文件：{source.name}")
    with zipfile.ZipFile(source) as archive:
        names = archive.namelist()
    if "pack.mcmeta" not in names:
        raise ValueError(
            f"不是有效数据包：{source.name} 根目录缺少 pack.mcmeta"
            "（若解压后是文件夹套文件夹，请重新打包）")
    directory = wdir / "datapacks"
    directory.mkdir(parents=True, exist_ok=True)
    dest = _unique_dest(directory, source.name)
    shutil.copy2(source, dest)
    return dest


def _resolve_inside(game_dir: Union[str, Path], world: str,
                    item_or_path: Union[DatapackItem, str, Path]) -> Path:
    """把条目/名称/路径解析为 datapacks 内的直接子路径，防穿越。"""
    directory = datapacks_dir(game_dir, world)
    if isinstance(item_or_path, DatapackItem):
        candidate = Path(item_or_path.path)
    else:
        raw = Path(str(item_or_path)).expanduser()
        candidate = raw if (raw.is_absolute() or len(raw.parts) > 1) \
            else directory / raw
    if candidate.is_symlink():
        raise ValueError(f"拒绝操作符号链接：{candidate.name}")
    resolved_dir = directory.resolve()
    # 不用 resolve() 解析候选本身的最后一段（禁用/启用时目标可能不存在），
    # 但父目录必须正好是 datapacks
    if candidate.parent.resolve() != resolved_dir:
        raise ValueError(f"拒绝操作 datapacks 目录外的文件：{item_or_path}")
    if not candidate.exists():
        raise FileNotFoundError(f"数据包不存在：{candidate.name}")
    return candidate


def set_datapack_enabled(game_dir: Union[str, Path], world: str,
                         item_or_path: Union[DatapackItem, str, Path],
                         enabled: bool) -> Path:
    """启用/禁用数据包（加/去 .disabled 后缀），返回新路径。"""
    path = _resolve_inside(game_dir, world, item_or_path)
    is_disabled = path.name.lower().endswith(DISABLED_SUFFIX)
    if enabled == (not is_disabled):
        return path
    if enabled:
        target = path.with_name(path.name[: -len(DISABLED_SUFFIX)])
    else:
        target = path.with_name(path.name + DISABLED_SUFFIX)
    if target.exists():
        raise FileExistsError(f"目标文件已存在，无法重命名：{target.name}")
    path.rename(target)
    return target


def toggle_datapack(game_dir: Union[str, Path], world: str,
                    item_or_path: Union[DatapackItem, str, Path]) -> Path:
    path = _resolve_inside(game_dir, world, item_or_path)
    enabled = not path.name.lower().endswith(DISABLED_SUFFIX)
    return set_datapack_enabled(game_dir, world, path, not enabled)


def delete_datapack(game_dir: Union[str, Path], world: str,
                    item_or_path: Union[DatapackItem, str, Path]) -> Path:
    """删除数据包（zip 文件或文件夹形式），只删 datapacks 内条目。"""
    path = _resolve_inside(game_dir, world, item_or_path)
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
    return path

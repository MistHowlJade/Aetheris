"""存档备份：saves/ 世界打包为 zip、列出备份、安全恢复（防路径穿越）。"""
from __future__ import annotations

import re
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Union

# <world>-<YYYYmmdd-HHMMSS>[-序号].zip
_BACKUP_NAME_RE = re.compile(r"^(.+)-(\d{8}-\d{6})(?:-\d+)?$")


def _validate_world_name(world_name: str) -> str:
    name = str(world_name or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError(f"非法的世界名称：{world_name!r}")
    return name


def _dir_size(path: Path) -> int:
    total = 0
    for file_path in path.rglob("*"):
        if file_path.is_file():
            try:
                total += file_path.stat().st_size
            except OSError:
                pass
    return total


def default_backups_dir(game_dir: Union[str, Path]) -> Path:
    return Path(game_dir).expanduser() / "backups"


def list_worlds(game_dir: Union[str, Path]) -> list[dict]:
    """列出 saves/ 下含 level.dat 的世界目录，按名称排序。

    每项 {name, path(Path), modified(float 时间戳), size(字节)}；
    saves/ 不存在返回 []。
    """
    saves = Path(game_dir).expanduser() / "saves"
    if not saves.is_dir():
        return []
    worlds = []
    for path in sorted(saves.iterdir(), key=lambda p: p.name.lower()):
        level_dat = path / "level.dat"
        if not path.is_dir() or not level_dat.is_file():
            continue
        try:
            modified = level_dat.stat().st_mtime
        except OSError:
            modified = 0.0
        worlds.append({
            "name": path.name,
            "path": path,
            "modified": modified,
            "size": _dir_size(path),
        })
    return worlds


def _format_timestamp(timestamp) -> str:
    if timestamp is None:
        moment = datetime.now()
    elif isinstance(timestamp, datetime):
        moment = timestamp
    elif isinstance(timestamp, (int, float)):
        moment = datetime.fromtimestamp(timestamp)
    else:  # 字符串：已是格式化好的时间戳，直接用
        return str(timestamp)
    return moment.strftime("%Y%m%d-%H%M%S")


def backup_world(game_dir: Union[str, Path], world_name: str,
                 backups_dir: Union[str, Path] | None = None,
                 timestamp=None) -> Path:
    """把 saves/<world> 打包到 <backups_dir>/<world>-<时间戳>.zip。

    zip 内顶层为世界目录名；同名备份已存在时加 -1/-2 后缀不覆盖。
    timestamp 可注入（datetime / epoch / 已格式化字符串），便于测试。
    """
    game_path = Path(game_dir).expanduser()
    world_name = _validate_world_name(world_name)
    world_path = game_path / "saves" / world_name
    if not world_path.is_dir():
        raise FileNotFoundError(f"世界不存在：{world_path}")
    target_dir = (Path(backups_dir).expanduser() if backups_dir
                  else default_backups_dir(game_path))
    target_dir.mkdir(parents=True, exist_ok=True)

    stamp = _format_timestamp(timestamp)
    dest = target_dir / f"{world_name}-{stamp}.zip"
    index = 1
    while dest.exists():
        dest = target_dir / f"{world_name}-{stamp}-{index}.zip"
        index += 1

    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(world_name + "/", "")
        for path in sorted(world_path.rglob("*")):
            arcname = f"{world_name}/{path.relative_to(world_path).as_posix()}"
            if path.is_dir():
                archive.writestr(arcname + "/", "")
            elif path.is_file():
                archive.write(path, arcname)
    return dest


def _world_from_backup_name(filename: str) -> str:
    match = _BACKUP_NAME_RE.match(Path(filename).stem)
    return match.group(1) if match else ""


def list_backups(game_dir: Union[str, Path],
                 backups_dir: Union[str, Path] | None = None) -> list[dict]:
    """列出备份 zip，按修改时间倒序（新在前）。

    每项 {name, path(Path), size, modified(float), world}，
    world 从文件名解析，解析不了为 ""。目录不存在返回 []。
    """
    target_dir = (Path(backups_dir).expanduser() if backups_dir
                  else default_backups_dir(game_dir))
    if not target_dir.is_dir():
        return []
    backups = []
    for path in target_dir.iterdir():
        if not path.is_file() or path.suffix.lower() != ".zip":
            continue
        try:
            stat = path.stat()
            size, modified = stat.st_size, stat.st_mtime
        except OSError:
            size, modified = 0, 0.0
        backups.append({
            "name": path.name,
            "path": path,
            "size": size,
            "modified": modified,
            "world": _world_from_backup_name(path.name),
        })
    backups.sort(key=lambda item: item["modified"], reverse=True)
    return backups


def _validate_zip_members(infos: list[zipfile.ZipInfo]) -> None:
    """拒绝绝对路径、盘符、.. 穿越与符号链接条目（在任何写入前调用）。"""
    for info in infos:
        name = info.filename.replace("\\", "/")
        if not name:
            continue
        if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
            raise ValueError(f"备份包含非法绝对路径，已拒绝恢复：{info.filename}")
        parts = [part for part in name.split("/") if part not in ("", ".")]
        if ".." in parts:
            raise ValueError(f"备份包含路径穿越条目，已拒绝恢复：{info.filename}")
        # Unix 符号链接（external_attr 高 16 位为文件模式）
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise ValueError(f"备份包含符号链接，已拒绝恢复：{info.filename}")


def _infer_top_level(infos: list[zipfile.ZipInfo]) -> str | None:
    """推断 zip 顶层目录名；条目都在根目录时返回 None；多个顶层时抛错。"""
    tops: set[str] = set()
    has_root_file = False
    for info in infos:
        raw = info.filename.replace("\\", "/")
        name = raw.strip("/")
        if not name:
            continue
        if "/" in name:
            tops.add(name.split("/", 1)[0])
        elif raw.endswith("/"):  # 顶层目录条目本身，如 "我的世界/"
            tops.add(name)
        else:
            has_root_file = True
    if len(tops) > 1:
        raise ValueError("备份 zip 包含多个顶层目录，无法确定要恢复的世界")
    if tops and not has_root_file:
        return next(iter(tops))
    return None


def restore_backup(game_dir: Union[str, Path],
                   backup_zip: Union[str, Path],
                   world_name: str | None = None,
                   overwrite: bool = False,
                   make_safety_backup: bool = True) -> Path:
    """把备份 zip 恢复到 saves/<world>，返回恢复后的世界路径。

    - 防路径穿越：含 ../、绝对路径或符号链接的 zip 直接拒绝，
      且在删除现有世界之前就完成校验。
    - world_name 缺省时从 zip 顶层目录推断（再不行从备份文件名解析）。
    - 目标已存在且 not overwrite 时抛 FileExistsError；
      overwrite 时若 make_safety_backup，先把现有世界备份一份再删再解压。
    """
    game_path = Path(game_dir).expanduser()
    backup_path = Path(backup_zip).expanduser()
    if not backup_path.is_file():
        raise FileNotFoundError(f"备份文件不存在：{backup_path}")
    if not zipfile.is_zipfile(backup_path):
        raise ValueError(f"不是有效的 zip 备份文件：{backup_path.name}")

    with zipfile.ZipFile(backup_path) as archive:
        infos = archive.infolist()
        _validate_zip_members(infos)  # 先校验，再动现有世界
        top_level = _infer_top_level(infos)
        if world_name:
            world_name = _validate_world_name(world_name)
        elif top_level:
            world_name = _validate_world_name(top_level)
        else:
            parsed = _world_from_backup_name(backup_path.name)
            if not parsed:
                raise ValueError(
                    "无法确定要恢复的世界名称，请显式传入 world_name")
            world_name = _validate_world_name(parsed)

        saves_dir = game_path / "saves"
        target = saves_dir / world_name
        if target.exists():
            if not overwrite:
                raise FileExistsError(
                    f"世界已存在，如需覆盖请确认：{world_name}")
            if make_safety_backup and (target / "level.dat").is_file():
                backup_world(game_path, world_name)
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()

        saves_dir.mkdir(parents=True, exist_ok=True)
        target.mkdir(parents=True, exist_ok=True)
        target_resolved = target.resolve()
        for info in infos:
            name = info.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if not parts:
                continue
            # 去掉 zip 顶层目录，内容落到 saves/<world_name>/ 下
            if top_level and parts[0] == top_level:
                parts = parts[1:]
            if not parts:
                continue
            dest = target.joinpath(*parts)
            # 双保险：最终落点必须在目标世界目录内
            if target_resolved not in dest.resolve().parents \
                    and dest.resolve() != target_resolved:
                raise ValueError(
                    f"备份包含路径穿越条目，已拒绝恢复：{info.filename}")
            if info.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, open(dest, "wb") as out:
                    shutil.copyfileobj(source, out)
    return target


def delete_backup(path: Union[str, Path]) -> None:
    """删除一个备份 zip 文件；拒绝删除目录与非 zip 文件。"""
    target = Path(path).expanduser()
    if target.is_dir():
        raise IsADirectoryError(f"拒绝删除目录：{target}")
    if not target.is_file():
        raise FileNotFoundError(f"备份文件不存在：{target}")
    if target.suffix.lower() != ".zip":
        raise ValueError(f"只允许删除 .zip 备份文件：{target.name}")
    target.unlink()

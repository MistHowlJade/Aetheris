"""世界与玩家（v0.13）：level.dat NBT 解析、玩家统计/进度汇总、
存档复制/重命名/删除（防穿越、删除确认、备份联动）。

NBT 解析器为纯标准库实现：支持 gzip 压缩与未压缩、全部 13 种标签
（Byte/Short/Int/Long/Float/Double/ByteArray/String/List/Compound/
IntArray/LongArray），带深度与大小上限防损坏文件撑爆内存。
重命名/复制时用带类型的解析树回写 level.dat 的 LevelName，
其余标签原样保留（类型不丢失）。
"""
from __future__ import annotations

import gzip
import io
import json
import os
import shutil
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Union

from .backup import backup_world, list_worlds  # noqa: F401  (复用世界枚举)

# NBT 标签 id
TAG_END, TAG_BYTE, TAG_SHORT, TAG_INT, TAG_LONG = 0, 1, 2, 3, 4
TAG_FLOAT, TAG_DOUBLE, TAG_BYTE_ARRAY, TAG_STRING = 5, 6, 7, 8
TAG_LIST, TAG_COMPOUND, TAG_INT_ARRAY, TAG_LONG_ARRAY = 9, 10, 11, 12

_MAX_DEPTH = 64
_MAX_BYTES = 64 * 1024 * 1024          # 解压后上限，level.dat 远小于此
_MAX_ELEMENTS = 4_000_000              # 单个 List/数组元素上限

GAME_TYPES = {0: "生存", 1: "创造", 2: "冒险", 3: "旁观"}
DIFFICULTIES = {0: "和平", 1: "简单", 2: "普通", 3: "困难"}

_WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{i}" for prefix in ("com", "lpt") for i in range(1, 10)}


class NBTError(ValueError):
    """NBT 数据损坏/超限。"""


# ------------------------------------------------------------ NBT 解析
class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def take(self, count: int) -> bytes:
        if count < 0 or self.pos + count > len(self.data):
            raise NBTError("NBT 数据截断（读取越界）")
        chunk = self.data[self.pos:self.pos + count]
        self.pos += count
        return chunk

    def unpack(self, fmt: str):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def string(self) -> str:
        length = self.unpack(">H")
        raw = self.take(length)
        # Java modified UTF-8：\xc0\x80 表示 NUL，先还原再按 utf-8 解
        raw = raw.replace(b"\xc0\x80", b"\x00")
        return raw.decode("utf-8", errors="replace")


def _read_payload(reader: _Reader, tag_id: int, depth: int, typed: bool):
    """读一个标签的载荷。typed=True 时返回 (tag_id, value) 保类型，
    Compound 为 {name: (tag_id, value)}、List 为 (elem_tag, [value...])，
    供回写；typed=False 返回普通 Python 值。"""
    if depth > _MAX_DEPTH:
        raise NBTError(f"NBT 嵌套超过 {_MAX_DEPTH} 层，疑似损坏文件")
    if tag_id == TAG_BYTE:
        value = reader.unpack(">b")
    elif tag_id == TAG_SHORT:
        value = reader.unpack(">h")
    elif tag_id == TAG_INT:
        value = reader.unpack(">i")
    elif tag_id == TAG_LONG:
        value = reader.unpack(">q")
    elif tag_id == TAG_FLOAT:
        value = reader.unpack(">f")
    elif tag_id == TAG_DOUBLE:
        value = reader.unpack(">d")
    elif tag_id == TAG_BYTE_ARRAY:
        count = reader.unpack(">i")
        if count < 0 or count > _MAX_BYTES:
            raise NBTError(f"ByteArray 长度异常：{count}")
        value = reader.take(count)
    elif tag_id == TAG_STRING:
        value = reader.string()
    elif tag_id == TAG_LIST:
        elem_tag = reader.unpack(">b")
        count = reader.unpack(">i")
        if count < 0 or count > _MAX_ELEMENTS:
            raise NBTError(f"List 长度异常：{count}")
        if count and not (TAG_BYTE <= elem_tag <= TAG_LONG_ARRAY):
            raise NBTError(f"List 元素标签未知：{elem_tag}")
        items = [_read_payload(reader, elem_tag, depth + 1, typed)
                 for _ in range(count)]
        value = (elem_tag, items) if typed else items
    elif tag_id == TAG_COMPOUND:
        compound: dict = {}
        while True:
            child_tag = reader.unpack(">b")
            if child_tag == TAG_END:
                break
            if not (TAG_BYTE <= child_tag <= TAG_LONG_ARRAY):
                raise NBTError(f"未知 NBT 标签：{child_tag}")
            name = reader.string()
            compound[name] = _read_payload(
                reader, child_tag, depth + 1, typed)
        value = compound
    elif tag_id in (TAG_INT_ARRAY, TAG_LONG_ARRAY):
        count = reader.unpack(">i")
        if count < 0 or count > _MAX_ELEMENTS:
            raise NBTError(f"数组长度异常：{count}")
        fmt, size = (">i", 4) if tag_id == TAG_INT_ARRAY else (">q", 8)
        value = [struct.unpack(fmt, reader.take(size))[0]
                 for _ in range(count)]
    else:
        raise NBTError(f"未知 NBT 标签：{tag_id}")
    return (tag_id, value) if typed else value


def parse_nbt(data: bytes, typed: bool = False):
    """解析一段 NBT 字节（自动识别 gzip）。返回根标签载荷
    （通常是含 Data 的 Compound dict）。typed 见 _read_payload。"""
    if len(data) > _MAX_BYTES:
        raise NBTError("NBT 文件过大，拒绝解析")
    if data[:2] == b"\x1f\x8b":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as fh:
                data = fh.read(_MAX_BYTES + 1)
        except OSError as exc:
            raise NBTError(f"gzip 解压失败：{exc}") from exc
        if len(data) > _MAX_BYTES:
            raise NBTError("NBT 解压后过大，拒绝解析")
    reader = _Reader(data)
    root_tag = reader.unpack(">b")
    if root_tag == TAG_END:
        return (TAG_END, None) if typed else None
    if not (TAG_BYTE <= root_tag <= TAG_LONG_ARRAY):
        raise NBTError(f"根标签未知：{root_tag}")
    reader.string()  # 根标签名（level.dat 里为空串）
    return _read_payload(reader, root_tag, 0, typed)


def read_nbt_file(path: Union[str, Path], typed: bool = False):
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise NBTError(f"无法读取 {path.name}：{exc}") from exc
    return parse_nbt(data, typed=typed)


# ------------------------------------------------------------ NBT 回写
def _write_string(out: bytearray, text: str) -> None:
    raw = str(text).encode("utf-8")
    if len(raw) > 0xFFFF:
        raise NBTError("字符串过长，无法写入 NBT")
    out += struct.pack(">H", len(raw)) + raw


def _write_payload(out: bytearray, tag_id: int, value) -> None:
    if tag_id == TAG_BYTE:
        out += struct.pack(">b", int(value))
    elif tag_id == TAG_SHORT:
        out += struct.pack(">h", int(value))
    elif tag_id == TAG_INT:
        out += struct.pack(">i", int(value))
    elif tag_id == TAG_LONG:
        out += struct.pack(">q", int(value))
    elif tag_id == TAG_FLOAT:
        out += struct.pack(">f", float(value))
    elif tag_id == TAG_DOUBLE:
        out += struct.pack(">d", float(value))
    elif tag_id == TAG_BYTE_ARRAY:
        raw = bytes(value)
        out += struct.pack(">i", len(raw)) + raw
    elif tag_id == TAG_STRING:
        _write_string(out, value)
    elif tag_id == TAG_LIST:
        elem_tag, items = value
        out += struct.pack(">bi", elem_tag, len(items))
        for item in items:
            # typed 列表元素本身是 (tag, value)；空列表无元素
            _write_payload(out, elem_tag,
                           item[1] if isinstance(item, tuple) else item)
    elif tag_id == TAG_COMPOUND:
        for name, (child_tag, child_value) in value.items():
            out += struct.pack(">b", child_tag)
            _write_string(out, name)
            _write_payload(out, child_tag, child_value)
        out += struct.pack(">b", TAG_END)
    elif tag_id in (TAG_INT_ARRAY, TAG_LONG_ARRAY):
        fmt = ">i" if tag_id == TAG_INT_ARRAY else ">q"
        out += struct.pack(">i", len(value))
        for item in value:
            out += struct.pack(fmt, int(item))
    else:
        raise NBTError(f"无法写入未知标签：{tag_id}")


def dump_nbt(typed_root, gzip_compress: bool = True) -> bytes:
    """把 typed 解析树写回 NBT 字节（根标签名为空串，与 level.dat 一致）。"""
    tag_id, value = typed_root
    out = bytearray(struct.pack(">b", tag_id))
    _write_string(out, "")
    _write_payload(out, tag_id, value)
    if gzip_compress:
        return gzip.compress(bytes(out))
    return bytes(out)


def _set_level_name(world_path: Path, new_name: str) -> bool:
    """回写 level.dat 的 Data.LevelName；失败返回 False 不抛错
    （文件夹改名已完成时不因 NBT 问题回滚）。原子写。"""
    level_dat = world_path / "level.dat"
    try:
        root = read_nbt_file(level_dat, typed=True)
        tag_id, compound = root
        if tag_id != TAG_COMPOUND or not isinstance(compound, dict):
            return False
        data = compound.get("Data")
        if not data or data[0] != TAG_COMPOUND:
            return False
        data[1]["LevelName"] = (TAG_STRING, new_name)
        tmp = level_dat.with_suffix(".dat.tmp")
        tmp.write_bytes(dump_nbt(root))
        tmp.replace(level_dat)
        return True
    except (NBTError, OSError, KeyError, TypeError, struct.error):
        return False


# ------------------------------------------------------------ 世界信息
@dataclass
class WorldInfo:
    folder_name: str = ""
    level_name: str = ""
    seed: int | None = None
    version_name: str = ""          # 如 1.21.4
    data_version: int | None = None
    snapshot: bool = False
    game_type: int | None = None
    difficulty: int | None = None
    hardcore: bool = False
    allow_commands: bool = False
    time_ticks: int | None = None   # 世界总刻数
    day_time: int | None = None     # 当日刻数 0-23999
    last_played_ms: int | None = None
    spawn: list = field(default_factory=list)      # [x, y, z]
    generator: str = ""
    raining: bool = False
    thundering: bool = False
    player: dict = field(default_factory=dict)     # 单人玩家概要
    player_files: int = 0           # playerdata/*.dat 数量
    size_bytes: int = 0
    path: str = ""

    @property
    def game_type_label(self) -> str:
        return GAME_TYPES.get(self.game_type, "未知") \
            if self.game_type is not None else "未知"

    @property
    def difficulty_label(self) -> str:
        return DIFFICULTIES.get(self.difficulty, "未知") \
            if self.difficulty is not None else "未知"

    @property
    def play_days(self) -> float | None:
        return round(self.time_ticks / 24000, 1) \
            if self.time_ticks is not None else None

    def to_dict(self) -> dict:
        data = asdict(self)
        data["game_type_label"] = self.game_type_label
        data["difficulty_label"] = self.difficulty_label
        data["play_days"] = self.play_days
        return data

    def summary(self) -> str:
        lines = [f"世界：{self.level_name or self.folder_name}"
                 f"（文件夹 {self.folder_name}）"]
        if self.seed is not None:
            lines.append(f"种子：{self.seed}")
        version = self.version_name or "未知"
        if self.data_version is not None:
            version += f"（DataVersion {self.data_version}）"
        if self.snapshot:
            version += " 快照版"
        lines.append(f"版本：{version}")
        lines.append(f"模式：{self.game_type_label}"
                     + ("（极限）" if self.hardcore else "")
                     + f"，难度：{self.difficulty_label}"
                     + ("，允许作弊" if self.allow_commands else ""))
        if self.time_ticks is not None:
            lines.append(f"世界时间：{self.time_ticks} 刻"
                         f"（约 {self.play_days} 游戏日）"
                         + (f"，当日 {self.day_time} 刻"
                            if self.day_time is not None else ""))
        if self.spawn:
            lines.append("出生点：" + ", ".join(str(v) for v in self.spawn))
        if self.generator:
            lines.append(f"生成器：{self.generator}")
        if self.last_played_ms:
            from datetime import datetime
            when = datetime.fromtimestamp(
                self.last_played_ms / 1000).strftime("%Y-%m-%d %H:%M")
            lines.append(f"上次游玩：{when}")
        if self.player:
            p = self.player
            bits = []
            if p.get("health") is not None:
                bits.append(f"生命 {p['health']}")
            if p.get("food") is not None:
                bits.append(f"饱食 {p['food']}")
            if p.get("xp_level") is not None:
                bits.append(f"经验等级 {p['xp_level']}")
            if p.get("dimension"):
                bits.append(f"维度 {p['dimension']}")
            if p.get("pos"):
                bits.append("位置 " + ", ".join(
                    f"{v:.0f}" if isinstance(v, float) else str(v)
                    for v in p["pos"]))
            if bits:
                lines.append("玩家：" + "，".join(bits))
        if self.player_files:
            lines.append(f"玩家数据文件：{self.player_files} 个")
        if self.size_bytes:
            lines.append(f"存档大小：{self.size_bytes / 1048576:.1f} MB")
        return "\n".join(lines)


def _player_summary(player: dict) -> dict:
    if not isinstance(player, dict) or not player:
        return {}
    pos = player.get("Pos")
    return {
        "health": player.get("Health"),
        "food": player.get("foodLevel"),
        "xp_level": player.get("XpLevel"),
        "xp_total": player.get("XpTotal"),
        "dimension": player.get("Dimension", ""),
        "pos": list(pos) if isinstance(pos, (list, tuple)) else [],
        "game_type": player.get("playerGameType"),
        "score": player.get("Score"),
    }


def world_info(game_dir: Union[str, Path], world_name: str) -> WorldInfo:
    """解析 saves/<world>/level.dat 返回 WorldInfo。
    世界不存在抛 FileNotFoundError，level.dat 损坏抛 NBTError。"""
    world_path = _resolve_world(game_dir, world_name)
    root = read_nbt_file(world_path / "level.dat")
    data = root.get("Data") if isinstance(root, dict) else None
    if not isinstance(data, dict):
        raise NBTError("level.dat 缺少 Data 标签，可能已损坏")
    seed = None
    world_gen = data.get("WorldGenSettings")
    if isinstance(world_gen, dict) and world_gen.get("seed") is not None:
        seed = world_gen["seed"]
    elif data.get("RandomSeed") is not None:
        seed = data["RandomSeed"]
    version = data.get("Version") if isinstance(
        data.get("Version"), dict) else {}
    spawn = []
    if all(data.get(k) is not None for k in ("SpawnX", "SpawnY", "SpawnZ")):
        spawn = [data["SpawnX"], data["SpawnY"], data["SpawnZ"]]
    elif isinstance(data.get("spawn"), dict):  # 较新版本结构兜底
        pos = data["spawn"].get("pos")
        if isinstance(pos, (list, tuple)) and len(pos) == 3:
            spawn = list(pos)
    generator = ""
    if isinstance(world_gen, dict):
        dims = world_gen.get("dimensions")
        if isinstance(dims, dict):
            overworld = dims.get("minecraft:overworld")
            if isinstance(overworld, dict):
                gen = overworld.get("generator")
                if isinstance(gen, dict):
                    generator = str(gen.get("type", ""))
    if not generator:
        generator = str(data.get("generatorName", "") or "")
    playerdata = world_path / "playerdata"
    player_files = sum(1 for p in playerdata.glob("*.dat")
                       if p.is_file()) if playerdata.is_dir() else 0
    size = 0
    for path in world_path.rglob("*"):
        if path.is_file() and not path.is_symlink():
            try:
                size += path.stat().st_size
            except OSError:
                pass
    return WorldInfo(
        folder_name=world_path.name,
        level_name=str(data.get("LevelName", "") or ""),
        seed=seed,
        version_name=str(version.get("Name", "") or ""),
        data_version=(version.get("Id") if version.get("Id") is not None
                      else data.get("DataVersion")),
        snapshot=bool(version.get("Snapshot")),
        game_type=data.get("GameType"),
        difficulty=data.get("Difficulty"),
        hardcore=bool(data.get("hardcore")),
        allow_commands=bool(data.get("allowCommands")),
        time_ticks=data.get("Time"),
        day_time=data.get("DayTime"),
        last_played_ms=data.get("LastPlayed"),
        spawn=spawn, generator=generator,
        raining=bool(data.get("raining")),
        thundering=bool(data.get("thundering")),
        player=_player_summary(data.get("Player") or {}),
        player_files=player_files, size_bytes=size,
        path=str(world_path))


# ------------------------------------------------------------ 玩家统计
_CUSTOM_KEYS = {
    "play_time_ticks": ("minecraft:play_time", "minecraft:play_one_minute",
                        "stat.playOneMinute"),
    "total_world_time_ticks": ("minecraft:total_world_time",),
    "deaths": ("minecraft:deaths", "stat.deaths"),
    "mob_kills": ("minecraft:mob_kills", "stat.mobKills"),
    "player_kills": ("minecraft:player_kills", "stat.playerKills"),
    "jumps": ("minecraft:jump", "stat.jump"),
    "walk_cm": ("minecraft:walk_one_cm", "stat.walkOneCm"),
    "sprint_cm": ("minecraft:sprint_one_cm", "stat.sprintOneCm"),
    "fly_cm": ("minecraft:fly_one_cm", "stat.flyOneCm"),
    "animals_bred": ("minecraft:animals_bred", "stat.animalsBred"),
    "fish_caught": ("minecraft:fish_caught", "stat.fishCaught"),
    "damage_dealt": ("minecraft:damage_dealt", "stat.damageDealt"),
    "damage_taken": ("minecraft:damage_taken", "stat.damageTaken"),
    "time_since_death_ticks": ("minecraft:time_since_death",),
}
_CATEGORY_TOTALS = ("mined", "crafted", "used", "broken",
                    "picked_up", "dropped", "killed", "killed_by")


def _parse_stats_file(path: Path) -> dict:
    """单个 stats/<uuid>.json → 概要 dict（新旧两种格式都认）。"""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    stats = raw.get("stats") if isinstance(raw.get("stats"), dict) else None
    custom: dict = {}
    categories: dict[str, int] = {}
    if stats is not None:  # 1.13+ 格式
        for category, entries in stats.items():
            if not isinstance(entries, dict):
                continue
            short = category.split(":")[-1]
            if short == "custom":
                custom = entries
            elif short in _CATEGORY_TOTALS:
                categories[short] = sum(
                    v for v in entries.values()
                    if isinstance(v, (int, float)))
    else:  # 旧格式：顶层平铺 stat.*
        custom = raw
    out: dict = {"player": path.stem}
    for field_name, keys in _CUSTOM_KEYS.items():
        for key in keys:
            if isinstance(custom.get(key), (int, float)):
                out[field_name] = int(custom[key])
                break
    for name in _CATEGORY_TOTALS:
        if name in categories:
            out[f"{name}_total"] = int(categories[name])
    if out.get("play_time_ticks") is not None:
        out["play_hours"] = round(out["play_time_ticks"] / 72000, 2)
    distance_cm = sum(out.get(k, 0) for k in ("walk_cm", "sprint_cm",
                                               "fly_cm"))
    if distance_cm:
        out["distance_km"] = round(distance_cm / 100000, 2)
    return out


def _parse_advancements(world_path: Path) -> dict:
    """advancements/*.json → {每玩家 done/total, 合计}。"""
    folder = world_path / "advancements"
    players = []
    if folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(raw, dict):
                continue
            entries = [v for v in raw.values() if isinstance(v, dict)]
            done = sum(1 for v in entries if v.get("done"))
            players.append({"player": path.stem, "done": done,
                            "total": len(entries)})
    return {"players": players,
            "done": sum(p["done"] for p in players),
            "total": sum(p["total"] for p in players)}


def player_stats(game_dir: Union[str, Path], world_name: str) -> dict:
    """汇总某世界的玩家统计与进度：
    {world, players:[每玩家概要], totals:{...}, advancements:{...}}。
    没有 stats 文件时 players 为空（诚实返回，不编造）。"""
    world_path = _resolve_world(game_dir, world_name)
    players = []
    stats_dir = world_path / "stats"
    if stats_dir.is_dir():
        for path in sorted(stats_dir.glob("*.json")):
            parsed = _parse_stats_file(path)
            if parsed:
                players.append(parsed)
    totals: dict = {}
    for player in players:
        for key, value in player.items():
            if isinstance(value, (int, float)) and key != "play_hours" \
                    and key != "distance_km":
                totals[key] = totals.get(key, 0) + value
    if totals.get("play_time_ticks") is not None:
        totals["play_hours"] = round(totals["play_time_ticks"] / 72000, 2)
    return {"world": world_path.name, "players": players,
            "player_count": len(players), "totals": totals,
            "advancements": _parse_advancements(world_path)}


def format_player_stats(stats: dict) -> str:
    lines = [f"世界「{stats['world']}」玩家统计"
             f"（{stats['player_count']} 名玩家）"]
    if not stats["players"]:
        lines.append("暂无 stats 数据（进过世界后游戏才会生成）。")
    labels = [("play_hours", "游玩小时"), ("deaths", "死亡"),
              ("mob_kills", "击杀生物"), ("player_kills", "击杀玩家"),
              ("jumps", "跳跃"), ("distance_km", "移动距离(km)"),
              ("mined_total", "挖掘方块"), ("crafted_total", "合成物品"),
              ("animals_bred", "繁殖动物"), ("fish_caught", "钓鱼")]
    for player in stats["players"]:
        bits = [f"{label} {player[key]}" for key, label in labels
                if player.get(key) is not None]
        lines.append(f"- {player['player'][:13]}…："
                     + ("，".join(bits) or "无记录"))
    adv = stats.get("advancements") or {}
    if adv.get("total"):
        lines.append(f"进度（advancements）：完成 {adv['done']}"
                     f"/{adv['total']} 项次"
                     + "".join(f"；{p['player'][:13]}… {p['done']}/{p['total']}"
                               for p in adv["players"]))
    return "\n".join(lines)


# ------------------------------------------------------------ 存档操作
def validate_world_name(name: str) -> str:
    """世界文件夹名校验：拒绝穿越/分隔符/控制字符/Windows 保留名。"""
    text = str(name or "").strip()
    if not text or text in (".", ".."):
        raise ValueError(f"非法的世界名称：{name!r}")
    if "/" in text or "\\" in text or "\x00" in text:
        raise ValueError(f"世界名称不能含路径分隔符：{name!r}")
    if any(ord(ch) < 32 for ch in text):
        raise ValueError("世界名称不能含控制字符")
    if text.endswith(".") or text.endswith(" "):
        raise ValueError("世界名称不能以点或空格结尾（Windows 不兼容）")
    if text.split(".")[0].lower() in _WINDOWS_RESERVED:
        raise ValueError(f"世界名称是 Windows 保留名：{name!r}")
    if len(text) > 100:
        raise ValueError("世界名称过长（上限 100 字符）")
    return text


def _saves_dir(game_dir: Union[str, Path]) -> Path:
    return Path(game_dir).expanduser() / "saves"


def _resolve_world(game_dir: Union[str, Path], world_name: str) -> Path:
    """定位 saves/<world> 并做防穿越校验（必须直属 saves、非符号链接、
    含 level.dat）。不存在抛 FileNotFoundError。"""
    name = validate_world_name(world_name)
    saves = _saves_dir(game_dir)
    target = saves / name
    if target.is_symlink():
        raise ValueError(f"拒绝操作符号链接世界目录：{name}")
    if not target.is_dir():
        raise FileNotFoundError(f"世界不存在：{target}")
    if target.resolve().parent != saves.resolve():
        raise ValueError(f"世界路径越界，已拒绝：{name}")
    if not (target / "level.dat").is_file():
        raise ValueError(f"「{name}」不含 level.dat，不是有效的世界存档")
    return target


def _check_destination(game_dir: Union[str, Path], new_name: str) -> Path:
    name = validate_world_name(new_name)
    saves = _saves_dir(game_dir)
    dest = saves / name
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"目标世界已存在：{name}")
    return dest


def copy_world(game_dir: Union[str, Path], world_name: str,
               new_name: str, update_level_name: bool = True) -> dict:
    """复制世界到 saves/<new_name>（跳过 session.lock；拒绝复制
    含符号链接的存档，避免把存档外文件带进来）。"""
    source = _resolve_world(game_dir, world_name)
    dest = _check_destination(game_dir, new_name)
    for path in source.rglob("*"):
        if path.is_symlink():
            raise ValueError(
                f"存档内含符号链接，拒绝复制："
                f"{path.relative_to(source)}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        source, dest,
        ignore=shutil.ignore_patterns("session.lock"))
    renamed = _set_level_name(dest, dest.name) if update_level_name \
        else False
    return {"source": source.name, "world": dest.name,
            "path": str(dest), "level_name_updated": renamed}


def rename_world(game_dir: Union[str, Path], world_name: str,
                 new_name: str, update_level_name: bool = True) -> dict:
    """重命名世界文件夹，并同步 level.dat 的 LevelName（失败只警告）。"""
    source = _resolve_world(game_dir, world_name)
    dest = _check_destination(game_dir, new_name)
    os.rename(source, dest)
    renamed = _set_level_name(dest, dest.name) if update_level_name \
        else False
    return {"source": source.name, "world": dest.name,
            "path": str(dest), "level_name_updated": renamed}


def delete_world(game_dir: Union[str, Path], world_name: str,
                 confirm: bool = False, backup_first: bool = True) -> dict:
    """删除世界。confirm 必须显式为 True（删除确认接口，CLI --yes /
    GUI 确认框）；backup_first 时先 zip 备份到 backups/ 再删，
    备份失败则不删除。返回 {world, backup_path}。"""
    source = _resolve_world(game_dir, world_name)
    if not confirm:
        raise ValueError(
            f"删除世界「{source.name}」需要显式确认"
            "（CLI 加 --yes，GUI 在确认框点确定）")
    backup_path = None
    if backup_first:
        backup_path = backup_world(game_dir, source.name)
    shutil.rmtree(source)
    return {"world": source.name,
            "backup_path": str(backup_path) if backup_path else ""}

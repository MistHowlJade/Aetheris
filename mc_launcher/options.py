"""游戏设置 options.txt 解析 / 校验 / 保存（标准库 only）。

格式为逐行 key:value。解析保留未知键、注释与空行的原样与顺序，
只在修改某键时重写该行；保存前自动备份 options.txt.bak，
并用临时文件 + os.replace 原子写，避免写一半损坏设置。
"""
from __future__ import annotations

import math
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Union

_KEY_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")
_LANG_RE = re.compile(r"^[a-z]{2,3}_[a-z]{2}$")
_TRUE_WORDS = {"true", "1", "yes", "on"}
_FALSE_WORDS = {"false", "0", "no", "off"}


@dataclass(frozen=True)
class OptionSpec:
    """一个常用设置的元数据：中文名、类型、范围/选项、默认值。"""
    key: str
    label: str
    type: str                       # bool / int / float / enum
    default: str = ""
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()
    aliases: tuple[tuple[str, str], ...] = ()   # 别名 -> 规范值（枚举用）
    description: str = ""


# 常用设置（键名与 options.txt 一致；枚举多为游戏内部的数字编码，
# description 里注明各数字含义，也接受英文别名输入）
KNOWN_OPTIONS: tuple[OptionSpec, ...] = (
    OptionSpec("renderDistance", "渲染距离（区块）", "int", "12", 2, 32),
    OptionSpec("simulationDistance", "模拟距离（区块）", "int", "12", 5, 32),
    OptionSpec("fov", "视野 FOV", "float", "70.0", 30, 110),
    OptionSpec("gamma", "亮度", "float", "0.5", 0, 1),
    OptionSpec("maxFps", "最大帧率", "int", "120", 10, 260,
               description="260 为无限制"),
    OptionSpec("enableVsync", "垂直同步", "bool", "true"),
    OptionSpec("fullscreen", "全屏", "bool", "false"),
    OptionSpec("lang", "游戏语言", "enum", "zh_cn",
               choices=("zh_cn", "zh_tw", "zh_hk", "en_us", "en_gb",
                        "ja_jp", "ko_kr", "de_de", "fr_fr", "es_es",
                        "ru_ru", "pt_br"),
               description="语言代码，如 zh_cn / en_us"),
    OptionSpec("difficulty", "难度", "enum", "2",
               choices=("0", "1", "2", "3"),
               aliases=(("peaceful", "0"), ("easy", "1"),
                        ("normal", "2"), ("hard", "3")),
               description="0 和平 / 1 简单 / 2 普通 / 3 困难"),
    OptionSpec("particles", "粒子效果", "enum", "0",
               choices=("0", "1", "2"),
               aliases=(("all", "0"), ("decreased", "1"),
                        ("minimal", "2")),
               description="0 全部 / 1 减少 / 2 最少"),
    OptionSpec("graphicsMode", "画质", "enum", "1",
               choices=("0", "1", "2"),
               aliases=(("fast", "0"), ("fancy", "1"),
                        ("fabulous", "2")),
               description="0 快速 / 1 精美 / 2 极佳"),
    OptionSpec("guiScale", "界面尺寸", "int", "0", 0, 4,
               description="0 为自动"),
    OptionSpec("mipmapLevels", "Mipmap 等级", "int", "4", 0, 4),
    OptionSpec("biomeBlendRadius", "生物群系混合", "int", "2", 0, 7),
    OptionSpec("entityDistanceScaling", "实体渲染距离倍率", "float",
               "1.0", 0.5, 5.0),
    OptionSpec("mouseSensitivity", "鼠标灵敏度", "float", "0.5", 0, 1),
    OptionSpec("ao", "平滑光照", "bool", "true"),
    OptionSpec("entityShadows", "实体阴影", "bool", "true"),
    OptionSpec("bobView", "视角晃动", "bool", "true"),
    OptionSpec("autoJump", "自动跳跃", "bool", "false"),
    OptionSpec("renderClouds", "云", "enum", "true",
               choices=("true", "false", "fast"),
               description="true 开 / false 关 / fast 快速"),
    OptionSpec("chatColors", "聊天颜色", "bool", "true"),
    OptionSpec("showSubtitles", "显示字幕", "bool", "false"),
    OptionSpec("invertYMouse", "反转鼠标 Y 轴", "bool", "false"),
    OptionSpec("forceUnicodeFont", "强制 Unicode 字体", "bool", "false"),
)

SPECS_BY_KEY: dict[str, OptionSpec] = {s.key: s for s in KNOWN_OPTIONS}


def options_path(game_dir: Union[str, Path]) -> Path:
    return Path(game_dir).expanduser() / "options.txt"


def backup_path(game_dir: Union[str, Path]) -> Path:
    return Path(game_dir).expanduser() / "options.txt.bak"


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def validate_value(key: str, value) -> str:
    """校验并格式化一个设置值，返回写入 options.txt 的字符串。

    已知键按元数据校验（类型/范围/枚举）；未知键只要求键名合法、
    值不含换行，原样保留。校验失败抛 ValueError（中文说明）。
    """
    key = str(key or "").strip()
    if not _KEY_RE.match(key):
        raise ValueError(f"非法的设置键名：{key!r}")
    if isinstance(value, bool):
        raw = "true" if value else "false"
    else:
        raw = str(value).strip()
    if "\n" in raw or "\r" in raw:
        raise ValueError(f"设置值不能包含换行：{key}")
    spec = SPECS_BY_KEY.get(key)
    if spec is None:
        return raw
    label = f"{spec.label}（{key}）"
    if spec.type == "bool":
        lowered = _unquote(raw).lower()
        if lowered in _TRUE_WORDS:
            return "true"
        if lowered in _FALSE_WORDS:
            return "false"
        raise ValueError(f"{label} 应为 true/false，收到：{raw!r}")
    if spec.type == "int":
        try:
            number = int(_unquote(raw), 10)
        except ValueError:
            raise ValueError(f"{label} 应为整数，收到：{raw!r}") from None
        _check_range(spec, label, number)
        return str(number)
    if spec.type == "float":
        try:
            number = float(_unquote(raw))
        except ValueError:
            raise ValueError(f"{label} 应为数字，收到：{raw!r}") from None
        if not math.isfinite(number):
            raise ValueError(f"{label} 应为有限数字，收到：{raw!r}")
        _check_range(spec, label, number)
        text = format(number, ".10g")
        if "." not in text and "e" not in text and "E" not in text:
            text += ".0"
        return text
    if spec.type == "enum":
        candidate = _unquote(raw)
        aliases = dict(spec.aliases)
        if candidate.lower() in aliases:
            return aliases[candidate.lower()]
        for choice in spec.choices:
            if candidate.lower() == choice.lower():
                return choice
        # 语言代码不限于常用列表，格式对就放行（如 it_it）
        if key == "lang" and _LANG_RE.match(candidate.lower()):
            return candidate.lower()
        allowed = "、".join(spec.choices)
        if aliases:
            allowed += "（或 " + "、".join(aliases) + "）"
        raise ValueError(f"{label} 应为 {allowed}，收到：{raw!r}")
    return raw


def _check_range(spec: OptionSpec, label: str, number: float) -> None:
    if spec.minimum is not None and number < spec.minimum:
        raise ValueError(
            f"{label} 不能小于 {_fmt_bound(spec.minimum)}，收到：{number:g}")
    if spec.maximum is not None and number > spec.maximum:
        raise ValueError(
            f"{label} 不能大于 {_fmt_bound(spec.maximum)}，收到：{number:g}")


def _fmt_bound(value: float) -> str:
    return format(value, ".10g")


def convert_value(key: str, raw: str):
    """把 options.txt 里的原始字符串转成 Python 值（bool/int/float/str）。"""
    spec = SPECS_BY_KEY.get(key)
    text = _unquote(str(raw))
    if spec is None:
        return text
    try:
        if spec.type == "bool":
            if text.lower() in _TRUE_WORDS:
                return True
            if text.lower() in _FALSE_WORDS:
                return False
            return text
        if spec.type == "int":
            return int(text)
        if spec.type == "float":
            return float(text)
    except ValueError:
        return text
    return text


@dataclass
class _Line:
    raw: str
    key: str | None = None       # None = 注释/空行/无冒号的原样行
    value: str = ""


@dataclass
class OptionsFile:
    """一份 options.txt：保留行顺序与未知内容，可改键后原子保存。"""
    path: Path | None = None
    _lines: list[_Line] = field(default_factory=list)

    @classmethod
    def from_text(cls, text: str, path: Path | None = None) -> "OptionsFile":
        lines: list[_Line] = []
        for raw in (text or "").splitlines():
            stripped = raw.strip()
            if not stripped or stripped.startswith("#") or ":" not in raw:
                lines.append(_Line(raw=raw))
                continue
            key, _, value = raw.partition(":")
            key = key.strip()
            if not _KEY_RE.match(key):
                lines.append(_Line(raw=raw))
                continue
            lines.append(_Line(raw=raw, key=key, value=value.strip()))
        return cls(path=path, _lines=lines)

    def keys(self) -> list[str]:
        """全部键（文件顺序，去重保留首次出现位置）。"""
        seen: list[str] = []
        for line in self._lines:
            if line.key is not None and line.key not in seen:
                seen.append(line.key)
        return seen

    def items(self) -> list[tuple[str, str]]:
        """全部 (键, 原始值)，文件顺序；重复键以最后一次为准。"""
        values: dict[str, str] = {}
        for line in self._lines:
            if line.key is not None:
                values[line.key] = line.value
        return [(key, values[key]) for key in self.keys()]

    def get(self, key: str, default=None):
        """取原始字符串值；不存在返回 default。"""
        result = default
        for line in self._lines:
            if line.key == key:
                result = line.value
        return result

    def get_typed(self, key: str, default=None):
        raw = self.get(key)
        if raw is None:
            return default
        return convert_value(key, raw)

    def __contains__(self, key: str) -> bool:
        return any(line.key == key for line in self._lines)

    def set(self, key: str, value) -> str:
        """校验并设置一个键，返回格式化后的值；新键追加到文件末尾。"""
        formatted = validate_value(key, value)
        key = str(key).strip()
        found = False
        for line in self._lines:
            if line.key == key:
                line.raw = f"{key}:{formatted}"
                line.value = formatted
                found = True
        if not found:
            self._lines.append(_Line(raw=f"{key}:{formatted}",
                                     key=key, value=formatted))
        return formatted

    def to_text(self) -> str:
        if not self._lines:
            return ""
        return "\n".join(line.raw for line in self._lines) + "\n"

    def save(self, path: Union[str, Path] | None = None,
             backup: bool = True) -> Path | None:
        """原子保存；已有文件且 backup 时先复制为 options.txt.bak。

        返回备份路径（没生成备份时 None）。
        """
        target = Path(path).expanduser() if path else self.path
        if target is None:
            raise ValueError("未指定 options.txt 路径，无法保存")
        target.parent.mkdir(parents=True, exist_ok=True)
        made_backup: Path | None = None
        if backup and target.is_file():
            made_backup = target.with_name(target.name + ".bak")
            shutil.copy2(target, made_backup)
        _atomic_write(target, self.to_text())
        self.path = target
        return made_backup


def _atomic_write(target: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=target.name + ".",
                                    suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_options(game_dir: Union[str, Path]) -> OptionsFile:
    """读取 <game_dir>/options.txt；文件不存在返回空的 OptionsFile
    （path 已指向目标位置，set 后 save 即可新建）。"""
    path = options_path(game_dir)
    if not path.is_file():
        return OptionsFile(path=path)
    text = path.read_text(encoding="utf-8", errors="replace")
    return OptionsFile.from_text(text, path=path)


def set_option(game_dir: Union[str, Path], key: str, value) -> tuple[str, str | None, Path | None]:
    """改一个设置并保存，返回 (旧值或 None, 新值格式化, 备份路径)。"""
    options = load_options(game_dir)
    old = options.get(key)
    formatted = options.set(key, value)
    made_backup = options.save()
    return old, formatted, made_backup


def set_options(game_dir: Union[str, Path], values: dict) -> int:
    """批量改设置：全部校验通过才写文件（备份只生成一次）。

    任一值非法时抛错且 options.txt / .bak 都不被改动。
    """
    options = load_options(game_dir)
    for key, value in values.items():
        options.set(key, value)  # 仅内存，validate 在此抛错
    options.save()
    return len(values)


def restore_backup(game_dir: Union[str, Path]) -> Path:
    """把 options.txt.bak 原子恢复为 options.txt，返回恢复后的路径。

    备份文件本身保留不删，可反复恢复；无备份抛 FileNotFoundError。
    """
    source = backup_path(game_dir)
    if not source.is_file():
        raise FileNotFoundError(f"没有设置备份可恢复：{source}")
    target = options_path(game_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(target, source.read_text(encoding="utf-8",
                                            errors="replace"))
    return target

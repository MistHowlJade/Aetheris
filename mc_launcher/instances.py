"""多实例 / 配置档案：每个实例独立的游戏版本、加载器、目录与内存设置。"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterator, Union

from .config import default_config_path

LOADERS = ("vanilla", "fabric", "forge", "neoforge", "quilt",
           "optifine", "liteloader")

# Windows 保留文件名
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10)
}
_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_name(name: str) -> str:
    """把实例名变成文件系统安全的目录名；空结果回退为 "instance"。"""
    cleaned = _ILLEGAL_CHARS.sub("_", str(name or "")).strip().strip(".")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return "instance"
    if cleaned.upper() in _RESERVED_NAMES:
        cleaned += "_"
    return cleaned


@dataclass
class Instance:
    name: str
    game_version: str = ""
    loader: str = "vanilla"       # vanilla/fabric/forge/neoforge/quilt
    loader_version: str = ""
    game_dir: str = ""            # 留空 = <base>/instances/<安全化 name>
    memory_mb: int = 2048
    java_path: str = ""           # 留空 = 自动检测
    jvm_args: str = ""
    isolated: bool = False        # 版本隔离：独立 mods/saves/config 等
    isolated_dirs: list = field(default_factory=lambda: [
        "mods", "saves", "config", "resourcepacks", "shaderpacks"])

    def __post_init__(self) -> None:
        self.name = str(self.name or "").strip()
        loader = str(self.loader or "vanilla").strip().lower()
        self.loader = loader if loader in LOADERS else "vanilla"
        self.isolated = bool(self.isolated)
        from .isolation import ISOLATED_DIRS
        dirs = self.isolated_dirs if isinstance(
            self.isolated_dirs, (list, tuple)) else []
        chosen = [d for d in dirs if d in ISOLATED_DIRS]
        self.isolated_dirs = chosen or list(ISOLATED_DIRS)
        try:
            self.memory_mb = max(512, min(int(self.memory_mb), 65536))
        except (TypeError, ValueError):
            self.memory_mb = 2048

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Instance":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        data = data if isinstance(data, dict) else {}
        return cls(**{k: v for k, v in data.items() if k in known})

    def effective_game_dir(self, base_game_dir: Union[str, Path]) -> Path:
        """实际游戏目录：显式 game_dir 优先（相对路径相对于 base），
        否则为 base/instances/<安全化 name>。"""
        base = Path(base_game_dir).expanduser()
        if self.game_dir:
            path = Path(self.game_dir).expanduser()
            return path if path.is_absolute() else base / path
        return base / "instances" / sanitize_name(self.name)

    def version_id(self) -> str:
        """该实例应启动的版本 id（versions/<id>/<id>.json）。

        注意：forge/neoforge 的 installer 实际生成的版本 id 可能与这里的
        约定不同（如带后缀），GUI 应允许用户手选已安装的版本 id 覆盖。
        loader_version 为空时返回 game_version，由安装流程补齐后再启动。
        """
        if not self.game_version:
            return ""
        if self.loader == "liteloader":
            return f"{self.game_version}-LiteLoader"
        if self.loader == "vanilla" or not self.loader_version:
            return self.game_version
        if self.loader == "fabric":
            return f"fabric-loader-{self.loader_version}-{self.game_version}"
        if self.loader == "quilt":
            return f"quilt-loader-{self.loader_version}-{self.game_version}"
        if self.loader == "forge":
            return f"{self.game_version}-forge-{self.loader_version}"
        if self.loader == "neoforge":
            return f"neoforge-{self.loader_version}"
        if self.loader == "optifine":
            return f"{self.game_version}-OptiFine_HD_U_{self.loader_version}"
        if self.loader == "liteloader":
            return f"{self.game_version}-LiteLoader"
        return self.game_version


def default_instances_path() -> Path:
    """与 config.json 同目录的 instances.json。"""
    return default_config_path().parent / "instances.json"


class InstanceStore:
    """实例列表持久化：JSON {"instances": [...], "active": "name"}。

    构造时若文件存在会自动 load；add/remove/set_active 后自动 save。
    """

    def __init__(self, path: Union[str, Path] | None = None):
        self.path = Path(path) if path else default_instances_path()
        self._instances: list[Instance] = []
        self._active: str = ""
        if self.path.is_file():
            self.load()

    # ------------------------------------------------------------ 持久化
    def load(self) -> "InstanceStore":
        """从磁盘重新读取；文件不存在或损坏时置为空列表。返回 self。"""
        self._instances = []
        self._active = ""
        if not self.path.is_file():
            return self
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return self
        if isinstance(data, dict):
            raw_list = data.get("instances") or []
            self._active = str(data.get("active") or "")
        elif isinstance(data, list):  # 容忍纯列表格式
            raw_list = data
        else:
            raw_list = []
        if not isinstance(raw_list, list):
            raw_list = []
        seen: set[str] = set()
        for raw in raw_list:
            if not isinstance(raw, dict):
                continue
            instance = Instance.from_dict(raw)
            if not instance.name or instance.name in seen:
                continue
            seen.add(instance.name)
            self._instances.append(instance)
        if self._active not in seen:
            self._active = self._instances[0].name if self._instances else ""
        return self

    def save(self) -> Path:
        """原子写入（先写 .tmp 再替换），返回文件路径。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "instances": [instance.to_dict() for instance in self._instances],
            "active": self._active,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(self.path)
        return self.path

    # ------------------------------------------------------------ 增删改查
    def list(self) -> list[Instance]:
        return list(self._instances)

    def __iter__(self) -> Iterator[Instance]:
        return iter(self.list())

    def __len__(self) -> int:
        return len(self._instances)

    def get(self, name: str) -> Instance | None:
        for instance in self._instances:
            if instance.name == name:
                return instance
        return None

    def add(self, instance: Instance, overwrite: bool = False) -> Instance:
        """新增实例；重名且未 overwrite 时抛 ValueError。
        overwrite=True 时原地替换（即“改”）。首个实例自动设为 active。"""
        if not instance.name:
            raise ValueError("实例名称不能为空")
        existing = self.get(instance.name)
        if existing is not None:
            if not overwrite:
                raise ValueError(f"实例已存在：{instance.name}")
            self._instances[self._instances.index(existing)] = instance
        else:
            self._instances.append(instance)
        if not self._active:
            self._active = instance.name
        self.save()
        return instance

    def update(self, instance: Instance) -> Instance:
        """更新已有实例（不存在则新增），等同 add(overwrite=True)。"""
        return self.add(instance, overwrite=True)

    def remove(self, name: str) -> bool:
        """删除实例，返回是否删到了；删掉 active 时自动切到第一个剩余实例。"""
        existing = self.get(name)
        if existing is None:
            return False
        self._instances.remove(existing)
        if self._active == name:
            self._active = self._instances[0].name if self._instances else ""
        self.save()
        return True

    def set_active(self, name: str) -> Instance:
        instance = self.get(name)
        if instance is None:
            raise ValueError(f"实例不存在：{name}")
        self._active = name
        self.save()
        return instance

    def active(self) -> Instance | None:
        """当前激活实例；无实例时返回 None。"""
        if self._active:
            found = self.get(self._active)
            if found is not None:
                return found
        return self._instances[0] if self._instances else None

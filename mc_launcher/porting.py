"""实例导入 / 导出（v0.11，对标 PCL2/HMCL 的实例迁移能力）。

导入识别（目录或 .zip）：
- PCL2：.minecraft/versions/<名>/ 结构 + PCL 配置（PCL/Setup.ini 等，
  容忍 key=value 与 key:value 两种写法），版本隔离内容在 versions/<名>/ 下。
- HMCL：hmcl.json（configurations / gameDir / selectedMinecraftVersion）
  与 versions/<名>/hmclversion.cfg。
- Prism / MultiMC：instance.cfg + mmc-pack.json 组件解析
  （net.minecraft / fabric-loader / quilt-loader / forge / neoforged 等 uid），
  游戏内容在实例内 .minecraft/（或 minecraft/）。
- 普通 .minecraft：versions/<名>/<名>.json + mods/config 等。

导入只复制内容目录（mods/config/resourcepacks/shaderpacks/saves 等）到
Aetheris隔离实例目录，不复制 versions/libraries/assets（共享基础目录，
缺失版本需在启动器里重新安装，导入结果会诚实提示）。

导出：
- .mrpack：本地文件走 overrides/ 方式（files 为空数组，不编造下载直链），
  另附 aetheris-export.json 记录每个文件的 sha1/sha512/大小与来源说明。
- 启动脚本 .bat/.sh：构造完整 java 命令，角色名/UUID/token 只写环境变量
  占位符，绝不写入真实 token；脚本不负责登录。
"""
from __future__ import annotations

import configparser
import hashlib
import json
import re
import shutil
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .instances import Instance, InstanceStore, sanitize_name

CONTENT_DIRS = ("mods", "config", "resourcepacks", "shaderpacks",
                "kubejs", "scripts", "defaultconfigs", "globalresources",
                "datapacks")
CONTENT_FILES = ("options.txt", "optionsof.txt", "optionsshaders.txt",
                 "servers.dat", "usercache.json")
_MC_VERSION_RE = re.compile(r"^\d+\.\d+(\.\d+)?([\-_].*)?$")
_LOADER_LIB_HINTS = (
    ("fabric", ("net.fabricmc:fabric-loader", "fabric-loader")),
    ("quilt", ("org.quiltmc:quilt-loader", "quilt-loader")),
    ("neoforge", ("net.neoforged:neoforge", "net.neoforged")),
    ("forge", ("net.minecraftforge:forge", "net.minecraftforge")),
    ("liteloader", ("com.mumfrey:liteloader", "liteloader")),
    ("optifine", ("optifine:optifine", "optifine")),
)
_MAIN_CLASS_HINTS = (
    ("fabric", "net.fabricmc"), ("quilt", "org.quiltmc"),
    ("forge", "cpw.mods"), ("neoforge", "net.neoforged"),
    ("liteloader", "liteloader"), ("optifine", "optifine"),
)
_MMC_UID_LOADERS = {
    "net.fabricmc.fabric-loader": "fabric",
    "org.quiltmc.quilt-loader": "quilt",
    "net.minecraftforge": "forge",
    "net.neoforged": "neoforge",
    "com.mumfrey.liteloader": "liteloader",
    "optifine.optifine": "optifine",
}
_MRPACK_DEP_KEYS = {"fabric": "fabric-loader", "quilt": "quilt-loader",
                    "forge": "forge", "neoforge": "neoforge"}


class PortingError(RuntimeError):
    pass


@dataclass
class ImportCandidate:
    source_kind: str            # pcl2/hmcl/prism/multimc/minecraft
    name: str
    game_version: str = ""
    loader: str = "vanilla"
    loader_version: str = ""
    version_id: str = ""        # 源 versions/<id>（如有）
    content_root: str = ""      # mods/config 等所在目录
    memory_mb: int = 2048
    java_path: str = ""
    jvm_args: str = ""
    notes: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        loader = self.loader + (f" {self.loader_version}"
                                if self.loader_version else "")
        return (f"[{self.source_kind}] {self.name}  Minecraft "
                f"{self.game_version or '?'}  {loader}  "
                f"{self.memory_mb} MB")


@dataclass
class ImportResult:
    instance: Instance
    candidate: ImportCandidate
    copied_files: int = 0
    skipped_files: int = 0
    warnings: list = field(default_factory=list)

    def summary(self) -> str:
        lines = [f"已导入实例：{self.instance.name}"
                 f"（{self.candidate.summary()}）",
                 f"复制文件 {self.copied_files} 个"
                 + (f"，跳过已存在 {self.skipped_files} 个"
                    if self.skipped_files else "")]
        lines += [f"提示：{w}" for w in self.warnings]
        return "\n".join(lines)


# ------------------------------------------------------------ 小工具
def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _parse_loose_ini(path: Path) -> dict:
    """容忍 key=value / key:value / [section] 的 ini 解析（PCL Setup.ini）。"""
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";", "[")):
            continue
        match = re.match(r"^([^=:\s][^=:]*?)\s*[=:]\s*(.*)$", line)
        if match:
            out[match.group(1).strip().lower()] = match.group(2).strip()
    return out


def _parse_memory(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        mb = int(value)
        return mb if 256 <= mb <= 65536 else None
    text = str(value).strip().upper()
    match = re.match(r"^(\d+(?:\.\d+)?)\s*([GMK]?B?)$", text)
    if not match:
        return None
    number, unit = float(match.group(1)), match.group(2)
    if unit.startswith("G"):
        mb = int(number * 1024)
    elif unit.startswith("K"):
        mb = int(number / 1024)
    else:
        mb = int(number)
    return mb if 256 <= mb <= 65536 else None


def _loader_from_version_json(data: dict) -> tuple[str, str]:
    libs = []
    for lib in data.get("libraries") or []:
        if isinstance(lib, dict) and lib.get("name"):
            libs.append(str(lib["name"]))
    for loader, hints in _LOADER_LIB_HINTS:
        for name in libs:
            if any(hint in name.lower() for hint in hints):
                parts = name.split(":")
                version = parts[2] if len(parts) >= 3 else ""
                # forge 坐标常为 1.21.4-54.0.1，去掉游戏版本前缀
                if loader in ("forge", "neoforge") and "-" in version:
                    tail = version.split("-", 1)[1]
                    if re.match(r"^\d", tail):
                        version = tail
                return loader, version
    main_class = str(data.get("mainClass") or "").lower()
    for loader, hint in _MAIN_CLASS_HINTS:
        if hint in main_class:
            return loader, ""
    return "vanilla", ""


def _game_version_from_json(data: dict, version_id: str) -> str:
    for key in ("inheritsFrom", "clientVersion", "minecraftVersion"):
        value = str(data.get(key) or "").strip()
        if value and _MC_VERSION_RE.match(value):
            return value
    if _MC_VERSION_RE.match(version_id or ""):
        return version_id
    match = re.search(r"(\d+\.\d+(?:\.\d+)?)", version_id or "")
    return match.group(1) if match else ""


def _apply_config_hints(candidate: ImportCandidate, hints: dict) -> None:
    """把 PCL/HMCL 配置里的版本/加载器/内存/Java 线索并入候选。"""
    for key, value in hints.items():
        low = str(key).lower()
        text = str(value).strip()
        if not text or text.lower() in ("true", "false", "none", "null"):
            continue
        if any(k in low for k in ("vanilla", "original", "minecraftversion",
                                  "gameversion", "selectedminecraft")):
            match = re.match(r"^(\d+\.\d+(?:\.\d+)?)", text)
            if match:
                candidate.game_version = match.group(1)
        for loader in ("fabric", "quilt", "neoforge", "forge",
                       "optifine", "liteloader"):
            if loader in low and re.match(r"^[\w.\-+]+$", text):
                candidate.loader = loader
                if re.search(r"\d", text):
                    candidate.loader_version = text
        if "memory" in low or low in ("maxmemalloc", "xmx"):
            memory = _parse_memory(text)
            if memory:
                candidate.memory_mb = memory
        if "java" in low and ("path" in low or "dir" in low
                              or low == "java"):
            candidate.java_path = text
        if "jvm" in low and "arg" in low:
            candidate.jvm_args = text


def _has_content(root: Path) -> bool:
    return any((root / name).exists()
               for name in CONTENT_DIRS + CONTENT_FILES + ("saves",))


# ------------------------------------------------------------ 识别
def _candidate_from_version_dir(version_dir: Path, kind: str,
                                base_root: Path) -> ImportCandidate:
    version_id = version_dir.name
    data = _read_json(version_dir / f"{version_id}.json")
    if not data:  # json 文件名与目录名不一致时取任意一个
        for json_path in sorted(version_dir.glob("*.json")):
            data = _read_json(json_path)
            if data.get("id") or data.get("mainClass"):
                break
    loader, loader_version = _loader_from_version_json(data)
    candidate = ImportCandidate(
        source_kind=kind, name=version_id, version_id=version_id,
        game_version=_game_version_from_json(data, version_id),
        loader=loader, loader_version=loader_version)
    # PCL 配置：versions/<名>/PCL/Setup.ini 等
    for ini in list(version_dir.glob("PCL/*.ini")) + \
            list(version_dir.glob("*.ini")):
        _apply_config_hints(candidate, _parse_loose_ini(ini))
        if kind == "minecraft":
            candidate.source_kind = "pcl2"
    # HMCL 配置：versions/<名>/hmclversion.cfg（JSON）
    hmcl_cfg = version_dir / "hmclversion.cfg"
    if hmcl_cfg.is_file():
        _apply_config_hints(candidate, _read_json(hmcl_cfg))
        if kind == "minecraft":
            candidate.source_kind = "hmcl"
    # 内容根：版本隔离时在 versions/<名>/，否则在 .minecraft 根
    if _has_content(version_dir):
        candidate.content_root = str(version_dir)
        candidate.notes.append("检测到版本隔离内容目录")
    else:
        candidate.content_root = str(base_root)
    return candidate


def _scan_minecraft_root(root: Path, kind: str) -> list[ImportCandidate]:
    versions_dir = root / "versions"
    candidates = []
    if versions_dir.is_dir():
        for version_dir in sorted(p for p in versions_dir.iterdir()
                                  if p.is_dir()):
            if list(version_dir.glob("*.json")):
                candidates.append(_candidate_from_version_dir(
                    version_dir, kind, root))
    if not candidates and _has_content(root):
        candidates.append(ImportCandidate(
            source_kind=kind, name=root.name or "imported",
            content_root=str(root),
            notes=["未找到 versions/，按内容目录导入（游戏版本未知）"]))
    return candidates


def _detect_prism(root: Path) -> list[ImportCandidate] | None:
    cfg_path = root / "instance.cfg"
    pack_path = root / "mmc-pack.json"
    if not cfg_path.is_file() and not pack_path.is_file():
        return None
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str.lower  # type: ignore[assignment]
    if cfg_path.is_file():
        try:
            parser.read_string("[instance]\n" + cfg_path.read_text(
                encoding="utf-8", errors="replace"))
        except configparser.Error:
            pass
    section = parser["instance"] if parser.has_section("instance") else {}
    get = (lambda k, d="": section.get(k, d)) if section else (lambda k, d="": d)
    kind = "prism" if (root / ".prism").exists() or \
        "prismlauncher" in str(root).lower() else "multimc"
    candidate = ImportCandidate(
        source_kind=kind, name=get("name") or root.name,
        java_path=get("javapath"), jvm_args=get("jvmargs"))
    memory = _parse_memory(get("maxmemalloc"))
    if memory:
        candidate.memory_mb = memory
    pack = _read_json(pack_path)
    for component in pack.get("components") or []:
        if not isinstance(component, dict):
            continue
        uid = str(component.get("uid") or "")
        version = str(component.get("version") or "")
        if uid == "net.minecraft":
            candidate.game_version = version
        elif uid in _MMC_UID_LOADERS:
            candidate.loader = _MMC_UID_LOADERS[uid]
            candidate.loader_version = version
    for sub in (".minecraft", "minecraft"):
        if (root / sub).is_dir():
            candidate.content_root = str(root / sub)
            break
    else:
        candidate.content_root = str(root)
        candidate.notes.append("未找到实例内 .minecraft 目录")
    return [candidate]


def _detect_hmcl(root: Path) -> list[ImportCandidate] | None:
    hmcl_json = root / "hmcl.json"
    if not hmcl_json.is_file():
        # hmcl.json 也可能在 .minecraft 的上一级，由调用方传根目录处理
        return None
    data = _read_json(hmcl_json)
    candidates: list[ImportCandidate] = []
    configurations = data.get("configurations")
    entries: list[tuple[str, dict]] = []
    if isinstance(configurations, dict):
        entries = [(str(k), v) for k, v in configurations.items()
                   if isinstance(v, dict)]
    if not entries:
        entries = [(root.name or "HMCL", data)]
    for name, conf in entries:
        game_dir_raw = str(conf.get("gameDir") or conf.get("game_dir")
                           or ".minecraft")
        game_dir = Path(game_dir_raw).expanduser()
        if not game_dir.is_absolute():
            game_dir = root / game_dir
        found = _scan_minecraft_root(game_dir, "hmcl") \
            if game_dir.is_dir() else []
        if not found:
            found = [ImportCandidate(
                source_kind="hmcl", name=name,
                content_root=str(game_dir),
                notes=["hmcl.json 指向的游戏目录不存在或为空"])]
        for candidate in found:
            _apply_config_hints(candidate, conf)
            if len(entries) > 1 or candidate.name == game_dir.name:
                candidate.name = name if len(found) == 1 else \
                    f"{name}-{candidate.name}"
            candidates.append(candidate)
    return candidates


def _detect_pcl(root: Path) -> list[ImportCandidate] | None:
    """PCL2 根目录：含 PCL 文件夹/Setup.ini，或 .minecraft + PCL 配置。"""
    pcl_markers = [root / "PCL", root / ".minecraft" / "PCL"]
    setup_inis = [p for p in (root / "Setup.ini",
                              root / "PCL" / "Setup.ini") if p.is_file()]
    if not any(p.exists() for p in pcl_markers) and not setup_inis:
        return None
    mc_root = root if (root / "versions").is_dir() else root / ".minecraft"
    candidates = _scan_minecraft_root(mc_root, "pcl2") \
        if mc_root.is_dir() else []
    hints: dict = {}
    for ini in setup_inis:
        hints.update(_parse_loose_ini(ini))
    for candidate in candidates:
        candidate.source_kind = "pcl2"
        if hints:
            _apply_config_hints(candidate, hints)
    return candidates or None


def detect_import_source(path: str | Path) -> list[ImportCandidate]:
    """识别导入来源，返回候选实例列表（可能多个版本）。zip 需先解压，
    这里只对目录识别；zip 请用 import_instance（自动安全解压）。"""
    root = Path(path).expanduser()
    if not root.is_dir():
        raise PortingError(f"导入来源不是目录：{path}"
                           "（.zip 请直接用 import 命令）")
    for detector in (_detect_prism, _detect_hmcl, _detect_pcl):
        found = detector(root)
        if found:
            return found
    # 直接指向 versions/<名> 目录
    if root.parent.name == "versions" and list(root.glob("*.json")):
        return [_candidate_from_version_dir(root, "minecraft",
                                            root.parent.parent)]
    # .minecraft 根，或包含 .minecraft 的父目录
    if (root / "versions").is_dir() or _has_content(root):
        found = _scan_minecraft_root(root, "minecraft")
        if found:
            return found
    nested = root / ".minecraft"
    if nested.is_dir():
        found = _scan_minecraft_root(nested, "minecraft")
        if found:
            return found
    raise PortingError(
        f"无法识别导入来源：{path}（未找到 PCL2/HMCL/Prism/MultiMC/"
        ".minecraft 结构）")


# ------------------------------------------------------------ 导入
def _safe_extract_zip(zip_path: Path, dest: Path) -> None:
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            name = member.filename.replace("\\", "/")
            if name.startswith("/") or ".." in Path(name).parts:
                raise PortingError(f"zip 内含不安全路径：{member.filename}")
            target = dest / name
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)


def import_instance(source: str | Path, base_game_dir: str | Path,
                    store: InstanceStore | None = None,
                    name: str | None = None, index: int = 0,
                    copy_content: bool = True, include_saves: bool = True,
                    overwrite: bool = False) -> ImportResult:
    """导入一个候选实例到 Aetheris（隔离实例 + 复制内容目录）。"""
    source_path = Path(source).expanduser()
    base = Path(base_game_dir).expanduser()
    temp_dir: tempfile.TemporaryDirectory | None = None
    try:
        if source_path.is_file() and source_path.suffix.lower() == ".zip":
            temp_dir = tempfile.TemporaryDirectory(prefix="aetheris-import-")
            _safe_extract_zip(source_path, Path(temp_dir.name))
            # zip 内单层包裹目录自动剥离
            entries = [p for p in Path(temp_dir.name).iterdir()]
            root = entries[0] if len(entries) == 1 and entries[0].is_dir() \
                else Path(temp_dir.name)
            candidates = detect_import_source(root)
        else:
            candidates = detect_import_source(source_path)
        if not (0 <= index < len(candidates)):
            raise PortingError(
                f"候选序号 {index} 超出范围（共 {len(candidates)} 个，"
                "先用 detect 查看）")
        candidate = candidates[index]
        store = store if store is not None else InstanceStore()
        instance_name = (name or candidate.name).strip() or "imported"
        if store.get(instance_name) and not overwrite:
            raise PortingError(
                f"实例已存在：{instance_name}（加 --overwrite 覆盖，"
                "或用 --name 改名）")
        instance = Instance(
            name=instance_name, game_version=candidate.game_version,
            loader=candidate.loader,
            loader_version=candidate.loader_version,
            memory_mb=candidate.memory_mb, java_path=candidate.java_path,
            jvm_args=candidate.jvm_args, isolated=True)
        warnings = list(candidate.notes)
        copied = skipped = 0
        if copy_content and candidate.content_root:
            content_root = Path(candidate.content_root)
            target_root = instance.effective_game_dir(base)
            target_root.mkdir(parents=True, exist_ok=True)
            dirs = list(CONTENT_DIRS) + (["saves"] if include_saves else [])
            for dirname in dirs:
                src_dir = content_root / dirname
                if not src_dir.is_dir():
                    continue
                for src in sorted(p for p in src_dir.rglob("*")
                                  if p.is_file() and not p.is_symlink()):
                    dest = target_root / dirname / src.relative_to(src_dir)
                    if dest.exists() and not overwrite:
                        skipped += 1
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
                    copied += 1
            for filename in CONTENT_FILES:
                src = content_root / filename
                if src.is_file():
                    dest = target_root / filename
                    if dest.exists() and not overwrite:
                        skipped += 1
                    else:
                        shutil.copy2(src, dest)
                        copied += 1
        elif not copy_content:
            warnings.append("未复制内容目录（--no-copy），实例为空壳")
        store.add(instance, overwrite=overwrite)
        version_id = instance.version_id()
        if version_id and not (base / "versions" / version_id).is_dir():
            warnings.append(
                f"版本 {version_id} 尚未在 Aetheris基础目录安装，"
                "启动前请先在启动器中安装对应版本/加载器"
                "（导入不复制 versions/libraries/assets）")
        if not candidate.game_version:
            warnings.append("未识别到游戏版本，请在实例中手动补齐")
        return ImportResult(instance=instance, candidate=candidate,
                            copied_files=copied, skipped_files=skipped,
                            warnings=warnings)
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()


# ------------------------------------------------------------ 导出 mrpack
def _hash_file(path: Path) -> tuple[str, str]:
    sha1, sha512 = hashlib.sha1(), hashlib.sha512()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1048576), b""):
            sha1.update(chunk)
            sha512.update(chunk)
    return sha1.hexdigest(), sha512.hexdigest()


def instance_content_root(instance: Instance,
                          base_game_dir: str | Path) -> Path:
    base = Path(base_game_dir).expanduser()
    if instance.isolated or instance.game_dir:
        return instance.effective_game_dir(base)
    return base


def export_mrpack(instance: Instance, base_game_dir: str | Path,
                  out_path: str | Path, version_id: str = "",
                  summary: str = "",
                  include_saves: bool = False) -> dict:
    """导出 .mrpack（overrides 方式）：本地文件全部进 overrides/，
    files 为空（不编造 Modrinth 下载直链），哈希清单写入
    aetheris-export.json 并在 summary 中诚实标注。"""
    if not instance.game_version:
        raise PortingError("实例未设置游戏版本，无法导出 mrpack"
                           "（dependencies.minecraft 必填）")
    root = instance_content_root(instance, base_game_dir)
    if not root.is_dir():
        raise PortingError(f"实例内容目录不存在：{root}")
    out = Path(out_path).expanduser()
    if out.suffix.lower() != ".mrpack":
        out = out.with_suffix(".mrpack")
    out.parent.mkdir(parents=True, exist_ok=True)
    dependencies = {"minecraft": instance.game_version}
    dep_key = _MRPACK_DEP_KEYS.get(instance.loader)
    if dep_key:
        dependencies[dep_key] = instance.loader_version or "*"
    pack_version = version_id or "1.0.0"
    note = ("由Aetheris 启动器导出：本地文件以 overrides 方式打包，"
            "files 为空（无 Modrinth 下载直链）；"
            "每个文件的 sha1/sha512 见 aetheris-export.json。")
    index = {
        "formatVersion": 1, "game": "minecraft",
        "versionId": pack_version, "name": instance.name,
        "summary": (summary + " " if summary else "") + note,
        "files": [], "dependencies": dependencies,
    }
    dirs = list(CONTENT_DIRS) + (["saves"] if include_saves else [])
    manifest_files = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("modrinth.index.json",
                    json.dumps(index, ensure_ascii=False, indent=2))
        for dirname in dirs:
            src_dir = root / dirname
            if not src_dir.is_dir():
                continue
            for src in sorted(p for p in src_dir.rglob("*")
                              if p.is_file() and not p.is_symlink()):
                rel = f"{dirname}/{src.relative_to(src_dir).as_posix()}"
                sha1, sha512 = _hash_file(src)
                manifest_files.append({
                    "path": rel, "sha1": sha1, "sha512": sha512,
                    "size": src.stat().st_size})
                zf.write(src, f"overrides/{rel}")
        for filename in CONTENT_FILES:
            src = root / filename
            if src.is_file() and filename != "usercache.json":
                sha1, sha512 = _hash_file(src)
                manifest_files.append({
                    "path": filename, "sha1": sha1, "sha512": sha512,
                    "size": src.stat().st_size})
                zf.write(src, f"overrides/{filename}")
        zf.writestr("aetheris-export.json", json.dumps({
            "exporter": "aetheris", "mode": "overrides",
            "note": note, "instance": instance.name,
            "game_version": instance.game_version,
            "loader": instance.loader,
            "loader_version": instance.loader_version,
            "include_saves": include_saves,
            "files": manifest_files,
        }, ensure_ascii=False, indent=2))
    return {"path": str(out), "files": len(manifest_files),
            "dependencies": dependencies, "version_id": pack_version,
            "note": note}


# ------------------------------------------------------------ 导出启动脚本
_SENTINELS = {"name": "__SPRUCE_PLAYER_NAME__",
              "uuid": "__SPRUCE_PLAYER_UUID__",
              "token": "__SPRUCE_ACCESS_TOKEN__"}


def _merged_version_json(base: Path, version_id: str) -> dict:
    from .installer import load_installed_version_json
    data = load_installed_version_json(base, version_id)
    if data is None:
        raise PortingError(
            f"版本 {version_id} 未安装（找不到 "
            f"versions/{version_id}/{version_id}.json），"
            "请先在启动器中安装后再导出脚本")
    parent_id = data.get("inheritsFrom")
    if parent_id:
        parent = load_installed_version_json(base, str(parent_id))
        if parent is not None:
            from .modloaders import merge_version_json
            data = merge_version_json(parent, data)
    return data


def build_script_command(instance: Instance, base_game_dir: str | Path,
                         java_path: str = "",
                         platform: str = "") -> list[str]:
    """构造完整 java 命令（角色名/UUID/token 为哨兵占位符）。"""
    from .auth import AuthProfile
    from .config import LauncherConfig
    from .launch import build_launch_command
    base = Path(base_game_dir).expanduser()
    version_id = instance.version_id()
    if not version_id:
        raise PortingError("实例未设置游戏版本，无法导出启动脚本")
    version_json = _merged_version_json(base, version_id)
    cfg = LauncherConfig(game_dir=str(base), memory_mb=instance.memory_mb,
                         jvm_args=instance.jvm_args,
                         selected_version=version_id)
    profile = AuthProfile(name=_SENTINELS["name"], uuid=_SENTINELS["uuid"],
                          access_token=_SENTINELS["token"],
                          user_type="msa")
    java = java_path or instance.java_path or "java"
    game_directory = instance_content_root(instance, base)
    os_name = {"bat": "windows", "sh": "linux"}.get(platform)
    kwargs = {"os_name": os_name, "arch": "x86_64"} if os_name else {}
    return build_launch_command(version_json, cfg, profile, java,
                                game_directory=game_directory, **kwargs)


_BAT_ENV = {"__SPRUCE_PLAYER_NAME__": "%MC_PLAYER_NAME%",
            "__SPRUCE_PLAYER_UUID__": "%MC_PLAYER_UUID%",
            "__SPRUCE_ACCESS_TOKEN__": "%MC_ACCESS_TOKEN%"}
_SH_ENV = {"__SPRUCE_PLAYER_NAME__": "$MC_PLAYER_NAME",
           "__SPRUCE_PLAYER_UUID__": "$MC_PLAYER_UUID",
           "__SPRUCE_ACCESS_TOKEN__": "$MC_ACCESS_TOKEN"}


def _quote_bat(arg: str) -> str:
    for sentinel, env in _BAT_ENV.items():
        if sentinel in arg:
            replaced = arg.replace(sentinel, "\x00")
            escaped = replaced.replace("%", "%%").replace('"', '""')
            return '"' + escaped.replace("\x00", env) + '"'
    escaped = arg.replace("%", "%%").replace('"', '""')
    if not escaped or re.search(r"[\s&|<>^();,=]", escaped):
        return f'"{escaped}"'
    return escaped


def _quote_sh(arg: str) -> str:
    import shlex
    for sentinel, env in _SH_ENV.items():
        if sentinel in arg:
            # 双引号内 $VAR 才会展开；转义其余 $ ` " \
            replaced = arg.replace(sentinel, "\x00")
            escaped = re.sub(r'([\$`"\\])', r"\\\1", replaced)
            return '"' + escaped.replace("\x00", env) + '"'
    return shlex.quote(arg)


def export_launch_script(instance: Instance, base_game_dir: str | Path,
                         out_path: str | Path, platform: str = "",
                         java_path: str = "") -> dict:
    """导出 .bat/.sh 启动脚本：完整 java 命令 + 环境变量占位符，
    不写真实 token、不负责登录（token 短时有效，须经正版登录获取）。"""
    out = Path(out_path).expanduser()
    plat = (platform or out.suffix.lstrip(".")).lower()
    if plat in ("bat", "cmd", "windows", "win"):
        plat, suffix = "bat", ".bat"
    elif plat in ("sh", "bash", "unix", "linux", "macos"):
        plat, suffix = "sh", ".sh"
    else:
        raise PortingError("平台需为 bat 或 sh（或输出文件以 .bat/.sh 结尾）")
    if out.suffix.lower() != suffix:
        out = out.with_suffix(suffix)
    command = build_script_command(instance, base_game_dir, java_path,
                                   platform=plat)
    game_dir = str(instance_content_root(
        instance, Path(base_game_dir).expanduser()))
    if plat == "bat":
        lines = [
            "@echo off",
            "rem 由Aetheris 启动器导出：完整启动命令，token 不包含在脚本内。",
            "rem 使用前请设置环境变量（经 Microsoft 正版登录获取，短时有效）：",
            "rem   set MC_PLAYER_NAME=你的角色名",
            "rem   set MC_PLAYER_UUID=你的UUID",
            "rem   set MC_ACCESS_TOKEN=正版登录的 access token",
            "rem 不要把填了真实 token 的脚本分享给任何人。",
            'if "%MC_ACCESS_TOKEN%"=="" (echo 未设置 MC_ACCESS_TOKEN，'
            "请先正版登录获取 token。& exit /b 1)",
            f'cd /d "{game_dir}"',
            " ".join(_quote_bat(a) for a in command),
            "pause",
        ]
        text = "\r\n".join(lines) + "\r\n"
    else:
        lines = [
            "#!/bin/sh",
            "# 由Aetheris 启动器导出：完整启动命令，token 不包含在脚本内。",
            "# 使用前请设置环境变量（经 Microsoft 正版登录获取，短时有效）：",
            "#   export MC_PLAYER_NAME=你的角色名",
            "#   export MC_PLAYER_UUID=你的UUID",
            "#   export MC_ACCESS_TOKEN=正版登录的 access token",
            "# 不要把填了真实 token 的脚本分享给任何人。",
            'if [ -z "$MC_ACCESS_TOKEN" ]; then echo '
            '"未设置 MC_ACCESS_TOKEN，请先正版登录获取 token。"; exit 1; fi',
            f"cd {__import__('shlex').quote(game_dir)} || exit 1",
            "exec " + " ".join(_quote_sh(a) for a in command),
        ]
        text = "\n".join(lines) + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="")
    if plat == "sh":
        try:
            out.chmod(0o755)
        except OSError:
            pass
    return {"path": str(out), "platform": plat,
            "command_args": len(command),
            "note": "脚本只含环境变量占位符，无真实 token；不负责登录。"}

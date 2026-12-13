"""Mod 依赖 / 冲突检查：解析 mods 下 jar 的描述文件并交叉核对。

支持 Fabric（fabric.mod.json）、Quilt（quilt.mod.json）、
Forge / NeoForge（META-INF/mods.toml、neoforge.mods.toml）。
报告缺失前置、版本不满足、重复 mod id、breaks/conflicts 命中
与无法解析的 jar。版本范围支持 >=、>、<=、<、=、!=、~、^、*、
x 通配、|| 或、空格/逗号与（AND），以及 Maven 区间 [a,b) 等。
纯本地解析，不联网、不运行 Mod 代码。
"""
from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Union

# 由运行环境提供、不是 mods 文件夹里的 jar 的特殊 id：
# 给了对应版本时才校验，否则跳过（不误报缺失）
_ENVIRONMENT_IDS = {
    "minecraft", "java", "fabricloader", "fabric-loader",
    "quilt_loader", "quilt-loader", "forge", "neoforge", "fml",
    "minecraftforge", "neoforged",
}


# ---------------------------------------------------------------- 版本比较

def _split_version(version: str) -> tuple[list[int], list[str]]:
    """拆版本为 (数字段, 预发布标识)。忽略 +build 后缀与前导 v。"""
    text = str(version or "").strip()
    if text[:1] in ("v", "V") and len(text) > 1 and text[1].isdigit():
        text = text[1:]
    text = text.split("+", 1)[0]
    core, _, prerelease = text.partition("-")
    numbers: list[int] = []
    for part in core.split("."):
        match = re.match(r"^(\d+)", part.strip())
        numbers.append(int(match.group(1)) if match else 0)
        # 形如 1.21.4rc1：数字后粘着的字母算预发布
        rest = part.strip()[match.end():] if match else part.strip()
        if rest:
            prerelease = rest + ("." + prerelease if prerelease else "")
    pre_parts = [p for p in re.split(r"[.\-]", prerelease) if p != ""]
    return numbers, pre_parts


def compare_versions(a: str, b: str) -> int:
    """semver 风格比较：返回 -1 / 0 / 1。正式版 > 同号预发布版。"""
    if str(a).strip() == str(b).strip():
        return 0
    nums_a, pre_a = _split_version(a)
    nums_b, pre_b = _split_version(b)
    length = max(len(nums_a), len(nums_b))
    nums_a += [0] * (length - len(nums_a))
    nums_b += [0] * (length - len(nums_b))
    if nums_a != nums_b:
        return -1 if nums_a < nums_b else 1
    if not pre_a and not pre_b:
        return 0
    if not pre_a:
        return 1
    if not pre_b:
        return -1
    for part_a, part_b in zip(pre_a, pre_b):
        if part_a == part_b:
            continue
        num_a, num_b = part_a.isdigit(), part_b.isdigit()
        if num_a and num_b:
            return -1 if int(part_a) < int(part_b) else 1
        if num_a != num_b:      # 数字标识 < 字母标识
            return -1 if num_a else 1
        return -1 if part_a < part_b else 1
    if len(pre_a) == len(pre_b):
        return 0
    return -1 if len(pre_a) < len(pre_b) else 1


def _wildcard_bounds(version: str) -> tuple[str, str] | None:
    """1.21.x -> (>=1.21.0, <1.22.0)；无通配返回 None。"""
    parts = str(version).strip().split(".")
    if not any(p.lower() in ("x", "*") for p in parts):
        return None
    fixed: list[int] = []
    for part in parts:
        if part.lower() in ("x", "*"):
            break
        match = re.match(r"^(\d+)", part)
        fixed.append(int(match.group(1)) if match else 0)
    if not fixed:
        return ("0", "")        # 纯 * / x：任意版本
    lower = ".".join(str(n) for n in fixed)
    upper_parts = fixed[:-1] + [fixed[-1] + 1]
    return lower, ".".join(str(n) for n in upper_parts)


def _satisfies_single(version: str, token: str) -> bool:
    token = token.strip().strip(",")
    if not token or token in ("*", "x", "X", "any"):
        return True
    # Maven 区间：[a,b] [a,b) (a,b] [a,) (,b] [a]
    if token[0] in "[(" and token[-1] in "])":
        inner = token[1:-1]
        if "," not in inner:
            return compare_versions(version, inner.strip()) == 0
        low, _, high = inner.partition(",")
        low, high = low.strip(), high.strip()
        if low:
            cmp_low = compare_versions(version, low)
            if cmp_low < 0 or (cmp_low == 0 and token[0] == "("):
                return False
        if high:
            cmp_high = compare_versions(version, high)
            if cmp_high > 0 or (cmp_high == 0 and token[-1] == ")"):
                return False
        return True
    match = re.match(r"^(>=|<=|!=|==|>|<|=|~|\^)?\s*(.+)$", token)
    if not match:
        return False
    op, target = match.group(1) or "=", match.group(2).strip()
    bounds = _wildcard_bounds(target)
    if bounds is not None:
        lower, upper = bounds
        if compare_versions(version, lower) < 0:
            return False
        return not upper or compare_versions(version, upper) < 0
    cmp_result = compare_versions(version, target)
    if op in ("=", "=="):
        return cmp_result == 0
    if op == "!=":
        return cmp_result != 0
    if op == ">=":
        return cmp_result >= 0
    if op == "<=":
        return cmp_result <= 0
    if op == ">":
        return cmp_result > 0
    if op == "<":
        return cmp_result < 0
    if op == "~":
        # ~1.2.3 -> >=1.2.3 <1.3.0；~1.2 -> <1.3.0；~1 -> <2.0.0
        nums, _ = _split_version(target)
        if len(nums) >= 2:
            upper = [nums[0], nums[1] + 1]
        else:
            upper = [nums[0] + 1] if nums else [1]
        return (cmp_result >= 0 and compare_versions(
            version, ".".join(str(n) for n in upper)) < 0)
    if op == "^":
        # ^1.2.3 -> <2.0.0；^0.2.3 -> <0.3.0；^0.0.3 -> <0.0.4
        nums, _ = _split_version(target)
        nums = (nums + [0, 0, 0])[:3]
        if nums[0] > 0:
            upper = [nums[0] + 1, 0, 0]
        elif nums[1] > 0:
            upper = [0, nums[1] + 1, 0]
        else:
            upper = [0, 0, nums[2] + 1]
        return (cmp_result >= 0 and compare_versions(
            version, ".".join(str(n) for n in upper)) < 0)
    return False


def _split_and(group: str) -> list[str]:
    """按空格/逗号拆 AND 条件，但不拆 Maven 区间内部的逗号。"""
    tokens: list[str] = []
    depth = 0
    current = ""
    for char in group:
        if char in "[(":
            depth += 1
        elif char in "])":
            depth = max(0, depth - 1)
        if depth == 0 and char in " \t,":
            if current.strip():
                tokens.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        tokens.append(current.strip())
    # 运算符与版本被空格分开时（如 ">= 1.2"）合并
    merged: list[str] = []
    for token in tokens:
        if merged and merged[-1] in (">=", "<=", "!=", "==", ">", "<",
                                     "=", "~", "^"):
            merged[-1] += token
        else:
            merged.append(token)
    return merged


def satisfies(version: str, range_text) -> bool:
    """版本是否满足范围表达式。

    range_text 可为字符串（|| 分隔或、空格/逗号分隔与），
    或字符串列表（Fabric 数组形式，任一满足即可）。
    """
    if range_text is None:
        return True
    if isinstance(range_text, (list, tuple)):
        if not range_text:
            return True
        return any(satisfies(version, item) for item in range_text)
    text = str(range_text).strip()
    if not text or text == "*":
        return True
    for group in text.split("||"):
        tokens = _split_and(group)
        if tokens and all(_satisfies_single(version, t) for t in tokens):
            return True
    return False


def _range_text(value) -> str:
    if isinstance(value, (list, tuple)):
        return " 或 ".join(str(v) for v in value)
    return str(value)


# ---------------------------------------------------------------- 数据结构

@dataclass
class ModInfo:
    id: str
    version: str
    path: Path
    name: str = ""
    loader: str = ""            # fabric / quilt / forge / neoforge
    depends: dict = field(default_factory=dict)
    optional_depends: dict = field(default_factory=dict)
    breaks: dict = field(default_factory=dict)
    conflicts: dict = field(default_factory=dict)
    provides: list = field(default_factory=list)  # [(id, version)]

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name or self.id,
                "version": self.version, "file": self.path.name,
                "loader": self.loader,
                "depends": {k: _range_text(v)
                            for k, v in self.depends.items()},
                "breaks": {k: _range_text(v)
                           for k, v in self.breaks.items()},
                "conflicts": {k: _range_text(v)
                              for k, v in self.conflicts.items()},
                "provides": [pid for pid, _ in self.provides]}


@dataclass
class ModIssue:
    kind: str       # missing / version / duplicate / breaks /
                    # conflicts / unparseable
    severity: str   # error / warning
    message: str
    mod_id: str = ""
    source: str = ""        # 提出要求的 Mod id
    required: str = ""
    found: str = ""

    def to_dict(self) -> dict:
        return {"kind": self.kind, "severity": self.severity,
                "message": self.message, "mod_id": self.mod_id,
                "source": self.source, "required": self.required,
                "found": self.found}


@dataclass
class ModCheckReport:
    mods: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    unparseable: list = field(default_factory=list)  # [{file, error}]
    disabled: list = field(default_factory=list)     # 被跳过的禁用 jar 名

    @property
    def errors(self) -> list:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {"ok": self.ok,
                "mods": [m.to_dict() for m in self.mods],
                "issues": [i.to_dict() for i in self.issues],
                "unparseable": list(self.unparseable),
                "disabled": list(self.disabled)}


# ---------------------------------------------------------------- 描述解析

def _as_dep_dict(value) -> dict:
    return dict(value) if isinstance(value, dict) else {}


def _parse_fabric(data: dict, path: Path) -> ModInfo | None:
    mod_id = str(data.get("id") or "").strip()
    if not mod_id:
        return None
    provides = []
    for entry in data.get("provides") or []:
        if isinstance(entry, str):
            provides.append((entry, str(data.get("version") or "")))
        elif isinstance(entry, dict) and entry.get("id"):
            provides.append((str(entry["id"]),
                             str(entry.get("version")
                                 or data.get("version") or "")))
    return ModInfo(
        id=mod_id, version=str(data.get("version") or ""), path=path,
        name=str(data.get("name") or mod_id), loader="fabric",
        depends=_as_dep_dict(data.get("depends")),
        breaks=_as_dep_dict(data.get("breaks")),
        conflicts=_as_dep_dict(data.get("conflicts")),
        provides=provides)


def _quilt_dep_list(value) -> dict:
    """Quilt depends/breaks 是 [{id, versions}] 列表，versions 可为
    字符串/列表/{any:[...]}/{all:[...]}，统一成 id -> 范围。"""
    result: dict = {}
    if isinstance(value, dict):
        return dict(value)
    for entry in value or []:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        versions = entry.get("versions", "*")
        if isinstance(versions, dict):
            if "any" in versions:
                versions = list(versions["any"])
            elif "all" in versions:
                versions = " ".join(str(v) for v in versions["all"])
            else:
                versions = "*"
        result[str(entry["id"])] = versions
    return result


def _parse_quilt(data: dict, path: Path) -> ModInfo | None:
    loader = data.get("quilt_loader") or {}
    mod_id = str(loader.get("id") or "").strip()
    if not mod_id:
        return None
    metadata = loader.get("metadata") or {}
    provides = []
    for entry in loader.get("provides") or []:
        if isinstance(entry, str):
            provides.append((entry, str(loader.get("version") or "")))
        elif isinstance(entry, dict) and entry.get("id"):
            provides.append((str(entry["id"]),
                             str(entry.get("version")
                                 or loader.get("version") or "")))
    return ModInfo(
        id=mod_id, version=str(loader.get("version") or ""), path=path,
        name=str(metadata.get("name") or mod_id), loader="quilt",
        depends=_quilt_dep_list(loader.get("depends")),
        breaks=_quilt_dep_list(loader.get("breaks")),
        conflicts=_quilt_dep_list(loader.get("conflicts")),
        provides=provides)


def _parse_toml_fallback(text: str) -> dict:
    """极简 TOML 子集解析（Python 3.10 无 tomllib 时用）。

    只支持 mods.toml 用到的：[表]、[[表数组]]、key = "字符串" /
    '字符串' / true/false / 数字 / 单行数组、# 注释。
    """
    root: dict = {}
    current = root
    for raw_line in text.splitlines():
        line = _strip_toml_comment(raw_line).strip()
        if not line:
            continue
        if line.startswith("[[") and line.endswith("]]"):
            keys = [k.strip().strip("\"'") for k in line[2:-2].split(".")]
            node = root
            for key in keys[:-1]:
                node = node.setdefault(key, {})
                if isinstance(node, list):
                    node = node[-1]
            bucket = node.setdefault(keys[-1], [])
            if not isinstance(bucket, list):
                raise ValueError(f"TOML 表冲突：{line}")
            bucket.append({})
            current = bucket[-1]
            continue
        if line.startswith("[") and line.endswith("]"):
            keys = [k.strip().strip("\"'") for k in line[1:-1].split(".")]
            node = root
            for key in keys:
                if isinstance(node, list):
                    node = node[-1]
                node = node.setdefault(key, {})
            current = node[-1] if isinstance(node, list) else node
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        current[key.strip().strip("\"'")] = _toml_value(value.strip())
    return root


def _strip_toml_comment(line: str) -> str:
    in_string = ""
    for index, char in enumerate(line):
        if in_string:
            if char == in_string:
                in_string = ""
        elif char in "\"'":
            in_string = char
        elif char == "#":
            return line[:index]
    return line


def _toml_value(text: str):
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [_toml_value(part.strip())
                for part in _split_toml_array(inner)]
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        body = text[1:-1]
        if text[0] == '"':
            try:
                return json.loads(text)
            except ValueError:
                return body
        return body
    if text in ("true", "false"):
        return text == "true"
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _split_toml_array(inner: str) -> list[str]:
    parts, current, in_string = [], "", ""
    for char in inner:
        if in_string:
            current += char
            if char == in_string:
                in_string = ""
        elif char in "\"'":
            in_string = char
            current += char
        elif char == ",":
            parts.append(current)
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current)
    return parts


def _load_toml(text: str) -> dict:
    try:
        import tomllib
    except ModuleNotFoundError:      # Python 3.10
        return _parse_toml_fallback(text)
    return tomllib.loads(text)


def _parse_forge_toml(data: dict, path: Path, loader: str) -> list[ModInfo]:
    mods: list[ModInfo] = []
    dependencies = data.get("dependencies") or {}
    for entry in data.get("mods") or []:
        if not isinstance(entry, dict):
            continue
        mod_id = str(entry.get("modId") or "").strip()
        if not mod_id:
            continue
        info = ModInfo(
            id=mod_id, version=str(entry.get("version") or ""), path=path,
            name=str(entry.get("displayName") or mod_id), loader=loader)
        for dep in dependencies.get(mod_id) or []:
            if not isinstance(dep, dict):
                continue
            dep_id = str(dep.get("modId") or "").strip()
            if not dep_id:
                continue
            version_range = str(dep.get("versionRange") or "*")
            dep_type = str(dep.get("type") or "").lower()
            mandatory = dep.get("mandatory")
            if dep_type == "incompatible":
                info.breaks[dep_id] = version_range
            elif dep_type == "discouraged":
                info.conflicts[dep_id] = version_range
            elif dep_type == "optional" or mandatory is False:
                info.optional_depends[dep_id] = version_range
            else:   # required / mandatory=true / 未注明（旧版默认必需）
                info.depends[dep_id] = version_range
        mods.append(info)
    return mods


def parse_mod_jar(path: Union[str, Path]) -> list[ModInfo]:
    """解析一个 jar 的 Mod 描述，返回 ModInfo 列表（Forge 可多 Mod）。

    不是 zip / 没有描述文件 / 描述损坏时抛 ValueError（中文说明）。
    同一 jar 内多加载器描述同 id 时只保留一份（Quilt>Fabric>NeoForge>Forge）。
    """
    path = Path(path)
    if not zipfile.is_zipfile(path):
        raise ValueError("不是有效的 jar（zip）文件")
    found: list[ModInfo] = []
    errors: list[str] = []
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        if "quilt.mod.json" in names:
            try:
                info = _parse_quilt(json.loads(
                    archive.read("quilt.mod.json").decode(
                        "utf-8", errors="replace")), path)
                if info:
                    found.append(info)
            except ValueError as exc:
                errors.append(f"quilt.mod.json 解析失败：{exc}")
        if "fabric.mod.json" in names:
            try:
                info = _parse_fabric(json.loads(
                    archive.read("fabric.mod.json").decode(
                        "utf-8", errors="replace")), path)
                if info:
                    found.append(info)
            except ValueError as exc:
                errors.append(f"fabric.mod.json 解析失败：{exc}")
        for member, loader in (("META-INF/neoforge.mods.toml", "neoforge"),
                               ("META-INF/mods.toml", "forge")):
            if member in names:
                try:
                    data = _load_toml(archive.read(member).decode(
                        "utf-8", errors="replace"))
                    found.extend(_parse_forge_toml(data, path, loader))
                except Exception as exc:  # tomllib 抛 TOMLDecodeError 等
                    errors.append(f"{member} 解析失败：{exc}")
    if not found:
        if errors:
            raise ValueError("；".join(errors))
        raise ValueError("jar 内没有找到 Mod 描述文件"
                         "（fabric.mod.json / quilt.mod.json / mods.toml）")
    deduped: list[ModInfo] = []
    seen: set[str] = set()
    for info in found:
        if info.id in seen:
            continue
        seen.add(info.id)
        deduped.append(info)
    return deduped


# ---------------------------------------------------------------- 检查

def check_mods(game_dir: Union[str, Path],
               minecraft_version: str | None = None,
               loader_version: str | None = None) -> ModCheckReport:
    """检查 <game_dir>/mods 下启用的 jar 的依赖与冲突。

    minecraft_version / loader_version 给了才校验对游戏本体与
    加载器本身的版本要求；不给则跳过这些特殊 id，不误报缺失。
    禁用的 jar（.disabled）跳过并记入 report.disabled。
    """
    mods_dir = Path(game_dir).expanduser() / "mods"
    report = ModCheckReport()
    if not mods_dir.is_dir():
        return report
    for path in sorted(mods_dir.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file():
            continue
        lower = path.name.lower()
        if lower.endswith(".jar.disabled"):
            report.disabled.append(path.name)
            continue
        if not lower.endswith(".jar"):
            continue
        try:
            report.mods.extend(parse_mod_jar(path))
        except ValueError as exc:
            report.unparseable.append({"file": path.name,
                                       "error": str(exc)})
            report.issues.append(ModIssue(
                kind="unparseable", severity="warning",
                message=f"无法解析 {path.name}：{exc}",
                mod_id=path.name))

    # id -> [(版本, 来源文件)]，含 provides 别名
    provided: dict[str, list[tuple[str, str]]] = {}
    for mod in report.mods:
        provided.setdefault(mod.id, []).append((mod.version, mod.path.name))
        for alias_id, alias_version in mod.provides:
            provided.setdefault(alias_id, []).append(
                (alias_version or mod.version, mod.path.name))

    environment: dict[str, str] = {}
    if minecraft_version:
        environment["minecraft"] = minecraft_version
    if loader_version:
        for env_id in ("fabricloader", "fabric-loader", "quilt_loader",
                       "quilt-loader", "forge", "neoforge", "fml"):
            environment[env_id] = loader_version

    # 重复 id（同一 id 来自不同文件）
    for mod_id, entries in sorted(provided.items()):
        files = sorted({name for _, name in entries})
        real = [m for m in report.mods if m.id == mod_id]
        if len(real) > 1 and len(files) > 1:
            report.issues.append(ModIssue(
                kind="duplicate", severity="error", mod_id=mod_id,
                message=f"重复的 Mod id「{mod_id}」出现在多个文件："
                        f"{'、'.join(files)}，游戏通常会因此拒绝启动",
                found="、".join(sorted({m.version for m in real}))))

    for mod in report.mods:
        _check_dependencies(mod, provided, environment, report)
        _check_incompatible(mod, mod.breaks, "breaks", "error",
                            "不兼容", provided, environment, report)
        _check_incompatible(mod, mod.conflicts, "conflicts", "warning",
                            "冲突", provided, environment, report)
    # 错误在前，同级按来源与 id 排序，输出稳定
    report.issues.sort(key=lambda i: (i.severity != "error",
                                      i.source, i.mod_id, i.kind))
    return report


def _lookup(dep_id: str, provided: dict,
            environment: dict) -> tuple[str, bool]:
    """查依赖的实际版本，返回 (版本, 是否环境提供)；找不到 ("", False)。"""
    if dep_id in provided:
        return provided[dep_id][0][0], False
    if dep_id in environment:
        return environment[dep_id], True
    return "", False


def _check_dependencies(mod: ModInfo, provided: dict, environment: dict,
                        report: ModCheckReport) -> None:
    for dep_id, required in sorted(mod.depends.items()):
        if dep_id == mod.id:
            continue
        found, _ = _lookup(dep_id, provided, environment)
        if not found:
            if dep_id in _ENVIRONMENT_IDS:
                continue    # 游戏/加载器本体，未给版本时不误报
            report.issues.append(ModIssue(
                kind="missing", severity="error", mod_id=dep_id,
                source=mod.id, required=_range_text(required),
                message=f"「{mod.name}」({mod.id}) 缺少前置 Mod：{dep_id}"
                        f"（要求 {_range_text(required)}），"
                        f"请把对应 Mod 放进 mods 文件夹"))
        elif not satisfies(found, required):
            report.issues.append(ModIssue(
                kind="version", severity="error", mod_id=dep_id,
                source=mod.id, required=_range_text(required), found=found,
                message=f"「{mod.name}」({mod.id}) 要求 {dep_id} "
                        f"{_range_text(required)}，但当前是 {found}，"
                        "请更新/更换该前置 Mod"))
    # 可选依赖：装了但版本不对也可能崩，报警告
    for dep_id, required in sorted(mod.optional_depends.items()):
        if dep_id == mod.id or dep_id in _ENVIRONMENT_IDS:
            continue
        found, _ = _lookup(dep_id, provided, environment)
        if found and not satisfies(found, required):
            report.issues.append(ModIssue(
                kind="version", severity="warning", mod_id=dep_id,
                source=mod.id, required=_range_text(required), found=found,
                message=f"「{mod.name}」({mod.id}) 的可选依赖 {dep_id} "
                        f"建议 {_range_text(required)}，当前是 {found}"))


def _check_incompatible(mod: ModInfo, table: dict, kind: str,
                        severity: str, word: str, provided: dict,
                        environment: dict,
                        report: ModCheckReport) -> None:
    for dep_id, required in sorted(table.items()):
        if dep_id == mod.id:
            continue
        found, _ = _lookup(dep_id, provided, environment)
        if found and satisfies(found, required):
            report.issues.append(ModIssue(
                kind=kind, severity=severity, mod_id=dep_id,
                source=mod.id, required=_range_text(required), found=found,
                message=f"「{mod.name}」({mod.id}) 与 {dep_id} {found} "
                        f"{word}（{kind} {_range_text(required)}），"
                        "请移除或更新其中一个"))


def format_report(report: ModCheckReport) -> str:
    """把检查报告格式化为中文文本（CLI / GUI 共用）。"""
    lines = [f"已解析 {len(report.mods)} 个 Mod"
             + (f"，跳过 {len(report.disabled)} 个禁用 jar"
                if report.disabled else "")
             + (f"，{len(report.unparseable)} 个 jar 无法解析"
                if report.unparseable else "") + "。"]
    if report.mods:
        lines.append("Mod 列表：" + "、".join(
            f"{m.id} {m.version}".strip() for m in report.mods))
    if not report.issues:
        lines.append("未发现依赖缺失或冲突。")
        return "\n".join(lines)
    for issue in report.issues:
        mark = "✗ 错误" if issue.severity == "error" else "⚠ 警告"
        lines.append(f"{mark}：{issue.message}")
    lines.append(f"共 {len(report.errors)} 个错误、"
                 f"{len(report.warnings)} 个警告。")
    return "\n".join(lines)

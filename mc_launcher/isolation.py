"""版本隔离：实例独立 mods/saves/config/resourcepacks/shaderpacks。

模型：versions/libraries/assets 仍共享在基础游戏目录（省磁盘）；
开启隔离后，启动时 --gameDir 指向实例目录，游戏的 mods/saves/
config/resourcepacks/shaderpacks/options.txt 等都落在实例目录里，
不同实例互不干扰。未开启隔离的实例与基础目录共享这些内容。
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

ISOLATED_DIRS = ("mods", "saves", "config", "resourcepacks", "shaderpacks")


@dataclass
class IsolationReport:
    instance_name: str
    isolated: bool
    root: Path                      # 实际 gameDir
    created: list[str] = field(default_factory=list)
    migrated: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues

    def summary(self) -> str:
        lines = [f"实例「{self.instance_name}」隔离"
                 f"{'已开启' if self.isolated else '未开启'}，"
                 f"gameDir：{self.root}"]
        if self.created:
            lines.append("新建目录：" + "、".join(self.created))
        if self.migrated:
            lines.append("已迁移：" + "、".join(self.migrated))
        if self.skipped:
            lines.append("跳过（目标已存在/源为空）：" + "、".join(self.skipped))
        for issue in self.issues:
            lines.append(f"⚠ {issue}")
        return "\n".join(lines)


def isolation_root(instance, base_game_dir: str | Path) -> Path:
    """该实例启动时应使用的 gameDir：隔离开启=实例目录，否则=基础目录。"""
    base = Path(base_game_dir).expanduser()
    if getattr(instance, "isolated", False):
        return instance.effective_game_dir(base)
    return base


def content_dirs(instance, base_game_dir: str | Path) -> dict[str, Path]:
    """隔离目录名 -> 实际路径（按实例选择的隔离子集）。"""
    root = isolation_root(instance, base_game_dir)
    chosen = getattr(instance, "isolated_dirs", None) or ISOLATED_DIRS
    return {name: root / name for name in ISOLATED_DIRS if name in chosen}


def ensure_isolation(instance, base_game_dir: str | Path,
                     migrate: str = "none") -> IsolationReport:
    """建好隔离目录；migrate: none/copy/move 把基础目录现有内容迁入。

    copy 保留源、move 移动源；目标已有同名内容时整目录跳过（不覆盖）。
    未开启隔离时只报告，不建目录、不迁移。
    """
    if migrate not in ("none", "copy", "move"):
        raise ValueError(f"未知迁移方式：{migrate}（none/copy/move）")
    base = Path(base_game_dir).expanduser()
    root = isolation_root(instance, base)
    report = IsolationReport(instance_name=instance.name,
                             isolated=bool(getattr(instance, "isolated", False)),
                             root=root)
    if not report.isolated:
        if migrate != "none":
            report.issues.append("实例未开启隔离，已忽略迁移请求；"
                                 "先开启隔离再迁移。")
        return report
    if root.resolve() == base.resolve():
        report.issues.append(
            "实例目录与基础游戏目录相同，隔离不起作用；"
            "请给实例设置独立目录。")
        return report
    for name, dest in content_dirs(instance, base).items():
        src = base / name
        if migrate != "none" and src.is_dir() and any(src.iterdir()):
            if dest.is_dir() and any(dest.iterdir()):
                report.skipped.append(name)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            if migrate == "copy":
                shutil.copytree(src, dest, dirs_exist_ok=True)
            else:
                if dest.exists():
                    dest.rmdir()  # 上面已确认空或不存在
                shutil.move(str(src), str(dest))
            report.migrated.append(name)
            continue
        if not dest.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            report.created.append(name)
    return report


def check_launch_consistency(instance, base_game_dir: str | Path,
                             command: list[str] | None = None,
                             config_game_dir: str | Path | None = None,
                             ) -> IsolationReport:
    """检查启动一致性：gameDir 与实例目录是否一致、隔离目录是否齐全。

    command 给了就从中解析 --gameDir 与期望值比对；config_game_dir
    给了就检查它指向基础目录（versions/libraries 所在处）而非误把
    实例目录当基础目录（会导致找不到版本文件）。
    """
    base = Path(base_game_dir).expanduser()
    root = isolation_root(instance, base)
    report = IsolationReport(instance_name=instance.name,
                             isolated=bool(getattr(instance, "isolated", False)),
                             root=root)
    if report.isolated:
        for name, path in content_dirs(instance, base).items():
            if not path.is_dir():
                report.issues.append(f"隔离目录缺失：{path}（{name}），"
                                     "启动前会自动创建。")
        if root.resolve() == base.resolve():
            report.issues.append("实例目录与基础游戏目录相同，隔离不起作用。")
    if config_game_dir is not None:
        cfg_dir = Path(config_game_dir).expanduser()
        if report.isolated and cfg_dir.resolve() == root.resolve() \
                and root.resolve() != base.resolve():
            report.issues.append(
                "配置 game_dir 指向实例目录，但 versions/libraries 在"
                f"基础目录 {base}，启动会找不到版本文件；"
                "应保持基础目录为配置 game_dir、实例目录只作 --gameDir。")
    if command:
        actual = None
        for i, part in enumerate(command):
            if part == "--gameDir" and i + 1 < len(command):
                actual = command[i + 1]
            elif part.startswith("--gameDir="):
                actual = part.split("=", 1)[1]
        if actual is None:
            report.issues.append("启动命令缺少 --gameDir，游戏会用工作目录"
                                 "存放 mods/saves，可能与实例不一致。")
        elif Path(actual).expanduser().resolve() != root.resolve():
            report.issues.append(
                f"启动命令 --gameDir={actual} 与期望 {root} 不一致，"
                "mods/saves 会落到别处。")
    return report

"""JVM 与性能 + 进程管理（v0.14）。

- JVM 参数预设：默认 / G1GC / ZGC / 低内存，按 Java 大版本适配
  （ZGC 需 Java 15+、分代 ZGC 需 21+、Java 8 用精简 G1 参数），
  不满足时给出中文提示并回退到可用参数，不让游戏因参数起不来。
- 内存自动推荐：按系统总内存/可用内存与 Mod 数量估算，
  跨平台读内存（Linux /proc/meminfo、macOS sysctl、Windows API）。
- 启动前检查：Java / 内存 / 磁盘 / 版本文件完整性 / 账户状态清单，
  只读检查不联网、不改文件。
- 游戏进程管理：启动后跟踪 PID/运行时间、强制结束接口、
  进程登记文件（供 CLI 跨进程查看/结束，绝不记录 token/完整命令）、
  游玩时长汇总（与首页统计联动）、崩溃后自动提示分析。
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import signal
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Union

# ------------------------------------------------------------ JVM 预设
PRESET_ALIASES = {
    "default": "default", "默认": "default", "none": "default",
    "g1gc": "g1gc", "g1": "g1gc",
    "zgc": "zgc", "z": "zgc",
    "low-memory": "low-memory", "low_memory": "low-memory",
    "lowmemory": "low-memory", "低内存": "low-memory",
}
PRESETS = {
    "default": {"label": "默认", "min_java": None,
                "description": "不加额外 GC 参数，用 JVM 自带默认"
                               "（Java 9+ 默认即 G1GC），最稳妥。"},
    "g1gc": {"label": "G1GC 优化", "min_java": 8,
             "description": "Aikar 风格 G1GC 调优参数，适合大内存/"
                            "多 Mod，停顿更平滑。"},
    "zgc": {"label": "ZGC 低延迟", "min_java": 15,
            "description": "ZGC 亚毫秒停顿，适合大内存与高配机器；"
                           "需 Java 15+（21+ 自动启用分代 ZGC）。"},
    "low-memory": {"label": "低内存", "min_java": 8,
                   "description": "SerialGC + 限制元空间/代码缓存，"
                                  "适合内存紧张的机器（多 Mod 可能卡顿）。"},
}

_G1_MODERN = [
    "-XX:+UseG1GC", "-XX:+ParallelRefProcEnabled",
    "-XX:MaxGCPauseMillis=200", "-XX:+UnlockExperimentalVMOptions",
    "-XX:+DisableExplicitGC", "-XX:+AlwaysPreTouch",
    "-XX:G1NewSizePercent=30", "-XX:G1MaxNewSizePercent=40",
    "-XX:G1HeapRegionSize=8M", "-XX:G1ReservePercent=20",
    "-XX:G1HeapWastePercent=5", "-XX:G1MixedGCCountTarget=4",
    "-XX:InitiatingHeapOccupancyPercent=15",
    "-XX:G1MixedGCLiveThresholdPercent=90",
    "-XX:G1RSetUpdatingPauseTimePercent=5", "-XX:SurvivorRatio=32",
    "-XX:+PerfDisableSharedMem", "-XX:MaxTenuringThreshold=1",
]
# Java 8 不认识 G1MixedGCCountTarget 等新参数，用精简集
_G1_JAVA8 = [
    "-XX:+UseG1GC", "-XX:+ParallelRefProcEnabled",
    "-XX:MaxGCPauseMillis=200", "-XX:+UnlockExperimentalVMOptions",
    "-XX:+DisableExplicitGC", "-XX:G1NewSizePercent=30",
    "-XX:G1MaxNewSizePercent=40", "-XX:G1HeapRegionSize=8M",
    "-XX:G1ReservePercent=20", "-XX:InitiatingHeapOccupancyPercent=15",
    "-XX:G1MixedGCLiveThresholdPercent=90", "-XX:SurvivorRatio=32",
    "-XX:MaxTenuringThreshold=1",
]
_LOW_MEMORY = [
    "-XX:+UseSerialGC", "-XX:MaxMetaspaceSize=384m",
    "-XX:ReservedCodeCacheSize=128m", "-XX:+UseStringDeduplication",
]


def normalize_preset(name: str | None) -> str:
    return PRESET_ALIASES.get(str(name or "default").strip().lower(),
                              "default")


def preset_args(preset: str | None, java_major: int | None = None,
                memory_mb: int | None = None) -> tuple[list[str], list[str]]:
    """返回 (JVM 参数列表, 中文提示列表)。Java 版本不满足时回退
    到可用参数并在提示里说明，绝不生成注定启动失败的参数组合。"""
    name = normalize_preset(preset)
    warnings: list[str] = []
    if name == "default":
        return [], warnings
    if name == "g1gc":
        if java_major is not None and java_major < 8:
            warnings.append(f"G1GC 需要 Java 8+，当前 Java {java_major}，"
                            "已回退默认参数。")
            return [], warnings
        if java_major == 8:
            warnings.append("Java 8 使用精简版 G1GC 参数"
                            "（新版调优项 Java 8 不支持）。")
            return list(_G1_JAVA8), warnings
        if memory_mb is not None and memory_mb < 2048:
            warnings.append("分配内存小于 2GB 时 G1GC 调优收益有限，"
                            "可考虑低内存预设或加大内存。")
        return list(_G1_MODERN), warnings
    if name == "zgc":
        if java_major is not None and java_major < 15:
            warnings.append(f"ZGC 需要 Java 15+，当前 Java {java_major}，"
                            "已回退 G1GC 参数。")
            args, _ = preset_args("g1gc", java_major, memory_mb)
            return args, warnings
        args = ["-XX:+UseZGC", "-XX:+DisableExplicitGC"]
        if java_major is not None and java_major >= 21:
            args.append("-XX:+ZGenerational")
        elif java_major is None:
            warnings.append("未检测到 Java 版本：ZGC 需 Java 15+，"
                            "若启动失败请改用 G1GC 或默认预设。")
        if memory_mb is not None and memory_mb < 4096:
            warnings.append("ZGC 建议分配 4GB 以上内存，当前分配偏小，"
                            "可能适得其反。")
        return args, warnings
    # low-memory：UseStringDeduplication 需 G1，SerialGC 下不生效，
    # Java 8 还需解锁实验参数；统一去掉该项避免误导
    args = [a for a in _LOW_MEMORY
            if a != "-XX:+UseStringDeduplication"]
    if memory_mb is not None and memory_mb > 6144:
        warnings.append("已分配大内存却选低内存预设，SerialGC 可能"
                        "成为瓶颈，建议改 G1GC/ZGC。")
    return args, warnings


def preset_summary(preset: str | None, java_major: int | None = None,
                   memory_mb: int | None = None) -> dict:
    name = normalize_preset(preset)
    args, warnings = preset_args(name, java_major, memory_mb)
    info = PRESETS[name]
    return {"preset": name, "label": info["label"],
            "description": info["description"],
            "min_java": info["min_java"], "args": args,
            "warnings": warnings}


# ------------------------------------------------------------ 系统内存
def parse_meminfo(text: str) -> dict:
    """解析 Linux /proc/meminfo → {total_mb, available_mb}。"""
    values = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            values[key.strip()] = int(parts[0]) // 1024  # kB -> MB
    return {"total_mb": values.get("MemTotal"),
            "available_mb": values.get("MemAvailable",
                                       values.get("MemFree"))}


def system_memory(runner=None) -> dict:
    """跨平台读系统内存 {total_mb, available_mb}，读不到为 None。
    runner 可注入（macOS sysctl 测试用）。"""
    system = platform.system()
    try:
        if system == "Linux":
            return parse_meminfo(
                Path("/proc/meminfo").read_text(encoding="utf-8"))
        if system == "Darwin":
            run = runner or (lambda cmd: subprocess.run(
                cmd, capture_output=True, text=True, timeout=5).stdout)
            total = int(str(run(["sysctl", "-n", "hw.memsize"])).strip())
            return {"total_mb": total // (1024 * 1024),
                    "available_mb": None}
        if system == "Windows":
            import ctypes

            class _Status(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual",
                             ctypes.c_ulonglong)]

            status = _Status()
            status.dwLength = ctypes.sizeof(_Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(  # type: ignore[attr-defined]
                    ctypes.byref(status)):
                return {"total_mb": status.ullTotalPhys // (1024 * 1024),
                        "available_mb":
                            status.ullAvailPhys // (1024 * 1024)}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {"total_mb": None, "available_mb": None}


def count_mods(game_dir: Union[str, Path]) -> int:
    mods = Path(game_dir).expanduser() / "mods"
    if not mods.is_dir():
        return 0
    return sum(1 for p in mods.iterdir()
               if p.is_file() and p.suffix.lower() in (".jar", ".zip"))


def recommend_memory(total_mb: int | None = None,
                     available_mb: int | None = None,
                     mod_count: int = 0) -> dict:
    """按系统内存 + Mod 数量推荐分配内存（MB，256 对齐）。
    返回 {recommended_mb, minimum_mb, maximum_mb, reason}。"""
    if mod_count <= 0:
        want, why = 2048, "原版/无 Mod"
    elif mod_count <= 10:
        want, why = 3072, f"{mod_count} 个 Mod"
    elif mod_count <= 50:
        want, why = 4096, f"{mod_count} 个 Mod"
    elif mod_count <= 100:
        want, why = 6144, f"{mod_count} 个 Mod"
    elif mod_count <= 200:
        want, why = 8192, f"{mod_count} 个 Mod"
    else:
        want, why = 12288, f"{mod_count} 个 Mod（大型整合包）"
    cap = None
    if total_mb:
        # 给系统与启动器留余量：最多占总内存一半（大内存机器放宽）
        if total_mb <= 4096:
            cap = 1536
        elif total_mb <= 8192:
            cap = 4096
        elif total_mb <= 16384:
            cap = 8192
        elif total_mb <= 32768:
            cap = 12288
        else:
            cap = 16384
    if available_mb:
        avail_cap = max(1024, int(available_mb * 0.7))
        cap = avail_cap if cap is None else min(cap, avail_cap)
    recommended = want if cap is None else min(want, cap)
    recommended = max(1024, (recommended // 256) * 256)
    reason = f"按 {why} 估算需要约 {want} MB"
    if cap is not None and recommended < want:
        reason += (f"，但受系统内存限制"
                   f"（总 {total_mb or '?'} MB"
                   + (f"，可用 {available_mb} MB" if available_mb else "")
                   + f"）建议 {recommended} MB")
    else:
        reason += f"，建议分配 {recommended} MB"
    return {"recommended_mb": recommended,
            "minimum_mb": 1024 if mod_count <= 50 else 4096,
            "maximum_mb": cap or 16384, "mod_count": mod_count,
            "total_mb": total_mb, "available_mb": available_mb,
            "reason": reason}


# ------------------------------------------------------------ 启动前检查
@dataclass
class CheckItem:
    name: str
    status: str          # ok / warn / error / skip
    detail: str = ""

    def summary(self) -> str:
        mark = {"ok": "✓", "warn": "⚠", "error": "✗",
                "skip": "–"}.get(self.status, "?")
        return f"[{mark}] {self.name}：{self.detail}"


@dataclass
class PrelaunchReport:
    version: str = ""
    items: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(i.status == "error" for i in self.items)

    @property
    def warnings(self) -> list:
        return [i for i in self.items if i.status in ("warn", "error")]

    def summary(self) -> str:
        head = f"启动前检查（{self.version or '未选版本'}）："
        head += "全部通过" if self.ok and not self.warnings else \
            ("有警告，可继续启动" if self.ok else "有错误，建议先处理")
        return "\n".join([head] + [i.summary() for i in self.items])

    def to_dict(self) -> dict:
        return {"version": self.version, "ok": self.ok,
                "items": [asdict(i) for i in self.items]}


def prelaunch_check(cfg, version_id: str = "", java_info=None,
                    account=None, account_detail: str = "",
                    include_assets: bool = False,
                    memory: dict | None = None,
                    disk_free_bytes: int | None = None,
                    mod_count: int | None = None) -> PrelaunchReport:
    """只读启动前检查清单。java_info/account/memory 等可注入便于测试；
    未注入时自动检测（账户只看档案是否存在，不联网验 token）。"""
    from .installer import check_version_files, load_installed_version_json
    from .java_detect import find_java, required_java_major

    report = PrelaunchReport(version=version_id or cfg.selected_version)
    game_dir = cfg.game_path
    version_json = None
    if report.version:
        version_json = load_installed_version_json(
            game_dir, report.version)

    # Java
    required = required_java_major(version_json) if version_json else None
    java = java_info if java_info is not None else find_java(
        cfg.java_path, required_major=required)
    if java is None:
        report.items.append(CheckItem(
            "Java", "error",
            "未检测到 Java，请安装"
            + (f" Java {required}+" if required else "对应版本 Java")
            + " 或用 java-download 自动下载"))
    elif required and (java.major or 0) < required:
        report.items.append(CheckItem(
            "Java", "error",
            f"该版本需要 Java {required}+，当前 {java.version}"
            f"（{java.path}）"))
    else:
        report.items.append(CheckItem(
            "Java", "ok",
            f"Java {java.version}（{java.path}）"
            + (f"，满足所需 {required}+" if required else "")))

    # JVM 预设适配
    preset = normalize_preset(getattr(cfg, "jvm_preset", "default"))
    if preset != "default":
        _, warns = preset_args(preset, java.major if java else None,
                               cfg.memory_mb)
        report.items.append(CheckItem(
            "JVM 预设", "warn" if warns else "ok",
            f"{PRESETS[preset]['label']}"
            + ("；" + "；".join(warns) if warns else "，与当前 Java 适配")))

    # 内存
    mem = memory if memory is not None else system_memory()
    mods = mod_count if mod_count is not None else count_mods(game_dir)
    rec = recommend_memory(mem.get("total_mb"), mem.get("available_mb"),
                           mods)
    if mem.get("total_mb") and cfg.memory_mb > mem["total_mb"] * 0.75:
        report.items.append(CheckItem(
            "内存", "warn",
            f"分配 {cfg.memory_mb} MB 占系统总内存 "
            f"{mem['total_mb']} MB 的大半，可能导致系统卡顿；"
            f"{rec['reason']}"))
    elif cfg.memory_mb < rec["minimum_mb"]:
        report.items.append(CheckItem(
            "内存", "warn",
            f"分配 {cfg.memory_mb} MB 偏小；{rec['reason']}"))
    else:
        report.items.append(CheckItem(
            "内存", "ok",
            f"分配 {cfg.memory_mb} MB；{rec['reason']}"))

    # 磁盘
    free = disk_free_bytes
    if free is None:
        try:
            probe = game_dir if game_dir.exists() else game_dir.parent
            free = shutil.disk_usage(probe).free
        except OSError:
            free = None
    if free is None:
        report.items.append(CheckItem("磁盘", "skip", "无法读取剩余空间"))
    elif free < 512 * 1024 * 1024:
        report.items.append(CheckItem(
            "磁盘", "error",
            f"剩余空间仅 {free / 1048576:.0f} MB，"
            "存档/日志可能写入失败"))
    elif free < 2 * 1024 * 1024 * 1024:
        report.items.append(CheckItem(
            "磁盘", "warn", f"剩余空间 {free / 1073741824:.1f} GB，偏紧"))
    else:
        report.items.append(CheckItem(
            "磁盘", "ok", f"剩余空间 {free / 1073741824:.1f} GB"))

    # 版本文件完整性
    if not report.version:
        report.items.append(CheckItem("版本文件", "skip", "未选择版本"))
    elif version_json is None:
        report.items.append(CheckItem(
            "版本文件", "error",
            f"版本 {report.version} 尚未安装（缺 version JSON），"
            "请先 install"))
    else:
        try:
            files = check_version_files(report.version, version_json,
                                        game_dir,
                                        include_assets=include_assets)
            if files.healthy:
                report.items.append(CheckItem(
                    "版本文件", "ok",
                    f"{len(files.entries)} 个文件完整"
                    + ("" if include_assets else "（未含 assets 明细）")))
            else:
                report.items.append(CheckItem(
                    "版本文件", "warn",
                    f"缺失 {len(files.missing)}、损坏 "
                    f"{len(files.corrupt)} 个文件，"
                    f"可用 repair {report.version} 修复"))
        except Exception as exc:  # 检查本身失败不阻断启动
            report.items.append(CheckItem(
                "版本文件", "skip", f"检查失败：{exc}"))

    # 账户状态（只看档案，不联网）
    if account_detail:
        report.items.append(CheckItem("账户", "ok", account_detail))
    elif account is not None:
        label = account.label() if hasattr(account, "label") \
            else str(account)
        report.items.append(CheckItem(
            "账户", "ok", f"当前账户 {label}（启动时登录验证）"))
    else:
        try:
            from .accounts import AccountStore
            active = AccountStore().active()
        except Exception:
            active = None
        if active is not None:
            report.items.append(CheckItem(
                "账户", "ok",
                f"当前账户 {active.label()}（启动时登录验证）"))
        else:
            report.items.append(CheckItem(
                "账户", "warn",
                "未添加账户档案，启动时需 Microsoft 正版登录"
                "（需配置 Client ID）"))
    return report


# ------------------------------------------------------------ 进程管理
def pid_alive(pid: int) -> bool:
    """跨平台判断 PID 是否存活（不发送信号给目标进程做事）。"""
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(  # type: ignore[attr-defined]
            0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)  # type: ignore[attr-defined]
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True   # 存在但无权发信号
    except OSError:
        return False
    return True


def kill_pid(pid: int, force: bool = False) -> bool:
    """结束指定 PID：force=False 发 SIGTERM（Windows TerminateProcess），
    force=True 发 SIGKILL。进程不存在返回 False。"""
    if not pid_alive(pid):
        return False
    try:
        if os.name == "nt":
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(  # type: ignore[attr-defined]
                0x0001, False, pid)  # PROCESS_TERMINATE
            if not handle:
                return False
            ok = bool(ctypes.windll.kernel32.TerminateProcess(  # type: ignore[attr-defined]
                handle, 1))
            ctypes.windll.kernel32.CloseHandle(handle)  # type: ignore[attr-defined]
            return ok
        os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
        return True
    except OSError:
        return False


@dataclass
class ProcessRecord:
    pid: int = 0
    version: str = ""
    instance: str = ""
    account: str = ""
    started_at: float = 0.0       # epoch 秒
    java_path: str = ""           # 只记 java 路径，绝不记完整命令/token

    @property
    def running(self) -> bool:
        return pid_alive(self.pid)

    @property
    def elapsed_seconds(self) -> float:
        return max(0.0, time.time() - self.started_at) \
            if self.started_at else 0.0

    def summary(self) -> str:
        state = "运行中" if self.running else "已退出"
        minutes = int(self.elapsed_seconds // 60)
        return (f"PID {self.pid}  {self.instance or self.version or '?'}"
                f"  {state}  已运行 {minutes} 分钟"
                + (f"  账户 {self.account}" if self.account else ""))

    def to_dict(self) -> dict:
        data = asdict(self)
        data["running"] = self.running
        data["elapsed_seconds"] = round(self.elapsed_seconds, 1)
        return data


class ProcessRegistry:
    """进程登记文件 processes.json：启动时登记、退出时注销，
    供 CLI `process list/kill` 跨进程查看与结束。残留的死 PID
    在读取时自动清理。"""

    def __init__(self, path: Union[str, Path] | None = None):
        if path:
            self.path = Path(path)
        else:
            from .experience import state_dir
            self.path = state_dir() / "processes.json"

    def _load(self) -> list[ProcessRecord]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        known = set(ProcessRecord.__dataclass_fields__)  # type: ignore
        return [ProcessRecord(**{k: v for k, v in item.items()
                                 if k in known})
                for item in raw if isinstance(item, dict)] \
            if isinstance(raw, list) else []

    def _save(self, records: list[ProcessRecord]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(
                [asdict(r) for r in records], ensure_ascii=False,
                indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass  # 登记失败不影响游戏运行

    def register(self, record: ProcessRecord) -> ProcessRecord:
        records = [r for r in self._load()
                   if r.pid != record.pid and r.running]
        records.append(record)
        self._save(records)
        return record

    def unregister(self, pid: int) -> None:
        self._save([r for r in self._load() if r.pid != pid])

    def records(self, prune: bool = True) -> list[ProcessRecord]:
        records = self._load()
        if prune:
            alive = [r for r in records if r.running]
            if len(alive) != len(records):
                self._save(alive)
            return alive
        return records

    def get(self, pid: int) -> ProcessRecord | None:
        for record in self.records(prune=False):
            if record.pid == pid:
                return record
        return None

    def kill(self, pid: int, force: bool = False,
             confirm: bool = False) -> dict:
        """结束已登记的游戏进程。只允许结束登记表里的 PID
        （防误杀无关进程），且必须 confirm=True。"""
        if not confirm:
            raise ValueError("结束游戏进程需要显式确认（CLI 加 --yes）")
        record = self.get(pid)
        if record is None:
            raise ValueError(
                f"PID {pid} 不在启动器登记表中，拒绝结束"
                "（只结束本启动器启动的游戏）")
        if not record.running:
            self.unregister(pid)
            return {"pid": pid, "killed": False,
                    "detail": "进程已退出，已清理登记"}
        killed = kill_pid(pid, force=force)
        if killed:
            self.unregister(pid)
        return {"pid": pid, "killed": killed,
                "detail": ("已强制结束" if force else "已发送结束信号")
                if killed else "结束失败（权限不足？）"}


class GameProcess:
    """本进程内跟踪的游戏子进程（GUI 强制结束按钮用）。"""

    def __init__(self, popen, version: str = "", instance: str = "",
                 account: str = "", registry: ProcessRegistry | None = None):
        self.popen = popen
        self.pid = popen.pid
        self.version, self.instance, self.account = \
            version, instance, account
        self.started_monotonic = time.monotonic()
        self.started_at = time.time()
        self.registry = registry
        if registry is not None:
            registry.register(ProcessRecord(
                pid=self.pid, version=version, instance=instance,
                account=account, started_at=self.started_at,
                java_path=str(popen.args[0]) if popen.args else ""))

    @property
    def running(self) -> bool:
        return self.popen.poll() is None

    @property
    def exit_code(self) -> int | None:
        return self.popen.poll()

    @property
    def elapsed_seconds(self) -> float:
        return max(0.0, time.monotonic() - self.started_monotonic)

    def summary(self) -> str:
        minutes = int(self.elapsed_seconds // 60)
        state = "运行中" if self.running else \
            f"已退出（退出码 {self.exit_code}）"
        return (f"PID {self.pid}  {self.instance or self.version or '?'}"
                f"  {state}  已运行 {minutes} 分钟")

    def terminate(self, force: bool = False,
                  timeout: float = 10.0) -> int | None:
        """结束游戏：先 terminate，超时未退再 kill（force=True 直接
        kill）。返回退出码；已退出则直接返回其退出码。"""
        if not self.running:
            self._unregister()
            return self.exit_code
        if force:
            self.popen.kill()
        else:
            self.popen.terminate()
            try:
                code = self.popen.wait(timeout=timeout)
                self._unregister()
                return code
            except subprocess.TimeoutExpired:
                self.popen.kill()
        code = self.popen.wait()
        self._unregister()
        return code

    def _unregister(self) -> None:
        if self.registry is not None:
            self.registry.unregister(self.pid)


# ------------------------------------------------------------ 时长/崩溃提示
def playtime_summary(history=None) -> dict:
    """游玩时长汇总：总时长/次数/平均单次 + 按版本/实例/账户拆分。
    数据来自启动历史（experience.LaunchHistory），与首页统计同源。"""
    if history is None:
        from .experience import LaunchHistory
        history = LaunchHistory()
    records = history.records()

    def bucket(key_of) -> list:
        grouped: dict[str, dict] = {}
        for record in records:
            key = key_of(record) or "（未记录）"
            entry = grouped.setdefault(
                key, {"name": key, "launches": 0, "seconds": 0.0,
                      "last_played": ""})
            entry["launches"] += 1
            entry["seconds"] += record.duration_seconds or 0
            if record.started_at > entry["last_played"]:
                entry["last_played"] = record.started_at
        out = sorted(grouped.values(), key=lambda e: -e["seconds"])
        for entry in out:
            entry["hours"] = round(entry["seconds"] / 3600, 2)
            entry["seconds"] = round(entry["seconds"], 1)
        return out

    total_seconds = sum(r.duration_seconds or 0 for r in records)
    return {
        "total_launches": len(records),
        "total_seconds": round(total_seconds, 1),
        "total_hours": round(total_seconds / 3600, 2),
        "average_minutes": round(total_seconds / len(records) / 60, 1)
        if records else 0,
        "by_version": bucket(lambda r: r.version),
        "by_instance": bucket(lambda r: r.instance),
        "by_account": bucket(lambda r: r.account),
        "last": records[0].summary() if records else "",
    }


def format_playtime(summary: dict) -> str:
    lines = [f"累计启动 {summary['total_launches']} 次，"
             f"游玩约 {summary['total_hours']} 小时"
             f"（平均单次 {summary['average_minutes']} 分钟）"]
    for title, key in (("按版本", "by_version"),
                       ("按实例", "by_instance"),
                       ("按账户", "by_account")):
        entries = [e for e in summary[key]
                    if e["name"] != "（未记录）"]
        if entries:
            lines.append(title + "：" + "；".join(
                f"{e['name']} {e['hours']} 小时/{e['launches']} 次"
                for e in entries[:10]))
    if summary["last"]:
        lines.append(f"最近一次：{summary['last']}")
    return "\n".join(lines)


def crash_hint(game_dir: Union[str, Path], exit_code: int | None,
               since_epoch: float | None = None) -> str | None:
    """游戏非正常退出后自动提示：若启动后产生了新的崩溃报告，
    返回一句话分析摘要（首要发现+建议）；无新报告返回 None。"""
    if exit_code in (None, 0):
        return None
    from . import crash
    latest = crash.latest_crash_file(Path(game_dir).expanduser())
    if latest is None:
        return (f"游戏异常退出（退出码 {exit_code}），未发现新的崩溃"
                "报告，可用 crash analyze 查看日志分析。")
    if since_epoch is not None and latest.modified < since_epoch - 5:
        return (f"游戏异常退出（退出码 {exit_code}），本次未生成新"
                "崩溃报告，可用 crash analyze 查看日志分析。")
    try:
        report = crash.analyze_file(latest.path)
    except Exception:
        return (f"游戏异常退出（退出码 {exit_code}），崩溃报告："
                f"{latest.path}（可用 crash analyze 分析）")
    if report.findings:
        top = report.findings[0]
        advice = top.suggestions[0] if top.suggestions else top.explanation
        return (f"游戏崩溃了（退出码 {exit_code}）：{top.title}。"
                f"{advice}（报告 {latest.path.name}，"
                "详情见崩溃分析页/crash analyze）")
    return (f"游戏异常退出（退出码 {exit_code}），崩溃报告："
            f"{latest.path}（可用 crash analyze 分析）")

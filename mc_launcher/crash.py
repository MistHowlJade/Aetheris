"""崩溃日志分析：解析 crash-reports / latest.log，给出中文原因与建议。

只做本地文本规则匹配，不上传日志；证据片段会先脱敏（token 等），
避免用户把分析结果贴到网上时泄露登录凭据。
"""
from __future__ import annotations

import gzip
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

MAX_READ_BYTES = 4 * 1024 * 1024  # 超大日志只读头+尾，避免卡死


class CrashError(RuntimeError):
    pass


@dataclass
class CrashFile:
    path: Path
    kind: str            # crash-report / latest-log / log / hs-err
    size: int
    modified: float

    def label(self) -> str:
        when = datetime.fromtimestamp(self.modified).strftime("%Y-%m-%d %H:%M")
        kinds = {"crash-report": "崩溃报告", "latest-log": "最新日志",
                 "log": "日志", "hs-err": "JVM 崩溃"}
        return (f"{self.path.name}（{kinds.get(self.kind, self.kind)}，"
                f"{when}，{self.size / 1024:.0f} KB）")


@dataclass
class Finding:
    code: str
    title: str
    severity: str        # 高 / 中 / 低
    explanation: str
    suggestions: tuple[str, ...] = ()
    evidence: str = ""


@dataclass
class CrashReport:
    path: str = ""
    kind: str = ""
    description: str = ""
    exception: str = ""
    game_version: str = ""
    java_version: str = ""
    operating_system: str = ""
    time_text: str = ""
    stack_top: list[str] = field(default_factory=list)
    suspected_mods: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    @property
    def looks_like_crash(self) -> bool:
        return bool(self.exception or self.findings)


# ---------- 脱敏 ----------
_REDACT_PATTERNS = [
    (re.compile(r"(--accessToken[=\s]+)\S+"), r"\1<已隐藏>"),
    (re.compile(r"(?i)\b(access[_-]?token|refresh[_-]?token|session[_-]?id|"
                r"password|client[_-]?secret)(\s*[:=]\s*)\S+"),
     r"\1\2<已隐藏>"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]+"), "Bearer <已隐藏>"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\."
                r"[A-Za-z0-9_\-]{5,}\b"), "<已隐藏的 JWT>"),
]


def redact_text(text: str) -> str:
    for pattern, repl in _REDACT_PATTERNS:
        text = pattern.sub(repl, text)
    return text


# ---------- 文件发现 ----------
def list_crash_files(game_dir: Path, limit: int = 50) -> list[CrashFile]:
    """按修改时间倒序列出 crash-reports、logs/latest.log、hs_err 日志。"""
    game_dir = Path(game_dir).expanduser()
    found: list[CrashFile] = []

    def add(path: Path, kind: str) -> None:
        try:
            stat = path.stat()
        except OSError:
            return
        if path.is_file():
            found.append(CrashFile(path, kind, stat.st_size, stat.st_mtime))

    crash_dir = game_dir / "crash-reports"
    if crash_dir.is_dir():
        for path in crash_dir.glob("crash-*.txt"):
            add(path, "crash-report")
    logs_dir = game_dir / "logs"
    if logs_dir.is_dir():
        add(logs_dir / "latest.log", "latest-log")
        for path in logs_dir.glob("*.log.gz"):
            add(path, "log")
    if game_dir.is_dir():
        for path in game_dir.glob("hs_err_pid*.log"):
            add(path, "hs-err")
    found.sort(key=lambda f: f.modified, reverse=True)
    return found[:max(1, limit)]


def latest_crash_file(game_dir: Path) -> CrashFile | None:
    """优先最新崩溃报告，其次 JVM 崩溃日志，最后 latest.log。"""
    files = list_crash_files(game_dir)
    for kind in ("crash-report", "hs-err", "latest-log"):
        for item in files:
            if item.kind == kind:
                return item
    return files[0] if files else None


def read_log_text(path: Path) -> str:
    path = Path(path)
    if not path.is_file():
        raise CrashError(f"找不到日志文件：{path}")
    try:
        if path.suffix == ".gz":
            with gzip.open(path, "rb") as fh:
                raw = fh.read(MAX_READ_BYTES)
        elif path.stat().st_size > MAX_READ_BYTES:
            with path.open("rb") as fh:
                head = fh.read(MAX_READ_BYTES // 4)
                fh.seek(-(MAX_READ_BYTES * 3 // 4), 2)
                tail = fh.read()
            raw = head + "\n...[中间省略]...\n".encode() + tail
        else:
            raw = path.read_bytes()
    except (OSError, EOFError) as exc:
        raise CrashError(f"读取日志失败：{path}（{exc}）") from exc
    return raw.decode("utf-8", errors="replace")


# ---------- 规则 ----------
# (code, 正则, 标题, 严重度, 解释, 建议)
_RULES: list[tuple[str, str, str, str, str, tuple[str, ...]]] = [
    ("oom-heap", r"OutOfMemoryError:\s*Java heap space|GC overhead limit exceeded",
     "内存不足（Java 堆溢出）", "高",
     "游戏分配的内存不够用了，常见于大型整合包、高清材质包或渲染距离过高。",
     ("在启动器里把分配内存调大（如整合包 6–8 GB），但不要超过物理内存的一半太多",
      "降低渲染距离、关闭高清材质包/光影后重试",
      "若内存已足够仍溢出，逐个禁用最近新增的 Mod 排查内存泄漏")),
    ("oom-native", r"OutOfMemoryError:.*(Direct buffer|Metaspace|unable to create new native thread|Native memory)",
     "内存不足（本地/元空间溢出）", "高",
     "JVM 本地内存或元空间不足，可能与 Mod 数量过多、光影或驱动有关。",
     ("关闭其他占内存的程序后重试",
      "减少 Mod 数量或光影设置；确认使用 64 位 Java")),
    ("java-too-old", r"UnsupportedClassVersionError|class file version \d+\.\d+",
     "Java 版本太旧", "高",
     "某个 Mod 或游戏本体是用更新的 Java 编译的，当前 Java 版本读不了。",
     ("按游戏版本换 Java：1.20.5+ 需 Java 21，1.18–1.20.4 需 Java 17，1.16 及更早用 Java 8",
      "在启动器里用「下载 Java」装对应版本，或检查 Mod 要求的 Java 版本")),
    ("java-mismatch", r"(requires|needs) Java (version )?\d+|Java \d+ or (higher|above|newer)|incompatible.*Java version",
     "Java 版本不匹配", "高",
     "游戏或加载器明确要求某个 Java 大版本，当前版本不符合。",
     ("按提示的版本号在启动器里下载/切换对应 Java 后重试",)),
    ("missing-class", r"NoClassDefFoundError|ClassNotFoundException",
     "缺少类（依赖缺失或文件损坏）", "高",
     "运行时找不到某个类，通常是缺了前置 Mod、Mod 版本与游戏/加载器不匹配，或 jar 损坏。",
     ("看证据行里缺失的类名属于哪个 Mod，补装其前置依赖",
      "确认所有 Mod 与当前游戏版本、加载器（Fabric/Forge/NeoForge）匹配",
      "删除并重新下载疑似损坏的 Mod jar")),
    ("mixin-fail", r"Mixin apply failed|MixinApplyError|Critical injection failure|mixin.*injection.*fail",
     "Mixin 注入失败（Mod 不兼容）", "高",
     "某个 Mod 用 Mixin 修改游戏代码失败，多为 Mod 与游戏版本不匹配，或两个 Mod 互相冲突。",
     ("更新或移除证据中提到的 Mod（注意其支持的游戏版本）",
      "二分法禁用 Mod 定位冲突的一方")),
    ("duplicate-mod", r"Duplicate (mods|mod)|duplicate.*mod (id|file)|Found a duplicate mod",
     "重复的 Mod", "中",
     "mods 文件夹里有同一个 Mod 的两个版本/副本，加载器无法决定用哪个。",
     ("在 mods 文件夹里只保留一个版本，删掉旧版 jar",)),
    ("missing-dependency",
     r"(Mod|mod) ['\"][^'\"]+['\"] (requires|needs)|missing (required )?dependencies|Missing or unsupported mandatory dependencies|requires version .* of",
     "Mod 缺少前置依赖", "高",
     "某个 Mod 需要的前置 Mod 没有安装，或前置版本太旧。",
     ("按提示安装/更新前置 Mod（如 Fabric API、Architectury 等）",
      "注意前置也要与游戏版本和加载器匹配")),
    ("mod-loading-failed", r"Mod loading has failed|Failed to load mod|Loading errors encountered",
     "Mod 加载失败", "高",
     "加载器在加载 Mod 阶段出错，具体 Mod 见证据与「疑似相关 Mod」。",
     ("先看本报告其他条目（依赖/版本/Mixin）",
      "逐个或二分禁用最近新增/更新的 Mod")),
    ("opengl", r"GLFW error|Pixel format not accelerated|OpenGL.*(error|not supported)|Could not create context|Failed to create.*window",
     "显卡/驱动/OpenGL 问题", "高",
     "创建游戏窗口或 OpenGL 上下文失败，多为显卡驱动过旧、远程桌面或虚拟机环境。",
     ("更新显卡驱动（NVIDIA/AMD/Intel 官网）后重启再试",
      "笔记本确认游戏用的是独立显卡而非核显（或反之排查驱动）",
      "关闭光影；远程桌面/虚拟机里通常无法正常跑 OpenGL")),
    ("native-crash", r"EXCEPTION_ACCESS_VIOLATION|SIGSEGV|SIGBUS|A fatal error has been detected by the Java Runtime Environment",
     "JVM 本地崩溃（hs_err）", "高",
     "JVM 本身在本地代码层崩溃，常见原因是显卡驱动、光影或本地库冲突。",
     ("更新显卡驱动；暂时关闭光影与高清材质",
      "看 hs_err 日志里「Problematic frame」指向的 dll/so，多为驱动文件",
      "换一个 Java 版本（如 Temurin 21）重试")),
    ("auth", r"Invalid session|Failed to verify username|Authentication.*(failed|error)|HTTP 401|Invalid token|session.*expired",
     "登录会话失效", "中",
     "正版会话已过期或验证失败，游戏无法确认账号身份。",
     ("在启动器里重新登录 Microsoft 账号后启动",
      "确认系统时间准确（时间偏差会导致验证失败）")),
    ("network", r"UnknownHostException|ConnectException|Connection refused|timed out|SocketTimeoutException|Failed to resolve",
     "网络连接问题", "中",
     "连接服务器或下载资源时网络不通（DNS、超时或被拒绝）。",
     ("检查网络/代理/VPN 设置，换 DNS（如 223.5.5.5）重试",
      "确认服务器地址与端口正确、服务器在线（可用启动器的服务器延迟检测）")),
    ("disk-full", r"No space left on device|磁盘空间不足|There is not enough space on the disk",
     "磁盘空间不足", "高",
     "游戏目录所在磁盘满了，写不进存档/日志/资源文件。",
     ("清理磁盘空间后重试；存档与备份可先移到其他盘",)),
    ("permission", r"AccessDeniedException|Permission denied|拒绝访问|Access is denied",
     "文件权限问题", "中",
     "游戏无权读写某些文件，常见于游戏目录在受保护位置或文件被占用/只读。",
     ("把游戏目录换到用户目录下（如默认 .minecraft）",
      "关闭占用文件的程序（杀毒软件、同步盘），检查文件只读属性")),
    ("corrupt-jar", r"ZipException|invalid (jar|zip)|Invalid or corrupt jarfile|error in opening zip file",
     "文件损坏（jar/zip）", "中",
     "某个 jar/zip 文件损坏或下载不完整，JVM 打不开。",
     ("删除证据中提到的文件并重新下载；版本文件可用启动器「下载/修复版本」修复",)),
    ("watchdog", r"single server tick took|Watchdog|ServerHangWatchdog|tick.*took \d+ seconds",
     "服务器/世界卡死（Watchdog）", "中",
     "一个 tick 执行太久被看门狗判定卡死，多为实体/红石/区块加载过重或某 Mod 死循环。",
     ("降低模拟距离、清理高密度实体与红石机器",
      "若是单人世界，禁用最近新增的 Mod 后重试")),
    ("stack-overflow", r"StackOverflowError",
     "栈溢出（递归过深）", "中",
     "代码递归调用过深，常见于 Mod 逻辑或数据包函数互相调用。",
     ("禁用最近新增的 Mod/数据包排查",
      "可在 JVM 参数里加 -Xss4M 临时缓解，但治标不治本")),
    ("world-corrupt", r"Failed to load chunk|Corrupt(ed)? (chunk|region|level)|level\.dat.*(error|corrupt)|Exception reading.*region",
     "存档/区块损坏", "高",
     "世界存档的区块或 level.dat 读取失败，存档可能已损坏。",
     ("先用启动器的存档备份功能备份当前世界，再尝试恢复旧备份",
      "不要在损坏存档上继续游玩覆盖备份")),
    ("rendering", r"Rendering (entity|block entity|screen|overlay)|Tesselating block|BufferBuilder.*error",
     "渲染阶段崩溃", "中",
     "渲染实体/方块/界面时崩溃，常与光影、材质包或某个 Mod 的渲染代码有关。",
     ("先关闭光影与材质包重试，再逐个禁用相关 Mod",)),
    ("lwjgl-native", r"Failed to load.*(lwjgl|native)|UnsatisfiedLinkError|no lwjgl in java\.library\.path",
     "本地库（LWJGL/natives）加载失败", "高",
     "游戏的本地库缺失或与系统架构不匹配（如 ARM 设备用了 x86 库）。",
     ("用启动器「下载/修复版本」重新下载 natives",
      "确认 Java 与系统架构一致（64 位/ARM64）")),
    ("concurrent", r"ConcurrentModificationException",
     "并发修改异常", "低",
     "多线程同时修改同一数据，多为某个 Mod 的 bug。",
     ("更新相关 Mod；记录触发场景（在做什么时崩）便于反馈作者",)),
    ("null-pointer", r"NullPointerException",
     "空指针异常", "低",
     "代码访问了不存在的对象，是最常见的 Mod/游戏 bug 之一，需结合堆栈定位。",
     ("看堆栈顶部的类名属于哪个 Mod，更新或暂时禁用它",)),
]

_CLASS_FILE_JAVA = {52: 8, 55: 11, 61: 17, 65: 21, 66: 22, 67: 23, 68: 24}

# 堆栈里这些包是游戏/加载器本体，不算「疑似 Mod」
_CORE_PACKAGES = (
    "java.", "javax.", "jdk.", "sun.", "com.sun.",
    "net.minecraft.", "com.mojang.", "org.lwjgl.", "org.joml.",
    "net.fabricmc.", "cpw.mods.", "net.minecraftforge.",
    "net.neoforged.", "org.spongepowered.", "org.quiltmc.",
    "io.netty.", "com.google.", "org.apache.", "org.slf4j.",
    "org.objectweb.", "com.ibm.", "oshi.", "io.github.llamalad7.",
)


def _evidence_for(pattern: re.Pattern, lines: list[str]) -> str:
    for line in lines:
        if pattern.search(line):
            text = redact_text(line.strip())
            return text[:300]
    return ""


def _parse_headers(text: str, report: CrashReport) -> None:
    patterns = {
        "description": r"^Description:\s*(.+)$",
        "time_text": r"^Time:\s*(.+)$",
        "game_version": r"^\s*Minecraft Version:\s*(.+)$",
        "java_version": r"^\s*Java Version:\s*(.+)$",
        "operating_system": r"^\s*Operating System:\s*(.+)$",
    }
    for attr, pat in patterns.items():
        match = re.search(pat, text, re.MULTILINE)
        if match:
            setattr(report, attr, match.group(1).strip()[:200])
    if not report.game_version:
        match = re.search(r"Minecraft (?:Java Edition )?(\d+\.\d+(?:\.\d+)?)",
                          text)
        if match:
            report.game_version = match.group(1)


def _parse_exception_and_stack(lines: list[str], report: CrashReport) -> None:
    exc_re = re.compile(r"^([\w.$]+(?:Exception|Error|Throwable))(?::\s*(.*))?$")
    frame_re = re.compile(r"^\s*at\s+([\w.$]+)\.([\w$<>]+)\(([^)]*)\)")
    for i, line in enumerate(lines):
        stripped = line.strip()
        # latest.log 里异常常带日志前缀，取行尾的异常类名
        match = exc_re.match(stripped)
        if not match:
            tail = re.search(r"([\w.$]+(?:Exception|Error))(?::\s*(.+))?$",
                             stripped)
            if tail and ("." in tail.group(1) or i + 1 < len(lines)
                         and frame_re.match(lines[i + 1])):
                match = tail
        if match and not report.exception:
            detail = (match.group(2) or "").strip()
            report.exception = redact_text(
                f"{match.group(1)}: {detail}" if detail else match.group(1)
            )[:300]
            frames = []
            for follow in lines[i + 1:i + 40]:
                frame = frame_re.match(follow)
                if frame:
                    frames.append(follow.strip())
                    if len(frames) >= 8:
                        break
                elif frames and follow.strip() and not follow.startswith("\t"):
                    break
            report.stack_top = [redact_text(f)[:200] for f in frames]
            break


def _suspected_mods(text: str, report: CrashReport) -> list[str]:
    mods: list[str] = []

    def add(name: str) -> None:
        name = name.strip().strip("'\"")
        if name and name.lower() not in {m.lower() for m in mods}:
            mods.append(name[:80])

    for match in re.finditer(r"Mod File:\s*(\S+\.jar)", text):
        add(Path(match.group(1)).name)
    for match in re.finditer(r"(?:Failure message|Mod)[:\s]+['\"]([\w\- ]+)['\"]",
                             text):
        add(match.group(1))
    for frame in report.stack_top:
        match = re.match(r"at\s+([\w.$]+)\.[\w$<>]+\(", frame)
        if not match:
            continue
        cls = match.group(1)
        if cls.startswith(_CORE_PACKAGES):
            continue
        parts = cls.split(".")
        add(".".join(parts[:2]) if len(parts) > 2 else cls)
    return mods[:6]


def analyze_text(text: str, path: str = "", kind: str = "") -> CrashReport:
    report = CrashReport(path=path, kind=kind)
    lines = text.splitlines()
    _parse_headers(text, report)
    _parse_exception_and_stack(lines, report)
    for code, pattern, title, severity, explanation, suggestions in _RULES:
        compiled = re.compile(pattern, re.IGNORECASE)
        evidence = _evidence_for(compiled, lines)
        if not evidence:
            continue
        extra = ""
        if code == "java-too-old":
            match = re.search(r"class file version (\d+)", text)
            if match:
                major = _CLASS_FILE_JAVA.get(int(match.group(1)))
                if major:
                    extra = f"（该文件需要 Java {major}）"
        report.findings.append(Finding(
            code=code, title=title + extra, severity=severity,
            explanation=explanation, suggestions=suggestions,
            evidence=evidence))
    order = {"高": 0, "中": 1, "低": 2}
    report.findings.sort(key=lambda f: order.get(f.severity, 3))
    report.suspected_mods = _suspected_mods(text, report)
    return report


def analyze_file(path: Path) -> CrashReport:
    path = Path(path)
    kind = ("crash-report" if "crash-reports" in path.parts else
            "hs-err" if path.name.startswith("hs_err") else
            "latest-log" if path.name == "latest.log" else "log")
    return analyze_text(read_log_text(path), path=str(path), kind=kind)


def analyze_latest(game_dir: Path) -> CrashReport:
    item = latest_crash_file(game_dir)
    if item is None:
        raise CrashError(
            f"在 {game_dir} 下没找到 crash-reports 或 logs/latest.log，"
            "请确认游戏目录正确，或先启动一次游戏产生日志。")
    return analyze_file(item.path)


def format_report(report: CrashReport) -> str:
    out: list[str] = []
    out.append("崩溃日志分析")
    if report.path:
        out.append(f"文件：{report.path}")
    meta = []
    if report.time_text:
        meta.append(f"时间 {report.time_text}")
    if report.game_version:
        meta.append(f"游戏版本 {report.game_version}")
    if report.java_version:
        meta.append(f"Java {report.java_version}")
    if report.operating_system:
        meta.append(report.operating_system)
    if meta:
        out.append("；".join(meta))
    if report.description:
        out.append(f"崩溃描述：{report.description}")
    if report.exception:
        out.append(f"异常：{report.exception}")
    if report.stack_top:
        out.append("堆栈顶部：")
        out.extend(f"  {frame}" for frame in report.stack_top[:5])
    if report.suspected_mods:
        out.append("疑似相关 Mod/包：" + "、".join(report.suspected_mods))
    out.append("")
    if not report.findings:
        out.append("没有匹配到已知崩溃原因。建议：把日志文件发给 Mod 作者或"
                   "社区求助时附上游戏版本、加载器与 Mod 列表；"
                   "也可以先禁用最近新增的 Mod 再试。")
        return "\n".join(out)
    out.append(f"可能原因（{len(report.findings)} 条，按严重度排序）：")
    for i, finding in enumerate(report.findings, 1):
        out.append(f"{i}. [{finding.severity}] {finding.title}")
        out.append(f"   {finding.explanation}")
        if finding.evidence:
            out.append(f"   证据：{finding.evidence}")
        for suggestion in finding.suggestions:
            out.append(f"   - {suggestion}")
    out.append("")
    out.append("说明：以上为本地规则匹配的推测，不保证是唯一原因；"
               "证据行已自动隐藏 token 等敏感信息。")
    return "\n".join(out)

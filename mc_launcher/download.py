"""下载引擎：哈希校验 / 断点续传 / 多线程并发 / 镜像源（标准库 urllib）。

v0.8 起：
- 下载源切换：官方（official）/ BMCLAPI 镜像（bmclapi）。BMCLAPI 重写
  覆盖 piston-meta/piston-data/launchermeta/launcher（Mojang 元数据与
  client jar）、resources.download（assets）、libraries.minecraft.net、
  Fabric meta/maven、Forge maven、NeoForge maven、Quilt meta/maven。
  未覆盖（诚实标注）：Microsoft/Xbox/Minecraft 登录域名、Modrinth、
  CurseForge、Adoptium、files.minecraftforge.net 的 promotions JSON
  （非 /maven 路径）——这些始终走官方地址。
- 断点续传：下载写 ``<dest>.part``，中断保留 .part；再次下载时若 .part
  非空则发 ``Range: bytes=N-``，服务器回 206 则追加、回 200 则从头下。
  哈希校验失败会删掉 .part（内容已不可信，不能续）。
- 多线程引擎 DownloadEngine：任务队列、并发 worker、聚合进度/速度/ETA、
  pause()/resume()/cancel() 接口。单文件 download_file 旧签名保持兼容。
"""
from __future__ import annotations

import hashlib
import queue
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

# progress(done_bytes, total_bytes_or_None, message)
ProgressCallback = Callable[[int, "int | None", str], None]

USER_AGENT = "spruce-launcher/0.8.0"

DOWNLOAD_SOURCES = ("official", "bmclapi")
BMCLAPI_BASE = "https://bmclapi2.bangbang93.com"

# (原域名, 原路径前缀或 "", BMCLAPI 路径前缀)
# 路径前缀非空时仅当原路径以该前缀开头才重写，并剥掉该前缀。
_BMCLAPI_RULES: tuple[tuple[str, str, str], ...] = (
    ("piston-meta.mojang.com", "", ""),
    ("piston-data.mojang.com", "", ""),
    ("launchermeta.mojang.com", "", ""),
    ("launcher.mojang.com", "", ""),
    ("resources.download.minecraft.net", "", "/assets"),
    ("libraries.minecraft.net", "", "/maven"),
    ("meta.fabricmc.net", "", "/fabric-meta"),
    ("maven.fabricmc.net", "", "/maven"),
    ("maven.minecraftforge.net", "", "/maven"),
    ("files.minecraftforge.net", "/maven", "/maven"),
    ("maven.neoforged.net", "/releases", "/maven"),
    ("meta.quiltmc.org", "", "/quilt-meta"),
    ("maven.quiltmc.org", "/repository/release", "/maven"),
)

_current_source = "official"
_source_lock = threading.Lock()


def normalize_source(source: str | None) -> str:
    """把下载源名字规范化为 official / bmclapi，未知值回退 official。"""
    value = str(source or "official").strip().lower()
    if value in ("bmclapi", "bmcl", "mirror"):
        return "bmclapi"
    return "official"


def set_download_source(source: str | None) -> str:
    """设置全局默认下载源（GUI/CLI 启动时按配置调用），返回规范化结果。"""
    global _current_source
    with _source_lock:
        _current_source = normalize_source(source)
        return _current_source


def get_download_source() -> str:
    with _source_lock:
        return _current_source


def rewrite_url(url: str, source: str | None = None) -> str:
    """按下载源重写 URL；official 或未覆盖域名原样返回。纯函数。

    source=None 时用全局默认源（set_download_source 设置）。
    """
    effective = normalize_source(
        get_download_source() if source is None else source)
    if effective != "bmclapi" or not url:
        return url
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return url
    host = (parts.hostname or "").lower()
    for rule_host, strip_prefix, add_prefix in _BMCLAPI_RULES:
        if host != rule_host:
            continue
        path = parts.path or "/"
        if strip_prefix:
            if path != strip_prefix and not path.startswith(strip_prefix + "/"):
                return url  # 同域名但不在镜像覆盖路径内（如 promotions）
            path = path[len(strip_prefix):] or "/"
        new_path = add_prefix + (path if path.startswith("/") else "/" + path)
        return urllib.parse.urlunsplit(
            ("https", "bmclapi2.bangbang93.com", new_path,
             parts.query, parts.fragment))
    return url


def sha1_of(path: Path) -> str:
    return _hash_of(path, "sha1")


def sha512_of(path: Path) -> str:
    return _hash_of(path, "sha512")


def _hash_of(path: Path, algorithm: str) -> str:
    h = hashlib.new(algorithm)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def file_ok(path: Path, sha1: str | None = None, size: int | None = None,
            sha512: str | None = None) -> bool:
    path = Path(path)
    if not path.is_file():
        return False
    if size is not None and path.stat().st_size != size:
        return False
    if sha1 and sha1_of(path).lower() != sha1.lower():
        return False
    if sha512 and sha512_of(path).lower() != sha512.lower():
        return False
    return True


class DownloadError(RuntimeError):
    pass


class DownloadCancelled(DownloadError):
    """用户取消下载（.part 保留，可断点续传）。"""


def download_file(url: str, dest: Path, sha1: str | None = None,
                  size: int | None = None,
                  progress: ProgressCallback | None = None,
                  timeout: float = 60.0,
                  sha512: str | None = None,
                  source: str | None = None,
                  resume: bool = True,
                  cancel_event: threading.Event | None = None,
                  pause_event: threading.Event | None = None) -> Path:
    """下载到 dest；已存在且校验通过则跳过。校验失败抛 DownloadError。

    断点续传：.part 残留时发 Range 请求（resume=False 则删掉重下）。
    cancel_event 置位时抛 DownloadCancelled 并保留 .part；
    pause_event 置位时在 chunk 之间阻塞等待（取消可打断暂停）。
    """
    dest = Path(dest)
    if file_ok(dest, sha1, size, sha512=sha512):
        if progress:
            progress(size or dest.stat().st_size, size,
                     f"跳过（已存在）{dest.name}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    if not resume:
        tmp.unlink(missing_ok=True)
    offset = tmp.stat().st_size if tmp.is_file() else 0
    if size is not None and offset > size:
        tmp.unlink(missing_ok=True)  # .part 比目标还大，内容不可信
        offset = 0
    if size is not None and offset == size and offset > 0:
        # .part 已下满，只差校验/落盘
        if _verify(tmp, sha1, sha512):
            tmp.replace(dest)
            if progress:
                progress(size, size, f"续传完成 {dest.name}")
            return dest
        tmp.unlink(missing_ok=True)
        offset = 0

    effective_url = rewrite_url(url, source)
    headers = {"User-Agent": USER_AGENT}
    if offset > 0:
        headers["Range"] = f"bytes={offset}-"
    req = urllib.request.Request(effective_url, headers=headers)
    done = offset
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200) or 200
            if offset > 0 and status == 206:
                mode = "ab"  # 服务器接受 Range，追加
            else:
                mode, done, offset = "wb", 0, 0  # 不支持续传，从头下
            total = size
            if total is None:
                length = resp.headers.get("Content-Length")
                if length and length.isdigit():
                    total = int(length) + offset
            with open(tmp, mode) as out:
                while True:
                    _wait_if_paused(pause_event, cancel_event)
                    if cancel_event is not None and cancel_event.is_set():
                        raise DownloadCancelled(f"已取消下载：{dest.name}")
                    chunk = resp.read(1024 * 128)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total, f"下载 {dest.name}")
    except DownloadCancelled:
        raise
    except Exception as exc:  # 网络错误统一包装；.part 保留供续传
        raise DownloadError(f"下载失败 {url}：{exc}") from exc
    if size is not None and tmp.stat().st_size != size:
        raise DownloadError(
            f"下载不完整：{dest.name}（{tmp.stat().st_size}/{size} 字节，"
            "已保留 .part 可重试续传）")
    if not _verify(tmp, sha1, sha512):
        tmp.unlink(missing_ok=True)
        raise DownloadError(
            f"哈希校验失败：{dest.name}（文件可能损坏或被篡改）")
    tmp.replace(dest)
    return dest


def _verify(path: Path, sha1: str | None, sha512: str | None) -> bool:
    if sha1 and sha1_of(path).lower() != sha1.lower():
        return False
    if sha512 and sha512_of(path).lower() != sha512.lower():
        return False
    return True


def _wait_if_paused(pause_event: threading.Event | None,
                    cancel_event: threading.Event | None) -> None:
    if pause_event is None:
        return
    while pause_event.is_set():
        if cancel_event is not None and cancel_event.is_set():
            return
        time.sleep(0.05)


def fetch_json(url: str, timeout: float = 30.0,
               source: str | None = None):
    """GET JSON（按下载源重写 URL）。返回 dict 或 list（视接口而定）。"""
    import json
    req = urllib.request.Request(rewrite_url(url, source),
                                 headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_text(url: str, timeout: float = 30.0,
               source: str | None = None) -> str:
    req = urllib.request.Request(rewrite_url(url, source),
                                 headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


# ------------------------------------------------------------ 多线程引擎

@dataclass
class DownloadTask:
    url: str
    dest: Path
    sha1: str | None = None
    sha512: str | None = None
    size: int | None = None
    label: str = ""
    status: str = "pending"   # pending/running/done/skipped/failed/cancelled
    downloaded: int = 0
    error: str = ""

    def __post_init__(self) -> None:
        self.dest = Path(self.dest)
        if not self.label:
            self.label = self.dest.name


@dataclass
class EngineProgress:
    """引擎聚合进度快照。"""
    total_tasks: int = 0
    done_tasks: int = 0
    failed_tasks: int = 0
    total_bytes: int | None = None   # 有未知大小任务时为 None
    done_bytes: int = 0
    speed_bps: float = 0.0
    eta_seconds: float | None = None
    paused: bool = False
    cancelled: bool = False
    current_label: str = ""

    @property
    def percent(self) -> float | None:
        if self.total_bytes:
            return min(100.0, self.done_bytes * 100.0 / self.total_bytes)
        if self.total_tasks:
            return self.done_tasks * 100.0 / self.total_tasks
        return 100.0

    def describe(self) -> str:
        parts = [f"{self.done_tasks}/{self.total_tasks} 个文件"]
        if self.total_bytes:
            parts.append(
                f"{self.done_bytes / 1048576:.1f}/"
                f"{self.total_bytes / 1048576:.1f} MB")
        if self.speed_bps > 0:
            parts.append(f"{self.speed_bps / 1048576:.2f} MB/s")
        if self.eta_seconds is not None:
            parts.append(f"预计剩余 {int(self.eta_seconds)} 秒")
        if self.paused:
            parts.append("已暂停")
        if self.current_label:
            parts.append(self.current_label)
        return " · ".join(parts)


EngineProgressCallback = Callable[[EngineProgress], None]


@dataclass
class EngineResult:
    tasks: list[DownloadTask] = field(default_factory=list)

    @property
    def downloaded(self) -> int:
        return sum(1 for t in self.tasks if t.status == "done")

    @property
    def skipped(self) -> int:
        return sum(1 for t in self.tasks if t.status == "skipped")

    @property
    def failed(self) -> list[DownloadTask]:
        return [t for t in self.tasks if t.status == "failed"]

    @property
    def cancelled(self) -> list[DownloadTask]:
        return [t for t in self.tasks if t.status == "cancelled"]

    @property
    def ok(self) -> bool:
        return not self.failed and not self.cancelled


class DownloadEngine:
    """多线程并发下载引擎：任务队列 + worker 池 + 暂停/取消。

    用法：
        engine = DownloadEngine(workers=8, source="bmclapi",
                                on_progress=lambda s: print(s.describe()))
        engine.add(url, dest, sha1=..., size=...)
        result = engine.run()          # 阻塞直到全部完成/失败/取消
    另一个线程可调用 engine.pause() / resume() / cancel()。
    单个任务失败不影响其他任务，失败汇总在 result.failed。
    """

    def __init__(self, workers: int = 8, source: str | None = None,
                 on_progress: EngineProgressCallback | None = None,
                 timeout: float = 60.0, record_label: str = ""):
        # record_label 非空时，run() 结束把批次状态记入下载任务记录
        self.record_label = record_label
        self.workers = max(1, min(int(workers or 1), 64))
        self.source = source
        self.on_progress = on_progress
        self.timeout = timeout
        self._tasks: list[DownloadTask] = []
        self._queue: queue.Queue = queue.Queue()
        self._cancel = threading.Event()
        self._pause = threading.Event()
        self._lock = threading.Lock()
        self._started_at: float | None = None
        self._bytes_at_start = 0
        self._current_label = ""

    def add(self, url: str, dest: Path, sha1: str | None = None,
            sha512: str | None = None, size: int | None = None,
            label: str = "") -> DownloadTask:
        task = DownloadTask(url=url, dest=Path(dest), sha1=sha1,
                            sha512=sha512, size=size, label=label)
        self._tasks.append(task)
        self._queue.put(task)
        return task

    def add_task(self, task: DownloadTask) -> DownloadTask:
        self._tasks.append(task)
        self._queue.put(task)
        return task

    @property
    def tasks(self) -> list[DownloadTask]:
        return list(self._tasks)

    def pause(self) -> None:
        self._pause.set()
        self._emit()

    def resume(self) -> None:
        self._pause.clear()
        self._emit()

    def cancel(self) -> None:
        self._cancel.set()
        self._pause.clear()  # 让暂停中的 worker 醒来退出

    @property
    def paused(self) -> bool:
        return self._pause.is_set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def snapshot(self) -> EngineProgress:
        with self._lock:
            tasks = list(self._tasks)
            current = self._current_label
        done_tasks = sum(1 for t in tasks
                         if t.status in ("done", "skipped"))
        failed = sum(1 for t in tasks if t.status == "failed")
        done_bytes = sum(t.downloaded for t in tasks)
        if all(t.size is not None for t in tasks) and tasks:
            total_bytes: int | None = sum(t.size or 0 for t in tasks)
        else:
            total_bytes = None
        speed = 0.0
        eta = None
        if self._started_at is not None:
            elapsed = max(0.001, time.monotonic() - self._started_at)
            speed = max(0.0, (done_bytes - self._bytes_at_start) / elapsed)
            if total_bytes and speed > 0 and total_bytes > done_bytes:
                eta = (total_bytes - done_bytes) / speed
        return EngineProgress(
            total_tasks=len(tasks), done_tasks=done_tasks,
            failed_tasks=failed, total_bytes=total_bytes,
            done_bytes=done_bytes, speed_bps=speed, eta_seconds=eta,
            paused=self.paused, cancelled=self.cancelled,
            current_label=current)

    def _emit(self) -> None:
        if self.on_progress:
            try:
                self.on_progress(self.snapshot())
            except Exception:
                pass  # 进度回调出错不拖垮下载

    def run(self) -> EngineResult:
        self._started_at = time.monotonic()
        self._bytes_at_start = sum(t.downloaded for t in self._tasks)
        self._emit()
        threads = []
        for _ in range(min(self.workers, max(1, len(self._tasks)))):
            thread = threading.Thread(target=self._worker, daemon=True)
            thread.start()
            threads.append(thread)
        for thread in threads:
            thread.join()
        self._emit()
        result = EngineResult(tasks=list(self._tasks))
        if self.record_label:
            try:
                from .experience import DownloadTaskRegistry
                DownloadTaskRegistry().record_engine_result(
                    self.record_label, result)
            except Exception:
                pass  # 记录失败不影响下载结果
        return result

    def _worker(self) -> None:
        while True:
            try:
                task = self._queue.get_nowait()
            except queue.Empty:
                return
            try:
                self._run_task(task)
            finally:
                self._queue.task_done()
                self._emit()

    def _run_task(self, task: DownloadTask) -> None:
        if self._cancel.is_set():
            task.status = "cancelled"
            return
        _wait_if_paused(self._pause, self._cancel)
        if self._cancel.is_set():
            task.status = "cancelled"
            return
        task.status = "running"
        with self._lock:
            self._current_label = task.label
        existed = file_ok(task.dest, task.sha1, task.size,
                          sha512=task.sha512)

        def byte_progress(done: int, _total, _msg: str) -> None:
            task.downloaded = done
            self._emit()

        try:
            download_file(task.url, task.dest, sha1=task.sha1,
                          sha512=task.sha512, size=task.size,
                          progress=byte_progress, timeout=self.timeout,
                          source=self.source,
                          cancel_event=self._cancel,
                          pause_event=self._pause)
        except DownloadCancelled:
            task.status = "cancelled"
            return
        except Exception as exc:
            task.status = "failed"
            task.error = str(exc)
            return
        if existed:
            task.status = "skipped"
            task.downloaded = task.size or (
                task.dest.stat().st_size if task.dest.is_file() else 0)
        else:
            task.status = "done"
            if task.size is not None:
                task.downloaded = task.size
            elif task.dest.is_file():
                task.downloaded = task.dest.stat().st_size

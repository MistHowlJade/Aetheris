"""本地 HTTP API 层（v0.25）：供 Tauri 前端经 sidecar 调用核心功能。

仅标准库：http.server.ThreadingHTTPServer，只绑 127.0.0.1。
鉴权：API 请求头 ``X-Aetheris-Token``。浏览器/webview 直接导航
无法带头，故 GET 静态文件、截图文件与 SSE（EventSource 不能设头）
允许 ``?token=``；静态文件以 query token 通过时下发 HttpOnly cookie，
后续子资源（JS/CSS/懒加载 chunk）凭 cookie 放行（范围同 query，
API 仍须请求头，cookie/query 都不能调 API）。无/错 token 一律 401。
启动时 stdout 打印一行 JSON ``{"port": N, "token": "..."}`` 供
Tauri sidecar 读取端口与 token；日志只写 stderr 且不含 query
（query 里可能有 token），token/密码绝不写日志、绝不回传前端
（账户只回 id/名称/类型/uuid）。

长任务（安装/下载/启动/整合包/Java 下载等）走后台线程 + 任务表，
进度经 SSE ``GET /api/events`` 推送：event 为 progress/done/error，
data 为 JSON 且含 task_id。所有 JSON 响应错误形如
``{"error": {"code": "...", "message": "中文提示"}}``。
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import queue
import re
import secrets
import sys
import threading
import time
import uuid as _uuid
from collections import deque
from dataclasses import asdict, dataclass, field, is_dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__
from .accounts import Account, AccountStore
from .auth import (AuthError, AuthProfile, ClientIdNotConfigured,
                   MicrosoftAuth)
from .config import LauncherConfig, default_config_path
from .content import (CONTENT_KINDS, delete_content, download_modrinth,
                      get_modrinth_versions, import_content, list_content,
                      search_modrinth, set_enabled)
from .crash import redact_text
from .download import DownloadCancelled, set_download_source
from .installer import install_version, is_installed, load_installed_version_json, repair_version
from .instances import Instance, InstanceStore
from .java_detect import candidate_paths, find_java, probe_java, required_java_major
from .launch import build_launch_command, launch_game, mask_command
from .manifest import fetch_manifest
from .servers import ServerStore, ping_many, ping_server

TOKEN_HEADER = "X-Aetheris-Token"
TOKEN_COOKIE = "aetheris_token"
_MAX_BODY = 1024 * 1024          # JSON 请求体上限 1MB
_EVENT_BUFFER = 300              # SSE 新连接回放最近事件数


class ApiError(Exception):
    """带 HTTP 状态与机器可读 code 的 API 错误（message 为中文）。"""

    def __init__(self, status: int, code: str, message: str,
                 data: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.data = data or {}


def _err(status: int, code: str, message: str, **data) -> ApiError:
    return ApiError(status, code, message, data or None)


def to_jsonable(value):
    """把 dataclass/Path/tuple/set 等递归转成 JSON 可序列化结构。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return to_jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(v) for v in value]
    return str(value)


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------------------ 任务表

@dataclass
class Task:
    id: str
    kind: str
    label: str = ""
    status: str = "running"      # running/done/error/cancelled
    done: int = 0
    total: int = 0
    message: str = ""
    result: dict | None = None
    error: dict | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    cancel_requested: bool = False
    engine: object = field(default=None, repr=False)   # DownloadEngine
    _last_publish: float = field(default=0.0, repr=False)

    def to_dict(self) -> dict:
        percent = None
        if self.total > 0:
            percent = round(min(100.0, self.done * 100.0 / self.total), 1)
        elif self.status == "done":
            percent = 100.0
        return {
            "task_id": self.id, "kind": self.kind, "label": self.label,
            "status": self.status,
            "progress": {"done": self.done, "total": self.total,
                         "percent": percent, "message": self.message},
            "result": self.result, "error": self.error,
            "created_at": self.created_at, "finished_at": self.finished_at,
        }


class ApiState:
    """服务状态：token、静态目录、任务表、SSE 订阅、登录会话缓存。

    config / 各 Store 每请求重新从磁盘读（尊重临时 HOME、外部修改），
    config_path 给定时 accounts/instances/servers 取其同目录文件。
    """

    def __init__(self, token: str | None = None,
                 static_dir: str | Path | None = None,
                 config_path: str | Path | None = None):
        self.token = token                     # None = --no-token 调试
        self.static_dir = (Path(static_dir) if static_dir
                           else default_static_dir())
        self.config_path = Path(config_path) if config_path else None
        self.lock = threading.Lock()
        self.tasks: dict[str, Task] = {}
        self._subscribers: list[queue.Queue] = []
        self._events: deque = deque(maxlen=_EVENT_BUFFER)
        # account_id -> (AuthProfile, extra_jvm_args)；token 只在内存
        self.profiles: dict[str, tuple[AuthProfile, list[str]]] = {}
        self.logins: dict[str, dict] = {}      # 设备码登录会话状态

    # ------------------------------------------------ 配置与存储
    def cfg(self) -> LauncherConfig:
        cfg = LauncherConfig.load(self.config_path)
        set_download_source(cfg.download_source)
        return cfg

    def save_cfg(self, cfg: LauncherConfig) -> LauncherConfig:
        cfg.save(self.config_path)
        set_download_source(cfg.download_source)
        return cfg

    def _sibling(self, name: str) -> Path | None:
        base = self.config_path or default_config_path()
        return base.parent / name if self.config_path else None

    def accounts(self) -> AccountStore:
        return AccountStore(self._sibling("accounts.json"))

    def instances(self) -> InstanceStore:
        return InstanceStore(self._sibling("instances.json"))

    def servers(self) -> ServerStore:
        return ServerStore(self._sibling("servers.json"))

    def get_instance(self, name: str | None) -> Instance | None:
        if not name:
            return None
        inst = self.instances().get(name)
        if inst is None:
            raise _err(404, "instance_not_found", f"实例不存在：{name}")
        return inst

    def content_root(self, cfg: LauncherConfig,
                     instance_name: str | None) -> Path:
        """内容/世界/截图/options 的落点目录（实例隔离时为实例目录）。"""
        inst = self.get_instance(instance_name)
        if inst is None:
            return cfg.game_path
        from .porting import instance_content_root
        return instance_content_root(inst, cfg.game_path)

    # ------------------------------------------------ 事件与任务
    def publish(self, event: str, payload: dict) -> None:
        item = (event, payload)
        with self.lock:
            self._events.append(item)
            subscribers = list(self._subscribers)
        for sub in subscribers:
            sub.put(item)

    def subscribe(self) -> tuple[queue.Queue, list]:
        sub: queue.Queue = queue.Queue()
        with self.lock:
            self._subscribers.append(sub)
            replay = list(self._events)
        return sub, replay

    def unsubscribe(self, sub: queue.Queue) -> None:
        with self.lock:
            if sub in self._subscribers:
                self._subscribers.remove(sub)

    def start_task(self, kind: str, label: str,
                   fn: Callable[[Task], dict]) -> Task:
        task = Task(id=_uuid.uuid4().hex[:16], kind=kind, label=label)
        with self.lock:
            self.tasks[task.id] = task
            # 任务表只留最近 100 个已结束任务，防无限增长
            finished = [t for t in self.tasks.values()
                        if t.status != "running"]
            for old in finished[:-100]:
                self.tasks.pop(old.id, None)

        def run() -> None:
            self._task_progress(task, 0, 0, label or "开始")
            try:
                result = fn(task) or {}
                if task.cancel_requested:
                    raise DownloadCancelled("任务已取消")
                task.status = "done"
                task.result = to_jsonable(result)
                task.finished_at = time.time()
                self.publish("done", task.to_dict())
            except DownloadCancelled:
                task.status = "cancelled"
                task.error = {"code": "cancelled", "message": "任务已取消"}
                task.finished_at = time.time()
                self.publish("error", task.to_dict())
            except ApiError as exc:
                task.status = "error"
                task.error = {"code": exc.code,
                              "message": redact_text(exc.message)}
                task.finished_at = time.time()
                self.publish("error", task.to_dict())
            except Exception as exc:  # 长任务失败经 SSE 汇报，不拖垮服务
                task.status = "error"
                task.error = {"code": "task_failed",
                              "message": redact_text(
                                  f"{label or kind}失败：{exc}")}
                task.finished_at = time.time()
                self.publish("error", task.to_dict())

        threading.Thread(target=run, daemon=True,
                         name=f"aetheris-task-{task.id}").start()
        return task

    def _task_progress(self, task: Task, done: int, total: int,
                       message: str, force: bool = False) -> None:
        task.done, task.total = int(done or 0), int(total or 0)
        task.message = redact_text(str(message or ""))
        now = time.monotonic()
        # 进度事件节流：最多约 10 次/秒，完成时必发
        if not force and task.done < task.total \
                and now - task._last_publish < 0.1:
            return
        task._last_publish = now
        self.publish("progress", task.to_dict())

    def progress_cb(self, task: Task) -> Callable[[int, int, str], None]:
        """(done,total,message) 计数型进度回调（安装/整合包）。"""
        def cb(done: int, total: int, message: str = "") -> None:
            self._task_progress(task, done, total, message)
        return cb

    def byte_progress_cb(self, task: Task) -> Callable:
        """(done_bytes,total_bytes|None,message) 字节型进度回调。"""
        def cb(done: int, total, message: str = "") -> None:
            if task.cancel_requested:
                raise DownloadCancelled("任务已取消")
            self._task_progress(task, done, total or 0, message)
        return cb

    def cancel_task(self, task_id: str) -> Task:
        with self.lock:
            task = self.tasks.get(task_id)
        if task is None:
            raise _err(404, "task_not_found", f"任务不存在：{task_id}")
        if task.status == "running":
            task.cancel_requested = True
            engine = task.engine
            if engine is not None and hasattr(engine, "cancel"):
                engine.cancel()
            self._task_progress(task, task.done, task.total,
                                "正在取消…", force=True)
        return task


def default_static_dir() -> Path:
    """前端 dist 查找顺序：环境变量 > PyInstaller 冻结目录 > 仓库布局。"""
    env = os.environ.get("AETHERIS_FRONTEND_DIST")
    if env:
        return Path(env).expanduser()
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:  # PyInstaller onefile 解包目录（spec datas: frontend/dist）
        return Path(meipass) / "frontend" / "dist"
    return Path(__file__).resolve().parent.parent / "frontend" / "dist"


def account_public(account: Account, active_id: str = "") -> dict:
    """账户对外视图：只回 id/名称/类型/uuid，绝不含 token/密码。"""
    return {"id": account.id, "name": account.display_name,
            "kind": account.kind, "uuid": account.uuid,
            "active": bool(active_id) and account.id == active_id}


# ------------------------------------------------------------------ 通用辅助

def _q(query: dict, name: str, default: str = "") -> str:
    values = query.get(name) or []
    return values[0] if values else default


def _require(body: dict, *names: str) -> None:
    for name in names:
        if body.get(name) in (None, ""):
            raise _err(400, "missing_field", f"缺少必填字段：{name}")


def _instance_name(query: dict, body: dict) -> str | None:
    return (body.get("instance") or _q(query, "instance") or None)


def _merged_version_json(game_dir: Path, version_id: str) -> dict | None:
    """读已装 version JSON，inheritsFrom 时与父版本合并。"""
    data = load_installed_version_json(game_dir, version_id)
    if data is None:
        return None
    parent_id = data.get("inheritsFrom")
    if parent_id:
        parent = load_installed_version_json(game_dir, str(parent_id))
        if parent is not None:
            from .modloaders import merge_version_json
            data = merge_version_json(parent, data)
    return data


def _installed_versions(game_dir: Path) -> list[dict]:
    from .experience import LaunchHistory
    last_played = LaunchHistory().last_played()
    versions_dir = game_dir / "versions"
    result = []
    if not versions_dir.is_dir():
        return result
    for child in versions_dir.iterdir():
        if not child.is_dir():
            continue
        data = load_installed_version_json(game_dir, child.name)
        if data is None:
            continue
        result.append({
            "id": child.name,
            "type": data.get("type", ""),
            "inherits_from": data.get("inheritsFrom", ""),
            "release_time": data.get("releaseTime", ""),
            "installed": is_installed(game_dir, child.name),
            "last_played": last_played.get(child.name, ""),
        })
    # 最近游玩在前，其余按 id
    result.sort(key=lambda v: v["id"].lower())
    result.sort(key=lambda v: v["last_played"], reverse=True)
    return result


def _acquire_profile(state: ApiState, cfg: LauncherConfig,
                     account: Account) -> tuple[AuthProfile, list[str]]:
    """拿启动用 AuthProfile：内存缓存 -> keyring refresh 恢复。

    恢复不了抛 login_required（前端应引导重新登录），绝不回传 token。
    """
    cached = state.profiles.get(account.id)
    if cached is not None:
        return cached
    if account.kind == "microsoft":
        auth = MicrosoftAuth(cfg.effective_client_id())
        profile = None
        for key in dict.fromkeys((account.token_key, "refresh_token")):
            try:
                profile = auth.login_with_stored_refresh(token_key=key)
            except ClientIdNotConfigured:
                raise _err(409, "client_id_not_configured",
                           "未配置 Azure Client ID，无法恢复 Microsoft "
                           "登录；请先在设置中填入 Client ID。")
            except AuthError:
                profile = None
            if profile is not None:
                break
        if profile is None:
            raise _err(409, "login_required",
                       "Microsoft 登录状态已失效或尚未登录，"
                       "请先完成设备码登录后再启动游戏。")
        state.profiles[account.id] = (profile, [])
        return profile, []
    # 外置登录：用 keyring 里保存的 access/client token validate/refresh
    from . import authlib
    store = state.accounts()
    saved = store.tokens.load_refresh_token(key=account.token_key)
    session = None
    if saved:
        try:
            saved_data = json.loads(saved)
            client = authlib.YggdrasilClient(account.server_url)
            if client.validate(saved_data["access_token"],
                               saved_data.get("client_token", "")):
                session = authlib.YggdrasilSession(
                    access_token=saved_data["access_token"],
                    client_token=saved_data.get("client_token", ""),
                    profiles=[{"id": account.uuid,
                               "name": account.display_name}],
                    selected={"id": account.uuid,
                              "name": account.display_name})
            else:
                session = client.refresh(
                    saved_data["access_token"],
                    saved_data.get("client_token", ""),
                    selected_profile={"id": account.uuid,
                                      "name": account.display_name})
        except Exception:
            session = None
    if session is None:
        raise _err(409, "login_required",
                   "外置登录状态已失效，请重新输入密码登录后再启动游戏。")
    profile = session.to_auth_profile()
    store.tokens.save_refresh_token(json.dumps({
        "access_token": session.access_token,
        "client_token": session.client_token}), key=account.token_key)
    jar = _authlib_jar(cfg)
    extra = [authlib.javaagent_arg(jar, account.server_url)]
    state.profiles[account.id] = (profile, extra)
    return profile, extra


def _authlib_jar(cfg: LauncherConfig) -> Path:
    """已有 authlib-injector jar 直接用，否则联网下载并校验。"""
    from . import authlib
    jar_dir = cfg.game_path / "authlib-injector"
    if jar_dir.is_dir():
        existing = sorted(jar_dir.glob("authlib-injector-*.jar"))
        if existing:
            return existing[-1]
    try:
        return authlib.download_authlib_injector(cfg.game_path)
    except Exception as exc:
        raise _err(409, "authlib_injector_failed",
                   f"authlib-injector 下载失败，外置登录无法启动：{exc}")


def _resolve_launch(state: ApiState, cfg: LauncherConfig, body: dict):
    """启动前检查：版本 -> 账户 -> Java。返回上下文 dict。

    缺失时抛带明确 code 的 ApiError（version_not_selected /
    version_not_installed / not_logged_in / java_not_found /
    java_version_too_old），message 为中文提示。
    """
    inst = state.get_instance(body.get("instance") or None)
    version = str(body.get("version") or "").strip()
    if not version and inst is not None:
        version = inst.version_id() or inst.game_version
    version = version or cfg.selected_version
    if not version:
        raise _err(400, "version_not_selected",
                   "尚未选择游戏版本，请先选择或安装一个版本。")
    version_json = _merged_version_json(cfg.game_path, version)
    if version_json is None or not is_installed(cfg.game_path, version):
        raise _err(409, "version_not_installed",
                   f"版本 {version} 尚未安装，请先安装该版本后再启动。")
    store = state.accounts()
    account = None
    if body.get("account"):
        account = store.get(str(body["account"]))
        if account is None:
            raise _err(404, "account_not_found",
                       f"账户不存在：{body['account']}")
    else:
        account = store.active()
    if account is None:
        raise _err(409, "not_logged_in",
                   "尚未登录任何账户，请先完成 Microsoft 正版登录"
                   "或外置登录后再启动游戏。")
    required = required_java_major(version_json)
    configured_java = (inst.java_path if inst and inst.java_path
                       else cfg.java_path)
    java = find_java(configured_java, required_major=required)
    if java is None:
        raise _err(409, "java_not_found",
                   "未检测到 Java，请先安装"
                   + (f" Java {required} 或更高版本" if required
                      else "对应版本的 Java")
                   + "，或在设置中指定 Java 路径/自动下载 Java。")
    if required and (java.major or 0) < required:
        raise _err(409, "java_version_too_old",
                   f"该版本需要 Java {required} 或更高，当前检测到 "
                   f"Java {java.version}，请升级 Java 或自动下载。")
    game_directory = None
    if inst is not None:
        from . import isolation
        isolation.ensure_isolation(inst, cfg.game_path)
        game_directory = isolation.isolation_root(inst, cfg.game_path)
    server = str(body.get("server") or "").strip() or None
    if server:
        entry = state.servers().get(server)
        server = entry.address if entry else server
    # 实例内存/JVM 参数覆盖全局配置（不落盘）
    if inst is not None:
        cfg.memory_mb = inst.memory_mb or cfg.memory_mb
        if inst.jvm_args:
            cfg.jvm_args = inst.jvm_args
    return {"instance": inst, "version": version,
            "version_json": version_json, "account": account,
            "java": java, "required_java": required,
            "game_directory": game_directory, "server": server}


def _install_task_fn(state: ApiState, cfg: LauncherConfig, body: dict):
    version = str(body.get("version") or "").strip()
    if not version:
        raise _err(400, "missing_field", "缺少必填字段：version")
    loader = str(body.get("loader") or "vanilla").strip().lower()
    loader_version = str(body.get("loader_version") or "").strip()
    include_assets = body.get("include_assets", True) is not False

    def fn(task: Task) -> dict:
        progress = state.progress_cb(task)
        byte_progress = state.byte_progress_cb(task)
        result = install_version(
            version, cfg.game_path, progress=progress,
            include_assets=include_assets, workers=cfg.download_threads,
            source=cfg.download_source,
            on_engine=lambda engine: setattr(task, "engine", engine))
        installed_id = result.version_id
        downloaded, skipped = result.downloaded, result.skipped
        if task.cancel_requested:
            raise DownloadCancelled("任务已取消")
        if loader in ("fabric", "quilt", "liteloader"):
            from . import modloaders
            installer = {"fabric": modloaders.install_fabric,
                         "quilt": modloaders.install_quilt,
                         "liteloader": modloaders.install_liteloader}[loader]
            loader_result = installer(
                cfg.game_path, version,
                loader_version=loader_version or None, progress=progress)
            installed_id = loader_result.version_id
            downloaded += loader_result.downloaded
            skipped += loader_result.skipped
        elif loader in ("forge", "neoforge", "optifine"):
            from . import modloaders
            java = find_java(cfg.java_path)
            java_path = java.path if java else None
            if loader == "forge":
                if not loader_version:
                    raise _err(400, "missing_field",
                               "安装 Forge 需要 loader_version（Forge 版本）")
                modloaders.install_forge(cfg.game_path, version,
                                         loader_version, java_path,
                                         progress=byte_progress)
                installed_id = f"{version}-forge-{loader_version}"
            elif loader == "neoforge":
                if not loader_version:
                    raise _err(400, "missing_field",
                               "安装 NeoForge 需要 loader_version"
                               "（NeoForge 版本）")
                modloaders.install_neoforge(cfg.game_path, loader_version,
                                            java_path,
                                            progress=byte_progress)
                installed_id = f"neoforge-{loader_version}"
            else:
                modloaders.install_optifine(
                    cfg.game_path, version, patch=loader_version or None,
                    java_path=java_path, progress=byte_progress)
        elif loader != "vanilla":
            raise _err(400, "unknown_loader",
                       f"未知加载器：{loader}（应为 vanilla/fabric/"
                       "quilt/forge/neoforge/optifine/liteloader）")
        cfg.selected_version = installed_id
        cfg.loader = loader
        cfg.loader_version = loader_version
        state.save_cfg(cfg)
        return {"version": version, "installed_version": installed_id,
                "loader": loader, "loader_version": loader_version,
                "downloaded": downloaded, "skipped": skipped}

    return version, loader, fn


# ------------------------------------------------------------------ 路由分发
# dispatch 返回 (status, obj)；obj 为特殊 dict 时由 Handler 处理：
# {"_file": Path, "_content_type": str} 文件服务。

def dispatch(state: ApiState, method: str, segments: list[str],
             query: dict, body: dict) -> tuple[int, object]:
    cfg = state.cfg()
    seg = segments
    # ---------------- 健康 / 配置 ----------------
    if seg == ["api", "health"] and method == "GET":
        return 200, {"ok": True, "name": "aetheris",
                     "version": __version__}
    if seg == ["api", "status"] and method == "GET":
        # 状态栏聚合：版本 / Java / 游戏运行 / 任务计数（真实状态）
        java = find_java(cfg.java_path)
        with state.lock:
            tasks = list(state.tasks.values())
        return 200, {
            "version": __version__,
            "java": ({"found": True, "major": java.major,
                      "version": java.version, "path": java.path}
                     if java else {"found": False}),
            "game_running": any(t.kind == "launch"
                                and t.status == "running" for t in tasks),
            "running_tasks": sum(1 for t in tasks
                                 if t.status == "running"),
        }
    if seg == ["api", "history", "recent"] and method == "GET":
        from .experience import LaunchHistory
        history = LaunchHistory()
        limit = max(1, min(50, _int(_q(query, "limit"), 10)))
        return 200, {
            "records": [to_jsonable(r) for r in history.recent(limit)],
            "stats": history.stats(),
        }
    if seg == ["api", "config"]:
        if method == "GET":
            return 200, {"config": to_jsonable(cfg)}
        if method in ("PUT", "PATCH", "POST"):
            updates = body.get("config") if isinstance(
                body.get("config"), dict) else body
            known = set(LauncherConfig.__dataclass_fields__)
            for key, value in (updates or {}).items():
                if key in known:
                    setattr(cfg, key, value)
            cfg.validate()
            state.save_cfg(cfg)
            return 200, {"config": to_jsonable(cfg)}
    # ---------------- 版本 ----------------
    if seg == ["api", "versions"] and method == "GET":
        manifest = fetch_manifest(
            cfg.game_path, use_cache=_truthy(_q(query, "offline")),
            max_age_seconds=0 if _truthy(_q(query, "refresh")) else 3600,
            source=cfg.download_source)
        entries = manifest.filter(
            show_snapshots=_truthy(_q(query, "snapshots"))
            or cfg.show_snapshots)
        limit = _int(_q(query, "limit"), 0)
        if limit > 0:
            entries = entries[:limit]
        return 200, {
            "latest_release": manifest.latest_release,
            "latest_snapshot": manifest.latest_snapshot,
            "versions": [{
                "id": v.id, "type": v.type, "release_time": v.release_time,
                "installed": is_installed(cfg.game_path, v.id),
            } for v in entries],
        }
    if seg == ["api", "versions", "installed"] and method == "GET":
        return 200, {"versions": _installed_versions(cfg.game_path)}
    if seg == ["api", "versions", "install"] and method == "POST":
        version, loader, fn = _install_task_fn(state, cfg, body)
        task = state.start_task(
            "install", f"安装 {version}"
            + (f"（{loader}）" if loader != "vanilla" else ""), fn)
        return 202, {"task_id": task.id, "status": task.status}
    if seg == ["api", "versions", "repair"] and method == "POST":
        _require(body, "version")
        version = str(body["version"])

        def repair_fn(task: Task) -> dict:
            report = repair_version(
                version, cfg.game_path, progress=state.progress_cb(task),
                include_assets=body.get("include_assets", True) is not False,
                workers=cfg.download_threads, source=cfg.download_source,
                on_engine=lambda engine: setattr(task, "engine", engine))
            return {"version": version, "healthy": report.healthy,
                    "repaired": getattr(report, "repaired", 0),
                    "summary": report.summary()}
        task = state.start_task("repair", f"修复 {version}", repair_fn)
        return 202, {"task_id": task.id, "status": task.status}
    # ---------------- 启动 ----------------
    if seg == ["api", "launch", "check"] and method == "GET":
        from .performance import prelaunch_check
        version = _q(query, "version") or cfg.selected_version
        active = state.accounts().active()
        report = prelaunch_check(cfg, version, account=active)
        return 200, {"check": report.to_dict()}
    if seg == ["api", "launch"] and method == "POST":
        ctx = _resolve_launch(state, cfg, body)
        if _truthy(body.get("dry_run")):
            placeholder = AuthProfile(
                name=ctx["account"].display_name or "<你的角色名>",
                uuid=ctx["account"].uuid or "<uuid>",
                access_token="<token>",
                user_type="mojang" if ctx["account"].kind == "authlib"
                else "msa")
            command = build_launch_command(
                ctx["version_json"], cfg, placeholder, ctx["java"].path,
                server=ctx["server"], game_directory=ctx["game_directory"],
                java_major=ctx["java"].major)
            return 200, {"dry_run": True, "version": ctx["version"],
                         "command": mask_command(command, placeholder)}
        profile, extra_jvm = _acquire_profile(state, cfg, ctx["account"])
        command = build_launch_command(
            ctx["version_json"], cfg, profile, ctx["java"].path,
            server=ctx["server"], game_directory=ctx["game_directory"],
            extra_jvm_args=extra_jvm, java_major=ctx["java"].major)
        cfg.selected_version = ctx["version"]
        state.save_cfg(cfg)
        inst_name = ctx["instance"].name if ctx["instance"] else ""
        game_dir = ctx["game_directory"] or cfg.game_path

        def launch_fn(task: Task) -> dict:
            import time as _time
            from . import experience
            started = _time.monotonic()
            started_epoch = _time.time()
            pid_holder: dict = {}

            def on_line(line: str) -> None:
                state._task_progress(task, 0, 0, line, force=True)

            def on_start(proc) -> None:
                pid_holder["pid"] = proc.pid
                state._task_progress(
                    task, 0, 0, f"游戏进程已启动（PID {proc.pid}）",
                    force=True)

            code = launch_game(command, game_dir, on_line=on_line,
                               on_start=on_start, version=ctx["version"],
                               instance=inst_name, account=profile.name)
            experience.record_launch(
                ctx["version"], instance=inst_name, account=profile.name,
                started_monotonic=started, exit_code=code)
            result = {"version": ctx["version"], "exit_code": code,
                      "pid": pid_holder.get("pid")}
            if code != 0:
                try:
                    from .performance import crash_hint
                    hint = crash_hint(game_dir, code,
                                      since_epoch=started_epoch)
                    if hint:
                        result["crash_hint"] = hint
                except Exception:
                    pass
            return result

        task = state.start_task("launch", f"启动 {ctx['version']}",
                                launch_fn)
        return 202, {"task_id": task.id, "status": task.status,
                     "version": ctx["version"],
                     "account": account_public(ctx["account"])}
    # ---------------- 任务 ----------------
    if seg == ["api", "tasks"] and method == "GET":
        with state.lock:
            tasks = sorted(state.tasks.values(),
                           key=lambda t: t.created_at, reverse=True)
        return 200, {"tasks": [t.to_dict() for t in tasks]}
    if len(seg) == 3 and seg[:2] == ["api", "tasks"] and method == "GET":
        task = state.tasks.get(seg[2])
        if task is None:
            raise _err(404, "task_not_found", f"任务不存在：{seg[2]}")
        return 200, {"task": task.to_dict()}
    if len(seg) == 4 and seg[:2] == ["api", "tasks"] \
            and seg[3] == "cancel" and method == "POST":
        task = state.cancel_task(seg[2])
        return 200, {"task": task.to_dict()}
    if seg == ["api", "downloads", "cancel"] and method == "POST":
        _require(body, "task_id")
        task = state.cancel_task(str(body["task_id"]))
        return 200, {"task": task.to_dict()}
    # ---------------- 实例 ----------------
    if seg == ["api", "instances"]:
        store = state.instances()
        if method == "GET":
            from .experience import LaunchHistory
            history = LaunchHistory()
            last_played = history.last_played()
            play_seconds = history.play_seconds_by("instance")
            active = store.active()
            items = []
            for inst in store.list():
                item = inst.to_dict()
                item["last_played"] = last_played.get(inst.name, "")
                item["play_seconds"] = play_seconds.get(inst.name, 0)
                items.append(item)
            return 200, {
                "instances": items,
                "active": active.name if active else ""}
        if method == "POST":
            _require(body, "name")
            inst = Instance.from_dict(body)
            store.add(inst, overwrite=_truthy(body.get("overwrite")))
            return 201, {"instance": inst.to_dict()}
    if seg == ["api", "instances", "import", "detect"] and method == "POST":
        _require(body, "path")
        from .porting import detect_import_source
        candidates = detect_import_source(str(body["path"]))
        return 200, {"candidates": [c.to_dict() for c in candidates]}
    if seg == ["api", "instances", "import"] and method == "POST":
        _require(body, "path")

        def import_fn(task: Task) -> dict:
            from .porting import import_instance
            result = import_instance(
                str(body["path"]), cfg.game_path, store=state.instances(),
                name=body.get("name") or None,
                index=_int(body.get("index"), 0),
                copy_content=body.get("copy_content", True) is not False,
                include_saves=body.get("include_saves", True) is not False,
                overwrite=_truthy(body.get("overwrite")))
            return {"instance": result.instance.to_dict(),
                    "copied_files": result.copied_files,
                    "skipped_files": result.skipped_files,
                    "warnings": result.warnings,
                    "summary": result.summary()}
        task = state.start_task("instance-import", "导入实例", import_fn)
        return 202, {"task_id": task.id, "status": task.status}
    if len(seg) >= 3 and seg[:2] == ["api", "instances"]:
        name = seg[2]
        store = state.instances()
        if len(seg) == 3:
            if method == "GET":
                inst = state.get_instance(name)
                return 200, {"instance": inst.to_dict()}
            if method in ("PUT", "PATCH"):
                existing = state.get_instance(name)
                data = existing.to_dict()
                data.update({k: v for k, v in body.items()
                             if k in Instance.__dataclass_fields__})
                data["name"] = name
                inst = Instance.from_dict(data)
                store.update(inst)
                return 200, {"instance": inst.to_dict()}
            if method == "DELETE":
                if not store.remove(name):
                    raise _err(404, "instance_not_found",
                               f"实例不存在：{name}")
                return 200, {"deleted": name}
        if len(seg) == 4 and seg[3] == "activate" and method == "POST":
            inst = store.set_active(name)
            return 200, {"instance": inst.to_dict(), "active": name}
        if len(seg) == 4 and seg[3] == "export" and method == "POST":
            _require(body, "out_path")
            inst = state.get_instance(name)

            def export_fn(task: Task) -> dict:
                from .porting import export_mrpack
                return export_mrpack(
                    inst, cfg.game_path, str(body["out_path"]),
                    version_id=str(body.get("version_id") or ""),
                    summary=str(body.get("summary") or ""),
                    include_saves=_truthy(body.get("include_saves")))
            task = state.start_task("instance-export",
                                    f"导出实例 {name}", export_fn)
            return 202, {"task_id": task.id, "status": task.status}
        if len(seg) == 4 and seg[3] == "export-script" \
                and method == "POST":
            _require(body, "out_path")
            inst = state.get_instance(name)
            from .porting import export_launch_script
            result = export_launch_script(
                inst, cfg.game_path, str(body["out_path"]),
                platform=str(body.get("platform") or ""),
                java_path=cfg.java_path)
            return 200, {"export": result}
    return _dispatch_rest(state, cfg, method, seg, query, body)


def _content_items(state: ApiState, cfg: LauncherConfig, kind: str,
                   query: dict, body: dict) -> tuple[Path, list[dict]]:
    root = state.content_root(cfg, _instance_name(query, body))
    if kind == "datapacks":
        from .datapacks import list_datapacks
        world = str(body.get("world") or _q(query, "world") or "")
        if not world:
            raise _err(400, "missing_field",
                       "数据包按世界存放，请提供 world（世界名）")
        items = list_datapacks(root, world)
        return root, [{k: v for k, v in item.to_dict().items()
                       if k != "path"} for item in items]
    if kind not in CONTENT_KINDS:
        raise _err(400, "unknown_content_kind",
                   f"未知的内容类型：{kind}（应为 mods/resourcepacks/"
                   "shaderpacks/datapacks）")
    items = list_content(root, kind)
    return root, [{"name": i.name, "kind": i.kind, "enabled": i.enabled,
                   "size": i.size} for i in items]


def _dispatch_rest(state: ApiState, cfg: LauncherConfig, method: str,
                   seg: list[str], query: dict,
                   body: dict) -> tuple[int, object]:
    # ---------------- 内容（mods/资源包/光影/数据包） ----------------
    if len(seg) >= 3 and seg[:2] == ["api", "content"]:
        kind = seg[2]
        root = state.content_root(cfg, _instance_name(query, body))
        world = str(body.get("world") or _q(query, "world") or "")
        if len(seg) == 3 and method == "GET":
            _, items = _content_items(state, cfg, kind, query, body)
            return 200, {"kind": kind, "items": items}
        if len(seg) == 4 and seg[3] in ("toggle", "set-enabled") \
                and method == "POST":
            _require(body, "name")
            name = str(body["name"])
            if kind == "datapacks":
                from .datapacks import (find_datapack,
                                        set_datapack_enabled,
                                        toggle_datapack)
                if not world:
                    raise _err(400, "missing_field",
                               "数据包操作需要 world（世界名）")
                item = find_datapack(root, world, name)
                if item is None:
                    raise _err(404, "content_not_found",
                               f"数据包不存在：{name}")
                if seg[3] == "toggle":
                    new_path = toggle_datapack(root, world, item)
                else:
                    new_path = set_datapack_enabled(
                        root, world, item, _truthy(body.get("enabled")))
                enabled = not new_path.name.lower().endswith(".disabled")
                return 200, {"name": item.name, "enabled": enabled}
            if kind not in CONTENT_KINDS:
                raise _err(400, "unknown_content_kind",
                           f"未知的内容类型：{kind}")
            item = next((i for i in list_content(root, kind)
                         if i.name == name), None)
            if item is None:
                raise _err(404, "content_not_found", f"文件不存在：{name}")
            enabled = (not item.enabled) if seg[3] == "toggle" \
                else _truthy(body.get("enabled"))
            set_enabled(item.path, enabled)
            return 200, {"name": item.name, "enabled": enabled}
        if len(seg) == 4 and seg[3] == "import" and method == "POST":
            _require(body, "path")
            if kind == "datapacks":
                from .datapacks import import_datapack
                if not world:
                    raise _err(400, "missing_field",
                               "数据包导入需要 world（世界名）")
                dest = import_datapack(root, world, str(body["path"]))
            elif kind in CONTENT_KINDS:
                dest = import_content(root, kind, str(body["path"]))
            else:
                raise _err(400, "unknown_content_kind",
                           f"未知的内容类型：{kind}")
            return 201, {"name": dest.name, "kind": kind}
        if len(seg) == 4 and method == "DELETE":
            name = seg[3]
            if kind == "datapacks":
                from .datapacks import delete_datapack, find_datapack
                if not world:
                    raise _err(400, "missing_field",
                               "数据包删除需要 world（世界名）")
                item = find_datapack(root, world, name)
                if item is None:
                    raise _err(404, "content_not_found",
                               f"数据包不存在：{name}")
                delete_datapack(root, world, item)
            elif kind in CONTENT_KINDS:
                item = next((i for i in list_content(root, kind)
                             if i.name == name), None)
                if item is None:
                    raise _err(404, "content_not_found",
                               f"文件不存在：{name}")
                delete_content(item.path)
            else:
                raise _err(400, "unknown_content_kind",
                           f"未知的内容类型：{kind}")
            return 200, {"deleted": name, "kind": kind}
    # ---------------- Modrinth ----------------
    if seg == ["api", "modrinth", "search"] and method == "GET":
        results = search_modrinth(
            _q(query, "q"), game_version=_q(query, "game_version") or None,
            loader=_q(query, "loader") or None,
            project_type=_q(query, "project_type", "mod") or "mod",
            limit=_int(_q(query, "limit"), 20))
        return 200, {"results": results}
    if len(seg) == 5 and seg[:3] == ["api", "modrinth", "projects"] \
            and seg[4] == "versions" and method == "GET":
        versions = get_modrinth_versions(
            seg[3], game_version=_q(query, "game_version") or None,
            loader=_q(query, "loader") or None)
        return 200, {"versions": versions}
    if seg == ["api", "modrinth", "download"] and method == "POST":
        project = body.get("project") or body.get("project_id") \
            or body.get("slug")
        if not project:
            raise _err(400, "missing_field",
                       "缺少 Modrinth 项目标识（project/project_id/slug）")
        root = state.content_root(cfg, _instance_name(query, body))
        kind = str(body.get("kind") or "mods")

        def download_fn(task: Task) -> dict:
            dest = download_modrinth(
                project, root,
                game_version=body.get("game_version") or None,
                loader=body.get("loader") or None, kind=kind,
                progress=state.byte_progress_cb(task))
            return {"name": dest.name, "kind": kind}
        task = state.start_task("modrinth-download", "下载 Modrinth 内容",
                                download_fn)
        return 202, {"task_id": task.id, "status": task.status}
    # ---------------- 整合包 ----------------
    if seg == ["api", "modpack", "parse"] and method == "POST":
        _require(body, "path")
        from .modpack import parse_modpack
        info = parse_modpack(Path(str(body["path"])).expanduser())
        data = info.to_dict()
        data["file_count"] = len(info.files)
        data["client_file_count"] = len(info.client_files())
        return 200, {"modpack": data}
    if seg == ["api", "modpack", "import"] and method == "POST":
        _require(body, "path")

        def modpack_fn(task: Task) -> dict:
            from .modpack import install_modpack
            java = find_java(cfg.java_path)
            result = install_modpack(
                Path(str(body["path"])).expanduser(), cfg.game_path,
                instance_name=body.get("instance_name") or None,
                instance_store=state.instances(),
                install_loader=body.get("install_loader", True) is not False,
                java_path=java.path if java else cfg.java_path,
                memory_mb=_int(body.get("memory_mb"), 4096),
                workers=cfg.download_threads, source=cfg.download_source,
                progress=state.progress_cb(task),
                on_engine=lambda engine: setattr(task, "engine", engine))
            return {"instance": result.instance.to_dict(),
                    "downloaded": result.downloaded,
                    "skipped": result.skipped,
                    "extracted": result.extracted,
                    "pending": [f.to_dict() for f in result.pending],
                    "loader_installed": result.loader_installed,
                    "loader_note": result.loader_note,
                    "summary": result.summary()}
        task = state.start_task("modpack-import", "导入整合包", modpack_fn)
        return 202, {"task_id": task.id, "status": task.status}
    # ---------------- 世界 / 备份 ----------------
    if seg[:2] == ["api", "worlds"]:
        return _dispatch_worlds(state, cfg, method, seg, query, body)
    # ---------------- 截图 ----------------
    if seg[:2] == ["api", "screenshots"]:
        from .screenshots import (delete_screenshot, find_screenshot,
                                  list_screenshots)
        root = state.content_root(cfg, _instance_name(query, body))
        if len(seg) == 2 and method == "GET":
            items = list_screenshots(root)
            return 200, {"screenshots": [
                {k: v for k, v in i.to_dict().items() if k != "path"}
                for i in items]}
        if len(seg) == 4 and seg[3] == "file" and method == "GET":
            item = find_screenshot(root, seg[2])
            if item is None:
                raise _err(404, "screenshot_not_found",
                           f"截图不存在：{seg[2]}")
            return 200, {"_file": item.path}
        if len(seg) == 3 and method == "DELETE":
            delete_screenshot(root, seg[2])
            return 200, {"deleted": seg[2]}
    # ---------------- 服务器 / LAN ----------------
    if seg == ["api", "servers"]:
        store = state.servers()
        if method == "GET":
            return 200, {"servers": [e.to_dict() for e in store.list()],
                         "groups": store.groups()}
        if method == "POST":
            _require(body, "address")
            entry = store.add(
                str(body.get("name") or ""), str(body["address"]),
                overwrite=_truthy(body.get("overwrite")),
                group=str(body.get("group") or ""))
            return 201, {"server": entry.to_dict()}
    if seg == ["api", "servers", "ping"] and method == "POST":
        timeout = float(body.get("timeout") or 5.0)
        if isinstance(body.get("addresses"), list):
            statuses = ping_many([str(a) for a in body["addresses"]],
                                 timeout=timeout)
            return 200, {"statuses": [to_jsonable(s) for s in statuses]}
        _require(body, "address")
        status = ping_server(str(body["address"]), timeout=timeout)
        return 200, {"status": to_jsonable(status)}
    if len(seg) == 4 and seg[:2] == ["api", "servers"] \
            and seg[3] == "ping" and method == "POST":
        entry = state.servers().get(seg[2])
        if entry is None:
            raise _err(404, "server_not_found", f"服务器不存在：{seg[2]}")
        status = ping_server(entry.address,
                             timeout=float(body.get("timeout") or 5.0))
        return 200, {"status": to_jsonable(status)}
    if len(seg) == 3 and seg[:2] == ["api", "servers"] \
            and method == "DELETE":
        entry = state.servers().remove(seg[2])
        return 200, {"deleted": entry.name}
    if seg == ["api", "lan"] and method == "GET":
        from .lan import discover_lan_worlds
        timeout = float(_q(query, "timeout", "4") or 4.0)
        worlds = discover_lan_worlds(timeout=max(0.1, min(timeout, 30.0)))
        return 200, {"worlds": [w.to_dict() for w in worlds]}
    if seg == ["api", "lan", "direct-connect"] and method == "POST":
        _require(body, "address")
        from .lan import direct_connect
        result = direct_connect(
            str(body["address"]),
            game_version=str(body.get("game_version") or ""),
            timeout=float(body.get("timeout") or 5.0),
            ping=body.get("ping", True) is not False)
        return 200, {"result": result.to_dict()}
    return _dispatch_accounts_etc(state, cfg, method, seg, query, body)


def _dispatch_worlds(state: ApiState, cfg: LauncherConfig, method: str,
                     seg: list[str], query: dict,
                     body: dict) -> tuple[int, object]:
    from . import backup as backup_mod
    root = state.content_root(cfg, _instance_name(query, body))
    backups_dir = backup_mod.default_backups_dir(root)
    if seg == ["api", "worlds"] and method == "GET":
        from .worlds import world_info
        worlds = []
        for item in backup_mod.list_worlds(root):
            entry = {"name": item["name"], "modified": item["modified"],
                     "size": item["size"]}
            try:
                entry["info"] = world_info(root, item["name"]).to_dict()
            except Exception:
                entry["info"] = None
            worlds.append(entry)
        return 200, {"worlds": worlds}
    if seg == ["api", "worlds", "backups"] and method == "GET":
        backups = [{k: v for k, v in b.items() if k != "path"}
                   for b in backup_mod.list_backups(root)]
        return 200, {"backups": backups}
    if seg == ["api", "worlds", "backups", "restore"] and method == "POST":
        _require(body, "name")
        backup_path = backups_dir / Path(str(body["name"])).name
        restored = backup_mod.restore_backup(
            root, backup_path,
            world_name=body.get("world_name") or None,
            overwrite=_truthy(body.get("overwrite")))
        return 200, {"restored": restored.name}
    if len(seg) == 4 and seg[:3] == ["api", "worlds", "backups"] \
            and method == "DELETE":
        backup_mod.delete_backup(backups_dir / Path(seg[3]).name)
        return 200, {"deleted": seg[3]}
    if len(seg) >= 3:
        name = seg[2]
        if len(seg) == 3 and method == "GET":
            from .worlds import player_stats, world_info
            info = world_info(root, name)
            try:
                stats = player_stats(root, name)
            except Exception:
                stats = {}
            return 200, {"world": info.to_dict(), "player_stats": stats}
        if len(seg) == 3 and method == "DELETE":
            confirm = _truthy(body.get("confirm")) \
                or _truthy(_q(query, "confirm"))
            if not confirm:
                raise _err(400, "confirm_required",
                           f"删除世界「{name}」需要显式确认"
                           "（confirm=true），删除前会先自动备份。")
            from .worlds import delete_world
            backup_first = body.get("backup_first", True) is not False
            result = delete_world(root, name, confirm=True,
                                  backup_first=backup_first)
            return 200, {"deleted": result["world"],
                         "backup": Path(result["backup_path"]).name
                         if result.get("backup_path") else ""}
        if len(seg) == 4 and seg[3] == "backup" and method == "POST":
            dest = backup_mod.backup_world(root, name)
            return 201, {"backup": dest.name, "world": name}
        if len(seg) == 4 and seg[3] in ("rename", "copy") \
                and method == "POST":
            _require(body, "new_name")
            from .worlds import copy_world, rename_world
            fn = rename_world if seg[3] == "rename" else copy_world
            result = fn(root, name, str(body["new_name"]))
            return 200, {"world": result["world"]}
    raise _err(404, "not_found", "请求的接口不存在")


def _dispatch_accounts_etc(state: ApiState, cfg: LauncherConfig,
                           method: str, seg: list[str], query: dict,
                           body: dict) -> tuple[int, object]:
    # ---------------- 账户 ----------------
    if seg == ["api", "accounts"] and method == "GET":
        store = state.accounts()
        active = store.active()
        return 200, {
            "accounts": [account_public(a, active.id if active else "")
                         for a in store.list()],
            "active": active.id if active else ""}
    if seg == ["api", "accounts", "microsoft", "device-code"] \
            and method == "POST":
        auth = MicrosoftAuth(cfg.effective_client_id())
        try:
            dc = auth.request_device_code()
        except ClientIdNotConfigured:
            raise _err(409, "client_id_not_configured",
                       "未配置 Azure Client ID，无法开始 Microsoft 登录；"
                       "请先在设置中填入 Client ID。")
        login_id = _uuid.uuid4().hex[:16]
        state.logins[login_id] = {"status": "pending", "account": None,
                                  "error": None}

        def poll() -> None:
            try:
                token_data = auth.poll_device_code(dc)
                profile = auth.profile_from_ms_token(
                    token_data["access_token"])
                if token_data.get("refresh_token"):
                    auth.store.save_refresh_token(
                        token_data["refresh_token"],
                        key=f"ms:{profile.uuid}")
                    auth.store.save_refresh_token(
                        token_data["refresh_token"], key="refresh_token")
                account = state.accounts().add(Account(
                    kind="microsoft", display_name=profile.name,
                    uuid=profile.uuid))
                state.profiles[account.id] = (profile, [])
                state.logins[login_id] = {
                    "status": "done",
                    "account": account_public(account, account.id),
                    "error": None}
            except Exception as exc:
                state.logins[login_id] = {
                    "status": "error", "account": None,
                    "error": {"code": "login_failed",
                              "message": redact_text(str(exc))}}

        threading.Thread(target=poll, daemon=True,
                         name=f"aetheris-login-{login_id}").start()
        return 202, {"login_id": login_id, "user_code": dc.user_code,
                     "verification_uri": dc.verification_uri,
                     "interval": dc.interval, "expires_in": dc.expires_in,
                     "status": "pending"}
    if len(seg) == 5 and seg[:4] == ["api", "accounts", "microsoft",
                                     "device-code"] and method == "GET":
        session = state.logins.get(seg[4])
        if session is None:
            raise _err(404, "login_not_found",
                       f"登录会话不存在或已过期：{seg[4]}")
        return 200, {"login_id": seg[4], **session}
    if seg == ["api", "accounts", "authlib", "metadata"] \
            and method == "POST":
        _require(body, "server_url")
        from . import authlib
        meta = authlib.YggdrasilClient(
            str(body["server_url"])).fetch_metadata()
        return 200, {"server_url": meta.server_url,
                     "server_name": meta.server_name,
                     "implementation_name": meta.implementation_name,
                     "implementation_version": meta.implementation_version,
                     "skin_domains": meta.skin_domains}
    if seg == ["api", "accounts", "authlib", "login"] and method == "POST":
        _require(body, "server_url", "username", "password")
        from . import authlib
        client = authlib.YggdrasilClient(str(body["server_url"]))
        # 密码只用于当次 authenticate，不落盘、不写日志、不回传
        session = client.authenticate(str(body["username"]),
                                      str(body["password"]))
        try:
            profile = session.to_auth_profile(
                role=str(body["role"]) if body.get("role") else None)
        except AuthError as exc:
            if len(session.profiles) > 1 and not body.get("role"):
                raise _err(409, "role_required", str(exc),
                           profiles=session.profiles)
            raise
        account = state.accounts().add(Account(
            kind="authlib", display_name=profile.name, uuid=profile.uuid,
            username=str(body["username"]), server_url=client.server_url))
        state.accounts().tokens.save_refresh_token(json.dumps({
            "access_token": session.access_token,
            "client_token": session.client_token}), key=account.token_key)
        jar = _authlib_jar(cfg)
        state.profiles[account.id] = (
            profile, [authlib.javaagent_arg(jar, client.server_url)])
        return 200, {"account": account_public(account, account.id)}
    if len(seg) == 4 and seg[:2] == ["api", "accounts"] \
            and seg[3] == "activate" and method == "POST":
        account = state.accounts().set_active(seg[2])
        return 200, {"account": account_public(account, account.id),
                     "active": account.id}
    if len(seg) == 4 and seg[:2] == ["api", "accounts"] \
            and seg[3] == "refresh" and method == "POST":
        store = state.accounts()
        account = store.get(seg[2])
        if account is None:
            raise _err(404, "account_not_found", f"账户不存在：{seg[2]}")
        state.profiles.pop(account.id, None)
        _acquire_profile(state, cfg, account)
        active = store.active()
        return 200, {"account": account_public(
            account, active.id if active else ""), "logged_in": True}
    if len(seg) == 3 and seg[:2] == ["api", "accounts"] \
            and method == "DELETE":
        removed = state.accounts().remove(seg[2])
        if removed is None:
            raise _err(404, "account_not_found", f"账户不存在：{seg[2]}")
        state.profiles.pop(removed.id, None)
        return 200, {"deleted": removed.id}
    # ---------------- 游戏 options ----------------
    if seg == ["api", "options"]:
        from .options import load_options, set_options
        root = state.content_root(cfg, _instance_name(query, body))
        if method == "GET":
            options = load_options(root)
            return 200, {
                "values": {k: options.get_typed(k)
                           for k in options.keys()},
                "raw": dict(options.items())}
        if method in ("PUT", "PATCH", "POST"):
            values = body.get("values") if isinstance(
                body.get("values"), dict) else body
            values = {k: v for k, v in (values or {}).items()
                      if k != "instance"}
            count = set_options(root, values)
            options = load_options(root)
            return 200, {"updated": count,
                         "values": {k: options.get_typed(k)
                                    for k in options.keys()}}
    if seg == ["api", "options", "restore"] and method == "POST":
        from .options import restore_backup
        root = state.content_root(cfg, _instance_name(query, body))
        restore_backup(root)
        return 200, {"restored": True}
    # ---------------- 日志 / 崩溃分析 ----------------
    if seg == ["api", "logs"] and method == "GET":
        from .experience import list_logs
        root = state.content_root(cfg, _instance_name(query, body))
        logs = list_logs(root, limit=_int(_q(query, "limit"), 100))
        return 200, {"logs": [{
            "name": Path(log.path).name, "path": log.path,
            "kind": log.kind, "size": log.size,
            "modified_at": log.modified_at} for log in logs]}
    if seg == ["api", "logs", "read"] and method == "GET":
        from .experience import read_log
        root = state.content_root(cfg, _instance_name(query, body))
        path = _resolve_inside(root, _q(query, "path"))
        lines = read_log(path, tail_lines=_int(_q(query, "tail"), 500),
                         keyword=_q(query, "keyword"),
                         level=_q(query, "level"))
        return 200, {"name": path.name, "lines": lines}
    if seg == ["api", "crash", "files"] and method == "GET":
        from .crash import list_crash_files
        root = state.content_root(cfg, _instance_name(query, body))
        files = list_crash_files(root)
        return 200, {"files": [{
            "name": f.path.name, "path": str(f.path), "kind": f.kind,
            "size": f.size, "modified": f.modified} for f in files]}
    if seg in (["api", "crash", "latest"], ["api", "crash", "analyze"]):
        from .crash import analyze_file, analyze_latest, format_report
        root = state.content_root(cfg, _instance_name(query, body))
        if seg[2] == "latest" and method == "GET":
            report = analyze_latest(root)
        elif seg[2] == "analyze" and method == "POST":
            _require(body, "path")
            report = analyze_file(_resolve_inside(root, str(body["path"])))
        else:
            raise _err(404, "not_found", "请求的接口不存在")
        data = to_jsonable(report)
        data["looks_like_crash"] = report.looks_like_crash
        data["summary"] = format_report(report)
        return 200, {"report": data}
    # ---------------- 性能 / JVM 预设 ----------------
    if seg == ["api", "performance"] and method == "GET":
        from .performance import (PRESETS, count_mods, prelaunch_check,
                                  preset_summary, recommend_memory,
                                  system_memory)
        root = state.content_root(cfg, _instance_name(query, body))
        memory = system_memory()
        java = find_java(cfg.java_path)
        version = _q(query, "version") or cfg.selected_version
        return 200, {
            "memory": memory,
            "recommendation": recommend_memory(
                memory.get("total_mb"), memory.get("available_mb"),
                count_mods(root)),
            "memory_mb": cfg.memory_mb,
            "jvm_preset": cfg.jvm_preset,
            "presets": [preset_summary(name, java.major if java else None,
                                       cfg.memory_mb)
                        for name in PRESETS],
            "prelaunch": prelaunch_check(
                cfg, version, java_info=java,
                account=state.accounts().active()).to_dict(),
        }
    if seg == ["api", "performance", "presets"] and method == "GET":
        from .performance import PRESETS, preset_summary
        java_major = _int(_q(query, "java_major"), 0) or None
        return 200, {"presets": [
            preset_summary(name, java_major,
                           _int(_q(query, "memory_mb"), cfg.memory_mb))
            for name in PRESETS], "current": cfg.jvm_preset}
    if seg == ["api", "performance", "preset"] \
            and method in ("PUT", "POST"):
        from .performance import normalize_preset, preset_summary
        if body.get("preset") is not None:
            cfg.jvm_preset = normalize_preset(str(body["preset"]))
        if body.get("memory_mb") is not None:
            cfg.memory_mb = _int(body["memory_mb"], cfg.memory_mb)
        cfg.validate()
        state.save_cfg(cfg)
        java = find_java(cfg.java_path)
        return 200, {"jvm_preset": cfg.jvm_preset,
                     "memory_mb": cfg.memory_mb,
                     "summary": preset_summary(
                         cfg.jvm_preset, java.major if java else None,
                         cfg.memory_mb)}
    # ---------------- 检查更新 ----------------
    if seg == ["api", "update", "check"] and method == "GET":
        from .updater import check_for_update
        check = check_for_update(force=_truthy(_q(query, "force")))
        data = check.to_dict()
        data["download_url"] = check.download_url()
        data["summary"] = check.summary()
        return 200, {"update": data}
    # ---------------- Java ----------------
    if seg == ["api", "java"] and method == "GET":
        from .java_download import SUPPORTED, find_downloaded_java
        java = find_java(cfg.java_path)
        runtimes = cfg.game_path / "runtimes"
        downloaded = {}
        for major in SUPPORTED:
            path = find_downloaded_java(runtimes, major)
            downloaded[str(major)] = str(path) if path else None
        return 200, {
            "found": java is not None,
            "java": to_jsonable(java) if java else None,
            "configured": cfg.java_path,
            "candidates": candidate_paths(cfg.java_path),
            "supported": list(SUPPORTED),
            "downloaded": downloaded}
    if seg == ["api", "java", "probe"] and method == "POST":
        _require(body, "path")
        info = probe_java(str(body["path"]))
        if info is None:
            raise _err(400, "java_probe_failed",
                       f"无法运行该 Java：{body['path']}"
                       "（请确认路径指向 bin/java 可执行文件）")
        return 200, {"java": to_jsonable(info)}
    if seg == ["api", "java", "download"] and method == "POST":
        from .java_download import SUPPORTED
        major = _int(body.get("major"), 0)
        if major not in SUPPORTED:
            raise _err(400, "unsupported_java",
                       f"不支持的 Java 版本：{major or body.get('major')}，"
                       f"可选版本：{'、'.join(str(m) for m in SUPPORTED)}")

        def java_fn(task: Task) -> dict:
            from .java_download import download_java
            path = download_java(major, cfg.game_path / "runtimes",
                                 progress=state.byte_progress_cb(task))
            if body.get("set_config", True) is not False:
                cfg.java_path = str(path)
                state.save_cfg(cfg)
            info = probe_java(str(path))
            return {"major": major, "path": str(path),
                    "java": to_jsonable(info) if info else None}
        task = state.start_task("java-download",
                                f"下载 Java {major}", java_fn)
        return 202, {"task_id": task.id, "status": task.status}
    raise _err(404, "not_found", "请求的接口不存在")


def _resolve_inside(root: Path, raw: str) -> Path:
    """把用户给的路径限制在 root 内（日志/崩溃文件读取防穿越）。"""
    if not raw:
        raise _err(400, "missing_field", "缺少必填字段：path")
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved_root = root.resolve()
    resolved = candidate.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise _err(403, "path_outside_game_dir",
                   "拒绝读取游戏目录之外的文件")
    if not resolved.is_file():
        raise _err(404, "file_not_found", f"文件不存在：{candidate.name}")
    return resolved


# ------------------------------------------------------------------ HTTP 服务

class _Handler(BaseHTTPRequestHandler):
    server_version = f"Aetheris/{__version__}"
    protocol_version = "HTTP/1.1"

    @property
    def state(self) -> ApiState:
        return self.server.state  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):  # 只记方法+路径（无 query/token）
        path = urlsplit(self.path).path
        sys.stderr.write(f"[api] {self.command} {path}\n")

    # ---- 响应工具 ----
    def _send(self, status: int, body: bytes, content_type: str,
              extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        if getattr(self, "_set_token_cookie", False):
            self.send_header(
                "Set-Cookie",
                f"{TOKEN_COOKIE}={self.state.token}; Path=/; HttpOnly; "
                "SameSite=Strict")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status: int, obj) -> None:
        body = json.dumps(to_jsonable(obj), ensure_ascii=False).encode()
        self._send(status, body, "application/json; charset=utf-8")

    def _send_error(self, exc: ApiError) -> None:
        payload = {"error": {"code": exc.code,
                             "message": redact_text(exc.message)}}
        payload.update(exc.data)
        self._send_json(exc.status, payload)

    # ---- 鉴权 ----
    def _query_scope(self, path: str) -> bool:
        """允许 ?token=/cookie 鉴权的范围：静态、截图文件、SSE。

        浏览器/webview 直接导航、<img>、EventSource 都不能设请求头；
        子资源（JS/CSS/chunk）靠 index 下发的 cookie。其余 API 仍须
        X-Aetheris-Token 请求头。
        """
        return self.command in ("GET", "HEAD") and (
            path == "/api/events"
            or not path.startswith("/api/")
            or re.fullmatch(r"/api/screenshots/[^/]+/file", path) is not None)

    def _authorized(self, path: str, query: dict) -> bool:
        token = self.state.token
        if token is None:                      # --no-token 本地调试
            return True
        provided = self.headers.get(TOKEN_HEADER) or ""
        if provided and secrets.compare_digest(provided, token):
            return True
        if not self._query_scope(path):
            return False
        provided = _q(query, "token")
        if provided and secrets.compare_digest(provided, token):
            # 静态导航带 query token 通过 -> 下发 cookie 给子资源用
            if not path.startswith("/api/"):
                self._set_token_cookie = True
            return True
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == TOKEN_COOKIE and value and \
                    secrets.compare_digest(value, token):
                return True
        return False

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        hostname = host.rsplit(":", 1)[0] if ":" in host else host
        return hostname in ("127.0.0.1", "localhost", "[::1]", "")

    # ---- 主处理 ----
    def _handle(self) -> None:
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        try:
            if self.command == "OPTIONS":      # CORS 预检不带 token
                self._send(204, b"", "text/plain", {
                    "Access-Control-Allow-Methods":
                        "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                    "Access-Control-Allow-Headers":
                        f"Content-Type, {TOKEN_HEADER}",
                    "Access-Control-Max-Age": "86400"})
                return
            if not self._host_ok():
                raise _err(403, "forbidden_host",
                           "只允许通过 127.0.0.1/localhost 访问本地 API")
            if not self._authorized(path, query):
                raise _err(401, "unauthorized",
                           "缺少或错误的访问令牌（X-Aetheris-Token）")
            if path == "/api/events" and self.command == "GET":
                self._serve_sse()
                return
            if path.startswith("/api/"):
                body = self._read_body()
                segments = [unquote(s) for s in path.split("/") if s]
                status, obj = dispatch(self.state, self.command,
                                       segments, query, body)
                if isinstance(obj, dict) and "_file" in obj:
                    self._serve_file(Path(obj["_file"]))
                else:
                    self._send_json(status, obj)
                return
            if self.command in ("GET", "HEAD"):
                self._serve_static(path)
                return
            raise _err(404, "not_found", "请求的接口不存在")
        except ApiError as exc:
            self._safe_send_error(exc)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # 统一错误格式，message 中文
            self._safe_send_error(_map_exception(exc))

    def _safe_send_error(self, exc: ApiError) -> None:
        try:
            self._send_error(exc)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _read_body(self) -> dict:
        length = _int(self.headers.get("Content-Length"), 0)
        if length <= 0:
            return {}
        if length > _MAX_BODY:
            raise _err(413, "body_too_large", "请求体过大（上限 1MB）")
        raw = self.rfile.read(length)
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise _err(400, "invalid_json", "请求体不是合法的 JSON")
        if not isinstance(data, dict):
            raise _err(400, "invalid_json", "请求体应为 JSON 对象")
        return data

    # ---- SSE ----
    def _serve_sse(self) -> None:
        sub, replay = self.state.subscribe()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            def emit(event: str, payload: dict) -> None:
                data = json.dumps(to_jsonable(payload),
                                  ensure_ascii=False)
                self.wfile.write(f"event: {event}\ndata: {data}\n\n"
                                 .encode())
                self.wfile.flush()

            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            for event, payload in replay:
                emit(event, payload)
            while True:
                try:
                    event, payload = sub.get(timeout=15)
                    emit(event, payload)
                except queue.Empty:
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self.state.unsubscribe(sub)

    # ---- 静态文件 / 图片 ----
    def _serve_file(self, path: Path) -> None:
        if not path.is_file():
            raise _err(404, "file_not_found", f"文件不存在：{path.name}")
        content_type = mimetypes.guess_type(path.name)[0] \
            or "application/octet-stream"
        self._send(200, path.read_bytes(), content_type,
                   {"Cache-Control": "no-cache"})

    def _serve_static(self, path: str) -> None:
        dist = self.state.static_dir
        # index 也必须 resolve：临时目录在 macOS 是 /var -> /private/var
        # 符号链接、Windows 是 8.3 短名，未 resolve 的 index 与
        # resolve 后的 dist 不在同一路径形态下，根路径会被误判穿越 403。
        index = (dist / "index.html").resolve()
        if not index.is_file():
            raise _err(404, "frontend_not_built",
                       "前端尚未构建（frontend/dist/index.html 不存在），"
                       "请先构建前端或通过 API 接口访问。")
        relative = path.lstrip("/")
        candidate = (dist / relative).resolve() if relative else index
        dist_resolved = dist.resolve()
        if candidate != dist_resolved \
                and dist_resolved not in candidate.parents:
            raise _err(403, "path_traversal", "拒绝访问静态目录之外的路径")
        if candidate.is_file():
            target = candidate
        elif "." in Path(relative).name:
            raise _err(404, "not_found", f"静态文件不存在：{relative}")
        else:
            target = index                     # SPA fallback
        content_type = mimetypes.guess_type(target.name)[0] \
            or "application/octet-stream"
        if target.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        cache = "no-cache" if target == index \
            else "public, max-age=3600"
        self._send(200, target.read_bytes(), content_type,
                   {"Cache-Control": cache})

    do_GET = _handle
    do_POST = _handle
    do_PUT = _handle
    do_PATCH = _handle
    do_DELETE = _handle
    do_HEAD = _handle
    do_OPTIONS = _handle


def _map_exception(exc: Exception) -> ApiError:
    """核心模块异常 -> 统一错误格式（保留其中文 message）。"""
    message = redact_text(str(exc)) or exc.__class__.__name__
    if isinstance(exc, ClientIdNotConfigured):
        return _err(409, "client_id_not_configured", message)
    if isinstance(exc, AuthError):
        return _err(409, "auth_failed", message)
    if isinstance(exc, FileNotFoundError):
        return _err(404, "not_found", message)
    if isinstance(exc, FileExistsError):
        return _err(409, "already_exists", message)
    if isinstance(exc, PermissionError):
        return _err(403, "permission_denied", message)
    if isinstance(exc, (ValueError, IsADirectoryError)):
        return _err(400, "bad_request", message)
    if isinstance(exc, RuntimeError):
        return _err(409, "operation_failed", message)
    return _err(500, "internal_error", f"服务器内部错误：{message}")


class ApiServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, state: ApiState):
        self.state = state
        super().__init__(address, _Handler)


def make_server(port: int = 0, token: str | None = None,
                static_dir: str | Path | None = None,
                config_path: str | Path | None = None) -> ApiServer:
    """建服务（绑 127.0.0.1；port=0 随机端口，token=None 无鉴权）。"""
    state = ApiState(token=token, static_dir=static_dir,
                     config_path=config_path)
    return ApiServer(("127.0.0.1", int(port)), state)


def _watch_stdin_eof(server: ApiServer) -> None:
    """stdin EOF 时关服务（Tauri 关壳防 sidecar 孤儿）。

    仅当 stdin 存在且不是 tty 时监听：终端手动跑 serve 时 stdin 是
    tty，不监听，用户 Ctrl+C 退出即可；Tauri 以管道持有 stdin，
    关壳时关管道触发 EOF。stdin 为 None（无控制台打包）不监听，
    避免一启动就误退。
    """
    stdin = sys.stdin
    if stdin is None:
        return
    try:
        if stdin.isatty():
            return
    except Exception:
        return

    def watch() -> None:
        try:
            while stdin.read(4096):
                pass
        except Exception:
            pass
        server.shutdown()

    threading.Thread(target=watch, daemon=True,
                     name="aetheris-stdin-watch").start()


def serve(port: int = 0, token: str | None = None,
          static_dir: str | Path | None = None,
          stdin_watch: bool = True, on_ready=None) -> int:
    """启动服务并阻塞；stdout 第一行打印 {"port":N,"token":"..."}。

    on_ready(port, token) 在开始监听后回调（无参数入口用它打开浏览器）；
    stdin_watch 见 _watch_stdin_eof（--no-stdin-watch 可关）。
    无控制台打包时 stdout 可能为 None，握手行打印失败不影响服务。
    """
    server = make_server(port=port, token=token, static_dir=static_dir)
    actual_port = server.server_address[1]
    try:
        print(json.dumps({"port": actual_port, "token": token or ""}),
              flush=True)
    except Exception:
        pass
    if stdin_watch:
        _watch_stdin_eof(server)
    if on_ready is not None:
        try:
            on_ready(actual_port, token or "")
        except Exception as exc:
            sys.stderr.write(f"[api] on_ready 回调失败：{exc}\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="aetheris serve",
        description="启动本地 API 服务（127.0.0.1，供 Tauri 前端调用）")
    parser.add_argument("--port", type=int, default=0,
                        help="监听端口（默认 0 = 随机端口）")
    parser.add_argument("--token", default="",
                        help="访问令牌（默认随机生成并打印到 stdout）")
    parser.add_argument("--no-token", action="store_true",
                        help="关闭鉴权（仅本地调试，勿在正式环境使用）")
    parser.add_argument("--static-dir", default="",
                        help="前端静态目录（默认 frontend/dist）")
    parser.add_argument("--no-stdin-watch", action="store_true",
                        help="不监听 stdin EOF 退出（默认仅 stdin 非 "
                             "tty 时监听，Tauri 关壳防孤儿）")
    args = parser.parse_args(argv)
    if args.no_token:
        token = None
    else:
        token = args.token or secrets.token_urlsafe(32)
    return serve(port=args.port, token=token,
                 static_dir=args.static_dir or None,
                 stdin_watch=not args.no_stdin_watch)


if __name__ == "__main__":
    raise SystemExit(main())

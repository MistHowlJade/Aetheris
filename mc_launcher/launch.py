"""构造 classpath 与启动命令，并用 subprocess 启动游戏。"""
from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path
from typing import Callable

from . import LAUNCHER_NAME, __version__
from .auth import AuthProfile
from .config import LauncherConfig
from .installer import client_jar_path, collect_library_items, version_dir
from .rules import current_platform, evaluate_rules


def classpath_separator(os_name: str) -> str:
    return ";" if os_name == "windows" else ":"


def build_classpath(version_json: dict, game_dir: Path, version_id: str,
                    os_name: str | None = None, arch: str | None = None) -> list[str]:
    os_name, arch = (os_name, arch) if os_name and arch else current_platform()
    libs, _ = collect_library_items(version_json, game_dir, os_name, arch)
    entries = [str(item.dest) for item in libs]
    entries.append(str(client_jar_path(game_dir, version_id)))
    return entries


def expand_arguments(arg_list: list, variables: dict[str, str],
                     os_name: str, arch: str,
                     features: dict | None = None) -> list[str]:
    """展开 arguments.jvm / arguments.game（含 rules 与 ${变量}）。"""
    out: list[str] = []
    for item in arg_list or []:
        if isinstance(item, str):
            values = [item]
        elif isinstance(item, dict):
            if not evaluate_rules(item.get("rules"), os_name, arch,
                                  features=features):
                continue
            value = item.get("value", [])
            values = [value] if isinstance(value, str) else list(value)
        else:
            continue
        for value in values:
            expanded = value
            for key, replacement in variables.items():
                expanded = expanded.replace("${" + key + "}", replacement)
            out.append(expanded)
    return out


def build_launch_command(version_json: dict, config: LauncherConfig,
                         profile: AuthProfile, java_path: str,
                         os_name: str | None = None,
                         arch: str | None = None,
                         server: str | None = None,
                         game_directory: str | Path | None = None,
                         extra_jvm_args: list[str] | None = None,
                         java_major: int | None = None) -> list[str]:
    """server 非空时追加一键加入参数（直连该服务器，见 servers.quick_join_args）。

    game_directory（版本隔离）：--gameDir 指向它（mods/saves 等落点），
    而 versions/libraries/assets 仍在 config.game_dir 基础目录。
    extra_jvm_args：额外 JVM 参数（如 authlib-injector 的 -javaagent），
    插在内存参数之后、版本 arguments.jvm 之前。
    config.jvm_preset（v0.14）：JVM 预设参数插在内存参数之后、
    用户自定义 jvm_args 之前（用户参数可覆盖预设）；java_major 用于
    预设的 Java 版本适配（ZGC 需 15+ 等），未知时按现代 Java 处理。"""
    os_name, arch = (os_name, arch) if os_name and arch else current_platform()
    game_dir = config.game_path
    version_id = version_json.get("id") or config.selected_version
    natives_dir = version_dir(game_dir, version_id) / "natives"
    assets_dir = game_dir / "assets"
    asset_index_id = (version_json.get("assetIndex") or {}).get("id", "")
    # 极旧版本把 assets 直接放在 resources/，用 virtual 标记区分
    if (version_json.get("assets") and not asset_index_id):
        asset_index_id = version_json["assets"]
    classpath = classpath_separator(os_name).join(
        build_classpath(version_json, game_dir, version_id, os_name, arch))

    variables = {
        "auth_player_name": profile.name,
        "version_name": version_id,
        "game_directory": str(Path(game_directory).expanduser()) if game_directory else str(game_dir),
        "assets_root": str(assets_dir),
        "assets_index_name": asset_index_id,
        "auth_uuid": profile.uuid,
        "auth_access_token": profile.access_token,
        "auth_session": profile.access_token,
        "user_type": profile.user_type,
        "version_type": version_json.get("type", "release"),
        "natives_directory": str(natives_dir),
        "launcher_name": LAUNCHER_NAME,
        "launcher_version": __version__,
        "classpath": classpath,
        "resolution_width": str(config.window_width),
        "resolution_height": str(config.window_height),
        "auth_xuid": profile.xuid or "0",
        "clientid": config.effective_client_id(),
        "user_properties": "{}",
        "game_assets": str(assets_dir),
    }
    features = {"has_custom_resolution": True}

    command: list[str] = [java_path,
                          f"-Xmx{config.memory_mb}M",
                          f"-Xms{min(config.memory_mb, 512)}M"]
    preset = getattr(config, "jvm_preset", "default")
    if preset and preset != "default":
        from .performance import preset_args
        preset_list, _warnings = preset_args(
            preset, java_major, config.memory_mb)
        command += preset_list
    if config.jvm_args.strip():
        command += shlex.split(config.jvm_args, posix=(os_name != "windows"))
    if extra_jvm_args:
        command += list(extra_jvm_args)

    arguments = version_json.get("arguments") or {}
    if arguments.get("jvm"):
        command += expand_arguments(arguments["jvm"], variables,
                                    os_name, arch, features)
    else:  # 旧版默认 JVM 参数
        command += [f"-Djava.library.path={natives_dir}", "-cp", classpath]

    main_class = version_json.get("mainClass", "net.minecraft.client.main.Main")
    command.append(main_class)

    if arguments.get("game"):
        command += expand_arguments(arguments["game"], variables,
                                    os_name, arch, features)
    elif version_json.get("minecraftArguments"):  # 1.12 及更早
        command += expand_arguments(
            shlex.split(version_json["minecraftArguments"]),
            variables, os_name, arch, features)
    if server:
        from .servers import quick_join_args
        command += quick_join_args(server, version_id)
    return command


def mask_command(command: list[str], profile: AuthProfile | None = None) -> str:
    """打印命令时隐藏 access token。"""
    masked = []
    for part in command:
        if profile and profile.access_token and profile.access_token in part:
            part = part.replace(profile.access_token, "***")
        masked.append(part)
    return " ".join(shlex.quote(p) for p in masked)


def launch_game(command: list[str], game_dir: Path,
                on_line: Callable[[str], None] | None = None,
                on_start: Callable | None = None,
                version: str = "", instance: str = "",
                account: str = "") -> int:
    """启动游戏并把 stdout/stderr 转发到回调与日志文件，返回退出码。

    v0.14 进程管理：启动后把 GameProcess 交给 on_start 回调
    （GUI 强制结束/运行时间显示），并登记到 processes.json 供
    CLI `process list/kill` 查看；退出时自动注销。登记只含
    PID/版本/实例/账户名/java 路径，绝不含完整命令与 token。"""
    game_dir = Path(game_dir)
    log_dir = game_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "mc-launcher-latest.log"
    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with open(log_path, "w", encoding="utf-8", errors="replace") as log_fh:
        proc = subprocess.Popen(
            command, cwd=str(game_dir), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", creationflags=creationflags)
        assert proc.stdout is not None
        game_process = None
        try:
            from .performance import GameProcess, ProcessRegistry
            game_process = GameProcess(
                proc, version=version, instance=instance,
                account=account, registry=ProcessRegistry())
            if on_start is not None:
                on_start(game_process)
        except Exception:
            game_process = None  # 进程跟踪失败不影响游戏
        try:
            return _pump_output(proc, log_fh, on_line)
        finally:
            if game_process is not None:
                game_process._unregister()


def _pump_output(proc, log_fh, on_line) -> int:
    for line in proc.stdout:
        line = line.rstrip("\n")
        log_fh.write(line + "\n")
        log_fh.flush()
        if on_line:
            on_line(line)
    proc.stdout.close()
    return proc.wait()

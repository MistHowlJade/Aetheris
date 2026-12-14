"""桌面快捷方式创建（v0.15）：指向启动器或指定实例/服务器快速启动。

- Windows：优先生成 .lnk（经 PowerShell WScript.Shell COM，无需
  pywin32）；PowerShell 不可用时回退 .bat 批处理（同样双击可用）。
  另可生成 .url（指向 Release/项目页，纯文本）。
- macOS：.command 可执行脚本（双击在终端运行）；应用别名需已有
  .app 包，源码版无 .app 时诚实说明并用 .command。
- Linux：.desktop 文件（Desktop Entry 规范，含 Exec 引号转义），
  放桌面并尽量设可执行位（部分桌面环境仍需右键「允许启动」）。

快捷方式只含启动命令（实例名/服务器地址），不含账号/token；
启动时仍走正常正版登录流程。
"""
from __future__ import annotations

import os
import platform
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


class ShortcutError(RuntimeError):
    pass


@dataclass
class ShortcutResult:
    path: Path
    kind: str                    # lnk / bat / url / command / desktop
    command: list
    note: str = ""

    def summary(self) -> str:
        text = f"快捷方式已创建：{self.path}（{self.kind}）"
        return text + (f"\n{self.note}" if self.note else "")


def launcher_command(instance: str = "", server: str = "",
                     version: str = "",
                     executable: str | None = None) -> list[str]:
    """构造快捷方式要执行的命令。

    打包版（PyInstaller frozen）：直接用当前 exe；
    源码版：<python> -m mc_launcher。
    无实例/服务器/版本 → 打开 GUI；否则 CLI launch 直达
    （版本可省略：launch 会按实例/已选版本解析）。"""
    if executable:
        base = [executable]
    elif getattr(sys, "frozen", False):
        base = [sys.executable]
    else:
        base = [sys.executable or "python3", "-m", "mc_launcher"]
    if not (instance or server or version):
        return base
    cmd = base + ["launch"]
    if version:
        cmd.append(version)
    if instance:
        cmd += ["--instance", instance]
    if server:
        cmd += ["--server", server]
    return cmd


def default_desktop_dir(system: str | None = None) -> Path:
    system = system or platform.system()
    if system == "Windows":
        return Path.home() / "Desktop"
    if system == "Darwin":
        return Path.home() / "Desktop"
    xdg = os.environ.get("XDG_DESKTOP_DIR")
    if xdg:
        return Path(xdg).expanduser()
    # 解析 ~/.config/user-dirs.dirs 里的 XDG_DESKTOP_DIR
    try:
        text = (Path.home() / ".config" / "user-dirs.dirs").read_text(
            encoding="utf-8", errors="replace")
        match = re.search(r'XDG_DESKTOP_DIR="([^"]+)"', text)
        if match:
            return Path(match.group(1).replace("$HOME", str(Path.home())))
    except OSError:
        pass
    return Path.home() / "Desktop"


def sanitize_shortcut_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", str(name or "")).strip()
    cleaned = cleaned.strip(". ")
    if not cleaned:
        raise ShortcutError("快捷方式名称不能为空")
    if cleaned.lower() in ("con", "prn", "aux", "nul"):
        cleaned += "_"
    return cleaned[:80]


def _quote_windows(arg: str) -> str:
    if arg and not re.search(r'[\s"]', arg):
        return arg
    return '"' + arg.replace('"', '\\"') + '"'


def windows_bat_content(command: list[str], working_dir: str = "") -> str:
    lines = ["@echo off", "chcp 65001 >nul"]
    if working_dir:
        lines.append(f'cd /d "{working_dir}"')
    lines.append(" ".join(_quote_windows(a) for a in command))
    lines.append("if errorlevel 1 pause")
    return "\r\n".join(lines) + "\r\n"


def windows_url_content(url: str) -> str:
    if not re.match(r"^https?://", url or ""):
        raise ShortcutError("URL 快捷方式只支持 http/https 地址")
    return f"[InternetShortcut]\r\nURL={url}\r\n"


def macos_command_content(command: list[str],
                          working_dir: str = "") -> str:
    lines = ["#!/bin/zsh"]
    if working_dir:
        lines.append(f"cd {shlex.quote(working_dir)} || exit 1")
    lines.append("exec " + " ".join(shlex.quote(a) for a in command))
    return "\n".join(lines) + "\n"


def linux_desktop_content(name: str, command: list[str],
                          working_dir: str = "",
                          comment: str = "") -> str:
    def esc_exec(arg: str) -> str:
        # Desktop Entry Exec：含特殊字符时双引号包裹并转义 " ` $ \
        if re.search(r'[\s"\'\\><~|&;$*?#()\[\]{}]', arg) or not arg:
            return '"' + re.sub(r'(["`$\\])', r"\\\1", arg) + '"'
        return arg.replace("%", "%%")
    lines = ["[Desktop Entry]", "Type=Application",
             f"Name={name}", f"Exec={' '.join(esc_exec(a) for a in command)}",
             "Terminal=false", "Categories=Game;"]
    if comment:
        lines.append(f"Comment={comment}")
    if working_dir:
        lines.append(f"Path={working_dir}")
    return "\n".join(lines) + "\n"


def _create_windows_lnk(path: Path, command: list[str],
                        working_dir: str, description: str) -> bool:
    """经 PowerShell COM 建 .lnk；失败返回 False 由调用方回退 .bat。"""
    target = command[0]
    arguments = " ".join(_quote_windows(a) for a in command[1:])

    def ps_quote(text: str) -> str:
        return "'" + str(text).replace("'", "''") + "'"
    script = (
        "$s=(New-Object -ComObject WScript.Shell)"
        f".CreateShortcut({ps_quote(str(path))});"
        f"$s.TargetPath={ps_quote(target)};"
        f"$s.Arguments={ps_quote(arguments)};"
        f"$s.WorkingDirectory={ps_quote(working_dir or str(Path(target).parent))};"
        f"$s.Description={ps_quote(description)};"
        "$s.Save()")
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-Command", script],
            capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and path.is_file()


def create_shortcut(name: str = "Aetheris 启动器", instance: str = "",
                    server: str = "", version: str = "",
                    dest_dir: str | Path | None = None,
                    system: str | None = None,
                    executable: str | None = None,
                    working_dir: str = "",
                    overwrite: bool = False) -> ShortcutResult:
    """在桌面（或 dest_dir）创建快捷方式。system 可注入便于测试。"""
    system = system or platform.system()
    clean = sanitize_shortcut_name(name)
    dest = Path(dest_dir).expanduser() if dest_dir \
        else default_desktop_dir(system)
    command = launcher_command(instance, server, version, executable)
    description = "Aetheris 启动器" + (f"（实例 {instance}）" if instance else "")
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ShortcutError(f"无法创建目录 {dest}：{exc}") from exc

    def claim(path: Path) -> Path:
        if path.exists() and not overwrite:
            raise ShortcutError(
                f"快捷方式已存在：{path}（加 --overwrite 覆盖）")
        return path

    try:
        if system == "Windows":
            lnk = claim(dest / f"{clean}.lnk")
            if _create_windows_lnk(lnk, command, working_dir, description):
                return ShortcutResult(lnk, "lnk", command)
            bat = claim(dest / f"{clean}.bat") if not lnk.exists() \
                else dest / f"{clean}.bat"
            bat.write_text(windows_bat_content(command, working_dir),
                           encoding="utf-8")
            return ShortcutResult(
                bat, "bat", command,
                note="PowerShell 创建 .lnk 失败，已回退为 .bat 批处理"
                     "（双击同样可启动）。")
        if system == "Darwin":
            path = claim(dest / f"{clean}.command")
            path.write_text(macos_command_content(command, working_dir),
                            encoding="utf-8")
            path.chmod(0o755)
            return ShortcutResult(
                path, "command", command,
                note="macOS 应用别名需要已有 .app 包；源码版用 "
                     ".command 脚本（双击在终端中启动）。")
        path = claim(dest / f"{clean}.desktop")
        path.write_text(linux_desktop_content(
            clean, command, working_dir, description), encoding="utf-8")
        path.chmod(0o755)
        return ShortcutResult(
            path, "desktop", command,
            note="部分桌面环境需右键快捷方式选择「允许启动」"
                 "（Allow Launching）后才显示图标。")
    except OSError as exc:
        raise ShortcutError(f"创建快捷方式失败：{exc}") from exc


def create_url_shortcut(name: str, url: str,
                        dest_dir: str | Path | None = None,
                        overwrite: bool = False) -> ShortcutResult:
    clean = sanitize_shortcut_name(name)
    dest = Path(dest_dir).expanduser() if dest_dir \
        else default_desktop_dir()
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"{clean}.url"
    if path.exists() and not overwrite:
        raise ShortcutError(f"快捷方式已存在：{path}（加 --overwrite 覆盖）")
    path.write_text(windows_url_content(url), encoding="utf-8")
    return ShortcutResult(path, "url", [url])

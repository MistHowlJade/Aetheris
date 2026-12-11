"""Mojang version JSON 的 rules 判断（libraries / arguments 共用）。"""
from __future__ import annotations

import platform
import re
import sys


def mojang_os_name(system: str | None = None) -> str:
    system = (system or platform.system()).lower()
    if system.startswith("win"):
        return "windows"
    if system in ("darwin", "macos", "osx"):
        return "osx"
    return "linux"


def mojang_arch(machine: str | None = None) -> str:
    machine = (machine or platform.machine()).lower()
    if machine in ("x86_64", "amd64"):
        return "x86_64"
    if machine in ("aarch64", "arm64"):
        return "arm64"
    if machine in ("i386", "i686", "x86"):
        return "x86"
    return machine


def _os_matches(os_rule: dict, os_name: str, arch: str,
                os_version: str | None) -> bool:
    if "name" in os_rule and os_rule["name"] != os_name:
        return False
    if "arch" in os_rule and os_rule["arch"] != arch:
        return False
    if "version" in os_rule:
        version = os_version if os_version is not None else platform.release()
        try:
            if not re.search(os_rule["version"], version):
                return False
        except re.error:
            return False
    return True


def evaluate_rules(rules: list[dict] | None, os_name: str | None = None,
                   arch: str | None = None, os_version: str | None = None,
                   features: dict | None = None) -> bool:
    """按 Mojang 语义求值：无 rules 默认允许；逐条匹配，最后一条命中的 action 生效。

    features 默认全部 False（如 is_demo_user、has_custom_resolution），
    调用方传入 True 时对应规则才可能命中。
    """
    if not rules:
        return True
    os_name = os_name or mojang_os_name()
    arch = arch or mojang_arch()
    features = features or {}
    allowed = False
    for rule in rules:
        action = rule.get("action", "allow")
        os_rule = rule.get("os")
        if os_rule and not _os_matches(os_rule, os_name, arch, os_version):
            continue
        feat_rule = rule.get("features") or {}
        if any(bool(features.get(k, False)) != bool(v)
               for k, v in feat_rule.items()):
            continue
        allowed = action == "allow"
    return allowed


def current_platform() -> tuple[str, str]:
    return mojang_os_name(), mojang_arch()

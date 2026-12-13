"""authlib-injector 外置登录（合法 Yggdrasil 服务器）。

只支持用户自填的、合法运营的 Yggdrasil 认证服务器（如 LittleSkin
等皮肤站/社区服务器）：元数据获取、authenticate/refresh/validate、
角色选择、启动时 -javaagent 注入 authlib-injector。明确不支持
离线/盗版绕过：没有服务器账号就无法登录，密码只用于当次
authenticate 请求、绝不落盘/写日志，access token 仅内存或 keyring。
"""
from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid as _uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .auth import AuthError, AuthProfile
from .download import USER_AGENT, download_file, fetch_json

AUTHLIB_LATEST_URL = "https://authlib-injector.yushi.moe/artifact/latest.json"

# http(method, url, headers, body) -> (status, parsed_json)
HttpFunc = Callable[[str, str, dict, "bytes | None"], "tuple[int, dict]"]


def normalize_server_url(url: str) -> str:
    """校验并规范化 Yggdrasil API 根地址。

    要求 https（localhost/127.0.0.1 本地调试允许 http）；去掉尾斜杠。
    """
    url = str(url or "").strip().rstrip("/")
    if not url:
        raise ValueError("请填写外置登录服务器地址（Yggdrasil API 根地址，"
                         "如 https://littleskin.cn/api/yggdrasil）")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"服务器地址不合法：{url}（需 http(s):// 开头）")
    if parts.scheme == "http" and parts.hostname not in (
            "localhost", "127.0.0.1", "::1"):
        raise ValueError(
            "外置登录服务器必须使用 https（密码与 token 不能明文传输）；"
            f"收到 http 地址：{url}")
    return url


@dataclass
class YggdrasilMetadata:
    server_url: str
    server_name: str = ""
    implementation_name: str = ""
    implementation_version: str = ""
    skin_domains: list = field(default_factory=list)
    raw: dict = field(default_factory=dict)

    def summary(self) -> str:
        name = self.server_name or self.implementation_name or "未知服务器"
        return (f"{name}（{self.server_url}）"
                + (f"，实现 {self.implementation_name} "
                   f"{self.implementation_version}" if self.implementation_name
                   else ""))


def parse_metadata(server_url: str, data: dict) -> YggdrasilMetadata:
    """解析 authlib-injector API 根元数据，纯函数。"""
    meta = (data or {}).get("meta") or {}
    if not meta and not (data or {}).get("skinDomains"):
        raise AuthError(
            f"{server_url} 返回的内容不像 Yggdrasil/authlib-injector "
            "服务器元数据（缺 meta 字段），请确认地址是 API 根地址。")
    return YggdrasilMetadata(
        server_url=server_url,
        server_name=str(meta.get("serverName") or ""),
        implementation_name=str(meta.get("implementationName") or ""),
        implementation_version=str(meta.get("implementationVersion") or ""),
        skin_domains=list((data or {}).get("skinDomains") or []),
        raw=data or {})


@dataclass
class YggdrasilSession:
    access_token: str
    client_token: str
    profiles: list = field(default_factory=list)   # [{id, name}]
    selected: dict | None = None                   # {id, name}

    def to_auth_profile(self, role: str | None = None) -> AuthProfile:
        """选角色生成启动用 AuthProfile；多角色未选时明确报错列出选项。"""
        chosen = None
        if role:
            chosen = next((p for p in self.profiles
                           if role in (p.get("id"), p.get("name"))), None)
            if chosen is None:
                raise AuthError(
                    f"角色不存在：{role}（可选："
                    + "、".join(p.get("name", "") for p in self.profiles) + "）")
        else:
            chosen = self.selected or (
                self.profiles[0] if len(self.profiles) == 1 else None)
        if chosen is None:
            if not self.profiles:
                raise AuthError("该外置账号下没有角色，请先到服务器网站创建角色。")
            raise AuthError(
                "该账号有多个角色，请选择一个："
                + "、".join(p.get("name", "") for p in self.profiles))
        return AuthProfile(name=chosen.get("name", ""),
                           uuid=chosen.get("id", ""),
                           access_token=self.access_token,
                           user_type="mojang")


def _default_http(method: str, url: str, headers: dict,
                  body: bytes | None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, json.loads(raw or "{}") if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw or "{}")
        except json.JSONDecodeError:
            return exc.code, {"error": raw[:200]}


class YggdrasilClient:
    """Yggdrasil 认证客户端（authserver 端点挂在 API 根之下）。"""

    def __init__(self, server_url: str, http: HttpFunc | None = None):
        self.server_url = normalize_server_url(server_url)
        self.http = http or _default_http

    def _post(self, path: str, payload: dict) -> tuple[int, dict]:
        body = json.dumps(payload).encode()
        return self.http("POST", f"{self.server_url}{path}",
                         {"Content-Type": "application/json",
                          "User-Agent": USER_AGENT}, body)

    @staticmethod
    def _error(action: str, status: int, data: dict) -> AuthError:
        detail = ""
        if isinstance(data, dict):
            detail = str(data.get("errorMessage") or data.get("error") or "")
        return AuthError(f"外置登录{action}失败（HTTP {status}）"
                         f"{'：' + detail if detail else ''}")

    def fetch_metadata(self) -> YggdrasilMetadata:
        status, data = self.http(
            "GET", self.server_url, {"User-Agent": USER_AGENT}, None)
        if status != 200:
            raise self._error("获取服务器元数据", status, data)
        return parse_metadata(self.server_url, data)

    @staticmethod
    def _session_from(data: dict, client_token: str) -> YggdrasilSession:
        profiles = [{"id": p.get("id", ""), "name": p.get("name", "")}
                    for p in data.get("availableProfiles") or []
                    if isinstance(p, dict)]
        selected = data.get("selectedProfile")
        if isinstance(selected, dict) and selected.get("id"):
            selected = {"id": selected["id"], "name": selected.get("name", "")}
            if not profiles:
                profiles = [selected]
        else:
            selected = None
        return YggdrasilSession(
            access_token=str(data.get("accessToken") or ""),
            client_token=str(data.get("clientToken") or client_token),
            profiles=profiles, selected=selected)

    def authenticate(self, username: str, password: str,
                     client_token: str | None = None) -> YggdrasilSession:
        """账号密码登录。密码只用于本次请求，不保存、不记录。"""
        if not str(username or "").strip():
            raise ValueError("请填写外置登录用户名/邮箱")
        if not password:
            raise ValueError("请填写外置登录密码")
        client_token = client_token or _uuid.uuid4().hex
        status, data = self._post("/authserver/authenticate", {
            "username": username, "password": password,
            "clientToken": client_token, "requestUser": True,
            "agent": {"name": "Minecraft", "version": 1},
        })
        if status != 200 or not data.get("accessToken"):
            raise self._error("authenticate", status, data)
        return self._session_from(data, client_token)

    def refresh(self, access_token: str, client_token: str,
                selected_profile: dict | None = None) -> YggdrasilSession:
        payload: dict = {"accessToken": access_token,
                         "clientToken": client_token, "requestUser": True}
        if selected_profile:
            payload["selectedProfile"] = selected_profile
        status, data = self._post("/authserver/refresh", payload)
        if status != 200 or not data.get("accessToken"):
            raise self._error("refresh", status, data)
        return self._session_from(data, client_token)

    def validate(self, access_token: str, client_token: str = "") -> bool:
        payload: dict = {"accessToken": access_token}
        if client_token:
            payload["clientToken"] = client_token
        status, _ = self._post("/authserver/validate", payload)
        return status == 204

    def invalidate(self, access_token: str, client_token: str) -> bool:
        status, _ = self._post("/authserver/invalidate", {
            "accessToken": access_token, "clientToken": client_token})
        return status == 204

    def signout(self, username: str, password: str) -> bool:
        status, data = self._post("/authserver/signout", {
            "username": username, "password": password})
        if status != 204:
            raise self._error("signout", status, data)
        return True


# ------------------------------------------------- authlib-injector jar

def parse_latest_artifact(data: dict) -> dict:
    """解析 authlib-injector latest.json，纯函数。"""
    download_url = str((data or {}).get("download_url") or "")
    version = str((data or {}).get("version") or "")
    sha256 = str(((data or {}).get("checksums") or {}).get("sha256") or "")
    if not download_url or not version:
        raise AuthError("authlib-injector 最新版本元数据不完整"
                        "（缺 download_url/version）")
    return {"version": version, "download_url": download_url,
            "sha256": sha256,
            "build_number": (data or {}).get("build_number")}


def fetch_latest_artifact() -> dict:
    return parse_latest_artifact(fetch_json(AUTHLIB_LATEST_URL))


def verify_sha256(path: Path, expected: str) -> bool:
    if not expected:
        return True
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest().lower() == expected.lower()


def download_authlib_injector(game_dir: Path, artifact: dict | None = None,
                              progress=None) -> Path:
    """下载 authlib-injector jar 到 game_dir/authlib-injector/ 并校验 sha256。

    已存在且校验通过则复用；校验失败删除并报错（不注入来路不明 jar）。
    """
    artifact = artifact or fetch_latest_artifact()
    dest = (Path(game_dir) / "authlib-injector"
            / f"authlib-injector-{artifact['version']}.jar")
    if dest.is_file() and verify_sha256(dest, artifact.get("sha256", "")):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    download_file(artifact["download_url"], dest, progress=progress)
    if not verify_sha256(dest, artifact.get("sha256", "")):
        dest.unlink(missing_ok=True)
        raise AuthError("authlib-injector jar sha256 校验失败，已删除；"
                        "请检查网络/镜像后重试。")
    return dest


def javaagent_arg(jar_path: str | Path, server_url: str) -> str:
    """启动参数：-javaagent:<jar>=<Yggdrasil API 根地址>。"""
    return f"-javaagent:{jar_path}={normalize_server_url(server_url)}"

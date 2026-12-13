"""Microsoft 正版登录：OAuth 设备码 -> Xbox Live -> XSTS -> Minecraft Services。

- 需要使用者自己在 Azure 注册应用并填入 Client ID（见 README），代码不硬编码凭据。
- access token 只保存在内存；refresh token 仅在系统 keyring 可用时存入 keyring，
  否则不持久化（下次启动重新走设备码登录）。任何 token 都不写日志。
- 不实现离线 / 盗版绕过：没有正版 profile 就不能启动游戏。
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

DEVICE_CODE_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/devicecode"
TOKEN_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
XBL_URL = "https://user.auth.xboxlive.com/user/authenticate"
XSTS_URL = "https://xsts.auth.xboxlive.com/xsts/authorize"
MC_LOGIN_URL = "https://api.minecraftservices.com/authentication/login_with_xbox"
MC_PROFILE_URL = "https://api.minecraftservices.com/minecraft/profile"
MC_ENTITLEMENTS_URL = "https://api.minecraftservices.com/entitlements/mcstore"
SCOPE = "XboxLive.signin offline_access"
KEYRING_SERVICE = "mc-launcher"

# http(method, url, headers, body_bytes) -> (status, parsed_json)
HttpFunc = Callable[[str, str, dict, "bytes | None"], "tuple[int, dict]"]


class AuthError(RuntimeError):
    pass


class ClientIdNotConfigured(AuthError):
    pass


@dataclass
class AuthProfile:
    name: str
    uuid: str
    access_token: str
    user_type: str = "msa"
    xuid: str = ""

    def masked(self) -> str:
        return f"{self.name} ({self.uuid})"


@dataclass
class DeviceCode:
    user_code: str
    verification_uri: str
    device_code: str
    interval: int = 5
    expires_in: int = 900


def _default_http(method: str, url: str, headers: dict,
                  body: bytes | None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw or "{}")
        except json.JSONDecodeError:
            return exc.code, {"error": raw[:200]}


class TokenStore:
    """refresh token 存储：优先系统 keyring；不可用则不持久化。"""

    def __init__(self) -> None:
        self._keyring = None
        try:
            import keyring  # 可选依赖，未安装时静默降级
            self._keyring = keyring
        except Exception:
            self._keyring = None

    @property
    def persistent(self) -> bool:
        return self._keyring is not None

    # key 用于多账户：每个账户一个 keyring 条目（如 ms:<uuid> /
    # authlib:<id>）；token 绝不写普通文件/日志。
    def save_refresh_token(self, token: str, key: str = "refresh_token") -> bool:
        if not self._keyring or not token:
            return False
        try:
            self._keyring.set_password(KEYRING_SERVICE, key, token)
            return True
        except Exception:
            return False

    def load_refresh_token(self, key: str = "refresh_token") -> str | None:
        if not self._keyring:
            return None
        try:
            return self._keyring.get_password(KEYRING_SERVICE, key)
        except Exception:
            return None

    def clear(self, key: str = "refresh_token") -> None:
        if self._keyring:
            try:
                self._keyring.delete_password(KEYRING_SERVICE, key)
            except Exception:
                pass


class MicrosoftAuth:
    def __init__(self, client_id: str, http: HttpFunc | None = None,
                 store: TokenStore | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.client_id = (client_id or "").strip()
        self.http = http or _default_http
        self.store = store or TokenStore()
        self.sleep = sleep

    def _require_client_id(self) -> None:
        if not self.client_id:
            raise ClientIdNotConfigured(
                "未配置 Azure Client ID：请按 README 在 Azure 注册应用后，"
                "在设置中填入 Client ID（或设置环境变量 MC_LAUNCHER_CLIENT_ID）。")

    # ---- OAuth 设备码流程 ----
    def request_device_code(self) -> DeviceCode:
        self._require_client_id()
        body = urllib.parse.urlencode(
            {"client_id": self.client_id, "scope": SCOPE}).encode()
        status, data = self.http(
            "POST", DEVICE_CODE_URL,
            {"Content-Type": "application/x-www-form-urlencoded"}, body)
        if status != 200 or "device_code" not in data:
            raise AuthError(f"获取设备码失败（HTTP {status}）："
                            f"{data.get('error_description') or data.get('error', '')}")
        return DeviceCode(
            user_code=data["user_code"],
            verification_uri=data.get("verification_uri",
                                      "https://www.microsoft.com/link"),
            device_code=data["device_code"],
            interval=int(data.get("interval", 5)),
            expires_in=int(data.get("expires_in", 900)))

    def poll_device_code(self, dc: DeviceCode) -> dict:
        """轮询直到用户完成登录；返回 token 响应（含 access/refresh token）。"""
        deadline = time.time() + dc.expires_in
        interval = dc.interval
        while time.time() < deadline:
            body = urllib.parse.urlencode({
                "client_id": self.client_id,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": dc.device_code,
            }).encode()
            status, data = self.http(
                "POST", TOKEN_URL,
                {"Content-Type": "application/x-www-form-urlencoded"}, body)
            if status == 200 and data.get("access_token"):
                return data
            error = data.get("error", "")
            if error == "authorization_pending":
                self.sleep(interval)
                continue
            if error == "slow_down":
                interval += 5
                self.sleep(interval)
                continue
            raise AuthError(f"设备码登录失败："
                            f"{data.get('error_description') or error or status}")
        raise AuthError("设备码已过期，请重新登录。")

    def refresh_ms_token(self, refresh_token: str) -> dict:
        self._require_client_id()
        body = urllib.parse.urlencode({
            "client_id": self.client_id,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": SCOPE,
        }).encode()
        status, data = self.http(
            "POST", TOKEN_URL,
            {"Content-Type": "application/x-www-form-urlencoded"}, body)
        if status != 200 or not data.get("access_token"):
            raise AuthError("刷新登录状态失败，请重新登录。")
        return data

    # ---- Xbox Live / XSTS / Minecraft ----
    def _post_json(self, url: str, payload: dict,
                   headers: dict | None = None) -> tuple[int, dict]:
        hdrs = {"Content-Type": "application/json", "Accept": "application/json"}
        hdrs.update(headers or {})
        return self.http("POST", url, hdrs, json.dumps(payload).encode())

    def xbox_live_token(self, ms_access_token: str) -> tuple[str, str]:
        status, data = self._post_json(XBL_URL, {
            "Properties": {
                "AuthMethod": "RPS",
                "SiteName": "user.auth.xboxlive.com",
                "RpsTicket": f"d={ms_access_token}",
            },
            "RelyingParty": "http://auth.xboxlive.com",
            "TokenType": "JWT",
        })
        if status != 200 or "Token" not in data:
            raise AuthError(f"Xbox Live 登录失败（HTTP {status}）。")
        uhs = data["DisplayClaims"]["xui"][0]["uhs"]
        return data["Token"], uhs

    def xsts_token(self, xbl_token: str) -> tuple[str, str]:
        status, data = self._post_json(XSTS_URL, {
            "Properties": {"SandboxId": "RETAIL", "UserTokens": [xbl_token]},
            "RelyingParty": "rp://api.minecraftservices.com/",
            "TokenType": "JWT",
        })
        if status == 401:
            xerr = data.get("XErr")
            hints = {
                2148916233: "该 Microsoft 账号还没有 Xbox 档案，请先在 xbox.com 创建。",
                2148916235: "该账号所在地区不支持 Xbox Live。",
                2148916236: "该账号需要成人验证（韩国）。",
                2148916237: "该账号需要成人验证（韩国）。",
                2148916238: "该账号是儿童账号，需要家长加入家庭组。",
            }
            raise AuthError(hints.get(xerr, f"XSTS 授权失败（XErr={xerr}）。"))
        if status != 200 or "Token" not in data:
            raise AuthError(f"XSTS 授权失败（HTTP {status}）。")
        uhs = data["DisplayClaims"]["xui"][0]["uhs"]
        return data["Token"], uhs

    def minecraft_login(self, uhs: str, xsts_token: str) -> str:
        status, data = self._post_json(MC_LOGIN_URL, {
            "identityToken": f"XBL3.0 x={uhs};{xsts_token}",
        })
        if status != 200 or "access_token" not in data:
            raise AuthError(f"Minecraft Services 登录失败（HTTP {status}）。")
        return data["access_token"]

    def fetch_entitlements(self, mc_access_token: str) -> dict:
        status, data = self.http(
            "GET", MC_ENTITLEMENTS_URL,
            {"Authorization": f"Bearer {mc_access_token}"}, None)
        if status != 200:
            raise AuthError(f"检查游戏所有权失败（HTTP {status}）。")
        return data

    def fetch_profile(self, mc_access_token: str) -> AuthProfile:
        status, data = self.http(
            "GET", MC_PROFILE_URL,
            {"Authorization": f"Bearer {mc_access_token}"}, None)
        if status == 404:
            raise AuthError("该账号没有 Minecraft Java 版档案"
                            "（可能未购买 Java 版，或尚未在官网创建角色名）。")
        if status != 200 or "id" not in data:
            raise AuthError(f"获取 Minecraft 档案失败（HTTP {status}）。")
        return AuthProfile(name=data.get("name", ""), uuid=data["id"],
                           access_token=mc_access_token)

    # ---- 组合流程 ----
    def profile_from_ms_token(self, ms_access_token: str) -> AuthProfile:
        xbl, _ = self.xbox_live_token(ms_access_token)
        xsts, uhs = self.xsts_token(xbl)
        mc_token = self.minecraft_login(uhs, xsts)
        entitlements = self.fetch_entitlements(mc_token)
        items = entitlements.get("items") or []
        if not items:
            raise AuthError("该账号未检测到 Minecraft 所有权（entitlement 为空），"
                            "请确认已购买 Java 版。")
        return self.fetch_profile(mc_token)

    def login_with_device_code(
            self, on_device_code: Callable[[DeviceCode], None],
            token_key: str = "refresh_token") -> AuthProfile:
        dc = self.request_device_code()
        on_device_code(dc)
        token_data = self.poll_device_code(dc)
        profile = self.profile_from_ms_token(token_data["access_token"])
        if token_data.get("refresh_token"):
            # 多账户时按 uuid 存，另保留默认 key 兼容旧流程
            self.store.save_refresh_token(token_data["refresh_token"],
                                          key=token_key)
            if token_key == "refresh_token":
                self.store.save_refresh_token(
                    token_data["refresh_token"], key=f"ms:{profile.uuid}")
        return profile

    def login_with_stored_refresh(
            self, token_key: str = "refresh_token") -> AuthProfile | None:
        refresh = self.store.load_refresh_token(key=token_key)
        if not refresh:
            return None
        token_data = self.refresh_ms_token(refresh)
        if token_data.get("refresh_token"):
            self.store.save_refresh_token(token_data["refresh_token"],
                                          key=token_key)
        return self.profile_from_ms_token(token_data["access_token"])

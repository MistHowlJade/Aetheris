"""多账户档案 + 皮肤/披风（Minecraft Services API）。

安全原则（延续 auth.py）：accounts.json 只存非敏感档案信息
（类型/显示名/uuid/外置服务器地址/用户名），绝不存 token/密码；
refresh/access token 仅进系统 keyring（无 keyring 则不持久化，
access token 只在内存）。任何 token 不写日志。
"""
from __future__ import annotations

import json
import mimetypes
import urllib.error
import urllib.request
import uuid as _uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Union

from .auth import AuthError, TokenStore
from .config import default_config_path
from .download import USER_AGENT

ACCOUNT_KINDS = ("microsoft", "authlib")
MC_PROFILE_URL = "https://api.minecraftservices.com/minecraft/profile"
MC_SKINS_URL = MC_PROFILE_URL + "/skins"
MC_CAPES_URL = MC_PROFILE_URL + "/capes/active"

# http(method, url, headers, body) -> (status, parsed_json)
HttpFunc = Callable[[str, str, dict, "bytes | None"], "tuple[int, dict]"]
# http_bytes(url, headers) -> (status, raw_bytes)
HttpBytesFunc = Callable[[str, dict], "tuple[int, bytes]"]


@dataclass
class Account:
    kind: str = "microsoft"          # microsoft / authlib
    display_name: str = ""           # 角色名
    uuid: str = ""                   # 角色 uuid（无连字符亦可）
    username: str = ""               # authlib 登录名（非密码）
    server_url: str = ""             # authlib Yggdrasil API 根地址
    id: str = field(default_factory=lambda: _uuid.uuid4().hex[:12])

    def __post_init__(self) -> None:
        kind = str(self.kind or "microsoft").strip().lower()
        self.kind = kind if kind in ACCOUNT_KINDS else "microsoft"
        self.display_name = str(self.display_name or "").strip()
        self.uuid = str(self.uuid or "").strip()
        self.username = str(self.username or "").strip()
        self.server_url = str(self.server_url or "").strip().rstrip("/")
        self.id = str(self.id or _uuid.uuid4().hex[:12])

    @property
    def token_key(self) -> str:
        """keyring 条目名（token 本身不进 accounts.json）。"""
        if self.kind == "microsoft":
            return f"ms:{self.uuid}" if self.uuid else f"ms:{self.id}"
        return f"authlib:{self.id}"

    def label(self) -> str:
        kind = "Microsoft 正版" if self.kind == "microsoft" else "外置登录"
        extra = f" @ {self.server_url}" if self.server_url else ""
        return f"{self.display_name or self.username or self.id}（{kind}{extra}）"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Account":
        # 防御：即使文件被手改塞了 token/密码字段也绝不读入/回写
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in (data or {}).items() if k in known})


def default_accounts_path() -> Path:
    return default_config_path().parent / "accounts.json"


class AccountStore:
    """账户档案持久化：JSON {"accounts": [...], "active": "<id>"}。"""

    def __init__(self, path: Union[str, Path] | None = None,
                 token_store: TokenStore | None = None):
        self.path = Path(path) if path else default_accounts_path()
        self.tokens = token_store or TokenStore()
        self._accounts: list[Account] = []
        self._active: str = ""
        if self.path.is_file():
            self.load()

    def load(self) -> "AccountStore":
        self._accounts, self._active = [], ""
        if not self.path.is_file():
            return self
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return self
        if isinstance(data, dict):
            raw_list = data.get("accounts") or []
            self._active = str(data.get("active") or "")
        elif isinstance(data, list):
            raw_list = data
        else:
            raw_list = []
        if not isinstance(raw_list, list):
            raw_list = []
        seen: set[str] = set()
        for raw in raw_list:
            if not isinstance(raw, dict):
                continue
            account = Account.from_dict(raw)
            if account.id in seen:
                continue
            seen.add(account.id)
            self._accounts.append(account)
        if self._active not in seen:
            self._active = self._accounts[0].id if self._accounts else ""
        return self

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"accounts": [a.to_dict() for a in self._accounts],
                   "active": self._active}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(self.path)
        return self.path

    def list(self) -> list[Account]:
        return list(self._accounts)

    def __len__(self) -> int:
        return len(self._accounts)

    def get(self, key: str) -> Account | None:
        """按 id / 显示名 / uuid / 用户名查找（精确匹配）。"""
        for account in self._accounts:
            if key in (account.id, account.display_name, account.uuid,
                       account.username):
                return account
        return None

    def add(self, account: Account, make_active: bool = True) -> Account:
        """新增或更新同身份账户（同 kind+uuid 或同 server+username 视为同一）。"""
        existing = None
        for other in self._accounts:
            same_ms = (account.kind == other.kind == "microsoft"
                       and account.uuid and account.uuid == other.uuid)
            same_authlib = (account.kind == other.kind == "authlib"
                            and account.server_url == other.server_url
                            and account.username == other.username
                            and account.uuid == other.uuid)
            if same_ms or same_authlib:
                existing = other
                break
        if existing is not None:
            account.id = existing.id
            self._accounts[self._accounts.index(existing)] = account
        else:
            self._accounts.append(account)
        if make_active or not self._active:
            self._active = account.id
        self.save()
        return account

    def remove(self, key: str, clear_token: bool = True) -> Account | None:
        account = self.get(key)
        if account is None:
            return None
        self._accounts.remove(account)
        if clear_token:
            self.tokens.clear(key=account.token_key)
        if self._active == account.id:
            self._active = self._accounts[0].id if self._accounts else ""
        self.save()
        return account

    def set_active(self, key: str) -> Account:
        account = self.get(key)
        if account is None:
            raise ValueError(f"账户不存在：{key}")
        self._active = account.id
        self.save()
        return account

    def active(self) -> Account | None:
        if self._active:
            found = self.get(self._active)
            if found is not None:
                return found
        return self._accounts[0] if self._accounts else None


# ------------------------------------------------------- 皮肤 / 披风 API

def _default_http(method: str, url: str, headers: dict,
                  body: bytes | None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, json.loads(raw or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw or "{}")
        except json.JSONDecodeError:
            return exc.code, {"error": raw[:200]}


def _default_http_bytes(url: str, headers: dict) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""


def parse_profile_skins(data: dict) -> dict:
    """把 Minecraft profile JSON 整理成皮肤/披风结构，纯函数。"""
    skins = [{"id": s.get("id", ""), "state": s.get("state", ""),
              "url": s.get("url", ""), "variant": s.get("variant", "")}
             for s in (data or {}).get("skins") or [] if isinstance(s, dict)]
    capes = [{"id": c.get("id", ""), "state": c.get("state", ""),
              "url": c.get("url", ""), "alias": c.get("alias", "")}
             for c in (data or {}).get("capes") or [] if isinstance(c, dict)]
    return {
        "id": (data or {}).get("id", ""), "name": (data or {}).get("name", ""),
        "skins": skins, "capes": capes,
        "active_skin": next((s for s in skins if s["state"] == "ACTIVE"), None),
        "active_cape": next((c for c in capes if c["state"] == "ACTIVE"), None),
    }


def build_multipart(fields: dict[str, str], file_field: str,
                    filename: str, file_bytes: bytes,
                    boundary: str = "----aetheris-boundary",
                    ) -> tuple[bytes, str]:
    """构造 multipart/form-data 请求体，纯函数。返回 (body, content_type)。"""
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="{name}"\r\n\r\n{value}\r\n'.encode())
    mime = mimetypes.guess_type(filename)[0] or "image/png"
    chunks.append(
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f'name="{file_field}"; filename="{filename}"\r\n'
        f"Content-Type: {mime}\r\n\r\n".encode())
    chunks.append(file_bytes)
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


class SkinClient:
    """Minecraft Services 皮肤/披风接口（需正版 access token）。

    无 token 时所有操作明确报错（不做离线/盗版绕过）；外置登录账户的
    皮肤由其 Yggdrasil 服务器管理，不走这里。
    """

    def __init__(self, access_token: str, http: HttpFunc | None = None,
                 http_bytes: HttpBytesFunc | None = None):
        self.access_token = (access_token or "").strip()
        self.http = http or _default_http
        self.http_bytes = http_bytes or _default_http_bytes

    def _headers(self, content_type: str | None = None) -> dict:
        if not self.access_token:
            raise AuthError(
                "没有正版登录 token，无法管理皮肤/披风："
                "请先用 Microsoft 正版账号登录（外置登录账户的皮肤"
                "请到其服务器网站修改）。")
        headers = {"Authorization": f"Bearer {self.access_token}",
                   "User-Agent": USER_AGENT}
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def _call(self, method: str, url: str, body: bytes | None = None,
              content_type: str | None = None) -> dict:
        status, data = self.http(method, url, self._headers(content_type), body)
        if status == 401:
            raise AuthError("正版 token 已失效（HTTP 401），请重新登录后再试。")
        if status not in (200, 204):
            detail = ""
            if isinstance(data, dict):
                detail = str(data.get("errorMessage") or data.get("error") or "")
            raise AuthError(f"皮肤/披风操作失败（HTTP {status}）"
                            f"{'：' + detail if detail else ''}")
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _check_variant(variant: str) -> str:
        variant = str(variant or "classic").strip().lower()
        if variant not in ("classic", "slim"):
            raise ValueError(f"皮肤模型只能是 classic/slim，收到：{variant}")
        return variant

    def get_profile(self) -> dict:
        """GET profile，返回 parse_profile_skins 结构。"""
        return parse_profile_skins(self._call("GET", MC_PROFILE_URL))

    def download_preview(self, url: str) -> bytes:
        """下载皮肤/披风预览图 PNG 字节（校验 PNG 文件头）。"""
        if not url:
            raise ValueError("预览图地址为空")
        status, raw = self.http_bytes(url, {"User-Agent": USER_AGENT})
        if status != 200 or not raw.startswith(b"\x89PNG"):
            raise AuthError(f"预览图下载失败（HTTP {status} 或非 PNG）")
        return raw

    def upload_skin_file(self, path: str | Path,
                         variant: str = "classic") -> dict:
        """上传本地皮肤 PNG 文件更换皮肤（multipart POST /skins）。"""
        variant = self._check_variant(variant)
        path = Path(path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"皮肤文件不存在：{path}")
        data = path.read_bytes()
        if not data.startswith(b"\x89PNG"):
            raise ValueError("皮肤文件必须是 PNG 图片（64x64 或 64x32）")
        body, content_type = build_multipart(
            {"variant": variant}, "file", path.name, data)
        return parse_profile_skins(
            self._call("POST", MC_SKINS_URL, body, content_type))

    def set_skin_url(self, url: str, variant: str = "classic") -> dict:
        """用图片 URL 更换皮肤（POST /skins JSON）。"""
        variant = self._check_variant(variant)
        if not str(url or "").startswith(("http://", "https://")):
            raise ValueError("皮肤 URL 必须以 http:// 或 https:// 开头")
        body = json.dumps({"variant": variant, "url": url}).encode()
        return parse_profile_skins(
            self._call("POST", MC_SKINS_URL, body, "application/json"))

    def reset_skin(self) -> dict:
        """重置为默认皮肤（DELETE /skins/active）。"""
        return parse_profile_skins(
            self._call("DELETE", MC_SKINS_URL + "/active"))

    def set_cape(self, cape_id: str) -> dict:
        """切换披风（PUT /capes/active）。"""
        if not str(cape_id or "").strip():
            raise ValueError("披风 id 不能为空（先用 skin show 查看）")
        body = json.dumps({"capeId": cape_id}).encode()
        return parse_profile_skins(
            self._call("PUT", MC_CAPES_URL, body, "application/json"))

    def hide_cape(self) -> dict:
        """隐藏披风（DELETE /capes/active）。"""
        return parse_profile_skins(self._call("DELETE", MC_CAPES_URL))

"""服务器列表与延迟检测：Minecraft Server List Ping 协议（1.7+）。

实现要点（纯标准库）：
- VarInt 编解码、握手包（next state = status）、Status Request/Response、
  Ping/Pong 测延迟。
- 地址解析：host、host:port、[IPv6]:port；未写端口且非 IP 时尝试
  DNS SRV 查询 ``_minecraft._tcp.<host>``（手写最小 DNS 报文解析，
  失败静默回退默认端口 25565，与原版客户端行为一致）。
- MOTD 聊天组件（字符串 / dict / extra 嵌套）转纯文本，去掉 § 颜色码。
- 收藏服务器持久化到启动器配置目录 servers.json（原子写）。
- 一键加入参数：现代版用 ``--quickPlayMultiplayer host:port``，
  旧版回退 ``--server host --port port``。
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import struct
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import default_config_path

DEFAULT_PORT = 25565
# 状态查询用的协议号：服务器对 status 请求基本不校验，用 -1 表示未知
# （部分服务器会据此返回其自身版本信息）；这里用 767（1.21）更接近真实客户端。
STATUS_PROTOCOL = 767
_MAX_PACKET = 2 * 1024 * 1024  # 状态响应上限，防恶意/异常服务器撑爆内存


class ServerError(RuntimeError):
    """服务器查询/收藏操作失败（中文消息，可直接展示）。"""


# ---------------- VarInt / 数据包 ----------------
def encode_varint(value: int) -> bytes:
    value &= 0xFFFFFFFF
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def decode_varint(data: bytes, offset: int = 0) -> tuple[int, int]:
    """返回 (值, 下一偏移)；数据不足/过长抛 ServerError。"""
    result = 0
    for i in range(5):
        if offset + i >= len(data):
            raise ServerError("数据包不完整（VarInt 截断）")
        byte = data[offset + i]
        result |= (byte & 0x7F) << (7 * i)
        if not byte & 0x80:
            if result >= 0x80000000:
                result -= 0x100000000
            return result, offset + i + 1
    raise ServerError("VarInt 过长，数据包异常")


def _packet(packet_id: int, payload: bytes = b"") -> bytes:
    body = encode_varint(packet_id) + payload
    return encode_varint(len(body)) + body


def _read_exact(sock: socket.socket, count: int) -> bytes:
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise ServerError("服务器提前断开连接")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _read_packet(sock: socket.socket) -> tuple[int, bytes]:
    # 先逐字节读长度 VarInt
    length = 0
    for i in range(5):
        byte = _read_exact(sock, 1)[0]
        length |= (byte & 0x7F) << (7 * i)
        if not byte & 0x80:
            break
    else:
        raise ServerError("数据包长度异常")
    if length <= 0 or length > _MAX_PACKET:
        raise ServerError(f"数据包长度异常：{length}")
    body = _read_exact(sock, length)
    packet_id, offset = decode_varint(body)
    return packet_id, body[offset:]


# ---------------- 地址解析与 SRV ----------------
@dataclass
class ServerAddress:
    host: str
    port: int = DEFAULT_PORT
    explicit_port: bool = False

    def display(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return host if self.port == DEFAULT_PORT and not self.explicit_port \
            else f"{host}:{self.port}"


def parse_address(text: str) -> ServerAddress:
    text = (text or "").strip()
    if not text:
        raise ServerError("服务器地址不能为空")
    if "://" in text:  # 容忍用户粘贴带协议头的地址
        text = text.split("://", 1)[1].split("/", 1)[0]
    host, port, explicit = text, DEFAULT_PORT, False
    if text.startswith("["):  # [IPv6] 或 [IPv6]:port
        end = text.find("]")
        if end < 0:
            raise ServerError(f"地址格式不正确：{text}")
        host = text[1:end]
        rest = text[end + 1:]
        if rest:
            if not rest.startswith(":"):
                raise ServerError(f"地址格式不正确：{text}")
            port, explicit = _parse_port(rest[1:]), True
    elif text.count(":") == 1:
        host, port_text = text.rsplit(":", 1)
        port, explicit = _parse_port(port_text), True
    host = host.strip().rstrip(".")
    if not host or any(c.isspace() for c in host):
        raise ServerError(f"地址格式不正确：{text}")
    return ServerAddress(host=host, port=port, explicit_port=explicit)


def _parse_port(text: str) -> int:
    try:
        port = int(text)
    except ValueError:
        raise ServerError(f"端口不是数字：{text}") from None
    if not 1 <= port <= 65535:
        raise ServerError(f"端口超出范围（1-65535）：{port}")
    return port


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _encode_dns_name(name: str) -> bytes:
    out = bytearray()
    for label in name.rstrip(".").split("."):
        encoded = label.encode("idna")
        out.append(len(encoded))
        out += encoded
    out.append(0)
    return bytes(out)


def _decode_dns_name(data: bytes, offset: int) -> tuple[str, int]:
    labels, jumped, next_offset = [], False, offset
    for _ in range(64):  # 防压缩指针环
        if offset >= len(data):
            raise ServerError("DNS 响应截断")
        length = data[offset]
        if length == 0:
            offset += 1
            break
        if length & 0xC0 == 0xC0:  # 压缩指针
            if offset + 1 >= len(data):
                raise ServerError("DNS 响应截断")
            pointer = ((length & 0x3F) << 8) | data[offset + 1]
            if not jumped:
                next_offset = offset + 2
            jumped, offset = True, pointer
            continue
        offset += 1
        labels.append(data[offset:offset + length].decode("utf-8", "replace"))
        offset += length
    else:
        raise ServerError("DNS 名称解析异常")
    return ".".join(labels), (next_offset if jumped else offset)


def parse_srv_response(data: bytes) -> list[tuple[int, int, int, str]]:
    """解析 DNS 响应，返回 [(priority, weight, port, target), ...]。"""
    if len(data) < 12:
        raise ServerError("DNS 响应过短")
    _id, _flags, qd, an, _ns, _ar = struct.unpack(">HHHHHH", data[:12])
    offset = 12
    for _ in range(qd):
        _, offset = _decode_dns_name(data, offset)
        offset += 4
    records = []
    for _ in range(an):
        _, offset = _decode_dns_name(data, offset)
        if offset + 10 > len(data):
            raise ServerError("DNS 响应截断")
        rtype, _rclass, _ttl, rdlen = struct.unpack(
            ">HHIH", data[offset:offset + 10])
        offset += 10
        rdata = data[offset:offset + rdlen]
        if rtype == 33 and rdlen >= 7:  # SRV
            priority, weight, port = struct.unpack(">HHH", rdata[:6])
            target, _ = _decode_dns_name(data, offset + 6)
            if target and target != ".":
                records.append((priority, weight, port, target))
        offset += rdlen
    records.sort(key=lambda r: (r[0], -r[1]))
    return records


def resolve_srv(host: str, timeout: float = 3.0,
                nameserver: str | None = None) -> ServerAddress | None:
    """查询 _minecraft._tcp.<host> SRV；无记录/失败返回 None。"""
    query_name = f"_minecraft._tcp.{host}"
    query = (struct.pack(">HHHHHH", 0x4D43, 0x0100, 1, 0, 0, 0)
             + _encode_dns_name(query_name) + struct.pack(">HH", 33, 1))
    server = nameserver or _system_nameserver()
    if not server:
        return None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(query, (server, 53))
            data, _ = sock.recvfrom(4096)
        records = parse_srv_response(data)
    except (OSError, ServerError):
        return None
    if not records:
        return None
    _pri, _weight, port, target = records[0]
    return ServerAddress(host=target.rstrip("."), port=port,
                         explicit_port=True)


def _system_nameserver() -> str | None:
    try:
        for line in Path("/etc/resolv.conf").read_text(
                encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] == "nameserver" \
                    and _is_ip(parts[1]) and ":" not in parts[1]:
                return parts[1]
    except OSError:
        pass
    return "8.8.8.8"  # Windows/macOS 无 resolv.conf 时的回退


def resolve_address(address: ServerAddress, timeout: float = 3.0,
                    use_srv: bool = True) -> ServerAddress:
    """未写端口且为域名时走 SRV，否则原样返回。"""
    if use_srv and not address.explicit_port and not _is_ip(address.host) \
            and address.host.lower() != "localhost":
        srv = resolve_srv(address.host, timeout=timeout)
        if srv:
            return srv
    return address


# ---------------- MOTD ----------------
_COLOR_CODE = re.compile(r"§[0-9a-fk-orx]", re.IGNORECASE)


def _motd_raw(description) -> str:
    if description is None:
        return ""
    if isinstance(description, str):
        return description
    if isinstance(description, list):
        return "".join(_motd_raw(item) for item in description)
    if isinstance(description, dict):
        parts = [str(description.get("text", ""))]
        if description.get("translate"):
            parts.append(str(description["translate"]))
        parts += [_motd_raw(extra) for extra in description.get("extra") or []]
        return "".join(parts)
    return str(description)


def motd_to_text(description) -> str:
    """聊天组件（str/dict/list）→ 纯文本，去颜色码、合并空白行。"""
    text = _COLOR_CODE.sub("", _motd_raw(description))
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


# ---------------- 状态查询 ----------------
@dataclass
class ServerStatus:
    address: str               # 展示用地址（解析后）
    online: bool = False
    latency_ms: float | None = None
    version_name: str = ""
    protocol: int | None = None
    players_online: int | None = None
    players_max: int | None = None
    player_sample: list[str] = field(default_factory=list)
    motd: str = ""
    favicon: str = ""          # data:image/png;base64,...（可能为空）
    error: str = ""

    def summary(self) -> str:
        if not self.online:
            return f"{self.address}  离线/不可达：{self.error or '未知错误'}"
        latency = f"{self.latency_ms:.0f} ms" if self.latency_ms is not None \
            else "延迟未知"
        players = ""
        if self.players_online is not None:
            players = f"  玩家 {self.players_online}/{self.players_max}"
        motd = f"  {self.motd.splitlines()[0]}" if self.motd else ""
        return (f"{self.address}  在线  {latency}{players}"
                f"  版本 {self.version_name or '未知'}{motd}")


def parse_status_json(raw: dict, address: ServerAddress,
                      latency_ms: float | None) -> ServerStatus:
    version = raw.get("version") or {}
    players = raw.get("players") or {}
    sample = [str(p.get("name", "")) for p in players.get("sample") or []
              if isinstance(p, dict) and p.get("name")]
    favicon = raw.get("favicon") or ""
    if not (isinstance(favicon, str)
            and favicon.startswith("data:image/png;base64,")):
        favicon = ""
    return ServerStatus(
        address=address.display(), online=True, latency_ms=latency_ms,
        version_name=str(version.get("name", "")),
        protocol=version.get("protocol")
        if isinstance(version.get("protocol"), int) else None,
        players_online=players.get("online")
        if isinstance(players.get("online"), int) else None,
        players_max=players.get("max")
        if isinstance(players.get("max"), int) else None,
        player_sample=sample,
        motd=motd_to_text(raw.get("description")),
        favicon=favicon)


def ping_server(address_text: str, timeout: float = 5.0,
                use_srv: bool = True) -> ServerStatus:
    """查询单个服务器状态；失败不抛异常，返回 online=False + 中文 error。"""
    try:
        address = resolve_address(parse_address(address_text),
                                  timeout=min(timeout, 3.0), use_srv=use_srv)
    except ServerError as exc:
        return ServerStatus(address=address_text, error=str(exc))
    started = time.monotonic()
    try:
        with socket.create_connection((address.host, address.port),
                                      timeout=timeout) as sock:
            sock.settimeout(timeout)
            host_bytes = address.host.encode("utf-8")
            handshake = (encode_varint(STATUS_PROTOCOL)
                         + encode_varint(len(host_bytes)) + host_bytes
                         + struct.pack(">H", address.port)
                         + encode_varint(1))  # next state: status
            sock.sendall(_packet(0x00, handshake))
            sock.sendall(_packet(0x00))  # Status Request
            packet_id, payload = _read_packet(sock)
            if packet_id != 0x00:
                raise ServerError(f"服务器返回了意外的包（id={packet_id}）")
            json_len, offset = decode_varint(payload)
            raw = json.loads(payload[offset:offset + json_len]
                             .decode("utf-8"))
            # Ping/Pong 测延迟（失败不影响状态结果）
            latency = None
            try:
                token = struct.pack(">q", int(time.time() * 1000))
                ping_at = time.monotonic()
                sock.sendall(_packet(0x01, token))
                pong_id, pong = _read_packet(sock)
                if pong_id == 0x01 and pong[:8] == token:
                    latency = (time.monotonic() - ping_at) * 1000
            except (OSError, ServerError):
                latency = (time.monotonic() - started) * 1000
            return parse_status_json(raw, address, latency)
    except socket.gaierror:
        error = "域名解析失败，请检查地址拼写"
    except (TimeoutError, socket.timeout):
        error = f"连接超时（{timeout:.0f} 秒），服务器可能离线或被防火墙拦截"
    except ConnectionRefusedError:
        error = "连接被拒绝，服务器可能未启动或端口不对"
    except (OSError, ServerError, ValueError) as exc:
        error = str(exc) or exc.__class__.__name__
    return ServerStatus(address=address.display(), error=error)


def ping_many(addresses: list[str], timeout: float = 5.0) -> list[ServerStatus]:
    """并发查询多个服务器（线程池），保持输入顺序。"""
    if not addresses:
        return []
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(16, len(addresses))) as pool:
        return list(pool.map(lambda a: ping_server(a, timeout=timeout),
                             addresses))


# ---------------- 一键加入 ----------------
def quick_join_args(address_text: str, game_version: str = "") -> list[str]:
    """生成启动时直连服务器的游戏参数。

    1.20+ 支持 --quickPlayMultiplayer；更早版本用 --server/--port。
    版本未知时用 --server/--port（兼容面最广）。
    """
    address = parse_address(address_text)
    major_minor = _version_tuple(game_version)
    if major_minor and major_minor >= (1, 20):
        host = f"[{address.host}]" if ":" in address.host else address.host
        return ["--quickPlayMultiplayer", f"{host}:{address.port}"]
    return ["--server", address.host, "--port", str(address.port)]


def _version_tuple(version: str) -> tuple[int, ...] | None:
    match = re.match(r"^(\d+)\.(\d+)", (version or "").strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


# ---------------- 收藏列表 ----------------
@dataclass
class ServerEntry:
    name: str
    address: str
    added_at: str = ""
    group: str = ""               # 分组（v0.16，空=未分组）
    icon: str = ""                # servers.dat 图标 base64（游戏互通）
    hide_address: bool = False    # servers.dat hideAddress
    accept_textures: bool | None = None  # servers.dat acceptTextures

    def __post_init__(self) -> None:
        self.name = str(self.name or "").strip()
        self.address = str(self.address or "").strip()
        self.group = str(self.group or "").strip()[:40]
        self.icon = str(self.icon or "")
        self.hide_address = bool(self.hide_address)
        if self.accept_textures is not None:
            self.accept_textures = bool(self.accept_textures)
        if not self.address:
            raise ServerError("服务器地址不能为空")
        parse_address(self.address)  # 校验格式
        if not self.name:
            self.name = self.address
        self.extra_nbt: dict = {}  # servers.dat 未知字段（不进 JSON）

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ServerEntry":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        data = data if isinstance(data, dict) else {}
        return cls(**{k: v for k, v in data.items() if k in known})


def default_servers_path() -> Path:
    return default_config_path().parent / "servers.json"


class ServerStore:
    """收藏服务器 JSON 存储（与 instances.json 同目录）。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else default_servers_path()
        self._entries: list[ServerEntry] = self._load()

    def _load(self) -> list[ServerEntry]:
        if not self.path.is_file():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            entries = []
            raw = data.get("servers", []) if isinstance(data, dict) else []
            for item in raw if isinstance(raw, list) else []:
                try:
                    entries.append(ServerEntry.from_dict(item))
                except (ServerError, TypeError, AttributeError, ValueError):
                    continue  # 跳过损坏条目，不让整个列表打不开
            return entries
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(
            {"servers": [e.to_dict() for e in self._entries]},
            ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def list(self, group: str | None = None) -> list[ServerEntry]:
        entries = list(self._entries)
        if group is not None:
            entries = [e for e in entries if e.group == group.strip()]
        return entries

    def groups(self) -> list[dict]:
        """分组清单：[{group, count}]，未分组记为 ''，按名称排序。"""
        counts: dict[str, int] = {}
        for entry in self._entries:
            counts[entry.group] = counts.get(entry.group, 0) + 1
        return [{"group": g, "count": counts[g]}
                for g in sorted(counts, key=lambda x: (x == "", x.lower()))]

    def set_group(self, name_or_address: str, group: str) -> ServerEntry:
        entry = self.get(name_or_address)
        if entry is None:
            raise ServerError(f"找不到收藏服务器：{name_or_address}")
        entry.group = str(group or "").strip()[:40]
        self._save()
        return entry

    def sort(self, key: str = "name", reverse: bool = False) -> list:
        """按 name/address/group/added 排序并持久化（手动顺序用 move）。"""
        key = str(key or "name").lower()
        if key not in ("name", "address", "group", "added"):
            raise ServerError("排序方式只能是 name/address/group/added")
        attr = {"added": "added_at"}.get(key, key)
        self._entries.sort(
            key=lambda e: (getattr(e, attr).lower(), e.name.lower()),
            reverse=reverse)
        self._save()
        return self.list()

    def export_json(self, path) -> Path:
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"servers": [e.to_dict() for e in self._entries]},
            ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def import_json(self, path, overwrite: bool = False) -> dict:
        path = Path(path).expanduser()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ServerError(f"无法读取导入文件 {path}：{exc}") from exc
        items = data.get("servers", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ServerError("导入文件格式不对：应为 {servers: [...]}")
        imported = skipped = 0
        for item in items:
            try:
                entry = ServerEntry.from_dict(item)
            except (ServerError, TypeError):
                skipped += 1
                continue
            existing = self.get(entry.address) or self.get(entry.name)
            if existing and not overwrite:
                skipped += 1
                continue
            if existing:
                self._entries.remove(existing)
            self._entries.append(entry)
            imported += 1
        self._save()
        return {"imported": imported, "skipped": skipped}

    def get(self, name_or_address: str) -> ServerEntry | None:
        key = (name_or_address or "").strip().lower()
        for entry in self._entries:
            if entry.name.lower() == key or entry.address.lower() == key:
                return entry
        return None

    def add(self, name: str, address: str,
            overwrite: bool = False, group: str = "", icon: str = "",
            hide_address: bool = False,
            accept_textures: bool | None = None) -> ServerEntry:
        entry = ServerEntry(
            name=name, address=address, group=group, icon=icon,
            hide_address=hide_address, accept_textures=accept_textures,
            added_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        existing = self.get(entry.name) or self.get(entry.address)
        if existing and not overwrite:
            raise ServerError(
                f"已存在同名/同地址服务器：{existing.name}（{existing.address}），"
                "加 --overwrite 覆盖")
        if existing:
            self._entries.remove(existing)
        self._entries.append(entry)
        self._save()
        return entry

    def remove(self, name_or_address: str) -> ServerEntry:
        entry = self.get(name_or_address)
        if entry is None:
            raise ServerError(f"找不到收藏服务器：{name_or_address}")
        self._entries.remove(entry)
        self._save()
        return entry

    def move(self, name_or_address: str, delta: int) -> None:
        entry = self.get(name_or_address)
        if entry is None:
            raise ServerError(f"找不到收藏服务器：{name_or_address}")
        index = self._entries.index(entry)
        new_index = max(0, min(len(self._entries) - 1, index + delta))
        self._entries.pop(index)
        self._entries.insert(new_index, entry)
        self._save()

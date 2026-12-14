"""联机助手（v0.16）：局域网世界发现、直连助手、servers.dat 互通。

- 局域网发现：Minecraft 单人世界「对局域网开放」后，游戏每 1.5 秒
  向组播 224.0.2.60:4445 广播 ``[MOTD]...[/MOTD][AD]端口[/AD]``。
  本模块加入组播组监听并解析；超时/权限/网络不支持时诚实提示，
  不编造结果。加入世界仍走正常启动+正版登录（--quickPlayMultiplayer
  或旧版 --server/--port）。
- 直连助手：地址解析 + SRV 解析 + 延迟检测（复用 servers 模块），
  给出一键加入参数。
- servers.dat：与游戏互通的 NBT 文件（<game_dir>/servers.dat，
  未压缩 NBT：根 Compound{servers: List[Compound{name, ip, icon?,
  acceptTextures?, hideAddress?}]}），读写复用 worlds 的 NBT 编解码，
  保留未知字段往返不丢失。导出前自动备份已有 servers.dat。
- P2P 陶瓦联机（Terracotta 类）：仅接口预留与可行性说明
  （见 P2P_FEASIBILITY / ROADMAP），**未实现**，不伪造可用。
"""
from __future__ import annotations

import re
import socket
import struct
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import servers as srv
from .servers import ServerEntry, ServerError

LAN_MULTICAST_GROUP = "224.0.2.60"
LAN_MULTICAST_PORT = 4445
_MAX_DATAGRAM = 4096

P2P_FEASIBILITY = (
    "P2P 联机（陶瓦 Terracotta / EasyTier 类方案）可行性说明（未实现）：\n"
    "- 原理：双方通过中继/打洞建立虚拟局域网（TUN 网卡或用户态代理），"
    "把 Minecraft 局域网广播与 TCP 连接转发到对端，房主开放单人世界后"
    "客方在多人游戏里看到并加入。\n"
    "- 难点：需要自建或依赖公共中继节点（带宽/可用性/滥用风险）、"
    "NAT 打洞成功率、虚拟网卡驱动需管理员权限（Windows）与代码签名、"
    "跨平台 TUN 实现量大；纯 Python 标准库无法完成，需引入原生组件。\n"
    "- 合规：只转发正版账号之间的联机流量，不绕过正版验证；"
    "不内置来路不明的中继服务。\n"
    "- 预留接口：lan.P2PProvider 协议（start_host/start_join/stop/"
    "status），未来接入 EasyTier/Terracotta 等开源组件时实现该接口"
    "并在 GUI 联机页挂载；当前调用会明确报「未实现」。\n"
    "- 现阶段替代：同一局域网用本页「局域网发现」；异地可用自有服务器"
    "或端口映射/VPN 后用「直连助手」输入地址加入。")


class LanError(RuntimeError):
    pass


# ------------------------------------------------------------ 局域网发现
@dataclass
class LanWorld:
    motd: str
    port: int
    host: str = ""               # 广播来源 IP
    last_seen: float = 0.0

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}" if self.host else str(self.port)

    def summary(self) -> str:
        return f"{self.motd or '（无名称）'}    {self.address}"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["address"] = self.address
        return data


_MOTD_RE = re.compile(r"\[MOTD\](.*?)\[/MOTD\]", re.S)
_AD_RE = re.compile(r"\[AD\](\d{1,5})\[/AD\]")


def parse_lan_datagram(data: bytes, host: str = "") -> LanWorld | None:
    """解析一条局域网广播报文；格式不符返回 None（忽略杂包）。"""
    try:
        text = bytes(data[:_MAX_DATAGRAM]).decode("utf-8", "replace")
    except Exception:
        return None
    motd_match, ad_match = _MOTD_RE.search(text), _AD_RE.search(text)
    if not ad_match:
        return None
    port = int(ad_match.group(1))
    if not (1 <= port <= 65535):
        return None
    motd = motd_match.group(1).strip() if motd_match else ""
    motd = re.sub(r"§.", "", motd)  # 去颜色码
    return LanWorld(motd=motd, port=port, host=host,
                    last_seen=time.time())


def build_lan_datagram(motd: str, port: int) -> bytes:
    """构造广播报文（测试/自检用，与游戏格式一致）。"""
    return f"[MOTD]{motd}[/MOTD][AD]{int(port)}[/AD]".encode("utf-8")


def discover_lan_worlds(timeout: float = 4.0, sock=None,
                        group: str = LAN_MULTICAST_GROUP,
                        port: int = LAN_MULTICAST_PORT) -> list[LanWorld]:
    """监听组播收集局域网世界（按 host:port 去重，保留最新 MOTD）。

    sock 可注入（测试用假 socket，需 recvfrom/settimeout/close）。
    权限/网络错误抛 LanError 并给出排查提示，不返回假结果。"""
    own_socket = sock is None
    if own_socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM,
                             socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("", port))
            membership = struct.pack("4sl", socket.inet_aton(group),
                                     socket.INADDR_ANY)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                            membership)
        except OSError as exc:
            sock.close()
            raise LanError(
                f"无法监听局域网广播 {group}:{port}：{exc}。"
                "请确认：与房主在同一局域网、防火墙放行 UDP 4445、"
                "系统允许组播；公司/校园网可能隔离组播，"
                "此时请让房主告知 IP:端口用直连助手加入。") from exc
    found: dict[str, LanWorld] = {}
    deadline = time.monotonic() + max(0.1, float(timeout))
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            sock.settimeout(remaining)
            try:
                data, addr = sock.recvfrom(_MAX_DATAGRAM)
            except socket.timeout:
                break
            except OSError as exc:
                raise LanError(f"局域网监听中断：{exc}") from exc
            host = addr[0] if addr else ""
            world = parse_lan_datagram(data, host)
            if world:
                found[world.address] = world
    finally:
        if own_socket:
            sock.close()
    return sorted(found.values(),
                  key=lambda w: (w.motd.lower(), w.address))


def lan_join_args(world: LanWorld, game_version: str = "") -> list[str]:
    if not world.host:
        raise LanError("该世界缺少来源 IP，无法加入（请重新发现）")
    return srv.quick_join_args(world.address, game_version)


# ------------------------------------------------------------ 直连助手
@dataclass
class DirectConnectResult:
    input_address: str
    parsed_host: str
    parsed_port: int
    explicit_port: bool
    resolved_host: str = ""      # SRV 解析后（无 SRV 时同 parsed）
    resolved_port: int = 0
    srv_used: bool = False
    status: object = None        # servers.ServerStatus | None
    join_args: list = field(default_factory=list)
    note: str = ""

    def summary(self) -> str:
        lines = [f"地址：{self.input_address} → "
                 f"{self.resolved_host}:{self.resolved_port}"
                 + ("（SRV 解析）" if self.srv_used else "")]
        if self.status is not None:
            lines.append(self.status.summary())
            if getattr(self.status, "motd", ""):
                lines.append("MOTD：" + self.status.motd.replace(
                    "\n", "\n      "))
        lines.append("一键加入参数：" + " ".join(self.join_args))
        if self.note:
            lines.append(self.note)
        return "\n".join(lines)

    def to_dict(self) -> dict:
        data = {k: v for k, v in asdict(self).items() if k != "status"}
        data["status"] = asdict(self.status) if self.status else None
        return data


def direct_connect(address_text: str, game_version: str = "",
                   timeout: float = 5.0, ping: bool = True,
                   srv_resolver=None, pinger=None) -> DirectConnectResult:
    """解析地址 → SRV → 延迟检测 → 一键加入参数（可注入便于测试）。"""
    address = srv.parse_address(address_text)  # 格式错误抛 ServerError
    resolved = (srv_resolver or srv.resolve_address)(address)
    result = DirectConnectResult(
        input_address=str(address_text).strip(),
        parsed_host=address.host, parsed_port=address.port,
        explicit_port=address.explicit_port,
        resolved_host=resolved.host, resolved_port=resolved.port,
        srv_used=(resolved.host, resolved.port)
        != (address.host, address.port),
        join_args=srv.quick_join_args(address_text, game_version))
    if ping:
        result.status = (pinger or srv.ping_server)(
            address_text, timeout=timeout)
        if not result.status.online:
            result.note = ("提示：当前检测离线，仍可尝试加入；"
                           "请核对地址/端口、服务器是否开启、"
                           "防火墙与网络（SRV 域名需 DNS 正常）。")
    return result


# ------------------------------------------------------------ servers.dat
def servers_dat_path(game_dir) -> Path:
    return Path(game_dir).expanduser() / "servers.dat"


def read_servers_dat(path) -> list[ServerEntry]:
    """读游戏 servers.dat（未压缩 NBT）→ 收藏条目（保留 icon 等）。"""
    from .worlds import (TAG_BYTE, TAG_COMPOUND, TAG_LIST, TAG_STRING,
                         NBTError, read_nbt_file)
    path = Path(path).expanduser()
    if not path.is_file():
        raise LanError(f"找不到 {path}（进游戏多人模式添加过服务器后"
                       "才会生成，或先用 export-dat 导出）")
    try:
        root = read_nbt_file(path, typed=True)
    except NBTError as exc:
        raise LanError(f"servers.dat 解析失败：{exc}") from exc
    tag_id, compound = root
    if tag_id != TAG_COMPOUND or not isinstance(compound, dict):
        raise LanError("servers.dat 根标签不是 Compound，文件可能损坏")
    servers_tag = compound.get("servers")
    if not servers_tag or servers_tag[0] != TAG_LIST:
        return []
    _elem, items = servers_tag[1]
    entries = []
    for item in items:
        if not isinstance(item, tuple) or item[0] != TAG_COMPOUND:
            continue
        fields = item[1]

        def text(key):
            value = fields.get(key)
            return str(value[1]) if value and value[0] == TAG_STRING \
                else ""

        def flag(key):
            value = fields.get(key)
            return bool(value[1]) if value and value[0] == TAG_BYTE \
                else None
        ip = text("ip")
        if not ip:
            continue
        try:
            entry = ServerEntry(
                name=text("name") or ip, address=ip,
                icon=text("icon"),
                hide_address=bool(flag("hideAddress")),
                accept_textures=flag("acceptTextures"))
        except ServerError:
            continue  # 跳过游戏里损坏/非法地址条目
        # 保留未知字段，导出时原样写回
        known = {"name", "ip", "icon", "acceptTextures", "hideAddress"}
        entry.extra_nbt = {k: v for k, v in fields.items()
                           if k not in known}
        entries.append(entry)
    return entries


def write_servers_dat(entries: list[ServerEntry], path,
                      backup: bool = True) -> Path:
    """写 servers.dat（未压缩 NBT，与游戏格式一致）；覆盖前先备份。"""
    from .worlds import (TAG_BYTE, TAG_COMPOUND, TAG_LIST, TAG_STRING,
                         dump_nbt)
    path = Path(path).expanduser()
    items = []
    for entry in entries:
        fields: dict = {}
        fields.update(getattr(entry, "extra_nbt", {}) or {})
        fields["name"] = (TAG_STRING, entry.name)
        fields["ip"] = (TAG_STRING, entry.address)
        if entry.icon:
            fields["icon"] = (TAG_STRING, entry.icon)
        if entry.accept_textures is not None:
            fields["acceptTextures"] = (
                TAG_BYTE, 1 if entry.accept_textures else 0)
        if entry.hide_address:
            fields["hideAddress"] = (TAG_BYTE, 1)
        items.append((TAG_COMPOUND, fields))
    root = (TAG_COMPOUND,
            {"servers": (TAG_LIST, (TAG_COMPOUND, items))})
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.is_file():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup_path = path.with_name(f"servers.dat.bak-{stamp}")
        backup_path.write_bytes(path.read_bytes())
    tmp = path.with_suffix(".dat.tmp")
    tmp.write_bytes(dump_nbt(root, gzip_compress=False))
    tmp.replace(path)
    return path


def import_servers_dat(store, path, overwrite: bool = False) -> dict:
    """把 servers.dat 条目并入收藏（按地址去重）。"""
    imported = skipped = 0
    for entry in read_servers_dat(path):
        existing = store.get(entry.address) or store.get(entry.name)
        if existing and not overwrite:
            skipped += 1
            continue
        store.add(entry.name, entry.address, overwrite=True,
                  group=getattr(entry, "group", "") or "游戏导入",
                  icon=entry.icon, hide_address=entry.hide_address,
                  accept_textures=entry.accept_textures)
        imported += 1
    return {"imported": imported, "skipped": skipped}


# ------------------------------------------------------------ P2P 预留
class P2PProvider:
    """P2P 联机接口预留（未实现）：未来接入开源组件时实现本协议。

    当前所有方法明确抛 LanError，不伪造联机可用。"""

    name = "p2p-unimplemented"

    def start_host(self, motd: str = "") -> dict:
        raise LanError("P2P 联机尚未实现。\n" + P2P_FEASIBILITY)

    def start_join(self, room_code: str) -> dict:
        raise LanError("P2P 联机尚未实现。\n" + P2P_FEASIBILITY)

    def stop(self) -> None:
        return None

    def status(self) -> dict:
        return {"implemented": False, "provider": self.name,
                "feasibility": P2P_FEASIBILITY}

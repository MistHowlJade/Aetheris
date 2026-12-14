"""服务器列表/延迟检测测试：VarInt、地址、SRV、MOTD、假服务器 Ping、收藏存储。"""
from __future__ import annotations

import json
import socket
import struct
import tempfile
import threading
import unittest
from pathlib import Path

from mc_launcher import servers
from mc_launcher.servers import (ServerError, ServerStore, decode_varint,
                                 encode_varint, motd_to_text, parse_address,
                                 parse_srv_response, parse_status_json,
                                 ping_server, quick_join_args)


class VarIntTest(unittest.TestCase):
    def test_roundtrip(self):
        for value in (0, 1, 127, 128, 255, 25565, 767, 2 ** 31 - 1, -1, -2147483648):
            encoded = encode_varint(value)
            decoded, offset = decode_varint(encoded)
            self.assertEqual(decoded, value)
            self.assertEqual(offset, len(encoded))

    def test_known_encodings(self):
        self.assertEqual(encode_varint(0), b"\x00")
        self.assertEqual(encode_varint(128), b"\x80\x01")
        self.assertEqual(encode_varint(-1), b"\xff\xff\xff\xff\x0f")

    def test_truncated(self):
        with self.assertRaises(ServerError):
            decode_varint(b"\x80")
        with self.assertRaises(ServerError):
            decode_varint(b"\xff\xff\xff\xff\xff\x01")


class AddressTest(unittest.TestCase):
    def test_plain_host(self):
        addr = parse_address("mc.example.com")
        self.assertEqual((addr.host, addr.port, addr.explicit_port),
                         ("mc.example.com", 25565, False))
        self.assertEqual(addr.display(), "mc.example.com")

    def test_host_port(self):
        addr = parse_address("mc.example.com:25566")
        self.assertEqual((addr.host, addr.port), ("mc.example.com", 25566))
        self.assertEqual(addr.display(), "mc.example.com:25566")

    def test_ipv6(self):
        addr = parse_address("[2001:db8::1]:25565")
        self.assertEqual((addr.host, addr.port), ("2001:db8::1", 25565))
        self.assertEqual(addr.display(), "[2001:db8::1]:25565")
        addr2 = parse_address("2001:db8::1")
        self.assertEqual(addr2.host, "2001:db8::1")

    def test_strips_scheme_and_trailing_dot(self):
        self.assertEqual(parse_address("https://mc.example.com./").host,
                         "mc.example.com")

    def test_invalid(self):
        for bad in ("", "  ", "host:0", "host:65536", "host:abc", "a b.com",
                    "[::1"):
            with self.assertRaises(ServerError, msg=bad):
                parse_address(bad)


class MotdTest(unittest.TestCase):
    def test_plain_string_with_color_codes(self):
        self.assertEqual(motd_to_text("§a欢迎 §l来到服务器"), "欢迎 来到服务器")

    def test_nested_extra(self):
        desc = {"text": "§6大厅 ", "extra": [
            {"text": "在线", "extra": [{"text": "！"}]},
            {"text": "\n第二行"}]}
        self.assertEqual(motd_to_text(desc), "大厅 在线！\n第二行")

    def test_list_and_none(self):
        self.assertEqual(motd_to_text([{"text": "a"}, "b"]), "ab")
        self.assertEqual(motd_to_text(None), "")


class SrvTest(unittest.TestCase):
    def _build_response(self) -> bytes:
        # 问题段 + 一个 SRV 回答（用压缩指针指回问题名）
        qname = servers._encode_dns_name("_minecraft._tcp.example.com")
        header = struct.pack(">HHHHHH", 0x4D43, 0x8180, 1, 1, 0, 0)
        question = qname + struct.pack(">HH", 33, 1)
        target = servers._encode_dns_name("mc.example.com")
        rdata = struct.pack(">HHH", 0, 5, 25566) + target
        answer = (b"\xc0\x0c" + struct.pack(">HHIH", 33, 1, 300, len(rdata))
                  + rdata)
        return header + question + answer

    def test_parse_srv(self):
        records = parse_srv_response(self._build_response())
        self.assertEqual(records, [(0, 5, 25566, "mc.example.com")])

    def test_parse_srv_truncated(self):
        with self.assertRaises(ServerError):
            parse_srv_response(b"\x00\x01")


class StatusJsonTest(unittest.TestCase):
    def test_parse(self):
        raw = {"version": {"name": "1.21.4", "protocol": 769},
               "players": {"online": 3, "max": 20,
                           "sample": [{"name": "Steve"}, {"name": "Alex"},
                                      {"id": "x"}]},
               "description": {"text": "§a你好"},
               "favicon": "data:image/png;base64,iVBORw0KGgo="}
        status = parse_status_json(raw, parse_address("mc.example.com"), 12.3)
        self.assertTrue(status.online)
        self.assertEqual(status.version_name, "1.21.4")
        self.assertEqual(status.player_sample, ["Steve", "Alex"])
        self.assertEqual(status.motd, "你好")
        self.assertIn("3/20", status.summary())

    def test_bad_favicon_dropped(self):
        status = parse_status_json({"favicon": "http://evil/x.png"},
                                   parse_address("a.com"), None)
        self.assertEqual(status.favicon, "")


class FakeServerTest(unittest.TestCase):
    """本地假 Minecraft 服务器，验证完整握手→状态→Ping 流程。"""

    def _serve_once(self, status: dict) -> int:
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]

        def handle():
            conn, _ = listener.accept()
            with conn:
                servers._read_packet(conn)   # handshake
                servers._read_packet(conn)   # status request
                payload = json.dumps(status).encode()
                body = encode_varint(len(payload)) + payload
                conn.sendall(servers._packet(0x00, body))
                packet_id, ping = servers._read_packet(conn)
                if packet_id == 0x01:
                    conn.sendall(servers._packet(0x01, ping))
            listener.close()

        threading.Thread(target=handle, daemon=True).start()
        return port

    def test_ping_online(self):
        port = self._serve_once({
            "version": {"name": "Paper 1.21.4", "protocol": 769},
            "players": {"online": 1, "max": 100},
            "description": "测试服务器"})
        status = ping_server(f"127.0.0.1:{port}", timeout=3)
        self.assertTrue(status.online, status.error)
        self.assertEqual(status.version_name, "Paper 1.21.4")
        self.assertIsNotNone(status.latency_ms)
        self.assertGreaterEqual(status.latency_ms, 0)

    def test_ping_refused(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        status = ping_server(f"127.0.0.1:{port}", timeout=2)
        self.assertFalse(status.online)
        # Windows 防火墙可能丢弃连接表现为超时，两种都算不可达
        self.assertTrue("拒绝" in status.error or "超时" in status.error,
                        status.error)

    def test_ping_bad_address(self):
        status = ping_server("host:notaport")
        self.assertFalse(status.online)
        self.assertIn("端口", status.error)


class QuickJoinTest(unittest.TestCase):
    def test_modern(self):
        self.assertEqual(quick_join_args("mc.example.com:25566", "1.21.4"),
                         ["--quickPlayMultiplayer", "mc.example.com:25566"])
        self.assertEqual(quick_join_args("mc.example.com", "1.20.1"),
                         ["--quickPlayMultiplayer", "mc.example.com:25565"])

    def test_legacy_and_unknown(self):
        expected = ["--server", "mc.example.com", "--port", "25565"]
        self.assertEqual(quick_join_args("mc.example.com", "1.19.4"), expected)
        self.assertEqual(quick_join_args("mc.example.com", ""), expected)
        self.assertEqual(quick_join_args("mc.example.com", "fabric-loader-0.16"),
                         expected)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "servers.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_list_remove_persist(self):
        store = ServerStore(self.path)
        store.add("生存服", "mc.example.com")
        store.add("", "play.example.org:25566")
        self.assertEqual([e.name for e in store.list()],
                         ["生存服", "play.example.org:25566"])
        reloaded = ServerStore(self.path)
        self.assertEqual(len(reloaded.list()), 2)
        removed = reloaded.remove("生存服")
        self.assertEqual(removed.address, "mc.example.com")
        self.assertEqual(len(ServerStore(self.path).list()), 1)

    def test_duplicate_and_overwrite(self):
        store = ServerStore(self.path)
        store.add("A", "a.example.com")
        with self.assertRaises(ServerError):
            store.add("A", "b.example.com")
        store.add("A", "b.example.com", overwrite=True)
        self.assertEqual(store.get("a").address, "b.example.com")

    def test_move_and_missing(self):
        store = ServerStore(self.path)
        for name in ("一", "二", "三"):
            store.add(name, f"{name}.example.com")
        store.move("三", -1)
        self.assertEqual([e.name for e in store.list()], ["一", "三", "二"])
        with self.assertRaises(ServerError):
            store.remove("不存在")

    def test_corrupt_file_tolerated(self):
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(ServerStore(self.path).list(), [])
        self.path.write_text(json.dumps({"servers": [
            {"name": "好", "address": "ok.example.com"},
            {"name": "坏", "address": ""}]}), encoding="utf-8")
        self.assertEqual([e.name for e in ServerStore(self.path).list()],
                         ["好"])


if __name__ == "__main__":
    unittest.main()

try:
    import ci_diag  # noqa: F401  CI 失败 annotation 诊断
except ImportError:
    from tests import ci_diag  # noqa: F401

"""v0.16：局域网发现 / 直连助手 / servers 分组排序导入导出 /
servers.dat NBT 互通 / P2P 预留。"""
import json
import socket
import tempfile
import unittest
from pathlib import Path

from mc_launcher import lan
from mc_launcher.servers import (ServerAddress, ServerEntry, ServerError,
                                 ServerStatus, ServerStore)


class FakeSocket:
    def __init__(self, datagrams):
        self.datagrams = list(datagrams)
        self.timeout = None
        self.closed = False

    def settimeout(self, value):
        self.timeout = value

    def recvfrom(self, size):
        if not self.datagrams:
            raise socket.timeout()
        return self.datagrams.pop(0)

    def close(self):
        self.closed = True


class LanParseTest(unittest.TestCase):
    def test_parse_datagram(self):
        world = lan.parse_lan_datagram(
            lan.build_lan_datagram("§a小明的世界", 54321), "192.168.1.5")
        self.assertEqual(world.motd, "小明的世界")
        self.assertEqual(world.port, 54321)
        self.assertEqual(world.address, "192.168.1.5:54321")

    def test_parse_rejects_garbage(self):
        self.assertIsNone(lan.parse_lan_datagram(b"hello", "1.2.3.4"))
        self.assertIsNone(lan.parse_lan_datagram(
            b"[MOTD]x[/MOTD][AD]99999[/AD]", "1.2.3.4"))
        self.assertIsNone(lan.parse_lan_datagram(b"", "1.2.3.4"))

    def test_discover_dedupes_and_ignores_garbage(self):
        sock = FakeSocket([
            (lan.build_lan_datagram("世界A", 1000), ("192.168.1.5", 4445)),
            (b"garbage", ("192.168.1.9", 4445)),
            (lan.build_lan_datagram("世界A改名", 1000),
             ("192.168.1.5", 4445)),
            (lan.build_lan_datagram("世界B", 2000), ("192.168.1.6", 4445)),
        ])
        worlds = lan.discover_lan_worlds(timeout=1.0, sock=sock)
        self.assertEqual(len(worlds), 2)
        by_addr = {w.address: w for w in worlds}
        self.assertEqual(by_addr["192.168.1.5:1000"].motd, "世界A改名")

    def test_discover_timeout_empty(self):
        worlds = lan.discover_lan_worlds(timeout=0.2, sock=FakeSocket([]))
        self.assertEqual(worlds, [])

    def test_lan_join_args(self):
        world = lan.LanWorld(motd="x", port=54321, host="192.168.1.5")
        self.assertEqual(lan.lan_join_args(world, "1.21.4"),
                         ["--quickPlayMultiplayer", "192.168.1.5:54321"])
        self.assertEqual(lan.lan_join_args(world, "1.19.2"),
                         ["--server", "192.168.1.5", "--port", "54321"])
        with self.assertRaises(lan.LanError):
            lan.lan_join_args(lan.LanWorld(motd="x", port=1))


class DirectConnectTest(unittest.TestCase):
    def test_srv_and_ping_and_join_args(self):
        def fake_srv(address):
            return ServerAddress(host="real.example.com", port=25566)
        def fake_ping(address, timeout=5.0):
            return ServerStatus(address=address, online=True,
                                latency_ms=23.0, version_name="1.21.4",
                                players_online=3, players_max=20,
                                motd="欢迎")
        result = lan.direct_connect(
            "mc.example.com", game_version="1.21.4",
            srv_resolver=fake_srv, pinger=fake_ping)
        self.assertTrue(result.srv_used)
        self.assertEqual(result.resolved_host, "real.example.com")
        self.assertEqual(result.join_args,
                         ["--quickPlayMultiplayer", "mc.example.com:25565"])
        self.assertIn("23 ms", result.summary())
        data = result.to_dict()
        self.assertEqual(data["status"]["players_online"], 3)

    def test_offline_note_and_no_ping(self):
        result = lan.direct_connect(
            "127.0.0.1:25565", ping=False,
            srv_resolver=lambda a: a)
        self.assertIsNone(result.status)
        self.assertFalse(result.srv_used)
        def fake_ping(address, timeout=5.0):
            return ServerStatus(address=address, online=False,
                                error="连接超时")
        result = lan.direct_connect(
            "127.0.0.1", srv_resolver=lambda a: a, pinger=fake_ping)
        self.assertIn("离线", result.note)

    def test_invalid_address(self):
        with self.assertRaises(ServerError):
            lan.direct_connect("")


class ServerStoreEnhanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ServerStore(Path(self.tmp.name) / "servers.json")
        self.store.add("B服", "b.example.com", group="生存")
        self.store.add("A服", "a.example.com", group="生存")
        self.store.add("小游戏", "mini.example.com")

    def tearDown(self):
        self.tmp.cleanup()

    def test_groups_and_filter(self):
        groups = self.store.groups()
        self.assertEqual(groups[0], {"group": "生存", "count": 2})
        self.assertEqual(len(self.store.list(group="生存")), 2)
        self.assertEqual(len(self.store.list(group="")), 1)
        self.store.set_group("小游戏", "小游戏组")
        self.assertEqual(self.store.get("小游戏").group, "小游戏组")

    def test_sort_and_move_persist(self):
        self.store.sort("name")
        names = [e.name for e in self.store.list()]
        self.assertEqual(names, sorted(names, key=str.lower))
        self.store.move(names[-1], -10)
        reloaded = ServerStore(self.store.path)
        self.assertEqual(reloaded.list()[0].name, names[-1])
        with self.assertRaises(ServerError):
            self.store.sort("bogus")

    def test_export_import_json(self):
        out = Path(self.tmp.name) / "export.json"
        self.store.export_json(out)
        other = ServerStore(Path(self.tmp.name) / "other.json")
        result = other.import_json(out)
        self.assertEqual(result, {"imported": 3, "skipped": 0})
        self.assertEqual(other.get("A服").group, "生存")
        again = other.import_json(out)  # 重复默认跳过
        self.assertEqual(again, {"imported": 0, "skipped": 3})
        bad = Path(self.tmp.name) / "bad.json"
        bad.write_text(json.dumps({"servers": [{"name": "x"}]}))
        self.assertEqual(other.import_json(bad)["skipped"], 1)


class ServersDatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dat = Path(self.tmp.name) / "servers.dat"

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_trip_with_icon_and_flags(self):
        entries = [
            ServerEntry(name="生存服", address="mc.example.com",
                        icon="aGVsbG8=", hide_address=True,
                        accept_textures=True),
            ServerEntry(name="二服", address="two.example.com:25566",
                        accept_textures=False),
        ]
        lan.write_servers_dat(entries, self.dat)
        raw = self.dat.read_bytes()
        self.assertNotEqual(raw[:2], b"\x1f\x8b")  # 游戏格式未压缩
        loaded = lan.read_servers_dat(self.dat)
        self.assertEqual([e.name for e in loaded], ["生存服", "二服"])
        self.assertEqual(loaded[0].icon, "aGVsbG8=")
        self.assertTrue(loaded[0].hide_address)
        self.assertTrue(loaded[0].accept_textures)
        self.assertFalse(loaded[1].accept_textures)
        self.assertEqual(loaded[1].address, "two.example.com:25566")

    def test_unknown_fields_preserved(self):
        from mc_launcher.worlds import (TAG_COMPOUND, TAG_INT, TAG_LIST,
                                        TAG_STRING, dump_nbt)
        root = (TAG_COMPOUND, {"servers": (TAG_LIST, (TAG_COMPOUND, [
            (TAG_COMPOUND, {"name": (TAG_STRING, "X"),
                            "ip": (TAG_STRING, "x.example.com"),
                            "futureField": (TAG_INT, 42)})]))})
        self.dat.write_bytes(dump_nbt(root, gzip_compress=False))
        loaded = lan.read_servers_dat(self.dat)
        self.assertIn("futureField", loaded[0].extra_nbt)
        lan.write_servers_dat(loaded, self.dat)
        reloaded = lan.read_servers_dat(self.dat)
        self.assertEqual(reloaded[0].extra_nbt["futureField"][1], 42)

    def test_backup_on_overwrite_and_import(self):
        lan.write_servers_dat(
            [ServerEntry(name="旧", address="old.example.com")], self.dat)
        lan.write_servers_dat(
            [ServerEntry(name="新", address="new.example.com")], self.dat)
        backups = list(Path(self.tmp.name).glob("servers.dat.bak-*"))
        self.assertEqual(len(backups), 1)
        store = ServerStore(Path(self.tmp.name) / "servers.json")
        result = lan.import_servers_dat(store, self.dat)
        self.assertEqual(result["imported"], 1)
        self.assertEqual(store.get("新").group, "游戏导入")

    def test_missing_and_corrupt(self):
        with self.assertRaises(lan.LanError):
            lan.read_servers_dat(Path(self.tmp.name) / "nope.dat")
        self.dat.write_bytes(b"\x0a\x00\x00garbage")
        with self.assertRaises(lan.LanError):
            lan.read_servers_dat(self.dat)

    def test_empty_list(self):
        lan.write_servers_dat([], self.dat)
        self.assertEqual(lan.read_servers_dat(self.dat), [])


class P2PReservedTest(unittest.TestCase):
    def test_not_implemented_honest(self):
        provider = lan.P2PProvider()
        self.assertFalse(provider.status()["implemented"])
        with self.assertRaises(lan.LanError):
            provider.start_host()
        with self.assertRaises(lan.LanError):
            provider.start_join("room")
        self.assertIn("未实现", lan.P2P_FEASIBILITY)


if __name__ == "__main__":
    unittest.main()

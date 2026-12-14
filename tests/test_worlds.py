"""v0.13 世界与玩家测试：NBT 解析（构造 fixture）、统计/进度、
存档复制/重命名/删除防穿越与备份联动。"""
import gzip
import json
import struct
import tempfile
import unittest
from pathlib import Path

from mc_launcher import worlds


# ---------- NBT fixture 构造器 ----------
def _s(text):
    raw = text.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


def _tag(tag_id, name, payload):
    return struct.pack(">b", tag_id) + _s(name) + payload


def byte(name, v):
    return _tag(1, name, struct.pack(">b", v))


def short(name, v):
    return _tag(2, name, struct.pack(">h", v))


def integer(name, v):
    return _tag(3, name, struct.pack(">i", v))


def long_(name, v):
    return _tag(4, name, struct.pack(">q", v))


def float_(name, v):
    return _tag(5, name, struct.pack(">f", v))


def double(name, v):
    return _tag(6, name, struct.pack(">d", v))


def byte_array(name, raw):
    return _tag(7, name, struct.pack(">i", len(raw)) + raw)


def string(name, v):
    return _tag(8, name, _s(v))


def list_(name, elem_tag, payloads):
    return _tag(9, name, struct.pack(">bi", elem_tag, len(payloads))
                + b"".join(payloads))


def compound(name, children):
    return _tag(10, name, b"".join(children) + b"\x00")


def int_array(name, values):
    return _tag(11, name, struct.pack(">i", len(values))
                + b"".join(struct.pack(">i", v) for v in values))


def long_array(name, values):
    return _tag(12, name, struct.pack(">i", len(values))
                + b"".join(struct.pack(">q", v) for v in values))


def make_level_dat(level_name="我的世界", seed=1234567890123,
                   compress=True, extra_data=()):
    data = compound("Data", [
        string("LevelName", level_name),
        integer("GameType", 0),
        byte("Difficulty", 2),
        byte("hardcore", 0),
        byte("allowCommands", 1),
        long_("Time", 480000),
        long_("DayTime", 6000),
        long_("LastPlayed", 1734000000000),
        integer("SpawnX", 100), integer("SpawnY", 64),
        integer("SpawnZ", -200),
        byte("raining", 1), byte("thundering", 0),
        compound("Version", [string("Name", "1.21.4"),
                             integer("Id", 4189), byte("Snapshot", 0)]),
        compound("WorldGenSettings", [
            long_("seed", seed),
            compound("dimensions", [
                compound("minecraft:overworld", [
                    compound("generator", [
                        string("type", "minecraft:noise")])])])]),
        compound("Player", [
            float_("Health", 18.5), short("foodLevel", 17),
            integer("XpLevel", 30), string("Dimension",
                                            "minecraft:overworld"),
            list_("Pos", 6, [struct.pack(">d", 1.5),
                             struct.pack(">d", 64.0),
                             struct.pack(">d", -2.5)]),
        ]),
        # 覆盖其余标签类型
        double("CustomDouble", 3.25),
        byte_array("CustomBytes", b"\x01\x02\x03"),
        int_array("CustomInts", [1, -2, 3]),
        long_array("CustomLongs", [10 ** 12, -5]),
        list_("CustomStrings", 8, [_s("甲"), _s("乙")]),
        list_("CustomCompounds", 10,
              [integer("a", 1) + b"\x00", integer("b", 2) + b"\x00"]),
        *extra_data,
    ])
    root = struct.pack(">b", 10) + _s("") + data + b"\x00"
    return gzip.compress(root) if compress else root


class WorldFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name)
        self.world = self.game / "saves" / "我的世界"
        self.world.mkdir(parents=True)
        (self.world / "level.dat").write_bytes(make_level_dat())
        (self.world / "session.lock").write_bytes(b"lock")
        (self.world / "region").mkdir()
        (self.world / "region" / "r.0.0.mca").write_bytes(b"x" * 100)

    def tearDown(self):
        self.tmp.cleanup()


class NbtParseTest(WorldFixture):
    def test_world_info_fields(self):
        info = worlds.world_info(self.game, "我的世界")
        self.assertEqual(info.level_name, "我的世界")
        self.assertEqual(info.seed, 1234567890123)
        self.assertEqual(info.version_name, "1.21.4")
        self.assertEqual(info.data_version, 4189)
        self.assertEqual(info.game_type_label, "生存")
        self.assertEqual(info.difficulty_label, "普通")
        self.assertTrue(info.allow_commands)
        self.assertFalse(info.hardcore)
        self.assertEqual(info.spawn, [100, 64, -200])
        self.assertEqual(info.play_days, 20.0)
        self.assertEqual(info.generator, "minecraft:noise")
        self.assertTrue(info.raining)
        self.assertEqual(info.player["health"], 18.5)
        self.assertEqual(info.player["xp_level"], 30)
        self.assertEqual(info.player["pos"], [1.5, 64.0, -2.5])
        self.assertIn("种子：1234567890123", info.summary())
        self.assertEqual(info.to_dict()["seed"], 1234567890123)

    def test_all_tag_types(self):
        root = worlds.read_nbt_file(self.world / "level.dat")
        data = root["Data"]
        self.assertEqual(data["CustomDouble"], 3.25)
        self.assertEqual(data["CustomBytes"], b"\x01\x02\x03")
        self.assertEqual(data["CustomInts"], [1, -2, 3])
        self.assertEqual(data["CustomLongs"], [10 ** 12, -5])
        self.assertEqual(data["CustomStrings"], ["甲", "乙"])
        self.assertEqual(data["CustomCompounds"], [{"a": 1}, {"b": 2}])

    def test_uncompressed_and_old_seed(self):
        old = self.game / "saves" / "旧世界"
        old.mkdir(parents=True)
        raw = make_level_dat("旧世界", compress=False,
                             extra_data=[long_("RandomSeed", -42)])
        # 去掉 WorldGenSettings 不易构造，直接验证未压缩可读
        (old / "level.dat").write_bytes(raw)
        info = worlds.world_info(self.game, "旧世界")
        self.assertEqual(info.level_name, "旧世界")
        self.assertEqual(info.seed, 1234567890123)  # 新字段优先

    def test_corrupt_nbt_rejected(self):
        bad = self.game / "saves" / "坏世界"
        bad.mkdir(parents=True)
        (bad / "level.dat").write_bytes(b"\x0a\x00\x00\x63garbage")
        with self.assertRaises(worlds.NBTError):
            worlds.world_info(self.game, "坏世界")
        (bad / "level.dat").write_bytes(gzip.compress(b"\x0a\x00"))
        with self.assertRaises(worlds.NBTError):
            worlds.world_info(self.game, "坏世界")

    def test_huge_list_length_rejected(self):
        payload = struct.pack(">b", 10) + _s("") + _tag(
            9, "x", struct.pack(">bi", 3, 99999999)) + b"\x00"
        with self.assertRaises(worlds.NBTError):
            worlds.parse_nbt(payload)

    def test_typed_roundtrip_preserves_types(self):
        root = worlds.read_nbt_file(self.world / "level.dat", typed=True)
        again = worlds.parse_nbt(worlds.dump_nbt(root))
        self.assertEqual(again["Data"]["LevelName"], "我的世界")
        self.assertEqual(again["Data"]["CustomLongs"], [10 ** 12, -5])
        self.assertEqual(again["Data"]["Player"]["Health"], 18.5)


class PlayerStatsTest(WorldFixture):
    def setUp(self):
        super().setUp()
        stats = self.world / "stats"
        stats.mkdir()
        (stats / "aaaa-1111.json").write_text(json.dumps({
            "stats": {
                "minecraft:custom": {
                    "minecraft:play_time": 720000,
                    "minecraft:deaths": 3,
                    "minecraft:mob_kills": 50,
                    "minecraft:jump": 1000,
                    "minecraft:walk_one_cm": 500000,
                    "minecraft:sprint_one_cm": 100000},
                "minecraft:mined": {"minecraft:stone": 200,
                                    "minecraft:dirt": 50},
                "minecraft:crafted": {"minecraft:torch": 64}},
            "DataVersion": 4189}), encoding="utf-8")
        (stats / "bbbb-2222.json").write_text(json.dumps({
            "stat.playOneMinute": 36000, "stat.deaths": 1}),
            encoding="utf-8")  # 旧格式
        adv = self.world / "advancements"
        adv.mkdir()
        (adv / "aaaa-1111.json").write_text(json.dumps({
            "minecraft:story/root": {"criteria": {}, "done": True},
            "minecraft:story/mine_stone": {"criteria": {},
                                           "done": False}}),
            encoding="utf-8")

    def test_stats_summary(self):
        result = worlds.player_stats(self.game, "我的世界")
        self.assertEqual(result["player_count"], 2)
        first = result["players"][0]
        self.assertEqual(first["play_hours"], 10.0)
        self.assertEqual(first["deaths"], 3)
        self.assertEqual(first["mined_total"], 250)
        self.assertEqual(first["distance_km"], 6.0)
        self.assertEqual(result["totals"]["deaths"], 4)
        self.assertEqual(result["advancements"]["done"], 1)
        self.assertEqual(result["advancements"]["total"], 2)
        text = worlds.format_player_stats(result)
        self.assertIn("游玩小时 10.0", text)
        self.assertIn("进度", text)

    def test_no_stats_honest_empty(self):
        empty = self.game / "saves" / "新世界"
        empty.mkdir(parents=True)
        (empty / "level.dat").write_bytes(make_level_dat("新世界"))
        result = worlds.player_stats(self.game, "新世界")
        self.assertEqual(result["player_count"], 0)
        self.assertIn("暂无 stats", worlds.format_player_stats(result))


class WorldOpsTest(WorldFixture):
    def test_copy_world_updates_level_name_skips_lock(self):
        result = worlds.copy_world(self.game, "我的世界", "副本世界")
        dest = self.game / "saves" / "副本世界"
        self.assertTrue((dest / "region" / "r.0.0.mca").is_file())
        self.assertFalse((dest / "session.lock").exists())
        self.assertTrue(result["level_name_updated"])
        self.assertEqual(
            worlds.world_info(self.game, "副本世界").level_name,
            "副本世界")
        with self.assertRaises(FileExistsError):
            worlds.copy_world(self.game, "我的世界", "副本世界")

    def test_rename_world(self):
        result = worlds.rename_world(self.game, "我的世界", "新名字")
        self.assertFalse(self.world.exists())
        self.assertTrue(result["level_name_updated"])
        info = worlds.world_info(self.game, "新名字")
        self.assertEqual(info.level_name, "新名字")
        self.assertEqual(info.seed, 1234567890123)  # 其余标签保留

    def test_delete_requires_confirm_and_backs_up(self):
        with self.assertRaises(ValueError):
            worlds.delete_world(self.game, "我的世界")
        self.assertTrue(self.world.exists())
        result = worlds.delete_world(self.game, "我的世界", confirm=True)
        self.assertFalse(self.world.exists())
        self.assertTrue(Path(result["backup_path"]).is_file())
        self.assertIn("backups", result["backup_path"])

    def test_delete_no_backup(self):
        result = worlds.delete_world(self.game, "我的世界", confirm=True,
                                     backup_first=False)
        self.assertEqual(result["backup_path"], "")
        self.assertFalse(self.world.exists())

    def test_traversal_and_illegal_names_rejected(self):
        for bad in ("../evil", "a/b", "a\\b", "..", "", "CON",
                    "name.", "x" * 101):
            with self.assertRaises(ValueError, msg=bad):
                worlds.validate_world_name(bad)
        with self.assertRaises(ValueError):
            worlds.copy_world(self.game, "我的世界", "../evil")
        with self.assertRaises(ValueError):
            worlds.delete_world(self.game, "../我的世界", confirm=True)

    def test_missing_and_non_world_rejected(self):
        with self.assertRaises(FileNotFoundError):
            worlds.world_info(self.game, "不存在")
        plain = self.game / "saves" / "普通文件夹"
        plain.mkdir(parents=True)
        with self.assertRaises(ValueError):
            worlds.delete_world(self.game, "普通文件夹", confirm=True)

    def test_symlink_world_rejected(self):
        link = self.game / "saves" / "链接世界"
        try:
            link.symlink_to(self.world, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("平台不支持符号链接")
        with self.assertRaises(ValueError):
            worlds.delete_world(self.game, "链接世界", confirm=True)
        self.assertTrue(self.world.exists())


if __name__ == "__main__":
    unittest.main()

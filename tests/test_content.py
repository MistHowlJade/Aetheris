"""v0.2 内容管理 / 实例 / 存档备份单元测试（临时目录，不联网）。"""
import json
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

from mc_launcher.backup import (backup_world, delete_backup, list_backups,
                                list_worlds, restore_backup)
from mc_launcher.content import (content_dir, delete_content, import_content,
                                 list_content, modrinth_kind,
                                 parse_modrinth_search,
                                 parse_modrinth_versions, pick_primary_file,
                                 set_enabled, toggle_content)
from mc_launcher.instances import Instance, InstanceStore, sanitize_name


class ContentTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.game = self.root / "game"

    def _make_source(self, name, data=b"data"):
        source = self.root / name
        source.write_bytes(data)
        return source

    def test_list_empty_when_dir_missing(self):
        self.assertEqual(list_content(self.game, "mods"), [])

    def test_import_list_enable_disable_delete(self):
        source = self._make_source("sodium.jar", b"jar-bytes")
        dest = import_content(self.game, "mods", source)
        self.assertEqual(dest, content_dir(self.game, "mods") / "sodium.jar")
        self.assertEqual(dest.read_bytes(), b"jar-bytes")

        items = list_content(self.game, "mods")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].name, "sodium.jar")
        self.assertTrue(items[0].enabled)
        self.assertEqual(items[0].kind, "mods")
        self.assertEqual(items[0].size, len(b"jar-bytes"))

        disabled = set_enabled(items[0], False)
        self.assertEqual(disabled.name, "sodium.jar.disabled")
        items = list_content(self.game, "mods")
        self.assertEqual(items[0].name, "sodium.jar")  # 展示名去掉后缀
        self.assertFalse(items[0].enabled)

        # 已是目标状态时原样返回
        self.assertEqual(set_enabled(disabled, False), disabled)

        enabled = toggle_content(disabled)
        self.assertEqual(enabled.name, "sodium.jar")
        self.assertTrue(list_content(self.game, "mods")[0].enabled)

        delete_content(enabled)
        self.assertEqual(list_content(self.game, "mods"), [])

    def test_import_duplicate_gets_suffix_not_overwrite(self):
        first = import_content(self.game, "resourcepacks",
                               self._make_source("pack.zip", b"one"))
        second = import_content(self.game, "resourcepacks",
                                self._make_source("pack.zip", b"two"))
        third = import_content(self.game, "resourcepacks",
                               self._make_source("pack.zip", b"three"))
        self.assertEqual(first.name, "pack.zip")
        self.assertEqual(second.name, "pack (1).zip")
        self.assertEqual(third.name, "pack (2).zip")
        self.assertEqual(first.read_bytes(), b"one")  # 未被覆盖
        self.assertEqual(len(list_content(self.game, "resourcepacks")), 3)

    def test_import_disabled_source_and_wrong_extension(self):
        dest = import_content(self.game, "mods",
                              self._make_source("old.jar.disabled"))
        self.assertEqual(dest.name, "old.jar.disabled")
        self.assertFalse(list_content(self.game, "mods")[0].enabled)

        with self.assertRaises(ValueError):
            import_content(self.game, "mods", self._make_source("pack.zip"))
        with self.assertRaises(FileNotFoundError):
            import_content(self.game, "mods", self.root / "不存在.jar")
        with self.assertRaises(ValueError):
            list_content(self.game, "datapacks")

    def test_set_enabled_conflict_and_delete_dir_rejected(self):
        mods = content_dir(self.game, "mods")
        mods.mkdir(parents=True)
        (mods / "a.jar").write_bytes(b"a")
        (mods / "a.jar.disabled").write_bytes(b"b")
        with self.assertRaises(FileExistsError):
            set_enabled(mods / "a.jar", False)
        with self.assertRaises(IsADirectoryError):
            delete_content(mods)
        # 非匹配扩展名不出现在列表里
        (mods / "readme.txt").write_text("hi")
        self.assertEqual([i.name for i in list_content(self.game, "mods")],
                         ["a.jar", "a.jar"])


class ModrinthParseTest(unittest.TestCase):
    def test_parse_search(self):
        data = {"hits": [{
            "slug": "sodium", "title": "Sodium", "description": "渲染优化",
            "downloads": 12345, "project_id": "AANobbMI",
            "latest_version": "mc1.21.4-0.6.5", "project_type": "mod",
            "icon_url": "https://example.invalid/icon.png",
        }, {"slug": "broken"}]}
        hits = parse_modrinth_search(data)
        self.assertEqual(hits[0]["slug"], "sodium")
        self.assertEqual(hits[0]["project_id"], "AANobbMI")
        self.assertEqual(hits[0]["downloads"], 12345)
        self.assertEqual(hits[0]["latest_version"], "mc1.21.4-0.6.5")
        self.assertEqual(hits[1]["title"], "")  # 缺字段给默认值
        self.assertEqual(parse_modrinth_search({}), [])
        self.assertEqual(parse_modrinth_search(None), [])

    def test_parse_versions_and_pick_primary(self):
        data = [{
            "id": "v1", "version_number": "0.6.5",
            "game_versions": ["1.21.4"], "loaders": ["fabric"],
            "files": [
                {"filename": "sodium-sources.jar", "url": "https://x/1",
                 "primary": False, "size": 10, "hashes": {"sha1": "aaa"}},
                {"filename": "sodium.jar", "url": "https://x/2",
                 "primary": True, "size": 20, "hashes": {"sha1": "bbb"}},
            ],
        }, {"id": "v0", "version_number": "0.6.0", "files": []}]
        versions = parse_modrinth_versions(data)
        self.assertEqual(versions[0]["game_versions"], ["1.21.4"])
        self.assertEqual(versions[0]["loaders"], ["fabric"])
        primary = pick_primary_file(versions[0])
        self.assertEqual(primary["filename"], "sodium.jar")
        self.assertEqual(primary["hashes"]["sha1"], "bbb")
        self.assertIsNone(pick_primary_file(versions[1]))
        self.assertIsNone(pick_primary_file({}))
        # 无 primary 标记时取第一个
        no_primary = {"files": [{"filename": "a.jar"}, {"filename": "b.jar"}]}
        self.assertEqual(pick_primary_file(no_primary)["filename"], "a.jar")
        self.assertEqual(parse_modrinth_versions({"nope": 1}), [])

    def test_modrinth_kind(self):
        self.assertEqual(modrinth_kind("mod"), "mods")
        self.assertEqual(modrinth_kind("resourcepack"), "resourcepacks")
        self.assertEqual(modrinth_kind("shader"), "shaderpacks")
        with self.assertRaises(ValueError):
            modrinth_kind("datapack")


class InstanceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_version_id(self):
        self.assertEqual(
            Instance("原版", game_version="1.21.4").version_id(), "1.21.4")
        self.assertEqual(
            Instance("F", game_version="1.21.4", loader="fabric",
                     loader_version="0.16.9").version_id(),
            "fabric-loader-0.16.9-1.21.4")
        # loader_version 为空时回退 game_version，由安装流程补
        self.assertEqual(
            Instance("F", game_version="1.21.4",
                     loader="fabric").version_id(), "1.21.4")
        self.assertEqual(
            Instance("Forge", game_version="1.20.1", loader="forge",
                     loader_version="47.2.0").version_id(),
            "1.20.1-forge-47.2.0")
        self.assertEqual(
            Instance("Neo", game_version="1.21.4", loader="neoforge",
                     loader_version="21.4.10").version_id(),
            "neoforge-21.4.10")
        self.assertEqual(Instance("空").version_id(), "")

    def test_effective_game_dir_and_sanitize(self):
        base = self.root / ".minecraft"
        instance = Instance("我的 世界/1", game_version="1.21.4")
        self.assertEqual(instance.effective_game_dir(base),
                         base / "instances" / "我的 世界_1")
        custom = Instance("自定义", game_dir=str(self.root / "elsewhere"))
        self.assertEqual(custom.effective_game_dir(base),
                         self.root / "elsewhere")
        relative = Instance("相对", game_dir="my-dir")
        self.assertEqual(relative.effective_game_dir(base), base / "my-dir")
        self.assertEqual(sanitize_name('a<b>c:d"e'), "a_b_c_d_e")
        self.assertEqual(sanitize_name("..."), "instance")
        self.assertEqual(sanitize_name("CON"), "CON_")

    def test_store_crud_persistence_active(self):
        path = self.root / "instances.json"
        store = InstanceStore(path)
        self.assertIsNone(store.active())
        store.add(Instance("原版", game_version="1.21.4"))
        store.add(Instance("模组服", game_version="1.21.4", loader="fabric",
                           loader_version="0.16.9", memory_mb=4096))
        self.assertEqual(store.active().name, "原版")  # 首个自动 active
        with self.assertRaises(ValueError):
            store.add(Instance("原版"))
        # overwrite 即更新
        store.add(Instance("原版", game_version="1.21.3"), overwrite=True)
        self.assertEqual(store.get("原版").game_version, "1.21.3")
        store.set_active("模组服")
        with self.assertRaises(ValueError):
            store.set_active("不存在")

        # 持久化：新 store 读回
        reloaded = InstanceStore(path)
        self.assertEqual([i.name for i in reloaded.list()], ["原版", "模组服"])
        self.assertEqual(reloaded.active().name, "模组服")
        self.assertEqual(reloaded.get("模组服").memory_mb, 4096)
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(raw["active"], "模组服")

        self.assertTrue(reloaded.remove("模组服"))
        self.assertEqual(reloaded.active().name, "原版")  # 自动切换
        self.assertFalse(reloaded.remove("模组服"))
        self.assertIsNone(reloaded.get("模组服"))


class BackupTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.game = Path(self._tmp.name) / "game"
        self.world = self.game / "saves" / "我的世界"
        (self.world / "region").mkdir(parents=True)
        (self.world / "level.dat").write_bytes(b"level-v1")
        (self.world / "region" / "r.0.0.mca").write_bytes(b"chunk")

    def test_list_worlds_and_backup_restore_roundtrip(self):
        # 没有 level.dat 的目录不算世界
        (self.game / "saves" / "空目录").mkdir()
        worlds = list_worlds(self.game)
        self.assertEqual([w["name"] for w in worlds], ["我的世界"])
        self.assertGreater(worlds[0]["size"], 0)

        backup = backup_world(self.game, "我的世界",
                              timestamp=datetime(2026, 12, 11, 21, 30, 0))
        self.assertEqual(backup.name, "我的世界-20261211-213000.zip")
        self.assertEqual(backup.parent, self.game / "backups")
        with zipfile.ZipFile(backup) as archive:
            self.assertIn("我的世界/level.dat", archive.namelist())

        backups = list_backups(self.game)
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0]["world"], "我的世界")

        # 改掉世界内容后恢复（目标已存在需 overwrite）
        (self.world / "level.dat").write_bytes(b"level-v2")
        with self.assertRaises(FileExistsError):
            restore_backup(self.game, backup)
        restored = restore_backup(self.game, backup, overwrite=True,
                                  make_safety_backup=False)
        self.assertEqual(restored, self.world)
        self.assertEqual((self.world / "level.dat").read_bytes(), b"level-v1")
        self.assertEqual((self.world / "region" / "r.0.0.mca").read_bytes(),
                         b"chunk")

    def test_restore_overwrite_makes_safety_backup(self):
        backup = backup_world(self.game, "我的世界",
                              timestamp=datetime(2026, 1, 1, 0, 0, 0))
        (self.world / "level.dat").write_bytes(b"level-v2")
        restore_backup(self.game, backup, overwrite=True)  # 默认安全备份
        backups = list_backups(self.game)
        self.assertEqual(len(backups), 2)  # 原备份 + 覆盖前的安全备份
        # 安全备份里应是覆盖前的 v2 内容
        contents = set()
        for item in backups:
            with zipfile.ZipFile(item["path"]) as archive:
                contents.add(archive.read("我的世界/level.dat"))
        self.assertEqual(contents, {b"level-v1", b"level-v2"})
        self.assertEqual((self.world / "level.dat").read_bytes(), b"level-v1")

    def test_restore_rejects_path_traversal(self):
        evil = self.root_evil = Path(self._tmp.name) / "evil.zip"
        with zipfile.ZipFile(evil, "w") as archive:
            archive.writestr("我的世界/level.dat", b"evil")
            archive.writestr("../逃逸.txt", b"pwned")
        with self.assertRaises(ValueError):
            restore_backup(self.game, evil, overwrite=True)
        self.assertFalse((self.game / "逃逸.txt").exists())
        self.assertFalse((Path(self._tmp.name) / "逃逸.txt").exists())
        # 现有世界未被破坏（校验在删除之前）
        self.assertEqual((self.world / "level.dat").read_bytes(), b"level-v1")

        absolute = Path(self._tmp.name) / "abs.zip"
        with zipfile.ZipFile(absolute, "w") as archive:
            archive.writestr("/tmp/绝对路径.txt", b"x")
        with self.assertRaises(ValueError):
            restore_backup(self.game, absolute, world_name="新世界")

    def test_delete_backup_and_missing_world(self):
        backup = backup_world(self.game, "我的世界",
                              timestamp=datetime(2026, 1, 1, 0, 0, 0))
        delete_backup(backup)
        self.assertFalse(backup.exists())
        with self.assertRaises(ValueError):
            backup_world(self.game, "../外面")
        with self.assertRaises(FileNotFoundError):
            backup_world(self.game, "不存在的世界")
        self.assertEqual(list_worlds(Path(self._tmp.name) / "nope"), [])
        self.assertEqual(list_backups(Path(self._tmp.name) / "nope"), [])


if __name__ == "__main__":
    unittest.main()

try:
    import ci_diag  # noqa: F401  CI 失败 annotation 诊断
except ImportError:
    from tests import ci_diag  # noqa: F401

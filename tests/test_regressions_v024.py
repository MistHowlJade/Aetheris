"""v0.24 回归测试：QA 发现的 bug 修复。"""
import tempfile
import unittest
from pathlib import Path

from mc_launcher.__main__ import main as entry_main
from mc_launcher.config import LauncherConfig


class ConfigCorruptTests(unittest.TestCase):
    def _load(self, content):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            p.write_text(content, encoding="utf-8")
            return LauncherConfig.load(p)

    def test_non_dict_json(self):
        for content in ("[1,2]", '"hi"', "123", "null"):
            cfg = self._load(content)
            self.assertEqual(cfg.memory_mb, 2048)

    def test_bad_numeric_fields(self):
        cfg = self._load('{"memory_mb":"abc","window_width":null,'
                         '"download_threads":"x"}')
        self.assertEqual((cfg.memory_mb, cfg.window_width,
                          cfg.download_threads), (2048, 854, 8))

    def test_bad_string_fields(self):
        cfg = self._load('{"game_dir":123,"show_snapshots":"yes"}')
        self.assertIsInstance(cfg.game_dir, str)
        self.assertTrue(cfg.game_dir)
        self.assertIs(cfg.show_snapshots, False)


class EntryTests(unittest.TestCase):
    def test_unknown_arg_rejected(self):
        self.assertEqual(entry_main(["badcmd"]), 2)
        self.assertEqual(entry_main(["--tk"]), 2)

    def test_version(self):
        self.assertEqual(entry_main(["--version"]), 0)


if __name__ == "__main__":
    unittest.main()


class QaBugTests(unittest.TestCase):
    def test_options_batch_atomic(self):
        from mc_launcher.options import load_options, set_options
        with tempfile.TemporaryDirectory() as d:
            game = Path(d)
            (game / "options.txt").write_text(
                "renderDistance:16\nfov:70\n", encoding="utf-8")
            with self.assertRaises(Exception):
                set_options(game, {"renderDistance": 20, "fov": "abc"})
            opts = load_options(game)
            self.assertEqual(opts.get("renderDistance"), "16")
            self.assertFalse((game / "options.txt.bak").exists())
            set_options(game, {"renderDistance": 20})
            self.assertEqual(load_options(game).get("renderDistance"), "20")
            self.assertIn("renderDistance:16",
                          (game / "options.txt.bak").read_text())

    def test_corrupt_stores(self):
        from mc_launcher.instances import InstanceStore
        from mc_launcher.servers import ServerStore
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "i.json"
            p.write_text('{"instances":[{"name":"x",'
                         '"isolated_dirs":123}]}')
            self.assertTrue(InstanceStore(p).list()[0].isolated_dirs)
            p = Path(d) / "s.json"
            p.write_text('{"servers":"notalist"}')
            self.assertEqual(ServerStore(p).list(), [])

    def test_datapack_disabled_toggle_by_path(self):
        from mc_launcher.datapacks import list_datapacks, toggle_datapack
        with tempfile.TemporaryDirectory() as d:
            dp = Path(d) / "saves" / "w" / "datapacks"
            dp.mkdir(parents=True)
            (dp / "a.zip.disabled").write_bytes(b"x")
            item = list_datapacks(d, "w")[0]
            self.assertFalse(item.enabled)
            toggle_datapack(d, "w", item.path)
            self.assertTrue((dp / "a.zip").exists())

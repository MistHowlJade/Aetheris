"""截图管理与 options.txt 设置测试（v0.5）。"""
import os
import struct
import tempfile
import time
import unittest
import zlib
from pathlib import Path

from mc_launcher import options as opts
from mc_launcher import screenshots as shots


def make_png(width=4, height=3):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def make_jpeg(width=640, height=480):
    # SOI + APP0(JFIF) + SOF0 + EOI，足够测段解析
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9
    sof = (b"\xff\xc0" + struct.pack(">H", 17) + b"\x08"
           + struct.pack(">HH", height, width) + b"\x03" + b"\x00" * 9)
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


class ScreenshotParseTest(unittest.TestCase):
    def test_png_size(self):
        self.assertEqual(shots.parse_png_size(make_png(1920, 1080)),
                         (1920, 1080))

    def test_png_rejects_garbage(self):
        self.assertIsNone(shots.parse_png_size(b"not a png at all....."))
        self.assertIsNone(shots.parse_png_size(b"\x89PNG\r\n\x1a\nshort"))
        bad = bytearray(make_png())
        bad[12:16] = b"XXXX"
        self.assertIsNone(shots.parse_png_size(bytes(bad)))

    def test_jpeg_size(self):
        self.assertEqual(shots.parse_jpeg_size(make_jpeg(800, 600)),
                         (800, 600))

    def test_jpeg_skips_other_segments_and_padding(self):
        data = (b"\xff\xd8\xff\xff\xff\xe1" + struct.pack(">H", 8)
                + b"Exif\x00\x00"
                + b"\xff\xc2" + struct.pack(">H", 17) + b"\x08"
                + struct.pack(">HH", 100, 200) + b"\x03" + b"\x00" * 9)
        self.assertEqual(shots.parse_jpeg_size(data), (200, 100))

    def test_jpeg_rejects_garbage(self):
        self.assertIsNone(shots.parse_jpeg_size(b"\x00\x01\x02\x03"))
        self.assertIsNone(shots.parse_jpeg_size(b"\xff\xd8\xff\xd9"))


class ScreenshotListDeleteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name)
        self.dir = self.game / "screenshots"
        self.dir.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, name, data, mtime):
        path = self.dir / name
        path.write_bytes(data)
        os.utime(path, (mtime, mtime))
        return path

    def test_list_sorted_newest_first_with_dimensions(self):
        now = time.time()
        self._write("old.png", make_png(10, 10), now - 100)
        self._write("new.jpg", make_jpeg(640, 480), now)
        self._write("mid.JPEG", make_jpeg(20, 20), now - 50)
        self._write("note.txt", b"hi", now + 100)      # 非图片不列
        (self.dir / "sub.png").mkdir()                  # 目录不列
        items = shots.list_screenshots(self.game)
        self.assertEqual([i.name for i in items],
                         ["new.jpg", "mid.JPEG", "old.png"])
        self.assertEqual((items[0].width, items[0].height, items[0].format),
                         (640, 480, "jpeg"))
        self.assertEqual(items[2].dimensions, "10×10")
        self.assertGreater(items[0].size, 0)

    def test_list_missing_dir(self):
        self.assertEqual(shots.list_screenshots(self.game / "nope"), [])

    def test_find_by_name_and_stem(self):
        self._write("2026-01-01_12.00.00.png", make_png(), time.time())
        self.assertIsNotNone(shots.find_screenshot(
            self.game, "2026-01-01_12.00.00.png"))
        self.assertIsNotNone(shots.find_screenshot(
            self.game, "2026-01-01_12.00.00"))
        self.assertIsNone(shots.find_screenshot(self.game, "不存在"))

    def test_delete_ok(self):
        path = self._write("a.png", make_png(), time.time())
        deleted = shots.delete_screenshot(self.game, "a.png")
        self.assertFalse(path.exists())
        self.assertEqual(deleted.name, "a.png")

    def test_delete_traversal_rejected(self):
        outside = self.game / "secret.png"
        outside.write_bytes(make_png())
        for evil in ("../secret.png", str(outside),
                     "sub/../../secret.png"):
            with self.assertRaises(ValueError, msg=evil):
                shots.delete_screenshot(self.game, evil)
        self.assertTrue(outside.exists())

    def test_delete_symlink_escape_rejected(self):
        outside = self.game / "outside.png"
        outside.write_bytes(make_png())
        link = self.dir / "link.png"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("平台不支持符号链接")
        with self.assertRaises(ValueError):
            shots.delete_screenshot(self.game, "link.png")
        self.assertTrue(outside.exists())

    def test_delete_non_image_and_missing(self):
        (self.dir / "a.txt").write_text("x")
        with self.assertRaises(ValueError):
            shots.delete_screenshot(self.game, "a.txt")
        with self.assertRaises(FileNotFoundError):
            shots.delete_screenshot(self.game, "missing.png")

    def test_open_dir_command_per_platform(self):
        target = str(Path("/tmp/x"))  # Windows 上分隔符为反斜杠
        self.assertEqual(shots.open_dir_command("/tmp/x", "Windows"),
                         ["explorer", target])
        self.assertEqual(shots.open_dir_command("/tmp/x", "Darwin"),
                         ["open", target])
        self.assertEqual(shots.open_dir_command("/tmp/x", "Linux"),
                         ["xdg-open", target])

    def test_open_dir_injected_runner_creates_dir(self):
        commands = []
        directory = shots.open_screenshots_dir(
            self.game / "fresh", runner=commands.append, system="Linux")
        self.assertTrue(directory.is_dir())
        self.assertEqual(commands, [["xdg-open", str(directory)]])


SAMPLE_OPTIONS = """\
# 我的设置注释
version:3955
renderDistance:12
fov:70.0
enableVsync:true
lang:zh_cn
someUnknownModKey:hello:world
key_key.jump:key.keyboard.space

resourcePacks:["vanilla","file/pack.zip"]
gamma:0.5
无冒号的怪行
"""


class OptionsParseTest(unittest.TestCase):
    def test_parse_keeps_unknown_and_order(self):
        options = opts.OptionsFile.from_text(SAMPLE_OPTIONS)
        self.assertEqual(options.get("renderDistance"), "12")
        self.assertEqual(options.get("someUnknownModKey"), "hello:world")
        self.assertEqual(options.keys()[0], "version")
        self.assertIn("resourcePacks", options)
        self.assertEqual(options.get_typed("fov"), 70.0)
        self.assertIs(options.get_typed("enableVsync"), True)

    def test_round_trip_preserves_comments_and_unknown(self):
        options = opts.OptionsFile.from_text(SAMPLE_OPTIONS)
        options.set("renderDistance", 16)
        text = options.to_text()
        self.assertIn("# 我的设置注释", text)
        self.assertIn("someUnknownModKey:hello:world", text)
        self.assertIn("无冒号的怪行", text)
        self.assertIn("renderDistance:16", text)
        # 顺序不变：renderDistance 仍在 fov 之前
        self.assertLess(text.index("renderDistance"),
                        text.index("fov:"))

    def test_set_new_key_appends(self):
        options = opts.OptionsFile.from_text("renderDistance:12\n")
        options.set("maxFps", 144)
        self.assertEqual(options.to_text(),
                         "renderDistance:12\nmaxFps:144\n")

    def test_at_least_15_known_options(self):
        self.assertGreaterEqual(len(opts.KNOWN_OPTIONS), 15)
        for key in ("renderDistance", "simulationDistance", "fov",
                    "gamma", "maxFps", "enableVsync", "fullscreen",
                    "lang", "difficulty", "particles", "graphicsMode"):
            self.assertIn(key, opts.SPECS_BY_KEY)


class OptionsValidateTest(unittest.TestCase):
    def test_bool_formats(self):
        self.assertEqual(opts.validate_value("enableVsync", True), "true")
        self.assertEqual(opts.validate_value("enableVsync", "OFF"), "false")
        self.assertEqual(opts.validate_value("fullscreen", "1"), "true")
        with self.assertRaises(ValueError):
            opts.validate_value("enableVsync", "maybe")

    def test_int_range(self):
        self.assertEqual(opts.validate_value("renderDistance", "16"), "16")
        for bad in ("1", "33", "12.5", "abc"):
            with self.assertRaises(ValueError, msg=bad):
                opts.validate_value("renderDistance", bad)

    def test_float_range_and_format(self):
        self.assertEqual(opts.validate_value("gamma", "0.50"), "0.5")
        self.assertEqual(opts.validate_value("fov", 90), "90.0")
        with self.assertRaises(ValueError):
            opts.validate_value("gamma", 1.5)
        with self.assertRaises(ValueError):
            opts.validate_value("fov", "nan")

    def test_enum_and_aliases(self):
        self.assertEqual(opts.validate_value("difficulty", "hard"), "3")
        self.assertEqual(opts.validate_value("difficulty", "2"), "2")
        self.assertEqual(opts.validate_value("graphicsMode", "fabulous"), "2")
        self.assertEqual(opts.validate_value("lang", "EN_US"), "en_us")
        self.assertEqual(opts.validate_value("lang", "it_it"), "it_it")
        with self.assertRaises(ValueError):
            opts.validate_value("difficulty", "nightmare")
        with self.assertRaises(ValueError):
            opts.validate_value("lang", "not a lang!")

    def test_unknown_key_passthrough_but_safe(self):
        self.assertEqual(opts.validate_value("modKey", "anything:ok"),
                         "anything:ok")
        with self.assertRaises(ValueError):
            opts.validate_value("bad key!", "x")
        with self.assertRaises(ValueError):
            opts.validate_value("modKey", "a\nb")


class OptionsSaveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name)
        (self.game / "options.txt").write_text(SAMPLE_OPTIONS,
                                               encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_creates_backup_and_is_atomic(self):
        old, formatted, backup = opts.set_option(
            self.game, "renderDistance", 20)
        self.assertEqual((old, formatted), ("12", "20"))
        self.assertEqual(backup, self.game / "options.txt.bak")
        self.assertIn("renderDistance:12",
                      backup.read_text(encoding="utf-8"))
        saved = (self.game / "options.txt").read_text(encoding="utf-8")
        self.assertIn("renderDistance:20", saved)
        self.assertIn("someUnknownModKey:hello:world", saved)
        # 原子写不留临时文件
        self.assertEqual(list(self.game.glob("*.tmp")), [])

    def test_validation_failure_leaves_file_untouched(self):
        before = (self.game / "options.txt").read_text(encoding="utf-8")
        with self.assertRaises(ValueError):
            opts.set_option(self.game, "renderDistance", 999)
        self.assertEqual((self.game / "options.txt").read_text(
            encoding="utf-8"), before)
        self.assertFalse((self.game / "options.txt.bak").exists())

    def test_load_missing_and_create_on_save(self):
        fresh = self.game / "fresh"
        options = opts.load_options(fresh)
        self.assertIsNone(options.get("renderDistance"))
        options.set("lang", "en_us")
        backup = options.save()
        self.assertIsNone(backup)  # 原文件不存在，无备份
        self.assertEqual(opts.load_options(fresh).get("lang"), "en_us")

    def test_restore_backup(self):
        opts.set_option(self.game, "gamma", 1.0)
        self.assertEqual(opts.load_options(self.game).get("gamma"), "1.0")
        opts.restore_backup(self.game)
        self.assertEqual(opts.load_options(self.game).get("gamma"), "0.5")
        # 备份保留，可再次恢复
        self.assertTrue((self.game / "options.txt.bak").is_file())

    def test_restore_without_backup(self):
        with self.assertRaises(FileNotFoundError):
            opts.restore_backup(self.game / "nowhere")


if __name__ == "__main__":
    unittest.main()

try:
    import ci_diag  # noqa: F401  CI 失败 annotation 诊断
except ImportError:
    from tests import ci_diag  # noqa: F401

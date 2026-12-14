"""v0.15：自更新检查 / 桌面快捷方式 / 英文 i18n 基础。"""
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mc_launcher import i18n, shortcuts, updater
from mc_launcher.config import LauncherConfig


def _release_payload(tag="v0.16.0"):
    return {"tag_name": tag, "name": f"Aetheris {tag}",
            "body": "新增联机助手", "html_url": "https://example.invalid/r",
            "published_at": "2026-12-14T00:00:00Z", "prerelease": False,
            "assets": [
                {"name": "aetheris-windows.zip",
                 "browser_download_url": "https://example.invalid/win.zip",
                 "size": 100},
                {"name": "aetheris-linux.tar.gz",
                 "browser_download_url": "https://example.invalid/lin.tgz",
                 "size": 90},
                {"name": "aetheris-macos.dmg",
                 "browser_download_url": "https://example.invalid/mac.dmg",
                 "size": 95}]}


class VersionCompareTest(unittest.TestCase):
    def test_parse_and_compare(self):
        self.assertEqual(updater.compare_versions("v0.15.0", "0.14.0"), 1)
        self.assertEqual(updater.compare_versions("0.14.0", "v0.14"), 0)
        self.assertEqual(updater.compare_versions("0.9.0", "0.14.0"), -1)
        # CI build 后缀同版本不算更新
        self.assertEqual(
            updater.compare_versions("v0.14.0-build.8", "0.14.0"), 0)
        # 预发布 < 正式版
        self.assertEqual(
            updater.compare_versions("0.16.0-beta.1", "0.16.0"), -1)
        self.assertIsNone(updater.parse_version("not-a-version"))
        self.assertTrue(updater.is_newer("v1.0.0", "0.99.0"))


class UpdateCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name) / "update-cache.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_online_update_available_and_asset_pick(self):
        result = updater.check_for_update(
            "0.15.0", fetcher=lambda url: _release_payload(),
            cache_path=self.cache)
        self.assertTrue(result.update_available)
        self.assertEqual(result.source, "online")
        self.assertEqual(result.latest_version, "0.16.0")
        self.assertIn("win.zip", result.download_url("Windows"))
        self.assertIn("lin.tgz", result.download_url("Linux"))
        self.assertIn("mac.dmg", result.download_url("Darwin"))
        self.assertIn("不会自动替换", result.summary())
        self.assertTrue(self.cache.is_file())

    def test_up_to_date_and_fresh_cache(self):
        updater.check_for_update(
            "0.16.0", fetcher=lambda url: _release_payload(),
            cache_path=self.cache)
        def boom(url):
            raise AssertionError("新鲜缓存不应联网")
        result = updater.check_for_update(
            "0.16.0", fetcher=boom, cache_path=self.cache)
        self.assertFalse(result.update_available)
        self.assertEqual(result.source, "cache")

    def test_offline_fallback_stale_cache(self):
        updater.check_for_update(
            "0.15.0", fetcher=lambda url: _release_payload(),
            cache_path=self.cache)
        def offline(url):
            raise OSError("network down")
        result = updater.check_for_update(
            "0.15.0", fetcher=offline, cache_path=self.cache, force=True)
        self.assertEqual(result.source, "cache")
        self.assertTrue(result.update_available)
        self.assertIn("离线回退", result.summary())

    def test_offline_no_cache_honest(self):
        def offline(url):
            raise OSError("network down")
        result = updater.check_for_update(
            "0.15.0", fetcher=offline, cache_path=self.cache)
        self.assertEqual(result.source, "none")
        self.assertFalse(result.update_available)
        self.assertIn("network down", result.summary())

    def test_parse_release_missing_tag(self):
        with self.assertRaises(updater.UpdateError):
            updater.parse_release({"name": "x"})


class ShortcutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dest = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_launcher_command_variants(self):
        base = shortcuts.launcher_command(executable="/opt/aetheris")
        self.assertEqual(base, ["/opt/aetheris"])
        cmd = shortcuts.launcher_command(
            instance="生存", server="mc.example.com",
            executable="/opt/aetheris")
        self.assertEqual(cmd, ["/opt/aetheris", "launch",
                               "--instance", "生存",
                               "--server", "mc.example.com"])
        cmd = shortcuts.launcher_command(version="1.21.4",
                                         executable="/opt/aetheris")
        self.assertEqual(cmd[1:], ["launch", "1.21.4"])

    def test_linux_desktop(self):
        result = shortcuts.create_shortcut(
            name="Aetheris 启动器", instance="我的 实例", dest_dir=self.dest,
            system="Linux", executable="/opt/aetheris launcher")
        self.assertEqual(result.kind, "desktop")
        text = result.path.read_text(encoding="utf-8")
        self.assertIn("[Desktop Entry]", text)
        self.assertIn('"/opt/aetheris launcher" launch --instance "我的 实例"',
                      text)
        self.assertTrue(os.access(result.path, os.X_OK))
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.create_shortcut(name="Aetheris 启动器",
                                      dest_dir=self.dest, system="Linux")

    def test_macos_command(self):
        result = shortcuts.create_shortcut(
            name="Aetheris", dest_dir=self.dest, system="Darwin",
            executable="/Applications/Aetheris")
        self.assertEqual(result.kind, "command")
        self.assertTrue(result.path.read_text(encoding="utf-8").startswith("#!/bin/zsh"))
        self.assertIn(".app", result.note)

    def test_windows_bat_fallback(self):
        with mock.patch.object(shortcuts, "_create_windows_lnk",
                               return_value=False):
            result = shortcuts.create_shortcut(
                name="Aetheris", instance="A", dest_dir=self.dest,
                system="Windows", executable=r"C:\Aetheris\aetheris.exe")
        self.assertEqual(result.kind, "bat")
        text = result.path.read_text(encoding="utf-8")
        self.assertIn(r"C:\Aetheris\aetheris.exe launch --instance A", text)
        self.assertIn(".lnk", result.note)

    def test_windows_lnk_success(self):
        def fake_lnk(path, command, working_dir, description):
            Path(path).write_bytes(b"lnk")
            return True
        with mock.patch.object(shortcuts, "_create_windows_lnk", fake_lnk):
            result = shortcuts.create_shortcut(
                name="Aetheris", dest_dir=self.dest, system="Windows",
                executable=r"C:\aetheris.exe")
        self.assertEqual(result.kind, "lnk")

    def test_url_shortcut_and_name_sanitize(self):
        result = shortcuts.create_url_shortcut(
            "发布页", "https://github.com/MistHowlJade/Aetheris",
            dest_dir=self.dest)
        self.assertIn("URL=https://", result.path.read_text(encoding="utf-8"))
        with self.assertRaises(shortcuts.ShortcutError):
            shortcuts.create_url_shortcut("x", "file:///etc/passwd",
                                          dest_dir=self.dest)
        self.assertEqual(shortcuts.sanitize_shortcut_name('a/b:c'),
                         "a_b_c")


class I18nTest(unittest.TestCase):
    def test_normalize_and_translate(self):
        self.assertEqual(i18n.normalize_language("en-US"), "en")
        self.assertEqual(i18n.normalize_language("zh_CN"), "zh")
        self.assertEqual(i18n.normalize_language("fr"), "zh")
        self.assertEqual(i18n.t("tab_launch", "en"), "Launch")
        self.assertEqual(i18n.t("tab_launch", "zh"), "启动")
        self.assertEqual(i18n.t("no_such_key", "en"), "no_such_key")
        self.assertIn("0.15.0",
                      i18n.t("current_version", "en", version="0.15.0"))

    def test_coverage_complete_for_core_keys(self):
        coverage = i18n.coverage()
        self.assertEqual(coverage["en"]["missing"], [])
        self.assertGreater(coverage["zh"]["strings"], 30)
        self.assertIn("覆盖范围", coverage["note_zh"])

    def test_config_language_persist(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = LauncherConfig(language="EN")
            cfg.save(path)
            loaded = LauncherConfig.load(path)
            self.assertEqual(loaded.language, "en")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["language"], "en")


if __name__ == "__main__":
    unittest.main()

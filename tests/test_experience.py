"""v0.12 界面与体验：历史/主题/公告/仪表盘/下载记录/日志/清理。"""
import gzip
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from mc_launcher import experience
from mc_launcher.config import LauncherConfig
from mc_launcher.instances import Instance, InstanceStore


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class ExperienceBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.game = self.root / ".minecraft"
        self.game.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()


class HistoryTests(ExperienceBase):
    def test_record_recent_stats_last_played(self):
        history = experience.LaunchHistory(self.root / "history.json")
        os.environ.pop("SPRUCE_NO_STATE_RECORD", None)
        try:
            history.record(version="1.21.4", instance="生存",
                           account="Steve", duration_seconds=3600,
                           exit_code=0)
            history.record(version="1.20.1", instance="科技",
                           duration_seconds=600, exit_code=1)
        finally:
            os.environ["SPRUCE_NO_STATE_RECORD"] = "1"
        recent = history.recent(1)
        self.assertEqual(recent[0].instance, "科技")
        self.assertIn("退出码 1", recent[0].summary())
        stats = history.stats()
        self.assertEqual(stats["total_launches"], 2)
        self.assertEqual(stats["total_play_seconds"], 4200)
        self.assertIn("生存", history.last_played())
        # 不含 token 字段
        raw = (self.root / "history.json").read_text(encoding="utf-8")
        self.assertNotIn("token", raw.lower())


class ThemeTests(ExperienceBase):
    def test_palette_dark_light_accent_preset(self):
        dark = experience.Theme(mode="dark", accent="启动器蓝").validate()
        self.assertEqual(dark.accent, "#3578c8")
        self.assertEqual(dark.palette()["accent"], "#3578c8")
        light = experience.Theme(mode="light", accent="#FF8800").validate()
        self.assertEqual(light.accent, "#ff8800")
        self.assertNotEqual(light.palette()["bg"], dark.palette()["bg"])
        bad = experience.Theme(mode="weird", accent="red").validate()
        self.assertEqual((bad.mode, bad.accent), ("system", "#3e8c46"))

    def test_theme_config_roundtrip(self):
        cfg = LauncherConfig(game_dir=str(self.game))
        experience.Theme(mode="light", accent="#ab47bc",
                         background_image="/tmp/bg.png").apply_to_config(cfg)
        path = self.root / "config.json"
        cfg.save(path)
        loaded = LauncherConfig.load(path)
        theme = experience.Theme.from_config(loaded)
        self.assertEqual(theme.mode, "light")
        self.assertEqual(theme.accent, "#ab47bc")
        self.assertEqual(theme.background_image, "/tmp/bg.png")
        self.assertIsNone(theme.background_path())  # 文件不存在诚实 None


class AnnouncementTests(ExperienceBase):
    def test_local_notice_priority(self):
        write(self.game / "NOTICE.md", "# 维护公告\n今晚 23 点维护")
        ann = experience.get_announcement(self.game, online=True,
                                          fetcher=lambda url: 1 / 0)
        self.assertEqual(ann.source, "local")
        self.assertEqual(ann.title, "维护公告")

    def test_github_release_and_cache_fallback(self):
        cache = self.root / "cache.json"
        os.environ.pop("SPRUCE_NO_STATE_RECORD", None)
        try:
            ann = experience.github_announcement(
                fetcher=lambda url: {"name": "v0.12 发布", "body": "新功能",
                                     "html_url": "https://example.invalid"},
                cache_path=cache)
            self.assertEqual(ann.source, "github-release")
            # 联网失败回退缓存（强制过期）
            data = json.loads(cache.read_text(encoding="utf-8"))
            data["fetched_at"] = 0
            cache.write_text(json.dumps(data), encoding="utf-8")
            ann2 = experience.github_announcement(
                fetcher=lambda url: (_ for _ in ()).throw(OSError("off")),
                cache_path=cache)
            self.assertEqual((ann2.source, ann2.title),
                             ("cache", "v0.12 发布"))
        finally:
            os.environ["SPRUCE_NO_STATE_RECORD"] = "1"

    def test_offline_no_announcement_honest(self):
        ann = experience.github_announcement(
            fetcher=lambda url: (_ for _ in ()).throw(OSError("off")),
            cache_path=self.root / "none.json")
        self.assertEqual(ann.source, "none")


class DashboardTests(ExperienceBase):
    def test_build_dashboard(self):
        store = InstanceStore(self.root / "instances.json")
        inst = Instance(name="生存", game_version="1.21.4",
                        loader="fabric", isolated=True)
        store.add(inst)
        mods = inst.effective_game_dir(self.game) / "mods"
        write(mods / "a.jar", "x")
        write(mods / "b.jar.disabled", "x")
        write(self.game / "versions" / "1.21.4" / "1.21.4.json", "{}")
        history = experience.LaunchHistory(self.root / "history.json")
        os.environ.pop("SPRUCE_NO_STATE_RECORD", None)
        try:
            history.record(version="1.21.4", instance="生存",
                           duration_seconds=120)
        finally:
            os.environ["SPRUCE_NO_STATE_RECORD"] = "1"
        cfg = LauncherConfig(game_dir=str(self.game))
        dash = experience.build_dashboard(cfg, history=history, store=store)
        self.assertEqual(dash.instances[0]["mods"], 1)
        self.assertTrue(dash.instances[0]["active"])
        self.assertTrue(dash.instances[0]["last_played"])
        self.assertEqual(dash.installed_versions, ["1.21.4"])
        self.assertIn("生存", dash.summary())
        self.assertEqual(dash.to_dict()["stats"]["total_launches"], 1)


class DownloadRegistryTests(ExperienceBase):
    def test_record_batches_and_clear(self):
        registry = experience.DownloadTaskRegistry(
            self.root / "download-tasks.json")
        result = SimpleNamespace(tasks=[
            SimpleNamespace(label="a.jar", status="done", error="",
                            size=10, downloaded=10),
            SimpleNamespace(label="b.jar", status="failed",
                            error="HTTP 404", size=5, downloaded=0),
            SimpleNamespace(label="c.jar", status="skipped", error="",
                            size=3, downloaded=0)])
        os.environ.pop("SPRUCE_NO_STATE_RECORD", None)
        try:
            batch = registry.record_engine_result("版本文件下载", result)
        finally:
            os.environ["SPRUCE_NO_STATE_RECORD"] = "1"
        self.assertEqual(batch.status, "部分失败")
        self.assertEqual((batch.done, batch.failed, batch.skipped),
                         (1, 1, 1))
        batches = registry.batches()
        self.assertEqual(len(batches), 1)
        self.assertIn("版本文件下载", batches[0].summary())
        registry.clear()
        self.assertEqual(registry.batches(), [])


class LogTests(ExperienceBase):
    def setUp(self):
        super().setUp()
        write(self.game / "logs" / "latest.log",
              "[INFO] hello\n[ERROR] boom accessToken=secret123\n"
              "[WARN] careful\n[INFO] hello again\n")
        write(self.game / "logs" / "mc-launcher-latest.log", "launcher\n")
        write(self.game / "crash-reports" / "crash-1.txt", "crash\n")
        with gzip.open(self.game / "logs" / "2026-01-01-1.log.gz",
                       "wt") as fh:
            fh.write("[INFO] archived\n")

    def test_list_logs_kinds(self):
        logs = experience.list_logs(self.game)
        kinds = {entry.kind for entry in logs}
        self.assertEqual(kinds, {"game", "launcher", "crash"})

    def test_read_filter_and_redact(self):
        path = self.game / "logs" / "latest.log"
        errors = experience.read_log(path, level="ERROR")
        self.assertEqual(len(errors), 1)
        self.assertNotIn("secret123", errors[0])
        hellos = experience.read_log(path, keyword="hello")
        self.assertEqual(len(hellos), 2)
        gz = experience.read_log(
            self.game / "logs" / "2026-01-01-1.log.gz")
        self.assertIn("archived", gz[0])

    def test_export_log_redacted(self):
        out = self.root / "export.log"
        info = experience.export_log(self.game / "logs" / "latest.log",
                                     out, level="ERROR")
        text = out.read_text(encoding="utf-8")
        self.assertEqual(info["lines"], 1)
        self.assertIn("已脱敏", text)
        self.assertNotIn("secret123", text)


class CleanupTests(ExperienceBase):
    def setUp(self):
        super().setUp()
        old = time.time() - 90 * 86400
        self.old_log = write(self.game / "logs" / "2025-01-01-1.log.gz",
                             "x" * 100)
        self.crash = write(self.game / "crash-reports" / "crash-1.txt",
                           "x" * 50)
        self.part = write(self.game / "libraries" / "a.jar.part", "x" * 10)
        self.cache = write(self.game / ".cache" / "web" / "f.bin",
                           "x" * 20)
        for path in (self.old_log, self.crash, self.part, self.cache):
            os.utime(path, (old, old))
        # 受保护：不应被扫描/删除
        self.latest = write(self.game / "logs" / "latest.log", "keep")
        self.save = write(self.game / "saves" / "世界" / "level.dat",
                          "keep")
        self.options = write(self.game / "options.txt", "keep")
        os.utime(self.latest, (old, old))

    def test_scan_categories_and_protected(self):
        scan = experience.scan_cleanup(self.game, older_than_days=30)
        paths = {item.path for item in scan.items}
        self.assertIn(str(self.old_log), paths)
        self.assertIn(str(self.crash), paths)
        self.assertIn(str(self.part), paths)
        self.assertIn(str(self.cache), paths)
        self.assertNotIn(str(self.latest), paths)
        self.assertNotIn(str(self.save), paths)
        self.assertEqual(scan.total_size, 180)
        # 新文件（0 天阈值外）不扫：阈值 365 天时旧文件也不够旧
        scan2 = experience.scan_cleanup(self.game, older_than_days=365)
        self.assertEqual(scan2.items, [])

    def test_clean_items_refuses_protected_and_outside(self):
        outside = write(self.root / "outside.log.gz", "x")
        result = experience.clean_items(
            [str(self.old_log), str(self.latest), str(self.save),
             str(self.options), str(outside)], self.game)
        self.assertEqual(result["deleted"], [str(self.old_log)])
        self.assertEqual(len(result["refused"]), 4)
        self.assertFalse(self.old_log.exists())
        self.assertTrue(self.latest.exists())
        self.assertTrue(self.save.exists())
        self.assertTrue(outside.exists())


if __name__ == "__main__":
    unittest.main()

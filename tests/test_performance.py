"""v0.14 JVM 与性能+进程管理测试：预设适配、内存推荐、启动前检查、
进程跟踪/强制结束、游玩时长、崩溃提示、启动命令联动。"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from mc_launcher import performance
from mc_launcher.config import LauncherConfig
from mc_launcher.java_detect import JavaInfo


class PresetTest(unittest.TestCase):
    def test_default_no_args(self):
        args, warns = performance.preset_args("default", 21, 4096)
        self.assertEqual(args, [])
        self.assertEqual(warns, [])

    def test_g1gc_modern_and_java8(self):
        args, _ = performance.preset_args("g1gc", 21, 8192)
        self.assertIn("-XX:+UseG1GC", args)
        self.assertIn("-XX:G1MixedGCCountTarget=4", args)
        args8, warns8 = performance.preset_args("g1gc", 8, 4096)
        self.assertIn("-XX:+UseG1GC", args8)
        self.assertNotIn("-XX:G1MixedGCCountTarget=4", args8)
        self.assertTrue(any("Java 8" in w for w in warns8))

    def test_zgc_requires_java15_fallback_g1(self):
        args, warns = performance.preset_args("zgc", 8, 8192)
        self.assertIn("-XX:+UseG1GC", args)
        self.assertNotIn("-XX:+UseZGC", args)
        self.assertTrue(any("15+" in w for w in warns))

    def test_zgc_generational_on_21(self):
        args, _ = performance.preset_args("zgc", 21, 8192)
        self.assertIn("-XX:+UseZGC", args)
        self.assertIn("-XX:+ZGenerational", args)
        args17, _ = performance.preset_args("zgc", 17, 8192)
        self.assertNotIn("-XX:+ZGenerational", args17)

    def test_low_memory_and_aliases(self):
        args, _ = performance.preset_args("低内存", 21, 2048)
        self.assertIn("-XX:+UseSerialGC", args)
        self.assertEqual(performance.normalize_preset("G1"), "g1gc")
        self.assertEqual(performance.normalize_preset("乱写"), "default")
        summary = performance.preset_summary("zgc", None, 2048)
        self.assertTrue(summary["warnings"])  # 未知 Java + 内存偏小提示

    def test_config_preset_validated(self):
        cfg = LauncherConfig(jvm_preset="ZGC").validate()
        self.assertEqual(cfg.jvm_preset, "zgc")
        cfg = LauncherConfig(jvm_preset="不存在").validate()
        self.assertEqual(cfg.jvm_preset, "default")


class MemoryTest(unittest.TestCase):
    def test_parse_meminfo(self):
        mem = performance.parse_meminfo(
            "MemTotal:       16384000 kB\nMemAvailable:   8192000 kB\n")
        self.assertEqual(mem["total_mb"], 16000)
        self.assertEqual(mem["available_mb"], 8000)

    def test_recommend_scales_with_mods_and_caps(self):
        vanilla = performance.recommend_memory(16384, 12000, 0)
        self.assertEqual(vanilla["recommended_mb"], 2048)
        heavy = performance.recommend_memory(32768, 24000, 250)
        self.assertGreaterEqual(heavy["recommended_mb"], 8192)
        small = performance.recommend_memory(4096, 2000, 100)
        self.assertLessEqual(small["recommended_mb"], 1536)
        self.assertIn("系统内存限制", small["reason"])
        unknown = performance.recommend_memory(None, None, 30)
        self.assertEqual(unknown["recommended_mb"], 4096)

    def test_count_mods(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "mods"
            mods.mkdir()
            (mods / "a.jar").write_bytes(b"x")
            (mods / "b.jar.disabled").write_bytes(b"x")
            (mods / "readme.txt").write_text("x")
            self.assertEqual(performance.count_mods(tmp), 1)


class PrelaunchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name)
        version_dir = self.game / "versions" / "1.21.4"
        version_dir.mkdir(parents=True)
        (version_dir / "1.21.4.json").write_text(json.dumps({
            "id": "1.21.4", "mainClass": "net.minecraft.client.main.Main",
            "javaVersion": {"majorVersion": 21},
            "libraries": [], "assetIndex": {"id": "17"}}),
            encoding="utf-8")
        (version_dir / "1.21.4.jar").write_bytes(b"jar")
        self.cfg = LauncherConfig(game_dir=str(self.game),
                                  memory_mb=4096,
                                  selected_version="1.21.4")

    def tearDown(self):
        self.tmp.cleanup()

    def _check(self, **kwargs):
        defaults = dict(
            java_info=JavaInfo(path="/usr/bin/java", version="21.0.3",
                               major=21),
            account_detail="已登录：Steve",
            memory={"total_mb": 16384, "available_mb": 12000},
            disk_free_bytes=50 * 1024 ** 3, mod_count=0)
        defaults.update(kwargs)
        return performance.prelaunch_check(self.cfg, "1.21.4", **defaults)

    def test_all_ok(self):
        report = self._check()
        self.assertTrue(report.ok, report.summary())
        names = [i.name for i in report.items]
        for expected in ("Java", "内存", "磁盘", "版本文件", "账户"):
            self.assertIn(expected, names)

    def test_java_too_old_is_error(self):
        report = self._check(java_info=JavaInfo(
            path="/usr/bin/java", version="1.8.0", major=8))
        self.assertFalse(report.ok)
        self.assertTrue(any(i.name == "Java" and i.status == "error"
                            for i in report.items))

    def test_missing_version_and_disk_and_memory_warn(self):
        self.cfg.memory_mb = 60000
        report = performance.prelaunch_check(
            self.cfg, "9.9.9",
            java_info=JavaInfo(path="java", version="21", major=21),
            account_detail="已登录：Steve",
            memory={"total_mb": 8192, "available_mb": 4000},
            disk_free_bytes=100 * 1024 * 1024, mod_count=0)
        statuses = {i.name: i.status for i in report.items}
        self.assertEqual(statuses["版本文件"], "error")
        self.assertEqual(statuses["磁盘"], "error")
        self.assertEqual(statuses["内存"], "warn")

    def test_preset_warning_item(self):
        self.cfg.jvm_preset = "zgc"
        report = self._check(java_info=JavaInfo(
            path="java", version="17", major=17))
        # Java 17 满足 ZGC 但不满足版本所需 21；预设项本身 ok
        preset_item = [i for i in report.items
                       if i.name == "JVM 预设"][0]
        self.assertEqual(preset_item.status, "ok")


class ProcessTest(unittest.TestCase):
    def _sleep_proc(self, seconds=30):
        return subprocess.Popen(
            [sys.executable, "-c", f"import time; time.sleep({seconds})"])

    def test_game_process_terminate(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = performance.ProcessRegistry(Path(tmp) / "p.json")
            proc = performance.GameProcess(
                self._sleep_proc(), version="1.21.4",
                registry=registry)
            self.assertTrue(proc.running)
            self.assertTrue(performance.pid_alive(proc.pid))
            self.assertEqual(len(registry.records()), 1)
            code = proc.terminate(timeout=5)
            self.assertIsNotNone(code)
            self.assertFalse(proc.running)
            self.assertEqual(registry.records(), [])

    def test_registry_kill_requires_confirm_and_registration(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = performance.ProcessRegistry(Path(tmp) / "p.json")
            popen = self._sleep_proc()
            try:
                registry.register(performance.ProcessRecord(
                    pid=popen.pid, version="1.21.4",
                    started_at=time.time()))
                with self.assertRaises(ValueError):
                    registry.kill(popen.pid)  # 未确认
                with self.assertRaises(ValueError):
                    registry.kill(999999, confirm=True)  # 未登记
                result = registry.kill(popen.pid, force=True,
                                       confirm=True)
                self.assertTrue(result["killed"])
                popen.wait(timeout=5)
            finally:
                if popen.poll() is None:
                    popen.kill()

    def test_registry_prunes_dead_and_never_stores_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            registry = performance.ProcessRegistry(path)
            registry.register(performance.ProcessRecord(
                pid=999999, version="1.21.4", started_at=time.time(),
                java_path="/usr/bin/java"))
            self.assertEqual(registry.records(), [])  # 死 PID 已清理
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("token", text.lower())


class PlaytimeCrashTest(unittest.TestCase):
    def test_playtime_summary(self):
        from mc_launcher.experience import LaunchHistory
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                os.environ, {"SPRUCE_NO_STATE_RECORD": "0"}):
            history = LaunchHistory(Path(tmp) / "history.json")
            history.record(version="1.21.4", instance="生存",
                           account="Steve", duration_seconds=3600,
                           started_at="2026-12-13T20:00:00")
            history.record(version="1.21.4", instance="生存",
                           account="Steve", duration_seconds=1800,
                           started_at="2026-12-13T22:00:00")
            summary = performance.playtime_summary(history)
            self.assertEqual(summary["total_launches"], 2)
            self.assertEqual(summary["total_hours"], 1.5)
            self.assertEqual(summary["by_instance"][0]["name"], "生存")
            self.assertIn("1.5 小时",
                          performance.format_playtime(summary))
            stats = history.stats()  # 首页统计联动
            self.assertEqual(stats["total_play_hours"], 1.5)
            self.assertEqual(
                history.play_seconds_by("instance")["生存"], 5400)

    def test_crash_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            self.assertIsNone(performance.crash_hint(game, 0))
            hint = performance.crash_hint(game, 1)
            self.assertIn("异常退出", hint)
            crash_dir = game / "crash-reports"
            crash_dir.mkdir()
            (crash_dir / "crash-2026-12-13.txt").write_text(
                "---- Minecraft Crash Report ----\n"
                "Description: Exception in server tick loop\n"
                "java.lang.OutOfMemoryError: Java heap space\n"
                "\tat net.minecraft.server.MinecraftServer.run"
                "(MinecraftServer.java:1)\n", encoding="utf-8")
            hint = performance.crash_hint(
                game, 1, since_epoch=time.time() - 60)
            self.assertIn("崩溃", hint)
            self.assertIn("crash-2026-12-13.txt", hint)


class LaunchIntegrationTest(unittest.TestCase):
    def test_preset_args_in_command_before_user_args(self):
        from mc_launcher.auth import AuthProfile
        from mc_launcher.launch import build_launch_command
        with tempfile.TemporaryDirectory() as tmp:
            cfg = LauncherConfig(game_dir=tmp, memory_mb=8192,
                                 jvm_preset="g1gc",
                                 jvm_args="-XX:MaxGCPauseMillis=50")
            profile = AuthProfile(name="Steve", uuid="u",
                                  access_token="tok")
            version_json = {"id": "1.21.4",
                            "mainClass": "net.minecraft.client.main.Main",
                            "libraries": [],
                            "arguments": {"jvm": ["-cp", "${classpath}"],
                                          "game": ["--username",
                                                   "${auth_player_name}"]}}
            command = build_launch_command(
                version_json, cfg, profile, "java", java_major=21)
            self.assertIn("-XX:+UseG1GC", command)
            # 用户参数在预设之后（可覆盖）
            self.assertLess(command.index("-XX:MaxGCPauseMillis=200"),
                            command.index("-XX:MaxGCPauseMillis=50"))
            self.assertLess(command.index("-Xmx8192M"),
                            command.index("-XX:+UseG1GC"))

    def test_launch_game_tracks_and_unregisters(self):
        from mc_launcher.launch import launch_game
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            game = Path(tmp) / "game"
            game.mkdir()
            seen = []
            with mock.patch.dict(os.environ,
                                 {"SPRUCE_STATE_DIR": str(state)}):
                code = launch_game(
                    [sys.executable, "-c", "print('hello game')"],
                    game, on_start=seen.append, version="1.21.4",
                    account="Steve")
                self.assertEqual(code, 0)
                self.assertEqual(len(seen), 1)
                self.assertGreater(seen[0].pid, 0)
                registry = performance.ProcessRegistry()
                self.assertEqual(registry.records(), [])


if __name__ == "__main__":
    unittest.main()

import gzip
import os
import tempfile
import time
import unittest
from pathlib import Path

from mc_launcher import crash

CRASH_SAMPLE = """---- Minecraft Crash Report ----
// Don't be sad, have a hug! <3

Time: 2026-12-11 23:00:00
Description: Initializing game

java.lang.OutOfMemoryError: Java heap space
\tat net.minecraft.client.Minecraft.run(Minecraft.java:100)
\tat com.example.coolmod.CoolMod.init(CoolMod.java:42)

-- System Details --
\tMinecraft Version: 1.21.4
\tJava Version: 21.0.3, Eclipse Adoptium
\tOperating System: Linux (amd64) version 6.8
"""


class AnalyzeTextTests(unittest.TestCase):
    def test_oom_crash_report_headers_and_stack(self):
        report = crash.analyze_text(CRASH_SAMPLE)
        self.assertEqual(report.description, "Initializing game")
        self.assertEqual(report.game_version, "1.21.4")
        self.assertIn("21.0.3", report.java_version)
        self.assertIn("OutOfMemoryError", report.exception)
        self.assertTrue(report.stack_top)
        codes = [f.code for f in report.findings]
        self.assertIn("oom-heap", codes)
        self.assertIn("com.example", report.suspected_mods)
        text = crash.format_report(report)
        self.assertIn("内存不足", text)
        self.assertIn("疑似相关", text)

    def test_java_too_old_class_file_version(self):
        report = crash.analyze_text(
            "java.lang.UnsupportedClassVersionError: com/example/Mod has been "
            "compiled by a more recent version of the Java Runtime "
            "(class file version 65.0), this version only recognizes "
            "class file versions up to 61.0")
        finding = report.findings[0]
        self.assertEqual(finding.code, "java-too-old")
        self.assertIn("Java 21", finding.title)

    def test_missing_dependency_and_mixin(self):
        report = crash.analyze_text(
            "Mod 'Cool Mod' (coolmod) requires version 0.100.0 or later of "
            "fabric-api\norg.spongepowered.asm.mixin.transformer.throwables."
            "MixinApplyError: Mixin apply failed coolmod.mixins.json")
        codes = [f.code for f in report.findings]
        self.assertIn("missing-dependency", codes)
        self.assertIn("mixin-fail", codes)

    def test_opengl_and_native_crash(self):
        report = crash.analyze_text(
            "GLFW error 65542: WGL: The driver does not appear to support "
            "OpenGL\n#  EXCEPTION_ACCESS_VIOLATION (0xc0000005)")
        codes = [f.code for f in report.findings]
        self.assertIn("opengl", codes)
        self.assertIn("native-crash", codes)

    def test_latest_log_prefixed_exception(self):
        report = crash.analyze_text(
            "[23:01:02] [main/ERROR]: Failed to start\n"
            "java.lang.NoClassDefFoundError: net/fabricmc/api/ModInitializer\n"
            "\tat com.example.coolmod.Main.main(Main.java:10)\n")
        self.assertIn("NoClassDefFoundError", report.exception)
        self.assertIn("missing-class", [f.code for f in report.findings])

    def test_no_findings_fallback_text(self):
        report = crash.analyze_text("all good, game started normally")
        self.assertFalse(report.findings)
        self.assertIn("没有匹配到已知崩溃原因", crash.format_report(report))

    def test_severity_order_high_first(self):
        report = crash.analyze_text(
            "java.lang.NullPointerException: boom\n"
            "java.lang.OutOfMemoryError: Java heap space")
        self.assertEqual(report.findings[0].severity, "高")

    def test_redaction(self):
        text = ("launch --accessToken abc123secret "
                "access_token=xyz789 Authorization: Bearer tok.en.value "
                "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0."
                "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c")
        redacted = crash.redact_text(text)
        for secret in ("abc123secret", "xyz789", "tok.en.value",
                       "eyJhbGciOiJIUzI1NiJ9"):
            self.assertNotIn(secret, redacted)
        self.assertIn("已隐藏", redacted)

    def test_evidence_redacted(self):
        report = crash.analyze_text(
            "ConnectException: refused --accessToken topsecretvalue")
        self.assertTrue(report.findings)
        self.assertNotIn("topsecretvalue", report.findings[0].evidence)

    def test_duplicate_and_corrupt_and_disk(self):
        report = crash.analyze_text(
            "Duplicate mods found: coolmod\n"
            "java.util.zip.ZipException: invalid zip file\n"
            "java.io.IOException: No space left on device")
        codes = [f.code for f in report.findings]
        for code in ("duplicate-mod", "corrupt-jar", "disk-full"):
            self.assertIn(code, codes)


class FileDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name)
        (self.game / "crash-reports").mkdir()
        (self.game / "logs").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, rel, text, mtime=None):
        path = self.game / rel
        path.write_text(text, encoding="utf-8")
        if mtime:
            os.utime(path, (mtime, mtime))
        return path

    def test_list_and_latest_prefers_crash_report(self):
        now = time.time()
        self._write("logs/latest.log", "latest", now)
        self._write("crash-reports/crash-2026-12-11_23.00.00-client.txt",
                    CRASH_SAMPLE, now - 3600)
        self._write("hs_err_pid123.log", "EXCEPTION_ACCESS_VIOLATION", now - 60)
        files = crash.list_crash_files(self.game)
        self.assertEqual(files[0].kind, "latest-log")  # 按时间倒序
        latest = crash.latest_crash_file(self.game)
        self.assertEqual(latest.kind, "crash-report")  # 但分析优先崩溃报告
        report = crash.analyze_latest(self.game)
        self.assertIn("oom-heap", [f.code for f in report.findings])

    def test_analyze_latest_falls_back_to_latest_log(self):
        self._write("logs/latest.log",
                    "java.lang.StackOverflowError\n\tat a.B.c(B.java:1)")
        report = crash.analyze_latest(self.game)
        self.assertEqual(report.kind, "latest-log")
        self.assertIn("stack-overflow", [f.code for f in report.findings])

    def test_analyze_latest_no_files_raises(self):
        with self.assertRaises(crash.CrashError):
            crash.analyze_latest(self.game)

    def test_gz_log_reading(self):
        path = self.game / "logs" / "2026-12-11-1.log.gz"
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            fh.write("java.lang.OutOfMemoryError: Java heap space")
        report = crash.analyze_file(path)
        self.assertIn("oom-heap", [f.code for f in report.findings])

    def test_missing_file_raises(self):
        with self.assertRaises(crash.CrashError):
            crash.analyze_file(self.game / "nope.txt")

    def test_label(self):
        path = self._write("crash-reports/crash-x.txt", "x")
        item = crash.list_crash_files(self.game)[0]
        self.assertIn("崩溃报告", item.label())
        self.assertEqual(item.path, path)


if __name__ == "__main__":
    unittest.main()

try:
    import ci_diag  # noqa: F401  CI 失败 annotation 诊断
except ImportError:
    from tests import ci_diag  # noqa: F401

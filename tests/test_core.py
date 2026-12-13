"""核心逻辑单元测试（不依赖真实账号 / 不下载完整游戏）。"""
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from mc_launcher.auth import (AuthError, ClientIdNotConfigured, MicrosoftAuth,
                              TokenStore)
from mc_launcher.config import LauncherConfig
from mc_launcher.download import download_file, file_ok
from mc_launcher.installer import (asset_object_url, collect_library_items,
                                   extract_natives, native_classifier)
from mc_launcher.java_detect import parse_java_version
from mc_launcher.launch import (build_classpath, build_launch_command,
                               expand_arguments, mask_command)
from mc_launcher.auth import AuthProfile
from mc_launcher.manifest import Manifest
from mc_launcher.rules import evaluate_rules

SAMPLE_VERSION_JSON = {
    "id": "1.21.4",
    "type": "release",
    "mainClass": "net.minecraft.client.main.Main",
    "javaVersion": {"majorVersion": 21},
    "assetIndex": {"id": "19", "url": "https://example.invalid/19.json",
                   "sha1": "x", "size": 1},
    "downloads": {"client": {"url": "https://example.invalid/client.jar",
                             "sha1": "y", "size": 2}},
    "libraries": [
        {"name": "org.lwjgl:lwjgl:3.3.3",
         "downloads": {"artifact": {
             "path": "org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3.jar",
             "url": "https://example.invalid/lwjgl.jar", "sha1": "a", "size": 3}}},
        {"name": "org.lwjgl:lwjgl:3.3.3:natives",
         "natives": {"linux": "natives-linux", "windows": "natives-windows",
                     "osx": "natives-macos"},
         "downloads": {
             "artifact": {"path": "org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3.jar",
                          "url": "https://example.invalid/lwjgl.jar",
                          "sha1": "a", "size": 3},
             "classifiers": {
                 "natives-linux": {"path": "org/lwjgl/lwjgl/3.3.3/lwjgl-natives-linux.jar",
                                   "url": "https://example.invalid/nl.jar",
                                   "sha1": "b", "size": 4},
                 "natives-windows": {"path": "org/lwjgl/lwjgl/3.3.3/lwjgl-natives-windows.jar",
                                     "url": "https://example.invalid/nw.jar",
                                     "sha1": "c", "size": 5}}}},
        {"name": "com.example:win-only:1.0",
         "rules": [{"action": "allow", "os": {"name": "windows"}}],
         "downloads": {"artifact": {
             "path": "com/example/win-only/1.0/win-only.jar",
             "url": "https://example.invalid/win.jar", "sha1": "d", "size": 6}}},
    ],
    "arguments": {
        "jvm": [
            "-Djava.library.path=${natives_directory}",
            {"rules": [{"action": "allow", "os": {"name": "osx"}}],
             "value": "-XstartOnFirstThread"},
            "-cp", "${classpath}",
        ],
        "game": [
            "--username", "${auth_player_name}",
            "--version", "${version_name}",
            "--gameDir", "${game_directory}",
            "--assetsDir", "${assets_root}",
            "--assetIndex", "${assets_index_name}",
            "--uuid", "${auth_uuid}",
            "--accessToken", "${auth_access_token}",
            "--userType", "${user_type}",
            {"rules": [{"action": "allow",
                        "features": {"has_custom_resolution": True}}],
             "value": ["--width", "${resolution_width}",
                       "--height", "${resolution_height}"]},
            {"rules": [{"action": "allow",
                        "features": {"is_demo_user": True}}],
             "value": "--demo"},
        ],
    },
}


class TestRules(unittest.TestCase):
    def test_no_rules_allows(self):
        self.assertTrue(evaluate_rules(None, "linux", "x86_64"))
        self.assertTrue(evaluate_rules([], "windows", "x86_64"))

    def test_os_allow(self):
        rules = [{"action": "allow", "os": {"name": "windows"}}]
        self.assertTrue(evaluate_rules(rules, "windows", "x86_64"))
        self.assertFalse(evaluate_rules(rules, "linux", "x86_64"))

    def test_allow_then_disallow(self):
        rules = [{"action": "allow"},
                 {"action": "disallow", "os": {"name": "osx"}}]
        self.assertTrue(evaluate_rules(rules, "linux", "arm64"))
        self.assertFalse(evaluate_rules(rules, "osx", "arm64"))

    def test_arch_and_features(self):
        rules = [{"action": "allow", "os": {"arch": "x86"}}]
        self.assertFalse(evaluate_rules(rules, "windows", "x86_64"))
        feat = [{"action": "allow", "features": {"is_demo_user": True}}]
        self.assertFalse(evaluate_rules(feat, "linux", "x86_64"))
        self.assertTrue(evaluate_rules(feat, "linux", "x86_64",
                                       features={"is_demo_user": True}))


class TestManifest(unittest.TestCase):
    def test_parse_and_filter(self):
        data = {"latest": {"release": "1.21.4", "snapshot": "25w01a"},
                "versions": [
                    {"id": "25w01a", "type": "snapshot", "url": "u1",
                     "sha1": "s1", "releaseTime": "2025-01-01T00:00:00+00:00"},
                    {"id": "1.21.4", "type": "release", "url": "u2",
                     "sha1": "s2", "releaseTime": "2024-12-03T00:00:00+00:00"},
                    {"id": "b1.7.3", "type": "old_beta", "url": "u3"},
                ]}
        m = Manifest.from_dict(data)
        self.assertEqual(m.latest_release, "1.21.4")
        self.assertEqual([v.id for v in m.filter()], ["1.21.4"])
        self.assertEqual([v.id for v in m.filter(True)], ["25w01a", "1.21.4"])
        self.assertEqual(m.get("1.21.4").sha1, "s2")
        self.assertIsNone(m.get("不存在"))


class TestConfig(unittest.TestCase):
    def test_roundtrip_and_clamp(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.json"
            cfg = LauncherConfig(game_dir="/tmp/mc", memory_mb=999999,
                                 client_id="abc", selected_version="1.21.4")
            cfg.save(path)
            loaded = LauncherConfig.load(path)
            self.assertEqual(loaded.game_dir, "/tmp/mc")
            self.assertEqual(loaded.memory_mb, 65536)  # 被钳制
            self.assertEqual(loaded.client_id, "abc")
            self.assertNotIn("token", path.read_text(encoding="utf-8"))

    def test_missing_file_defaults(self):
        cfg = LauncherConfig.load(Path("/nonexistent-dir-xyz/config.json"))
        self.assertEqual(cfg.memory_mb, 2048)


class TestJavaVersion(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_java_version(
            'openjdk version "21.0.3" 2024-04-16'), ("21.0.3", 21))
        self.assertEqual(parse_java_version(
            'java version "1.8.0_402"'), ("1.8.0_402", 8))
        self.assertEqual(parse_java_version("garbage"), ("", None))


class TestInstallerHelpers(unittest.TestCase):
    def test_collect_libraries_linux(self):
        with tempfile.TemporaryDirectory() as td:
            libs, natives = collect_library_items(
                SAMPLE_VERSION_JSON, Path(td), "linux", "x86_64")
            names = [i.label for i in libs]
            self.assertNotIn("com.example:win-only:1.0", names)
            self.assertEqual(len(natives), 1)
            self.assertTrue(str(natives[0].dest).endswith("lwjgl-natives-linux.jar"))

    def test_collect_libraries_windows(self):
        with tempfile.TemporaryDirectory() as td:
            libs, natives = collect_library_items(
                SAMPLE_VERSION_JSON, Path(td), "windows", "x86_64")
            self.assertIn("com.example:win-only:1.0", [i.label for i in libs])
            self.assertTrue(str(natives[0].dest).endswith("lwjgl-natives-windows.jar"))

    def test_native_classifier_arch_template(self):
        lib = {"natives": {"windows": "natives-windows-${arch}"}}
        self.assertEqual(native_classifier(lib, "windows", "x86_64"),
                         "natives-windows-64")
        self.assertEqual(native_classifier(lib, "windows", "x86"),
                         "natives-windows-32")
        self.assertIsNone(native_classifier(lib, "linux", "x86_64"))

    def test_asset_url(self):
        h = "abcdef0123456789"
        self.assertEqual(asset_object_url(h),
                         "https://resources.download.minecraft.net/ab/" + h)

    def test_extract_natives(self):
        with tempfile.TemporaryDirectory() as td:
            jar = Path(td) / "natives.jar"
            with zipfile.ZipFile(jar, "w") as zf:
                zf.writestr("liblwjgl.so", b"fake")
                zf.writestr("META-INF/MANIFEST.MF", b"skip")
            out = Path(td) / "natives"
            self.assertEqual(extract_natives([jar], out), 1)
            self.assertTrue((out / "liblwjgl.so").is_file())


class TestDownload(unittest.TestCase):
    def test_skip_existing_with_sha1(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "f.bin"
            dest.write_bytes(b"hello")
            sha = hashlib.sha1(b"hello").hexdigest()
            self.assertTrue(file_ok(dest, sha, 5))
            # URL 不可达也应因跳过而成功
            result = download_file("https://example.invalid/f.bin", dest,
                                   sha1=sha, size=5)
            self.assertEqual(result, dest)


class TestLaunchCommand(unittest.TestCase):
    def _cfg_profile(self, td):
        cfg = LauncherConfig(game_dir=td, memory_mb=4096,
                             selected_version="1.21.4")
        profile = AuthProfile(name="Steve", uuid="uuid-123",
                              access_token="SECRET-TOKEN")
        return cfg, profile

    def test_modern_arguments_linux(self):
        with tempfile.TemporaryDirectory() as td:
            cfg, profile = self._cfg_profile(td)
            cmd = build_launch_command(SAMPLE_VERSION_JSON, cfg, profile,
                                       "/usr/bin/java", "linux", "x86_64")
            self.assertEqual(cmd[0], "/usr/bin/java")
            self.assertIn("-Xmx4096M", cmd)
            self.assertNotIn("-XstartOnFirstThread", cmd)  # 仅 macOS
            self.assertIn("net.minecraft.client.main.Main", cmd)
            joined = " ".join(cmd)
            self.assertIn("--username Steve", joined)
            self.assertIn("--accessToken SECRET-TOKEN", joined)
            self.assertIn("--width 854", joined)
            self.assertNotIn("--demo", joined)
            cp = cmd[cmd.index("-cp") + 1]
            self.assertIn(":", cp)
            self.assertTrue(cp.endswith("1.21.4.jar"))
            masked = mask_command(cmd, profile)
            self.assertNotIn("SECRET-TOKEN", masked)
            self.assertIn("***", masked)

    def test_macos_first_thread_and_windows_separator(self):
        with tempfile.TemporaryDirectory() as td:
            cfg, profile = self._cfg_profile(td)
            cmd = build_launch_command(SAMPLE_VERSION_JSON, cfg, profile,
                                       "java", "osx", "arm64")
            self.assertIn("-XstartOnFirstThread", cmd)
            cp_list = build_classpath(SAMPLE_VERSION_JSON, Path(td),
                                      "1.21.4", "windows", "x86_64")
            self.assertTrue(any("win-only" in p for p in cp_list))

    def test_legacy_minecraft_arguments(self):
        legacy = dict(SAMPLE_VERSION_JSON)
        legacy.pop("arguments")
        legacy["minecraftArguments"] = (
            "--username ${auth_player_name} --session ${auth_session} "
            "--gameDir ${game_directory}")
        with tempfile.TemporaryDirectory() as td:
            cfg, profile = self._cfg_profile(td)
            cmd = build_launch_command(legacy, cfg, profile, "java",
                                       "linux", "x86_64")
            joined = " ".join(cmd)
            self.assertIn("--username Steve", joined)
            self.assertIn("-Djava.library.path=", joined)
            self.assertIn("-cp", cmd)

    def test_expand_arguments(self):
        out = expand_arguments(
            ["a-${x}", {"rules": [{"action": "allow", "os": {"name": "windows"}}],
                        "value": ["b", "c"]}],
            {"x": "1"}, "linux", "x86_64")
        self.assertEqual(out, ["a-1"])


class FakeHttp:
    """模拟 Microsoft / Xbox / Minecraft 接口。"""

    def __init__(self):
        self.calls = []
        self.poll_count = 0

    def __call__(self, method, url, headers, body):
        self.calls.append(url)
        if "devicecode" in url:
            return 200, {"device_code": "dc", "user_code": "ABCD-EFGH",
                         "verification_uri": "https://www.microsoft.com/link",
                         "interval": 1, "expires_in": 60}
        if url.endswith("/token"):
            self.poll_count += 1
            if self.poll_count == 1:
                return 400, {"error": "authorization_pending"}
            return 200, {"access_token": "MS-TOKEN", "refresh_token": "RT"}
        if "user.auth.xboxlive.com" in url:
            payload = json.loads(body)
            assert payload["Properties"]["RpsTicket"] == "d=MS-TOKEN"
            return 200, {"Token": "XBL-TOKEN",
                         "DisplayClaims": {"xui": [{"uhs": "uhs1"}]}}
        if "xsts.auth.xboxlive.com" in url:
            return 200, {"Token": "XSTS-TOKEN",
                         "DisplayClaims": {"xui": [{"uhs": "uhs1"}]}}
        if "login_with_xbox" in url:
            payload = json.loads(body)
            assert payload["identityToken"] == "XBL3.0 x=uhs1;XSTS-TOKEN"
            return 200, {"access_token": "MC-TOKEN"}
        if "entitlements" in url:
            assert headers["Authorization"] == "Bearer MC-TOKEN"
            return 200, {"items": [{"name": "game_minecraft"}]}
        if url.endswith("/minecraft/profile"):
            return 200, {"id": "uuid-123", "name": "Steve"}
        raise AssertionError(f"unexpected url {url}")


class TestAuth(unittest.TestCase):
    def test_full_device_code_flow_mocked(self):
        fake = FakeHttp()
        auth = MicrosoftAuth("client-123", http=fake,
                             store=TokenStore(), sleep=lambda s: None)
        seen_codes = []
        profile = auth.login_with_device_code(
            lambda dc: seen_codes.append(dc.user_code))
        self.assertEqual(seen_codes, ["ABCD-EFGH"])
        self.assertEqual(profile.name, "Steve")
        self.assertEqual(profile.uuid, "uuid-123")
        self.assertEqual(profile.access_token, "MC-TOKEN")

    def test_missing_client_id(self):
        auth = MicrosoftAuth("", http=FakeHttp())
        with self.assertRaises(ClientIdNotConfigured):
            auth.request_device_code()

    def test_no_entitlement_rejected(self):
        def http(method, url, headers, body):
            fake = FakeHttp()
            if "entitlements" in url:
                return 200, {"items": []}
            return fake(method, url, headers, body)
        # 需要先走完前置流程：直接测 profile_from_ms_token
        auth = MicrosoftAuth("cid", http=http, sleep=lambda s: None)
        with self.assertRaises(AuthError):
            auth.profile_from_ms_token("MS-TOKEN")


if __name__ == "__main__":
    unittest.main()

try:
    import ci_diag  # noqa: F401  CI 失败 annotation 诊断
except ImportError:
    from tests import ci_diag  # noqa: F401

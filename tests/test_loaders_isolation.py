"""v0.9：Quilt / OptiFine / LiteLoader / 版本隔离（mock 元数据）。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mc_launcher import isolation, modloaders
from mc_launcher.auth import AuthProfile
from mc_launcher.config import LauncherConfig
from mc_launcher.instances import Instance, InstanceStore
from mc_launcher.launch import build_launch_command

PARENT = {
    "id": "1.21.4", "type": "release",
    "mainClass": "net.minecraft.client.main.Main",
    "assetIndex": {"id": "17"},
    "arguments": {"jvm": ["-cp", "${classpath}"],
                  "game": ["--gameDir", "${game_directory}"]},
    "libraries": [{"name": "com.example:vanilla:1.0"}],
}
QUILT_PROFILE = {
    "id": "quilt-loader-0.26.0-1.21.4", "inheritsFrom": "1.21.4",
    "type": "release",
    "mainClass": "org.quiltmc.loader.impl.launch.knot.KnotClient",
    "arguments": {"game": [], "jvm": ["-XX:+UnlockDiagnosticVMOptions"]},
    "libraries": [
        {"name": "org.quiltmc:quilt-loader:0.26.0",
         "url": "https://maven.quiltmc.org/repository/release/"},
        {"name": "net.fabricmc:sponge-mixin:0.12.5",
         "url": "https://maven.fabricmc.net/"},
    ],
}


def _seed_vanilla(game_dir: Path, version="1.21.4"):
    vdir = game_dir / "versions" / version
    (vdir / "natives").mkdir(parents=True)
    (vdir / f"{version}.jar").write_bytes(b"jar")
    (vdir / f"{version}.json").write_text(json.dumps(PARENT))


class QuiltTest(unittest.TestCase):
    def test_parse_loaders_stable(self):
        data = [{"loader": {"version": "0.27.0-beta.1"}},
                {"loader": {"version": "0.26.0"},
                 "hashed": {"version": "1.21.4"}}]
        loaders = modloaders.parse_quilt_loaders(data)
        self.assertFalse(loaders[0]["stable"])
        self.assertTrue(loaders[1]["stable"])
        self.assertEqual(loaders[1]["hashed"]["version"], "1.21.4")

    def test_list_quilt_url(self):
        with mock.patch.object(modloaders, "fetch_json",
                               return_value=[{"loader": {"version": "0.26.0"}}]) as f:
            loaders = modloaders.list_quilt_loaders("1.21.4")
        self.assertIn("meta.quiltmc.org/v3/versions/loader/1.21.4",
                      f.call_args[0][0])
        self.assertEqual(loaders[0]["version"], "0.26.0")

    def test_install_quilt_merges_and_downloads(self):
        with tempfile.TemporaryDirectory() as td:
            game = Path(td)
            _seed_vanilla(game)
            with mock.patch.object(modloaders, "download_file",
                                   side_effect=lambda u, d, **k: Path(d)) as dl:
                result = modloaders.install_quilt(
                    game, "1.21.4", profile=QUILT_PROFILE,
                    parent_json=dict(PARENT))
            self.assertEqual(result.version_id, "quilt-loader-0.26.0-1.21.4")
            self.assertEqual(result.version_json["mainClass"],
                             QUILT_PROFILE["mainClass"])
            self.assertNotIn("inheritsFrom", result.version_json)
            names = [l["name"] for l in result.version_json["libraries"]]
            self.assertIn("com.example:vanilla:1.0", names)
            quilt_lib = result.version_json["libraries"][0]
            self.assertTrue(quilt_lib["downloads"]["artifact"]["url"]
                            .endswith("quilt-loader-0.26.0.jar"))
            self.assertEqual(dl.call_count, 2)
            written = json.loads((game / "versions" / result.version_id
                                  / f"{result.version_id}.json")
                                 .read_text(encoding="utf-8"))
            self.assertEqual(written["id"], result.version_id)
            self.assertTrue((game / "versions" / result.version_id
                             / f"{result.version_id}.jar").is_file())

    def test_install_quilt_picks_stable(self):
        with tempfile.TemporaryDirectory() as td:
            game = Path(td)
            _seed_vanilla(game)
            with mock.patch.object(
                    modloaders, "list_quilt_loaders",
                    return_value=[{"version": "0.27.0-beta.1", "stable": False},
                                  {"version": "0.26.0", "stable": True}]), \
                 mock.patch.object(modloaders, "get_quilt_profile",
                                   return_value=QUILT_PROFILE) as gp, \
                 mock.patch.object(modloaders, "download_file",
                                   side_effect=lambda u, d, **k: Path(d)):
                result = modloaders.install_quilt(
                    game, "1.21.4", parent_json=dict(PARENT))
            gp.assert_called_once_with("1.21.4", "0.26.0")
            self.assertEqual(result.version_id, "quilt-loader-0.26.0-1.21.4")


class OptiFineTest(unittest.TestCase):
    INDEX = [
        {"mcversion": "1.21.4", "type": "HD_U_J3", "patch": "pre1",
         "filename": "preview_OptiFine_1.21.4_HD_U_J3_pre1.jar"},
        {"mcversion": "1.21.4", "type": "HD_U", "patch": "J3",
         "filename": "OptiFine_1.21.4_HD_U_J3.jar", "forge": "Forge 54.0.34"},
    ]

    def test_parse_sorts_release_first_and_url(self):
        entries = modloaders.parse_optifine_versions(self.INDEX, "1.21.4")
        self.assertEqual(entries[0]["patch"], "J3")
        self.assertFalse(entries[0]["preview"])
        self.assertTrue(entries[1]["preview"])
        self.assertEqual(entries[0]["download_url"],
                         "https://bmclapi2.bangbang93.com/optifine/1.21.4/HD_U/J3")
        self.assertIn("BMCLAPI", entries[0]["source"])

    def test_install_mods_mode_no_java(self):
        with tempfile.TemporaryDirectory() as td:
            game = Path(td)
            entry = modloaders.parse_optifine_versions(self.INDEX)[0]

            def fake_download(url, dest, progress=None):
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
                Path(dest).write_bytes(b"optifine")
                return Path(dest)

            with mock.patch.object(modloaders, "download_installer_jar",
                                   side_effect=fake_download):
                path = modloaders.install_optifine(
                    game, "1.21.4", entry=entry, mode="mods")
            self.assertEqual(path, game / "mods" / entry["filename"])
            self.assertTrue(path.is_file())

    def test_install_installer_requires_java_before_download(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(modloaders, "download_optifine") as dl:
                with self.assertRaises(RuntimeError) as ctx:
                    modloaders.install_optifine(
                        Path(td), "1.21.4", java_path=None,
                        entry=modloaders.parse_optifine_versions(self.INDEX)[0])
            self.assertIn("Java", str(ctx.exception))
            dl.assert_not_called()

    def test_run_installer_no_java_message(self):
        with self.assertRaises(RuntimeError) as ctx:
            modloaders.run_optifine_installer(Path("x.jar"), "")
        self.assertIn("--mode mods", str(ctx.exception))


class LiteLoaderTest(unittest.TestCase):
    DATA = {"versions": {
        "1.12.2": {"artefacts": {"com.mumfrey:liteloader": {
            "latest": {"version": "1.12.2-SNAPSHOT"}}}},
        "1.7.10": {"artefacts": {"com.mumfrey:liteloader": {
            "latest": {"version": "1.7.10_04"}}}},
    }}

    def test_parse_sorted_with_maven_url(self):
        entries = modloaders.parse_liteloader_versions(self.DATA)
        self.assertEqual([e["game_version"] for e in entries],
                         ["1.7.10", "1.12.2"])
        self.assertTrue(entries[1]["url"].endswith(
            "com/mumfrey/liteloader/1.12.2-SNAPSHOT/"
            "liteloader-1.12.2-SNAPSHOT.jar"))

    def test_profile_tweak_class(self):
        parent = {"id": "1.12.2",
                  "minecraftArguments": "--username ${auth_player_name}",
                  "libraries": [{"name": "net.minecraft:launchwrapper:1.12"}]}
        merged = modloaders.build_liteloader_profile(
            parent, "1.12.2", "1.12.2-SNAPSHOT")
        self.assertEqual(merged["id"], "1.12.2-LiteLoader")
        self.assertEqual(merged["mainClass"],
                         "net.minecraft.launchwrapper.Launch")
        self.assertIn("com.mumfrey.liteloader.launch.LiteLoaderTweaker",
                      merged["arguments"]["game"])
        self.assertEqual(merged["libraries"][0]["name"],
                         "com.mumfrey:liteloader:1.12.2-SNAPSHOT")

    def test_install_liteloader(self):
        with tempfile.TemporaryDirectory() as td:
            game = Path(td)
            _seed_vanilla(game, "1.12.2")
            parent = {"id": "1.12.2", "libraries": [],
                      "minecraftArguments": "--username ${auth_player_name}"}
            entry = modloaders.parse_liteloader_versions(self.DATA)[1]
            with mock.patch.object(modloaders, "download_file",
                                   side_effect=lambda u, d, **k: Path(d)):
                result = modloaders.install_liteloader(
                    game, "1.12.2", entry=entry, parent_json=parent)
            self.assertEqual(result.version_id, "1.12.2-LiteLoader")
            self.assertTrue((game / "versions" / "1.12.2-LiteLoader"
                             / "1.12.2-LiteLoader.json").is_file())

    def test_instructions_mention_limit(self):
        self.assertIn("1.12.2", modloaders.liteloader_instructions())


class IsolationTest(unittest.TestCase):
    def test_ensure_creates_dirs_and_migrate_copy(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "mods").mkdir()
            (base / "mods" / "a.jar").write_bytes(b"a")
            inst = Instance(name="隔离实例", game_version="1.21.4",
                            isolated=True)
            report = isolation.ensure_isolation(inst, base, migrate="copy")
            root = base / "instances" / "隔离实例"
            self.assertTrue(report.ok, report.summary())
            for name in isolation.ISOLATED_DIRS:
                self.assertTrue((root / name).is_dir(), name)
            self.assertTrue((root / "mods" / "a.jar").is_file())
            self.assertTrue((base / "mods" / "a.jar").is_file())  # copy 保留源
            self.assertIn("mods", report.migrated)

    def test_migrate_move_and_skip_existing(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "saves" / "w").mkdir(parents=True)
            inst = Instance(name="i", isolated=True)
            root = isolation.isolation_root(inst, base)
            (root / "saves" / "existing").mkdir(parents=True)
            report = isolation.ensure_isolation(inst, base, migrate="move")
            self.assertIn("saves", report.skipped)
            self.assertTrue((base / "saves" / "w").is_dir())  # 未覆盖未移动

    def test_not_isolated_noop(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            inst = Instance(name="i", isolated=False)
            report = isolation.ensure_isolation(inst, base, migrate="copy")
            self.assertFalse(report.isolated)
            self.assertEqual(isolation.isolation_root(inst, base), base)
            self.assertTrue(report.issues)

    def test_instance_persistence_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            store = InstanceStore(Path(td) / "instances.json")
            store.add(Instance(name="q", game_version="1.21.4",
                               loader="quilt", loader_version="0.26.0",
                               isolated=True, isolated_dirs=["mods", "bogus"]))
            loaded = InstanceStore(Path(td) / "instances.json").get("q")
            self.assertTrue(loaded.isolated)
            self.assertEqual(loaded.isolated_dirs, ["mods"])
            self.assertEqual(loaded.version_id(),
                             "quilt-loader-0.26.0-1.21.4")

    def test_launch_game_directory_split_and_consistency(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            inst = Instance(name="i", game_version="1.21.4", isolated=True)
            isolation.ensure_isolation(inst, base)
            cfg = LauncherConfig(game_dir=str(base), selected_version="1.21.4")
            profile = AuthProfile(name="Steve", uuid="u", access_token="t")
            root = isolation.isolation_root(inst, base)
            command = build_launch_command(
                dict(PARENT), cfg, profile, "java", game_directory=root)
            self.assertEqual(command[command.index("--gameDir") + 1],
                             str(root))
            report = isolation.check_launch_consistency(
                inst, base, command=command, config_game_dir=base)
            self.assertTrue(report.ok, report.summary())
            bad = isolation.check_launch_consistency(
                inst, base, command=["java", "--gameDir", str(base)])
            self.assertFalse(bad.ok)


if __name__ == "__main__":
    unittest.main()

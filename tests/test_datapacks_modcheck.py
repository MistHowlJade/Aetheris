"""数据包管理与 Mod 依赖/冲突检查测试（v0.6）。"""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from mc_launcher import datapacks as dp
from mc_launcher import modcheck


def make_zip(path, files):
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return path


def make_datapack_zip(path, description="测试数据包", pack_format=48):
    return make_zip(path, {
        "pack.mcmeta": json.dumps(
            {"pack": {"pack_format": pack_format,
                      "description": description}}),
        "data/test/function/hello.mcfunction": "say hello",
    })


def make_fabric_jar(path, mod_id, version, depends=None, breaks=None,
                    conflicts=None, provides=None, name=None):
    data = {"schemaVersion": 1, "id": mod_id, "version": version,
            "name": name or mod_id}
    if depends:
        data["depends"] = depends
    if breaks:
        data["breaks"] = breaks
    if conflicts:
        data["conflicts"] = conflicts
    if provides:
        data["provides"] = provides
    return make_zip(path, {"fabric.mod.json": json.dumps(data)})


class DatapackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name) / "game"
        self.world = self.game / "saves" / "我的世界"
        self.world.mkdir(parents=True)
        (self.world / "level.dat").write_bytes(b"\x00")
        self.incoming = Path(self.tmp.name) / "incoming"
        self.incoming.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_worlds_and_empty_list(self):
        self.assertEqual([w["name"] for w in dp.list_worlds(self.game)],
                         ["我的世界"])
        self.assertEqual(dp.list_datapacks(self.game, "我的世界"), [])
        with self.assertRaises(FileNotFoundError):
            dp.list_datapacks(self.game, "不存在的世界")
        with self.assertRaises(ValueError):
            dp.list_datapacks(self.game, "../etc")

    def test_import_list_toggle_delete(self):
        source = make_datapack_zip(self.incoming / "cool.zip")
        dest = dp.import_datapack(self.game, "我的世界", source)
        self.assertTrue(dest.is_file())
        items = dp.list_datapacks(self.game, "我的世界")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].name, "cool.zip")
        self.assertTrue(items[0].enabled)
        self.assertEqual(items[0].pack_format, 48)
        self.assertEqual(items[0].description, "测试数据包")

        disabled = dp.set_datapack_enabled(
            self.game, "我的世界", items[0], enabled=False)
        self.assertTrue(disabled.name.endswith(".zip.disabled"))
        items = dp.list_datapacks(self.game, "我的世界")
        self.assertFalse(items[0].enabled)
        self.assertEqual(items[0].name, "cool.zip")

        dp.toggle_datapack(self.game, "我的世界", items[0])
        self.assertTrue(dp.list_datapacks(self.game, "我的世界")[0].enabled)

        dp.delete_datapack(self.game, "我的世界", "cool.zip")
        self.assertEqual(dp.list_datapacks(self.game, "我的世界"), [])

    def test_import_rejects_non_datapack_and_dedupes(self):
        bad = make_zip(self.incoming / "bad.zip", {"readme.txt": "hi"})
        with self.assertRaises(ValueError):
            dp.import_datapack(self.game, "我的世界", bad)
        not_zip = self.incoming / "x.zip"
        not_zip.write_text("not zip")
        with self.assertRaises(ValueError):
            dp.import_datapack(self.game, "我的世界", not_zip)
        with self.assertRaises(FileNotFoundError):
            dp.import_datapack(self.game, "没这个世界",
                               make_datapack_zip(self.incoming / "a.zip"))
        source = make_datapack_zip(self.incoming / "dup.zip")
        first = dp.import_datapack(self.game, "我的世界", source)
        second = dp.import_datapack(self.game, "我的世界", source)
        self.assertNotEqual(first, second)
        self.assertTrue(first.exists() and second.exists())

    def test_folder_datapack_listed_and_deleted(self):
        folder = self.world / "datapacks" / "folderpack"
        folder.mkdir(parents=True)
        (folder / "pack.mcmeta").write_text(json.dumps(
            {"pack": {"pack_format": 41,
                      "description": {"text": "文件夹包"}}}),
            encoding="utf-8")
        plain = self.world / "datapacks" / "not-a-pack"
        plain.mkdir()
        items = dp.list_datapacks(self.game, "我的世界")
        self.assertEqual([i.name for i in items], ["folderpack"])
        self.assertTrue(items[0].is_dir)
        self.assertEqual(items[0].description, "文件夹包")
        dp.delete_datapack(self.game, "我的世界", items[0])
        self.assertFalse(folder.exists())
        self.assertTrue(plain.exists())

    def test_delete_traversal_rejected(self):
        outside = self.game / "saves" / "evil.zip"
        make_datapack_zip(outside)
        dp.import_datapack(self.game, "我的世界",
                           make_datapack_zip(self.incoming / "ok.zip"))
        for evil in ("../evil.zip", str(outside)):
            with self.assertRaises(ValueError, msg=evil):
                dp.delete_datapack(self.game, "我的世界", evil)
        self.assertTrue(outside.exists())


class VersionRangeTest(unittest.TestCase):
    def test_compare(self):
        self.assertEqual(modcheck.compare_versions("1.21.4", "1.21.4"), 0)
        self.assertLess(modcheck.compare_versions("1.21.3", "1.21.4"), 0)
        self.assertGreater(modcheck.compare_versions("2.0", "1.99.9"), 0)
        self.assertLess(modcheck.compare_versions("1.0.0-beta.1", "1.0.0"), 0)
        self.assertLess(modcheck.compare_versions("1.0.0-alpha", "1.0.0-beta"), 0)
        self.assertEqual(modcheck.compare_versions("v1.2", "1.2.0"), 0)
        self.assertEqual(modcheck.compare_versions("0.100.0+1.21", "0.100.0"), 0)

    def test_operators(self):
        cases = [
            ("1.2.3", "*", True), ("1.2.3", "", True),
            ("1.2.3", ">=1.2", True), ("1.1", ">=1.2", False),
            ("1.2.3", ">1.2.3", False), ("1.2.4", ">1.2.3", True),
            ("1.2.3", "<=1.2.3", True), ("1.2.3", "<1.2.3", False),
            ("1.2.3", "=1.2.3", True), ("1.2.3", "1.2.3", True),
            ("1.2.3", "!=1.2.3", False), ("1.2.4", "!=1.2.3", True),
            ("1.21.4", "1.21.x", True), ("1.22.0", "1.21.x", False),
            ("1.9", "1.x", True), ("2.0", "1.x", False),
        ]
        for version, expr, expected in cases:
            self.assertEqual(modcheck.satisfies(version, expr), expected,
                             f"{version} vs {expr}")

    def test_tilde_caret(self):
        cases = [
            ("1.2.9", "~1.2.3", True), ("1.3.0", "~1.2.3", False),
            ("1.2.0", "~1.2", True), ("1.3.0", "~1.2", False),
            ("1.9", "~1", True), ("2.0", "~1", False),
            ("1.9.9", "^1.2.3", True), ("2.0.0", "^1.2.3", False),
            ("0.2.9", "^0.2.3", True), ("0.3.0", "^0.2.3", False),
            ("0.0.3", "^0.0.3", True), ("0.0.4", "^0.0.3", False),
            ("1.0.0", "^1.2.3", False),
        ]
        for version, expr, expected in cases:
            self.assertEqual(modcheck.satisfies(version, expr), expected,
                             f"{version} vs {expr}")

    def test_or_and_maven_and_list(self):
        self.assertTrue(modcheck.satisfies("1.20.1", "~1.20 || ~1.21"))
        self.assertTrue(modcheck.satisfies("1.21.4", "~1.20 || ~1.21"))
        self.assertFalse(modcheck.satisfies("1.19", "~1.20 || ~1.21"))
        self.assertTrue(modcheck.satisfies("1.21.4", ">=1.21 <1.22"))
        self.assertFalse(modcheck.satisfies("1.22", ">=1.21, <1.22"))
        self.assertTrue(modcheck.satisfies("47.2.0", "[47,)"))
        self.assertFalse(modcheck.satisfies("46.0", "[47,)"))
        self.assertTrue(modcheck.satisfies("1.20.1", "[1.20,1.21)"))
        self.assertFalse(modcheck.satisfies("1.21", "[1.20,1.21)"))
        self.assertTrue(modcheck.satisfies("1.20", "(,1.20]"))
        self.assertTrue(modcheck.satisfies("1.2", ["<1.0", ">=1.2"]))


class ModCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name)
        self.mods = self.game / "mods"
        self.mods.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def kinds(self, report):
        return sorted(i.kind for i in report.issues)

    def test_all_good_with_environment(self):
        make_fabric_jar(self.mods / "api.jar", "fabric-api", "0.100.0",
                        depends={"fabricloader": ">=0.15",
                                 "minecraft": "~1.21"})
        make_fabric_jar(self.mods / "cool.jar", "cool", "1.0.0",
                        depends={"fabric-api": ">=0.90", "minecraft": "*"})
        report = modcheck.check_mods(self.game, minecraft_version="1.21.4",
                                     loader_version="0.16.0")
        self.assertTrue(report.ok)
        self.assertEqual(report.issues, [])
        self.assertEqual(len(report.mods), 2)

    def test_environment_skipped_without_versions(self):
        make_fabric_jar(self.mods / "a.jar", "a", "1.0",
                        depends={"minecraft": "~1.21",
                                 "fabricloader": ">=0.15", "java": ">=21"})
        report = modcheck.check_mods(self.game)
        self.assertTrue(report.ok)

    def test_missing_and_version_mismatch(self):
        make_fabric_jar(self.mods / "lib.jar", "lib", "1.0.0")
        make_fabric_jar(self.mods / "cool.jar", "cool", "1.0.0",
                        depends={"lib": ">=2.0", "ghost": "*"})
        report = modcheck.check_mods(self.game)
        self.assertFalse(report.ok)
        self.assertEqual(self.kinds(report), ["missing", "version"])
        missing = [i for i in report.issues if i.kind == "missing"][0]
        self.assertEqual(missing.mod_id, "ghost")
        self.assertEqual(missing.source, "cool")

    def test_breaks_conflicts_duplicate_unparseable(self):
        make_fabric_jar(self.mods / "a.jar", "dup", "1.0",
                        breaks={"bad": "<2.0"},
                        conflicts={"meh": "*"})
        make_fabric_jar(self.mods / "b.jar", "dup", "1.1")
        make_fabric_jar(self.mods / "bad.jar", "bad", "1.5")
        make_fabric_jar(self.mods / "meh.jar", "meh", "3.0")
        (self.mods / "broken.jar").write_bytes(b"not a zip")
        make_zip(self.mods / "nodesc.jar", {"com/x/A.class": b"\x00"})
        report = modcheck.check_mods(self.game)
        self.assertIn("duplicate", self.kinds(report))
        self.assertIn("breaks", self.kinds(report))
        conflicts = [i for i in report.issues if i.kind == "conflicts"]
        self.assertEqual(conflicts[0].severity, "warning")
        self.assertEqual(len(report.unparseable), 2)
        self.assertFalse(report.ok)

    def test_provides_alias_and_disabled_skipped(self):
        make_fabric_jar(self.mods / "bundle.jar", "bundle", "2.0",
                        provides=["old-lib"])
        make_fabric_jar(self.mods / "user.jar", "user", "1.0",
                        depends={"old-lib": ">=1.0"})
        make_fabric_jar(self.mods / "off.jar.disabled", "off", "1.0",
                        depends={"ghost": "*"})
        report = modcheck.check_mods(self.game)
        self.assertTrue(report.ok)
        self.assertEqual(report.disabled, ["off.jar.disabled"])

    def test_quilt(self):
        make_zip(self.mods / "q.jar", {"quilt.mod.json": json.dumps({
            "quilt_loader": {
                "id": "qmod", "version": "1.2.0",
                "metadata": {"name": "Quilt Mod"},
                "depends": [{"id": "minecraft", "versions": "~1.21"},
                            {"id": "missing-lib", "versions": "*"}],
                "provides": [{"id": "qalias", "version": "1.0"}],
            }})})
        report = modcheck.check_mods(self.game)
        self.assertEqual(report.mods[0].loader, "quilt")
        self.assertEqual(self.kinds(report), ["missing"])

    def test_forge_toml(self):
        toml = """
modLoader="javafml"
loaderVersion="[47,)"
license="MIT"
[[mods]]
modId="forgemod"
version="1.0.0"
displayName="Forge Mod"
[[dependencies.forgemod]]
modId="forge"
mandatory=true
versionRange="[47,)"
ordering="NONE"
side="BOTH"
[[dependencies.forgemod]]
modId="jei"
mandatory=true
versionRange="[17,)"
[[dependencies.forgemod]]
modId="optlib"
mandatory=false
versionRange="[2,)"
"""
        make_zip(self.mods / "forge.jar",
                 {"META-INF/mods.toml": toml})
        make_fabric_jar(self.mods / "optlib.jar", "optlib", "1.0")
        report = modcheck.check_mods(self.game)
        self.assertEqual(report.mods[0].loader, "forge")
        # jei 缺失=错误；optlib 可选但版本不对=警告；forge 本体跳过
        by_kind = {(i.kind, i.mod_id): i.severity for i in report.issues}
        self.assertEqual(by_kind[("missing", "jei")], "error")
        self.assertEqual(by_kind[("version", "optlib")], "warning")
        self.assertEqual(len(report.issues), 2)

    def test_neoforge_incompatible_type(self):
        toml = """
[[mods]]
modId="neomod"
version="2.0"
[[dependencies.neomod]]
modId="evil"
type="incompatible"
versionRange="[0,)"
"""
        make_zip(self.mods / "neo.jar",
                 {"META-INF/neoforge.mods.toml": toml})
        make_fabric_jar(self.mods / "evil.jar", "evil", "1.0")
        report = modcheck.check_mods(self.game)
        self.assertEqual(self.kinds(report), ["breaks"])

    def test_toml_fallback_parser(self):
        data = modcheck._parse_toml_fallback(
            'title="x # not comment"\ncount=3\nflag=true\n'
            'tags=["a", "b"]\n[[mods]]\nmodId="m1"\n'
            '[[dependencies.m1]]\nmodId="forge"\nmandatory=true\n')
        self.assertEqual(data["title"], "x # not comment")
        self.assertEqual(data["count"], 3)
        self.assertIs(data["flag"], True)
        self.assertEqual(data["tags"], ["a", "b"])
        self.assertEqual(data["mods"][0]["modId"], "m1")
        self.assertEqual(
            data["dependencies"]["m1"][0]["mandatory"], True)

    def test_no_mods_dir_and_format(self):
        report = modcheck.check_mods(self.game / "empty")
        self.assertTrue(report.ok)
        self.assertIn("未发现", modcheck.format_report(report))
        make_fabric_jar(self.mods / "a.jar", "a", "1.0",
                        depends={"ghost": "*"})
        text = modcheck.format_report(modcheck.check_mods(self.game))
        self.assertIn("缺少前置", text)
        self.assertIn("1 个错误", text)


if __name__ == "__main__":
    unittest.main()

try:
    import ci_diag  # noqa: F401  CI 失败 annotation 诊断
except ImportError:
    from tests import ci_diag  # noqa: F401

"""v0.11 实例导入导出：PCL2/HMCL/Prism/MultiMC/.minecraft 识别、
导入复制、mrpack 导出往返、启动脚本占位符。"""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from mc_launcher import porting
from mc_launcher.instances import Instance, InstanceStore
from mc_launcher.modpack import parse_modpack


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def version_json(vid, inherits=None, libs=None, main="net.minecraft.client.main.Main"):
    data = {"id": vid, "type": "release", "mainClass": main,
            "libraries": [{"name": n} for n in (libs or [])],
            "arguments": {"game": ["--username", "${auth_player_name}",
                                   "--uuid", "${auth_uuid}",
                                   "--accessToken", "${auth_access_token}",
                                   "--version", "${version_name}",
                                   "--gameDir", "${game_directory}",
                                   "--assetsDir", "${assets_root}",
                                   "--assetIndex", "${assets_index_name}"],
                          "jvm": ["-Djava.library.path=${natives_directory}",
                                  "-cp", "${classpath}"]},
            "assetIndex": {"id": "17"}}
    if inherits:
        data["inheritsFrom"] = inherits
    return data


class PortingTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.base = self.root / "base"
        self.base.mkdir()
        self.store = InstanceStore(self.root / "instances.json")

    def tearDown(self):
        self.tmp.cleanup()


class DetectTests(PortingTestBase):
    def test_pcl2_isolated_version_with_setup_ini(self):
        mc = self.root / "pcl" / ".minecraft"
        vdir = mc / "versions" / "1.21.4-Fabric"
        write(vdir / "1.21.4-Fabric.json", json.dumps(version_json(
            "1.21.4-Fabric", inherits="1.21.4",
            libs=["net.fabricmc:fabric-loader:0.16.9"],
            main="net.fabricmc.loader.impl.launch.knot.KnotClient")))
        write(vdir / "PCL" / "Setup.ini",
              "VersionVanillaName:1.21.4\nVersionFabric:0.16.9\n"
              "Memory:4096\n")
        write(vdir / "mods" / "sodium.jar", "jar")
        write(self.root / "pcl" / "PCL" / "Setup.ini", "Theme:1\n")
        candidates = porting.detect_import_source(self.root / "pcl")
        self.assertEqual(len(candidates), 1)
        c = candidates[0]
        self.assertEqual(c.source_kind, "pcl2")
        self.assertEqual(c.game_version, "1.21.4")
        self.assertEqual((c.loader, c.loader_version), ("fabric", "0.16.9"))
        self.assertEqual(c.memory_mb, 4096)
        self.assertEqual(Path(c.content_root), vdir)

    def test_hmcl_json_configurations(self):
        root = self.root / "hmcl"
        mc = root / ".minecraft"
        vdir = mc / "versions" / "1.20.1-forge"
        write(vdir / "1.20.1-forge.json", json.dumps(version_json(
            "1.20.1-forge", inherits="1.20.1",
            libs=["net.minecraftforge:forge:1.20.1-47.2.0"])))
        write(vdir / "hmclversion.cfg",
              json.dumps({"maxMemory": 6144, "javaDir": "/opt/java21"}))
        write(mc / "mods" / "jei.jar", "jar")
        write(root / "hmcl.json", json.dumps({
            "configurations": {"生存": {
                "gameDir": ".minecraft",
                "selectedMinecraftVersion": "1.20.1-forge"}}}))
        candidates = porting.detect_import_source(root)
        self.assertEqual(len(candidates), 1)
        c = candidates[0]
        self.assertEqual(c.source_kind, "hmcl")
        self.assertEqual(c.game_version, "1.20.1")
        self.assertEqual((c.loader, c.loader_version), ("forge", "47.2.0"))
        self.assertEqual(c.memory_mb, 6144)
        self.assertEqual(c.java_path, "/opt/java21")

    def test_prism_instance_cfg_and_mmc_pack(self):
        inst = self.root / "Prism" / "instances" / "科技包"
        write(inst / "instance.cfg",
              "InstanceType=OneSix\nname=科技包\nMaxMemAlloc=8192\n"
              "JavaPath=/usr/lib/jvm/java-21/bin/java\nJvmArgs=-XX:+UseG1GC\n")
        write(inst / "mmc-pack.json", json.dumps({"components": [
            {"uid": "net.minecraft", "version": "1.21.4"},
            {"uid": "org.quiltmc.quilt-loader", "version": "0.26.0"},
            {"uid": "net.fabricmc.intermediary", "version": "1.21.4"}]}))
        write(inst / ".minecraft" / "mods" / "qsl.jar", "jar")
        candidates = porting.detect_import_source(inst)
        c = candidates[0]
        self.assertIn(c.source_kind, ("prism", "multimc"))
        self.assertEqual(c.name, "科技包")
        self.assertEqual(c.game_version, "1.21.4")
        self.assertEqual((c.loader, c.loader_version), ("quilt", "0.26.0"))
        self.assertEqual(c.memory_mb, 8192)
        self.assertEqual(c.jvm_args, "-XX:+UseG1GC")
        self.assertTrue(c.content_root.endswith(".minecraft"))

    def test_plain_minecraft_multiple_versions(self):
        mc = self.root / ".minecraft"
        for vid in ("1.21.4", "1.20.1"):
            write(mc / "versions" / vid / f"{vid}.json",
                  json.dumps(version_json(vid)))
        write(mc / "options.txt", "fov:0.5\n")
        candidates = porting.detect_import_source(mc)
        self.assertEqual([c.game_version for c in candidates],
                         ["1.20.1", "1.21.4"])
        self.assertTrue(all(c.source_kind == "minecraft"
                            for c in candidates))
        self.assertTrue(all(c.loader == "vanilla" for c in candidates))

    def test_direct_version_dir_and_unknown(self):
        vdir = self.root / ".minecraft" / "versions" / "1.21.4"
        write(vdir / "1.21.4.json", json.dumps(version_json("1.21.4")))
        candidates = porting.detect_import_source(vdir)
        self.assertEqual(candidates[0].game_version, "1.21.4")
        with self.assertRaises(porting.PortingError):
            porting.detect_import_source(self.root / "nope")
        empty = self.root / "empty"
        empty.mkdir()
        with self.assertRaises(porting.PortingError):
            porting.detect_import_source(empty)


class ImportTests(PortingTestBase):
    def _prism_source(self):
        inst = self.root / "科技包"
        write(inst / "instance.cfg", "name=科技包\nMaxMemAlloc=4096\n")
        write(inst / "mmc-pack.json", json.dumps({"components": [
            {"uid": "net.minecraft", "version": "1.21.4"},
            {"uid": "net.fabricmc.fabric-loader", "version": "0.16.9"}]}))
        write(inst / ".minecraft" / "mods" / "a.jar", "aaa")
        write(inst / ".minecraft" / "config" / "a.toml", "x=1")
        write(inst / ".minecraft" / "saves" / "世界" / "level.dat", "dat")
        write(inst / ".minecraft" / "options.txt", "fov:0.5")
        write(inst / ".minecraft" / "logs" / "latest.log", "log")
        return inst

    def test_import_copies_content_not_logs(self):
        result = porting.import_instance(
            self._prism_source(), self.base, store=self.store)
        inst = result.instance
        self.assertTrue(inst.isolated)
        self.assertEqual(inst.loader, "fabric")
        target = inst.effective_game_dir(self.base)
        self.assertTrue((target / "mods" / "a.jar").is_file())
        self.assertTrue((target / "config" / "a.toml").is_file())
        self.assertTrue((target / "saves" / "世界" / "level.dat").is_file())
        self.assertTrue((target / "options.txt").is_file())
        self.assertFalse((target / "logs").exists())
        self.assertEqual(result.copied_files, 4)
        self.assertTrue(any("尚未" in w for w in result.warnings))
        self.assertIsNotNone(self.store.get("科技包"))

    def test_import_no_saves_and_duplicate_guard(self):
        src = self._prism_source()
        porting.import_instance(src, self.base, store=self.store,
                                include_saves=False)
        target = self.store.get("科技包").effective_game_dir(self.base)
        self.assertFalse((target / "saves").exists())
        with self.assertRaises(porting.PortingError):
            porting.import_instance(src, self.base, store=self.store)
        result = porting.import_instance(src, self.base, store=self.store,
                                         overwrite=True)
        self.assertGreaterEqual(result.skipped_files, 0)

    def test_import_zip_with_wrapper_and_traversal_guard(self):
        src = self._prism_source()
        zip_path = self.root / "pack.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            for path in src.rglob("*"):
                if path.is_file():
                    zf.write(path, f"wrapped/{path.relative_to(src)}")
        result = porting.import_instance(zip_path, self.base,
                                         store=self.store)
        self.assertEqual(result.instance.name, "科技包")
        evil = self.root / "evil.zip"
        with zipfile.ZipFile(evil, "w") as zf:
            zf.writestr("../evil.txt", "x")
        with self.assertRaises(porting.PortingError):
            porting.import_instance(evil, self.base, store=self.store)


class ExportTests(PortingTestBase):
    def _instance_with_content(self):
        inst = Instance(name="我的包", game_version="1.21.4",
                        loader="fabric", loader_version="0.16.9",
                        memory_mb=4096, isolated=True)
        root = inst.effective_game_dir(self.base)
        write(root / "mods" / "sodium.jar", "jar-bytes")
        write(root / "config" / "sodium.json", "{}")
        write(root / "resourcepacks" / "faithful.zip", "zip")
        write(root / "saves" / "世界" / "level.dat", "dat")
        write(root / "options.txt", "fov:0.5")
        write(root / "logs" / "latest.log", "secret log")
        return inst

    def test_export_mrpack_overrides_and_roundtrip(self):
        inst = self._instance_with_content()
        out = self.root / "out" / "mypack.mrpack"
        info = porting.export_mrpack(inst, self.base, out)
        self.assertEqual(info["files"], 4)  # 不含 saves/logs
        with zipfile.ZipFile(out) as zf:
            names = zf.namelist()
            index = json.loads(zf.read("modrinth.index.json"))
            manifest = json.loads(zf.read("aetheris-export.json"))
        self.assertEqual(index["files"], [])
        self.assertEqual(index["dependencies"],
                         {"minecraft": "1.21.4",
                          "fabric-loader": "0.16.9"})
        self.assertIn("overrides", index["summary"])
        self.assertIn("overrides/mods/sodium.jar", names)
        self.assertNotIn("overrides/saves/世界/level.dat", names)
        entry = next(f for f in manifest["files"]
                     if f["path"] == "mods/sodium.jar")
        self.assertEqual(len(entry["sha1"]), 40)
        self.assertEqual(len(entry["sha512"]), 128)
        parsed = parse_modpack(out)  # 自家整合包解析器可读回
        self.assertEqual(parsed.minecraft_version, "1.21.4")
        self.assertEqual(parsed.loader, "fabric")
        self.assertIn("overrides", parsed.overrides_dirs)

    def test_export_mrpack_include_saves_and_version_guard(self):
        inst = self._instance_with_content()
        info = porting.export_mrpack(inst, self.base,
                                     self.root / "x.mrpack",
                                     include_saves=True)
        self.assertEqual(info["files"], 5)
        bad = Instance(name="无版本", isolated=True)
        (bad.effective_game_dir(self.base)).mkdir(parents=True)
        with self.assertRaises(porting.PortingError):
            porting.export_mrpack(bad, self.base, self.root / "y.mrpack")

    def _installed_instance(self):
        inst = self._instance_with_content()
        vdir = self.base / "versions" / "fabric-loader-0.16.9-1.21.4"
        child = version_json("fabric-loader-0.16.9-1.21.4",
                             inherits="1.21.4")
        child["libraries"] = [{
            "name": "net.fabricmc:fabric-loader:0.16.9",
            "downloads": {"artifact": {
                "path": "net/fabricmc/fabric-loader/0.16.9/"
                        "fabric-loader-0.16.9.jar",
                "url": "https://example.invalid/fabric-loader.jar"}}}]
        child["arguments"] = {"jvm": [], "game": []}
        write(vdir / "fabric-loader-0.16.9-1.21.4.json",
              json.dumps(child))
        parent = self.base / "versions" / "1.21.4"
        write(parent / "1.21.4.json", json.dumps(version_json("1.21.4")))
        return inst

    def test_export_script_bat_placeholders_no_token(self):
        inst = self._installed_instance()
        out = self.root / "launch.bat"
        info = porting.export_launch_script(inst, self.base, out)
        text = out.read_text(encoding="utf-8")
        self.assertEqual(info["platform"], "bat")
        self.assertIn("%MC_ACCESS_TOKEN%", text)
        self.assertIn("%MC_PLAYER_NAME%", text)
        self.assertIn("-Xmx4096M", text)
        self.assertIn("net.minecraft.client.main.Main", text)
        self.assertIn(";", text)  # windows classpath 分隔符
        self.assertNotIn("__SPRUCE_", text)

    def test_export_script_sh_placeholders(self):
        inst = self._installed_instance()
        out = self.root / "launch.sh"
        porting.export_launch_script(inst, self.base, out)
        text = out.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/bin/sh"))
        self.assertIn('"$MC_ACCESS_TOKEN"', text)
        self.assertIn("exec java", text)
        self.assertNotIn("__SPRUCE_", text)

    def test_export_script_uninstalled_version(self):
        inst = self._instance_with_content()
        with self.assertRaises(porting.PortingError):
            porting.export_launch_script(inst, self.base,
                                         self.root / "x.sh")


if __name__ == "__main__":
    unittest.main()

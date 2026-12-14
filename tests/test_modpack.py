"""整合包测试（v0.7）：本地构造 mrpack/CF/普通 zip + mock 下载。"""
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from mc_launcher import modpack as mp
from mc_launcher.instances import InstanceStore


def _hashes(data: bytes) -> dict:
    return {"sha1": hashlib.sha1(data).hexdigest(),
            "sha512": hashlib.sha512(data).hexdigest()}


def make_mrpack(path: Path, files_extra=None, overrides=None,
                client_overrides=None, dependencies=None) -> dict:
    mod_data = b"fake-mod-jar"
    server_data = b"server-only"
    index = {
        "formatVersion": 1, "game": "minecraft", "versionId": "1.0.0",
        "name": "测试整合包", "summary": "简介",
        "files": [
            {"path": "mods/example.jar",
             "hashes": _hashes(mod_data),
             "env": {"client": "required", "server": "required"},
             "downloads": ["https://cdn.example.invalid/example.jar"],
             "fileSize": len(mod_data)},
            {"path": "mods/server-only.jar",
             "hashes": _hashes(server_data),
             "env": {"client": "unsupported", "server": "required"},
             "downloads": ["https://cdn.example.invalid/server.jar"],
             "fileSize": len(server_data)},
            {"path": "resourcepacks/pack.zip",
             "hashes": _hashes(b"rp"),
             "env": {"client": "optional", "server": "unsupported"},
             "downloads": ["https://cdn.example.invalid/pack.zip"],
             "fileSize": 2},
        ] + (files_extra or []),
        "dependencies": dependencies or {
            "minecraft": "1.21.4", "fabric-loader": "0.16.9"},
    }
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("modrinth.index.json", json.dumps(index))
        for name, data in (overrides or {"config/example.toml": "a=1"}).items():
            zf.writestr(f"overrides/{name}", data)
        for name, data in (client_overrides or {}).items():
            zf.writestr(f"client-overrides/{name}", data)
    return {"mod_data": mod_data, "index": index}


class FakeDownloader:
    def __init__(self, payloads=None):
        self.calls = []
        self.payloads = payloads or {}

    def __call__(self, url, dest, sha1=None, sha512=None, size=None):
        self.calls.append(url)
        data = self.payloads.get(url, b"fake-mod-jar"
                                 if "example" in url else b"rp")
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return dest


class TestMrpackParse(unittest.TestCase):
    def test_parse_info(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "pack.mrpack"
            make_mrpack(pack, client_overrides={"options.txt": "fov:90"})
            info = mp.parse_modpack(pack)
            self.assertEqual(info.format, "mrpack")
            self.assertEqual(info.name, "测试整合包")
            self.assertEqual(info.minecraft_version, "1.21.4")
            self.assertEqual(info.loader, "fabric")
            self.assertEqual(info.loader_version, "0.16.9")
            self.assertEqual(len(info.files), 3)
            self.assertEqual(len(info.client_files()), 2)
            self.assertEqual(info.overrides_dirs,
                             ["overrides", "client-overrides"])

    def test_loader_dependencies(self):
        cases = [({"minecraft": "1.20.1", "forge": "47.2.0"}, "forge"),
                 ({"minecraft": "1.21.1", "neoforge": "21.1.0"}, "neoforge"),
                 ({"minecraft": "1.20.4", "quilt-loader": "0.19.0"}, "quilt"),
                 ({"minecraft": "1.21.4"}, "vanilla")]
        with tempfile.TemporaryDirectory() as td:
            for deps, loader in cases:
                pack = Path(td) / "p.mrpack"
                make_mrpack(pack, dependencies=deps)
                self.assertEqual(mp.parse_modpack(pack).loader, loader)

    def test_bad_mrpack(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "bad.mrpack"
            with zipfile.ZipFile(pack, "w") as zf:
                zf.writestr("readme.txt", "hi")
            with self.assertRaises(mp.ModpackError):
                mp.parse_modpack(pack)
            notzip = Path(td) / "x.mrpack"
            notzip.write_bytes(b"not zip")
            with self.assertRaises(mp.ModpackError):
                mp.parse_modpack(notzip)


class TestMrpackInstall(unittest.TestCase):
    def _install(self, td, pack, downloader=None, **kwargs):
        store = InstanceStore(Path(td) / "instances.json")
        calls = []

        def fake_loader(info, game_dir, java, progress, source):
            calls.append((info.loader, info.minecraft_version))
            return True, "mock loader ok"

        result = mp.install_modpack(
            pack, Path(td) / "base", instance_store=store,
            downloader=downloader or FakeDownloader(),
            loader_installer=fake_loader, **kwargs)
        return result, store, calls

    def test_install_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "pack.mrpack"
            make_mrpack(pack, client_overrides={"options.txt": "fov:90"})
            downloader = FakeDownloader()
            result, store, calls = self._install(td, pack, downloader)
            game_dir = result.game_dir
            self.assertTrue((game_dir / "mods/example.jar").is_file())
            self.assertTrue((game_dir / "resourcepacks/pack.zip").is_file())
            # env client=unsupported 的服务端文件不下载
            self.assertFalse((game_dir / "mods/server-only.jar").exists())
            self.assertEqual(len(downloader.calls), 2)
            # overrides + client-overrides 解压
            self.assertEqual(
                (game_dir / "config/example.toml").read_text(encoding="utf-8"), "a=1")
            self.assertEqual(
                (game_dir / "options.txt").read_text(encoding="utf-8"), "fov:90")
            self.assertEqual(result.downloaded, 2)
            self.assertEqual(result.extracted, 2)
            self.assertTrue(result.loader_installed)
            self.assertEqual(calls, [("fabric", "1.21.4")])
            instance = store.get("测试整合包")
            self.assertIsNotNone(instance)
            self.assertEqual(instance.game_version, "1.21.4")
            self.assertEqual(instance.loader, "fabric")
            self.assertTrue((game_dir / "modpack.json").is_file())

    def test_fallback_download_url(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "pack.mrpack"
            data = b"fallback-data"
            make_mrpack(pack, files_extra=[{
                "path": "mods/fallback.jar", "hashes": _hashes(data),
                "env": {"client": "required", "server": "required"},
                "downloads": ["https://bad.invalid/a.jar",
                              "https://good.invalid/a.jar"],
                "fileSize": len(data)}])

            def flaky(url, dest, sha1=None, sha512=None, size=None):
                if "bad.invalid" in url:
                    raise RuntimeError("boom")
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
                Path(dest).write_bytes(
                    data if "good" in url else
                    b"fake-mod-jar" if "example" in url else b"rp")
                return Path(dest)

            result, _store, _calls = self._install(td, pack, flaky)
            self.assertEqual(
                (result.game_dir / "mods/fallback.jar").read_bytes(), data)

    def test_no_loader_records_dependency(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "pack.mrpack"
            make_mrpack(pack)
            store = InstanceStore(Path(td) / "instances.json")
            result = mp.install_modpack(
                pack, Path(td) / "base", instance_store=store,
                install_loader=False, downloader=FakeDownloader())
            self.assertFalse(result.loader_installed)
            self.assertIn("未自动安装", result.loader_note)

    def test_path_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "evil.mrpack"
            make_mrpack(pack, overrides={"../evil.txt": "x"})
            with self.assertRaises(mp.ModpackError):
                self._install(td, pack)
            self.assertFalse((Path(td) / "evil.txt").exists())
        with self.assertRaises(mp.ModpackError):
            mp.safe_join(Path("/tmp/base"), "../etc/passwd")
        with self.assertRaises(mp.ModpackError):
            mp.safe_join(Path("/tmp/base"), "/etc/passwd")
        with self.assertRaises(mp.ModpackError):
            mp.safe_join(Path("/tmp/base"), "C:\\windows\\evil")


def make_curseforge(path: Path, with_direct=False) -> None:
    manifest = {
        "minecraft": {"version": "1.20.1",
                      "modLoaders": [{"id": "forge-47.2.0",
                                      "primary": True}]},
        "manifestType": "minecraftModpack", "manifestVersion": 1,
        "name": "CF 整合包", "version": "2.0", "author": "someone",
        "files": [
            {"projectID": 238222, "fileID": 4642991, "required": True},
            {"projectID": 999, "fileID": 111, "required": False,
             **({"downloadUrl": "https://cdn.example.invalid/direct.jar",
                 "fileName": "direct.jar"} if with_direct else {})},
        ],
        "overrides": "overrides",
    }
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("overrides/config/cf.toml", "b=2")


class TestCurseForge(unittest.TestCase):
    def test_parse(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "cf.zip"
            make_curseforge(pack)
            info = mp.parse_modpack(pack)
            self.assertEqual(info.format, "curseforge")
            self.assertEqual(info.minecraft_version, "1.20.1")
            self.assertEqual((info.loader, info.loader_version),
                             ("forge", "47.2.0"))
            self.assertEqual(info.files[0].project_id, 238222)
            self.assertEqual(info.files[0].file_id, 4642991)
            self.assertEqual(info.files[0].downloads, [])

    def test_install_without_api_key_pending_list(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "cf.zip"
            make_curseforge(pack)
            store = InstanceStore(Path(td) / "instances.json")
            result = mp.install_modpack(
                pack, Path(td) / "base", instance_store=store,
                install_loader=False, downloader=FakeDownloader())
            self.assertEqual(len(result.pending), 2)
            self.assertIsNotNone(result.pending_path)
            payload = json.loads(result.pending_path.read_text(encoding="utf-8"))
            self.assertEqual(len(payload["files"]), 2)
            self.assertIn("API key", payload["note"])
            self.assertEqual(
                (result.game_dir / "config/cf.toml").read_text(encoding="utf-8"), "b=2")
            self.assertIn("未能自动下载", result.summary())

    def test_install_with_direct_link(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "cf.zip"
            make_curseforge(pack, with_direct=True)
            store = InstanceStore(Path(td) / "instances.json")
            downloader = FakeDownloader(
                {"https://cdn.example.invalid/direct.jar": b"direct"})
            result = mp.install_modpack(
                pack, Path(td) / "base", instance_store=store,
                install_loader=False, downloader=downloader)
            self.assertEqual(result.downloaded, 1)
            self.assertEqual(len(result.pending), 1)
            self.assertTrue(
                (result.game_dir / "mods/direct.jar").is_file())


class TestMinecraftZip(unittest.TestCase):
    def test_plain_structure(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "plain.zip"
            with zipfile.ZipFile(pack, "w") as zf:
                zf.writestr("mods/a.jar", b"a")
                zf.writestr("config/b.toml", "c=3")
                zf.writestr("options.txt", "fov:80")
            info = mp.parse_modpack(pack)
            self.assertEqual(info.format, "minecraft-zip")
            store = InstanceStore(Path(td) / "instances.json")
            result = mp.install_modpack(
                pack, Path(td) / "base", instance_store=store,
                install_loader=False)
            self.assertEqual(result.extracted, 3)
            self.assertTrue((result.game_dir / "mods/a.jar").is_file())

    def test_wrapped_directory(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "wrapped.zip"
            with zipfile.ZipFile(pack, "w") as zf:
                zf.writestr("MyPack/mods/a.jar", b"a")
                zf.writestr("MyPack/versions/1.21.4/1.21.4.json", "{}")
            info = mp.parse_modpack(pack)
            self.assertEqual(info.format, "minecraft-zip")
            self.assertEqual(info.minecraft_version, "1.21.4")
            store = InstanceStore(Path(td) / "instances.json")
            result = mp.install_modpack(
                pack, Path(td) / "base", instance_store=store,
                install_loader=False)
            self.assertTrue((result.game_dir / "mods/a.jar").is_file())
            self.assertFalse((result.game_dir / "MyPack").exists())

    def test_unknown_zip_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "unknown.zip"
            with zipfile.ZipFile(pack, "w") as zf:
                zf.writestr("hello.txt", "hi")
            with self.assertRaises(mp.ModpackError):
                mp.parse_modpack(pack)


if __name__ == "__main__":
    unittest.main()

"""模组加载器与 Java 下载的单元测试（mock 网络，不下载大文件）。"""
import io
import json
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from mc_launcher import java_download, modloaders
from mc_launcher.installer import collect_library_items
from mc_launcher.java_download import (archive_ext, download_java,
                                       find_downloaded_java,
                                       java_download_url, safe_extract)
from mc_launcher.modloaders import (fabric_version_id, forge_installer_url,
                                    install_fabric, list_fabric_loaders,
                                    maven_path, merge_version_json,
                                    neoforge_installer_url,
                                    parse_forge_promos,
                                    parse_maven_metadata,
                                    run_forge_installer)

PARENT_JSON = {
    "id": "1.21.1",
    "type": "release",
    "mainClass": "net.minecraft.client.main.Main",
    "javaVersion": {"majorVersion": 21},
    "assetIndex": {"id": "17", "url": "https://example.invalid/17.json",
                   "sha1": "x", "size": 1},
    "downloads": {"client": {"url": "https://example.invalid/client.jar",
                             "sha1": "y", "size": 2}},
    "libraries": [
        {"name": "org.lwjgl:lwjgl:3.3.3",
         "downloads": {"artifact": {
             "path": "org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3.jar",
             "url": "https://example.invalid/lwjgl.jar"}}},
        {"name": "com.google.code.gson:gson:2.10.1",
         "downloads": {"artifact": {
             "path": "com/google/code/gson/gson/2.10.1/gson-2.10.1.jar",
             "url": "https://example.invalid/gson.jar"}}},
    ],
    "arguments": {
        "jvm": ["-Djava.library.path=${natives_directory}",
                "-cp", "${classpath}"],
        "game": ["--username", "${auth_player_name}"],
    },
}

FABRIC_PROFILE = {
    "id": "fabric-loader-0.16.9-1.21.1",
    "inheritsFrom": "1.21.1",
    "type": "release",
    "mainClass": "net.fabricmc.loader.impl.launch.knot.KnotClient",
    "arguments": {"game": [], "jvm": ["-DFabricMcEmu= net.minecraft.client.main.Main "]},
    "libraries": [
        {"name": "net.fabricmc:fabric-loader:0.16.9",
         "url": "https://maven.fabricmc.net/"},
        # 与原版同名，应去重保留 child 这一条
        {"name": "com.google.code.gson:gson:2.10.1",
         "url": "https://maven.fabricmc.net/"},
    ],
}


def make_vanilla(game_dir: Path, version: str = "1.21.1") -> None:
    vdir = game_dir / "versions" / version
    (vdir / "natives").mkdir(parents=True)
    (vdir / f"{version}.jar").write_bytes(b"vanilla-client-jar")
    (vdir / "natives" / "liblwjgl.so").write_bytes(b"native-lib")


class MergeVersionJsonTest(unittest.TestCase):
    def test_merge_rules(self):
        merged = merge_version_json(PARENT_JSON, FABRIC_PROFILE)
        self.assertEqual(merged["id"], "fabric-loader-0.16.9-1.21.1")
        self.assertEqual(merged["mainClass"],
                         "net.fabricmc.loader.impl.launch.knot.KnotClient")
        self.assertNotIn("inheritsFrom", merged)
        # child 缺失的字段继承 parent
        self.assertEqual(merged["assetIndex"], PARENT_JSON["assetIndex"])
        self.assertEqual(merged["downloads"], PARENT_JSON["downloads"])
        self.assertEqual(merged["javaVersion"], {"majorVersion": 21})
        # libraries：child 在前、按 name 去重保留 child
        names = [lib["name"] for lib in merged["libraries"]]
        self.assertEqual(names, ["net.fabricmc:fabric-loader:0.16.9",
                                 "com.google.code.gson:gson:2.10.1",
                                 "org.lwjgl:lwjgl:3.3.3"])
        gson = merged["libraries"][1]
        self.assertEqual(gson["url"], "https://maven.fabricmc.net/")
        # arguments：parent 在前、child 在后拼接
        self.assertEqual(merged["arguments"]["jvm"],
                         PARENT_JSON["arguments"]["jvm"] +
                         FABRIC_PROFILE["arguments"]["jvm"])
        self.assertEqual(merged["arguments"]["game"],
                         PARENT_JSON["arguments"]["game"])

    def test_merge_does_not_mutate_inputs(self):
        parent = json.loads(json.dumps(PARENT_JSON))
        child = json.loads(json.dumps(FABRIC_PROFILE))
        merge_version_json(parent, child)
        self.assertEqual(parent, PARENT_JSON)
        self.assertEqual(child, FABRIC_PROFILE)


class MavenPathTest(unittest.TestCase):
    def test_plain_and_classifier(self):
        self.assertEqual(
            maven_path("net.fabricmc:fabric-loader:0.16.9"),
            "net/fabricmc/fabric-loader/0.16.9/fabric-loader-0.16.9.jar")
        self.assertEqual(
            maven_path("org.lwjgl:lwjgl:3.3.3:natives-linux"),
            "org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3-natives-linux.jar")

    def test_invalid(self):
        for bad in ("", "a:b", "a:b:c:d:e", "a::c"):
            with self.assertRaises(ValueError):
                maven_path(bad)

    def test_fabric_version_id(self):
        self.assertEqual(fabric_version_id("1.21.1", "0.16.9"),
                         "fabric-loader-0.16.9-1.21.1")


class FabricApiTest(unittest.TestCase):
    def test_list_loaders_flat(self):
        payload = [{"version": "0.16.9", "stable": True},
                   {"version": "0.17.0-beta", "stable": False}]
        with mock.patch.object(modloaders, "fetch_json",
                               return_value=payload) as fetch:
            loaders = list_fabric_loaders()
        fetch.assert_called_once_with(
            "https://meta.fabricmc.net/v2/versions/loader")
        self.assertEqual(loaders[0], {"version": "0.16.9", "stable": True})

    def test_list_loaders_for_game_normalizes(self):
        payload = [{"loader": {"version": "0.16.9", "stable": True,
                               "maven": "net.fabricmc:fabric-loader:0.16.9"},
                    "intermediary": {"version": "1.21.1", "stable": True}}]
        with mock.patch.object(modloaders, "fetch_json",
                               return_value=payload) as fetch:
            loaders = list_fabric_loaders("1.21.1")
        fetch.assert_called_once_with(
            "https://meta.fabricmc.net/v2/versions/loader/1.21.1")
        self.assertEqual(loaders[0]["version"], "0.16.9")
        self.assertTrue(loaders[0]["stable"])


class InstallFabricTest(unittest.TestCase):
    def test_injected_profile_no_libraries(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            make_vanilla(game_dir)
            profile = {**FABRIC_PROFILE, "libraries": []}
            result = install_fabric(game_dir, "1.21.1", "0.16.9",
                                    profile=profile,
                                    parent_json=PARENT_JSON)
            self.assertEqual(result.version_id,
                             "fabric-loader-0.16.9-1.21.1")
            json_path = (game_dir / "versions" / result.version_id /
                         f"{result.version_id}.json")
            written = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(written, result.version_json)
            self.assertEqual(written["mainClass"],
                             FABRIC_PROFILE["mainClass"])
            self.assertEqual(written["assetIndex"],
                             PARENT_JSON["assetIndex"])
            # client jar 复制、natives 复制
            jar = json_path.with_suffix(".jar")
            self.assertEqual(jar.read_bytes(), b"vanilla-client-jar")
            self.assertEqual(
                (result.natives_dir / "liblwjgl.so").read_bytes(),
                b"native-lib")

    def test_injected_profile_downloads_libraries(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            make_vanilla(game_dir)
            calls = []

            def fake_download(url, dest, **kwargs):
                calls.append((url, Path(dest)))
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
                Path(dest).write_bytes(b"jar")
                return Path(dest)

            with mock.patch.object(modloaders, "download_file",
                                   side_effect=fake_download):
                result = install_fabric(game_dir, "1.21.1", "0.16.9",
                                        profile=FABRIC_PROFILE,
                                        parent_json=PARENT_JSON)
            self.assertEqual(result.downloaded, 2)
            expected_dest = (game_dir / "libraries" / "net" / "fabricmc" /
                             "fabric-loader" / "0.16.9" /
                             "fabric-loader-0.16.9.jar")
            self.assertIn(
                ("https://maven.fabricmc.net/net/fabricmc/fabric-loader/"
                 "0.16.9/fabric-loader-0.16.9.jar", expected_dest), calls)
            # 合并 JSON 里 fabric lib 带 downloads.artifact，能进 classpath
            libs, _ = collect_library_items(result.version_json, game_dir)
            dests = [str(item.dest) for item in libs]
            self.assertIn(str(expected_dest), dests)

    def test_loader_none_picks_latest_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            make_vanilla(game_dir)
            loaders = [{"version": "0.17.0-beta", "stable": False},
                       {"version": "0.16.9", "stable": True}]
            profile = {**FABRIC_PROFILE, "libraries": []}
            with mock.patch.object(modloaders, "list_fabric_loaders",
                                   return_value=loaders), \
                    mock.patch.object(modloaders, "get_fabric_profile",
                                      return_value=profile) as get_profile:
                result = install_fabric(game_dir, "1.21.1",
                                        parent_json=PARENT_JSON)
            get_profile.assert_called_once_with("1.21.1", "0.16.9")
            self.assertEqual(result.version_id,
                             "fabric-loader-0.16.9-1.21.1")


class ForgeTest(unittest.TestCase):
    def test_installer_url(self):
        self.assertEqual(
            forge_installer_url("1.20.1", "47.2.0"),
            "https://maven.minecraftforge.net/net/minecraftforge/forge/"
            "1.20.1-47.2.0/forge-1.20.1-47.2.0-installer.jar")

    def test_parse_promos(self):
        data = {"homepage": "x", "promos": {
            "1.20.1-latest": "47.3.0",
            "1.20.1-recommended": "47.2.0",
            "1.19.2-recommended": "43.2.0",
        }}
        self.assertEqual(parse_forge_promos(data, "1.20.1"), [
            {"version": "47.2.0", "kind": "recommended"},
            {"version": "47.3.0", "kind": "latest"},
        ])
        # 同版本只保留 recommended；无记录返回空
        same = {"promos": {"1.21.1-latest": "52.0.0",
                           "1.21.1-recommended": "52.0.0"}}
        self.assertEqual(parse_forge_promos(same, "1.21.1"),
                         [{"version": "52.0.0", "kind": "recommended"}])
        self.assertEqual(parse_forge_promos(data, "1.16.5"), [])

    def test_run_installer_without_java(self):
        with tempfile.TemporaryDirectory() as tmp:
            jar = Path(tmp) / "forge-installer.jar"
            jar.write_bytes(b"jar")
            for bad_java in ("", None, "/nonexistent/path/java"):
                with self.assertRaises(RuntimeError) as ctx:
                    run_forge_installer(jar, Path(tmp), bad_java)
                self.assertIn("Java", str(ctx.exception))


class NeoForgeTest(unittest.TestCase):
    XML = """<?xml version="1.0" encoding="UTF-8"?>
<metadata><groupId>net.neoforged</groupId><artifactId>neoforge</artifactId>
<versioning><versions>
<version>20.4.237</version><version>21.0.167</version>
<version>21.1.72</version><version>21.1.73</version>
<version>21.3.1-beta</version>
</versions></versioning></metadata>"""

    def test_parse_and_filter(self):
        self.assertEqual(parse_maven_metadata(self.XML, "1.21.1"),
                         ["21.1.72", "21.1.73"])
        self.assertEqual(parse_maven_metadata(self.XML, "1.21"),
                         ["21.0.167"])
        self.assertEqual(parse_maven_metadata(self.XML, "1.20.4"),
                         ["20.4.237"])
        self.assertEqual(len(parse_maven_metadata(self.XML)), 5)

    def test_installer_url(self):
        self.assertEqual(
            neoforge_installer_url("21.1.73"),
            "https://maven.neoforged.net/releases/net/neoforged/neoforge/"
            "21.1.73/neoforge-21.1.73-installer.jar")


class JavaDownloadUrlTest(unittest.TestCase):
    def test_platforms(self):
        self.assertEqual(
            java_download_url(21, "windows", "x64"),
            "https://api.adoptium.net/v3/binary/latest/21/ga/windows/x64"
            "/jre/hotspot/normal/eclipse")
        self.assertEqual(
            java_download_url(17, "Darwin", "arm64"),
            "https://api.adoptium.net/v3/binary/latest/17/ga/mac/aarch64"
            "/jre/hotspot/normal/eclipse")
        self.assertEqual(
            java_download_url(8, "Linux", "AMD64"),
            "https://api.adoptium.net/v3/binary/latest/8/ga/linux/x64"
            "/jre/hotspot/normal/eclipse")

    def test_archive_ext_and_unsupported(self):
        self.assertEqual(archive_ext("windows"), "zip")
        self.assertEqual(archive_ext("mac"), "tar.gz")
        self.assertEqual(archive_ext("linux"), "tar.gz")
        with self.assertRaises(ValueError):
            java_download_url(11, "linux", "x64")


def make_tar_gz(path: Path, members: dict[str, bytes],
                links: dict[str, str] | None = None) -> None:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tf.addfile(info)


class SafeExtractTest(unittest.TestCase):
    def test_zip_normal_single_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "jdk.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("jdk-21/bin/java.exe", b"exe")
                zf.writestr("jdk-21/release", b"JAVA_VERSION=21")
            root = safe_extract(archive, Path(tmp) / "out")
            self.assertEqual(root.name, "jdk-21")
            self.assertTrue((root / "bin" / "java.exe").is_file())

    def test_tar_gz_normal(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "jre.tar.gz"
            make_tar_gz(archive, {"jdk-21/bin/java": b"#!/bin/sh\n"})
            root = safe_extract(archive, Path(tmp) / "out")
            self.assertEqual(root.name, "jdk-21")
            self.assertTrue((root / "bin" / "java").is_file())

    def test_zip_path_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "evil.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("../evil.txt", b"evil")
            with self.assertRaises(ValueError):
                safe_extract(archive, Path(tmp) / "out")
            self.assertFalse((Path(tmp) / "evil.txt").exists())

    def test_tar_path_traversal_and_link_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "evil.tar.gz"
            make_tar_gz(archive, {"../evil.txt": b"evil"})
            with self.assertRaises(ValueError):
                safe_extract(archive, Path(tmp) / "out")
            self.assertFalse((Path(tmp) / "evil.txt").exists())

            link_archive = Path(tmp) / "link.tar.gz"
            make_tar_gz(link_archive, {"jdk/bin/java": b"x"},
                        links={"jdk/escape": "/etc"})
            with self.assertRaises(ValueError):
                safe_extract(link_archive, Path(tmp) / "out2")

            rel_link = Path(tmp) / "rellink.tar.gz"
            make_tar_gz(rel_link, {"jdk/bin/java": b"x"},
                        links={"jdk/escape": "../../etc"})
            with self.assertRaises(ValueError):
                safe_extract(rel_link, Path(tmp) / "out3")


class DownloadJavaTest(unittest.TestCase):
    def test_download_extract_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtimes = Path(tmp) / "runtimes"
            calls = []

            def fake_download(url, dest, **kwargs):
                calls.append(url)
                dest = Path(dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                make_tar_gz(dest, {"jdk-21.0.5+11-jre/bin/java": b"java-bin",
                                   "jdk-21.0.5+11-jre/release": b"21"})
                return dest

            with mock.patch.object(java_download, "download_file",
                                   side_effect=fake_download):
                java = download_java(21, runtimes, os_name="linux",
                                     arch="x64")
                self.assertEqual(calls, [java_download_url(21, "linux",
                                                           "x64")])
                self.assertTrue(java.is_file())
                self.assertEqual(java.parent.name, "bin")
                self.assertEqual(find_downloaded_java(runtimes, 21), java)
                # 幂等：第二次不再下载
                again = download_java(21, runtimes, os_name="linux",
                                      arch="x64")
                self.assertEqual(again, java)
                self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()

try:
    import ci_diag  # noqa: F401  CI 失败 annotation 诊断
except ImportError:
    from tests import ci_diag  # noqa: F401

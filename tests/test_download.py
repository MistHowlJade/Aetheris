"""下载增强测试（v0.8）：镜像重写/断点续传/多线程引擎/文件修复。

用本地 HTTP 服务器（127.0.0.1）模拟 Range 与并发，不下大文件。
"""
import hashlib
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from mc_launcher import download as dl
from mc_launcher.config import LauncherConfig
from mc_launcher.installer import check_version_files, repair_version


class RangeHandler(BaseHTTPRequestHandler):
    files: dict = {}
    ranges_seen: list = []
    support_range = True

    def log_message(self, *args):
        pass

    def do_GET(self):
        data = self.files.get(self.path)
        if data is None:
            self.send_response(404)
            self.end_headers()
            return
        range_header = self.headers.get("Range")
        if range_header and self.support_range:
            self.ranges_seen.append(range_header)
            start = int(range_header.removeprefix("bytes=").rstrip("-"))
            body = data[start:]
            self.send_response(206)
            self.send_header("Content-Range",
                             f"bytes {start}-{len(data) - 1}/{len(data)}")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class LocalServer:
    def __enter__(self):
        RangeHandler.files = {}
        RangeHandler.ranges_seen = []
        RangeHandler.support_range = True
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


class TestRewriteUrl(unittest.TestCase):
    def test_official_unchanged(self):
        url = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
        self.assertEqual(dl.rewrite_url(url, "official"), url)
        self.assertEqual(dl.rewrite_url(url, None)
                         if dl.get_download_source() == "official" else url,
                         url)

    def test_bmclapi_rules(self):
        cases = {
            "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json":
                "https://bmclapi2.bangbang93.com/mc/game/version_manifest_v2.json",
            "https://piston-data.mojang.com/v1/objects/abc/client.jar":
                "https://bmclapi2.bangbang93.com/v1/objects/abc/client.jar",
            "https://resources.download.minecraft.net/ab/abcdef":
                "https://bmclapi2.bangbang93.com/assets/ab/abcdef",
            "https://libraries.minecraft.net/org/lwjgl/lwjgl.jar":
                "https://bmclapi2.bangbang93.com/maven/org/lwjgl/lwjgl.jar",
            "https://meta.fabricmc.net/v2/versions/loader":
                "https://bmclapi2.bangbang93.com/fabric-meta/v2/versions/loader",
            "https://maven.fabricmc.net/net/fabricmc/loader.jar":
                "https://bmclapi2.bangbang93.com/maven/net/fabricmc/loader.jar",
            "https://maven.minecraftforge.net/net/minecraftforge/forge.jar":
                "https://bmclapi2.bangbang93.com/maven/net/minecraftforge/forge.jar",
            "https://files.minecraftforge.net/maven/net/minecraftforge/forge.jar":
                "https://bmclapi2.bangbang93.com/maven/net/minecraftforge/forge.jar",
            "https://maven.neoforged.net/releases/net/neoforged/neoforge.jar":
                "https://bmclapi2.bangbang93.com/maven/net/neoforged/neoforge.jar",
            "https://meta.quiltmc.org/v3/versions/loader":
                "https://bmclapi2.bangbang93.com/quilt-meta/v3/versions/loader",
            "https://maven.quiltmc.org/repository/release/org/quiltmc/loader.jar":
                "https://bmclapi2.bangbang93.com/maven/org/quiltmc/loader.jar",
        }
        for original, expected in cases.items():
            self.assertEqual(dl.rewrite_url(original, "bmclapi"), expected,
                             original)

    def test_uncovered_unchanged(self):
        for url in ("https://api.modrinth.com/v2/search",
                    "https://login.microsoftonline.com/consumers/oauth2",
                    "https://api.adoptium.net/v3/info",
                    "https://files.minecraftforge.net/net/minecraftforge/"
                    "forge/promotions_slim.json"):
            self.assertEqual(dl.rewrite_url(url, "bmclapi"), url)

    def test_global_source_and_config(self):
        try:
            self.assertEqual(dl.set_download_source("bmclapi"), "bmclapi")
            self.assertTrue(dl.rewrite_url(
                "https://libraries.minecraft.net/a.jar").startswith(
                "https://bmclapi2.bangbang93.com/maven/"))
            self.assertEqual(dl.set_download_source("nonsense"), "official")
        finally:
            dl.set_download_source("official")
        cfg = LauncherConfig(download_source="BMCLAPI",
                             download_threads=999).validate()
        self.assertEqual(cfg.download_source, "bmclapi")
        self.assertEqual(cfg.download_threads, 64)
        cfg = LauncherConfig(download_source="x",
                             download_threads=0).validate()
        self.assertEqual((cfg.download_source, cfg.download_threads),
                         ("official", 1))


class TestResume(unittest.TestCase):
    def test_range_resume(self):
        data = b"0123456789" * 100
        with LocalServer() as server, tempfile.TemporaryDirectory() as td:
            RangeHandler.files["/f.bin"] = data
            dest = Path(td) / "f.bin"
            part = Path(td) / "f.bin.part"
            part.write_bytes(data[:400])  # 模拟中断残留
            result = dl.download_file(
                f"{server.base}/f.bin", dest,
                sha1=hashlib.sha1(data).hexdigest(), size=len(data))
            self.assertEqual(result.read_bytes(), data)
            self.assertEqual(RangeHandler.ranges_seen, ["bytes=400-"])
            self.assertFalse(part.exists())

    def test_server_without_range_restarts(self):
        data = b"abcdefghij" * 50
        with LocalServer() as server, tempfile.TemporaryDirectory() as td:
            RangeHandler.files["/f.bin"] = data
            RangeHandler.support_range = False
            dest = Path(td) / "f.bin"
            Path(td, "f.bin.part").write_bytes(b"garbage-part")
            result = dl.download_file(f"{server.base}/f.bin", dest,
                                      size=len(data))
            self.assertEqual(result.read_bytes(), data)

    def test_complete_part_no_request(self):
        data = b"complete-data"
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "f.bin"
            Path(td, "f.bin.part").write_bytes(data)
            result = dl.download_file(
                "https://example.invalid/f.bin", dest,
                sha512=hashlib.sha512(data).hexdigest(), size=len(data))
            self.assertEqual(result.read_bytes(), data)

    def test_hash_mismatch_deletes_part(self):
        with LocalServer() as server, tempfile.TemporaryDirectory() as td:
            RangeHandler.files["/f.bin"] = b"real"
            dest = Path(td) / "f.bin"
            with self.assertRaises(dl.DownloadError):
                dl.download_file(f"{server.base}/f.bin", dest,
                                 sha1="0" * 40, size=4)
            self.assertFalse(dest.exists())
            self.assertFalse(Path(td, "f.bin.part").exists())

    def test_cancel_keeps_part(self):
        with tempfile.TemporaryDirectory() as td:
            cancel = threading.Event()
            cancel.set()
            with LocalServer() as server:
                RangeHandler.files["/f.bin"] = b"x" * 1000
                dest = Path(td) / "f.bin"
                with self.assertRaises(dl.DownloadCancelled):
                    dl.download_file(f"{server.base}/f.bin", dest,
                                     cancel_event=cancel)
                self.assertTrue(Path(td, "f.bin.part").exists())


class TestEngine(unittest.TestCase):
    def test_concurrent_download_and_progress(self):
        with LocalServer() as server, tempfile.TemporaryDirectory() as td:
            snapshots = []
            engine = dl.DownloadEngine(
                workers=4, on_progress=snapshots.append)
            for i in range(8):
                data = f"file-{i}-".encode() * 20
                RangeHandler.files[f"/f{i}.bin"] = data
                engine.add(f"{server.base}/f{i}.bin",
                           Path(td) / f"f{i}.bin",
                           sha1=hashlib.sha1(data).hexdigest(),
                           size=len(data))
            result = engine.run()
            self.assertTrue(result.ok)
            self.assertEqual(result.downloaded, 8)
            snap = engine.snapshot()
            self.assertEqual(snap.done_tasks, 8)
            self.assertEqual(snap.percent, 100.0)
            self.assertTrue(snapshots)
            self.assertIn("8/8", snap.describe())

    def test_failure_isolated_and_skip(self):
        with LocalServer() as server, tempfile.TemporaryDirectory() as td:
            RangeHandler.files["/ok.bin"] = b"ok"
            existing = Path(td) / "exist.bin"
            existing.write_bytes(b"here")
            engine = dl.DownloadEngine(workers=2)
            engine.add(f"{server.base}/ok.bin", Path(td) / "ok.bin", size=2)
            engine.add(f"{server.base}/missing.bin",
                       Path(td) / "missing.bin")
            engine.add("https://example.invalid/exist.bin", existing,
                       sha1=hashlib.sha1(b"here").hexdigest(), size=4)
            result = engine.run()
            self.assertEqual(result.downloaded, 1)
            self.assertEqual(result.skipped, 1)
            self.assertEqual(len(result.failed), 1)
            self.assertFalse(result.ok)

    def test_cancel_before_run(self):
        with tempfile.TemporaryDirectory() as td:
            engine = dl.DownloadEngine(workers=2)
            engine.add("https://example.invalid/a.bin", Path(td) / "a.bin")
            engine.cancel()
            result = engine.run()
            self.assertEqual(len(result.cancelled), 1)

    def test_pause_resume_interface(self):
        engine = dl.DownloadEngine()
        engine.pause()
        self.assertTrue(engine.paused)
        self.assertTrue(engine.snapshot().paused)
        engine.resume()
        self.assertFalse(engine.paused)


def _version_json(base: str, client: bytes, lib: bytes,
                  asset: bytes) -> tuple[dict, dict]:
    asset_hash = hashlib.sha1(asset).hexdigest()
    index = {"objects": {"test/sound.ogg": {"hash": asset_hash,
                                            "size": len(asset)}}}
    index_bytes = json.dumps(index).encode()
    version = {
        "id": "1.21.4",
        "downloads": {"client": {
            "url": f"{base}/client.jar",
            "sha1": hashlib.sha1(client).hexdigest(), "size": len(client)}},
        "libraries": [{"name": "org.example:lib:1.0", "downloads": {
            "artifact": {"path": "org/example/lib/1.0/lib-1.0.jar",
                         "url": f"{base}/lib.jar",
                         "sha1": hashlib.sha1(lib).hexdigest(),
                         "size": len(lib)}}}],
        "assetIndex": {"id": "17", "url": f"{base}/17.json",
                       "sha1": hashlib.sha1(index_bytes).hexdigest(),
                       "size": len(index_bytes)},
    }
    return version, {"index_bytes": index_bytes, "asset_hash": asset_hash}


class TestRepair(unittest.TestCase):
    def _setup_game(self, td, base, version, index_bytes, asset_hash,
                    client, lib, asset):
        game = Path(td) / "game"
        vdir = game / "versions" / "1.21.4"
        vdir.mkdir(parents=True)
        (vdir / "1.21.4.json").write_text(json.dumps(version))
        (vdir / "1.21.4.jar").write_bytes(client)
        lib_path = game / "libraries/org/example/lib/1.0/lib-1.0.jar"
        lib_path.parent.mkdir(parents=True)
        lib_path.write_bytes(lib)
        index_path = game / "assets/indexes/17.json"
        index_path.parent.mkdir(parents=True)
        index_path.write_bytes(index_bytes)
        obj = game / "assets/objects" / asset_hash[:2] / asset_hash
        obj.parent.mkdir(parents=True)
        obj.write_bytes(asset)
        return game

    def test_check_healthy_and_problems(self):
        client, lib, asset = b"client", b"library", b"asset-data"
        version, extra = _version_json("http://127.0.0.1", client, lib,
                                       asset)
        with tempfile.TemporaryDirectory() as td:
            game = self._setup_game(td, "", version, extra["index_bytes"],
                                    extra["asset_hash"], client, lib, asset)
            report = check_version_files("1.21.4", version, game)
            self.assertTrue(report.healthy)
            self.assertEqual(len(report.ok), 4)
            # 删 client、改坏 library
            (game / "versions/1.21.4/1.21.4.jar").unlink()
            (game / "libraries/org/example/lib/1.0/lib-1.0.jar"
             ).write_bytes(b"corrupt!")
            report = check_version_files("1.21.4", version, game)
            self.assertFalse(report.healthy)
            self.assertEqual(len(report.missing), 1)
            self.assertEqual(len(report.corrupt), 1)
            payload = report.to_dict()
            self.assertEqual(payload["missing"], 1)

    def test_repair_dry_run_and_real(self):
        client, lib, asset = b"client-jar", b"library-jar", b"asset-data"
        with LocalServer() as server, tempfile.TemporaryDirectory() as td:
            version, extra = _version_json(server.base, client, lib, asset)
            # assets object URL 固定指向官方域名，测试里改 version 让
            # asset index 缺失场景走 dry-run；真实修复只测 client+lib
            RangeHandler.files["/client.jar"] = client
            RangeHandler.files["/lib.jar"] = lib
            RangeHandler.files["/17.json"] = extra["index_bytes"]
            game = self._setup_game(td, server.base, version,
                                    extra["index_bytes"],
                                    extra["asset_hash"], client, lib, asset)
            (game / "versions/1.21.4/1.21.4.jar").unlink()
            (game / "libraries/org/example/lib/1.0/lib-1.0.jar"
             ).write_bytes(b"bad")
            dry = repair_version("1.21.4", game, dry_run=True)
            self.assertEqual(len(dry.needs_repair), 2)
            self.assertEqual(dry.repaired, 0)
            self.assertFalse(
                (game / "versions/1.21.4/1.21.4.jar").exists())
            fixed = repair_version("1.21.4", game, workers=2)
            self.assertEqual(fixed.repaired, 2)
            self.assertEqual(
                (game / "versions/1.21.4/1.21.4.jar").read_bytes(), client)
            again = repair_version("1.21.4", game, dry_run=True)
            self.assertTrue(again.healthy)

    def test_missing_asset_index_unchecked(self):
        client, lib, asset = b"c", b"l", b"a"
        version, extra = _version_json("http://127.0.0.1", client, lib,
                                       asset)
        with tempfile.TemporaryDirectory() as td:
            game = self._setup_game(td, "", version, extra["index_bytes"],
                                    extra["asset_hash"], client, lib, asset)
            (game / "assets/indexes/17.json").unlink()
            report = check_version_files("1.21.4", version, game)
            self.assertTrue(report.assets_unchecked)
            self.assertFalse(report.healthy)
            self.assertIn("未", report.summary())


if __name__ == "__main__":
    unittest.main()

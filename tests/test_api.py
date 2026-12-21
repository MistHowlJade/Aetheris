"""本地 API 层测试（v0.25）：临时 HOME/游戏目录起真实服务测
鉴权、config 往返、静态服务、任务事件（SSE）、启动前检查错误。
不联网：版本清单/Modrinth/登录网络流程不在此测。
"""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from mc_launcher import api
from mc_launcher.java_detect import JavaInfo

TOKEN = "test-token-123"


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.game_dir = root / "game"
        self.dist = root / "dist"
        (self.dist / "assets").mkdir(parents=True)
        (self.dist / "index.html").write_text(
            "<html><body>aetheris-spa</body></html>", encoding="utf-8")
        (self.dist / "assets" / "app.js").write_text(
            "console.log(1)", encoding="utf-8")
        self.game_dir.mkdir(parents=True)
        # 全平台隔离：HOME/XDG（Linux/macOS）+ APPDATA/USERPROFILE
        # （Windows 的 Path.home 与默认目录走这两个变量，只设 HOME
        # 会让配置/账户写进 runner 真实目录并跨测试污染）。
        self._env = {k: os.environ.get(k)
                     for k in ("HOME", "XDG_CONFIG_HOME",
                               "APPDATA", "USERPROFILE")}
        os.environ["HOME"] = str(self.home)
        os.environ["USERPROFILE"] = str(self.home)
        os.environ["XDG_CONFIG_HOME"] = str(self.home / ".config")
        os.environ["APPDATA"] = str(self.home / "AppData" / "Roaming")
        self.addCleanup(self._restore_env)
        self.server = api.make_server(port=0, token=TOKEN,
                                      static_dir=self.dist)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.05),
                                       daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)
        # config 指向临时游戏目录
        status, _ = self.request("PUT", "/api/config",
                                 {"game_dir": str(self.game_dir)})
        self.assertEqual(status, 200)

    def _restore_env(self):
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()

    def request(self, method, path, body=None, token=TOKEN, raw=False):
        from urllib.parse import quote
        url = (f"http://127.0.0.1:{self.port}"
               + quote(path, safe="/?=&%"))
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        if token:
            req.add_header(api.TOKEN_HEADER, token)
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                payload = resp.read()
                return resp.status, payload if raw else json.loads(payload)
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            return exc.code, payload if raw else json.loads(payload)


class TestAuthAndConfig(ApiTestCase):
    def test_no_token_401(self):
        status, data = self.request("GET", "/api/health", token=None)
        self.assertEqual(status, 401)
        self.assertEqual(data["error"]["code"], "unauthorized")
        self.assertIn("令牌", data["error"]["message"])

    def test_wrong_token_401_and_static_also_requires_token(self):
        status, _ = self.request("GET", "/api/health", token="wrong")
        self.assertEqual(status, 401)
        status, _ = self.request("GET", "/", token=None)
        self.assertEqual(status, 401)

    def test_query_token_only_for_sse_static_and_screenshot(self):
        # 普通 API 不接受 ?token=（仍须请求头）
        status, _ = self.request(
            "GET", f"/api/health?token={TOKEN}", token=None)
        self.assertEqual(status, 401)
        # 静态文件允许 ?token=（webview/浏览器直接导航无法带头）
        status, body = self.request(
            "GET", f"/?token={TOKEN}", token=None, raw=True)
        self.assertEqual(status, 200)
        self.assertIn(b"aetheris-spa", body)
        status, body = self.request(
            "GET", f"/assets/app.js?token={TOKEN}", token=None, raw=True)
        self.assertEqual(status, 200)
        # 错 token 的 query 仍 401；无 token 静态仍 401
        status, _ = self.request(
            "GET", "/?token=wrong", token=None)
        self.assertEqual(status, 401)
        status, _ = self.request("GET", "/assets/app.js", token=None)
        self.assertEqual(status, 401)

    def test_static_query_token_sets_cookie_for_assets(self):
        # index 以 ?token= 打开 -> 下发 HttpOnly cookie，子资源凭 cookie 放行
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", f"/?token={TOKEN}")
        resp = conn.getresponse()
        resp.read()
        self.assertEqual(resp.status, 200)
        cookie = resp.getheader("Set-Cookie") or ""
        conn.close()
        self.assertIn(f"{api.TOKEN_COOKIE}={TOKEN}", cookie)
        self.assertIn("HttpOnly", cookie)
        # 子资源带 cookie -> 200；API 带 cookie（无请求头）仍 401
        for path, expected in (("/assets/app.js", 200),
                               ("/api/health", 401),
                               ("/api/screenshots", 401)):
            conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                              timeout=10)
            conn.request("GET", path,
                         headers={"Cookie": f"{api.TOKEN_COOKIE}={TOKEN}"})
            resp = conn.getresponse()
            resp.read()
            conn.close()
            self.assertEqual(resp.status, expected, path)
        # 错 cookie 静态仍 401
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", "/assets/app.js",
                     headers={"Cookie": f"{api.TOKEN_COOKIE}=wrong"})
        resp = conn.getresponse()
        resp.read()
        conn.close()
        self.assertEqual(resp.status, 401)

    def test_health_ok(self):
        status, data = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        from mc_launcher import __version__
        self.assertEqual(data["version"], __version__)

    def test_status_and_history_recent(self):
        # v0.26 状态栏/最近游玩：真实状态，不造假数据
        state_dir = Path(self.tmp.name) / "state"
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "history.json").write_text(json.dumps([
            {"version": "1.21.4", "instance": "生存", "account": "a",
             "started_at": "2026-12-20T21:30:00+08:00",
             "finished_at": "2026-12-20T22:30:00+08:00",
             "exit_code": 0, "duration_seconds": 3600},
        ]), encoding="utf-8")
        with mock.patch.dict(os.environ,
                             {"SPRUCE_STATE_DIR": str(state_dir)}):
            status, data = self.request("GET", "/api/status")
            self.assertEqual(status, 200)
            from mc_launcher import __version__
            self.assertEqual(data["version"], __version__)
            self.assertIn("found", data["java"])
            self.assertFalse(data["game_running"])
            self.assertEqual(data["running_tasks"], 0)

            status, data = self.request(
                "GET", "/api/history/recent?limit=5")
            self.assertEqual(status, 200)
            self.assertEqual(len(data["records"]), 1)
            self.assertEqual(data["records"][0]["instance"], "生存")
            self.assertEqual(data["stats"]["total_launches"], 1)

            # 已装版本带 last_played（无记录为空串，不编造）
            vdir = self.game_dir / "versions" / "1.21.4"
            vdir.mkdir(parents=True)
            (vdir / "1.21.4.json").write_text(json.dumps(
                {"id": "1.21.4", "type": "release"}), encoding="utf-8")
            (vdir / "1.21.4.jar").write_bytes(b"PK")
            status, data = self.request("GET", "/api/versions/installed")
            self.assertEqual(status, 200)
            self.assertEqual(data["versions"][0]["last_played"],
                             "2026-12-20T21:30:00+08:00")

    def test_config_roundtrip(self):
        status, data = self.request(
            "PUT", "/api/config",
            {"memory_mb": 4096, "selected_version": "1.21.4",
             "unknown_field": "ignored"})
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["memory_mb"], 4096)
        status, data = self.request("GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["game_dir"], str(self.game_dir))
        self.assertEqual(data["config"]["selected_version"], "1.21.4")
        config_file = (self.home / ".config" / "mc-launcher"
                       / "config.json")
        self.assertTrue(config_file.is_file())
        saved = json.loads(config_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["memory_mb"], 4096)
        self.assertNotIn("unknown_field", saved)


class TestConfigPathOverride(unittest.TestCase):
    def test_xdg_config_home_wins_on_all_platforms(self):
        # 显式 XDG_CONFIG_HOME 全平台优先，Win/Mac 测试隔离才成立
        from mc_launcher import config
        for system in ("Windows", "Darwin", "Linux"):
            with mock.patch.object(config.platform, "system",
                                   return_value=system), \
                    mock.patch.dict(
                        os.environ,
                        {"XDG_CONFIG_HOME": "/tmp/xdg-test"}):
                self.assertEqual(
                    config.default_config_path(),
                    Path("/tmp/xdg-test/mc-launcher/config.json"),
                    system)


class TestStatic(ApiTestCase):
    def test_index_and_spa_fallback(self):
        status, body = self.request("GET", "/", raw=True)
        self.assertEqual(status, 200)
        self.assertIn(b"aetheris-spa", body)
        status, body = self.request("GET", "/instances/detail", raw=True)
        self.assertEqual(status, 200)
        self.assertIn(b"aetheris-spa", body)

    def test_asset_and_missing_asset(self):
        status, body = self.request("GET", "/assets/app.js", raw=True)
        self.assertEqual(status, 200)
        self.assertIn(b"console.log", body)
        status, data = self.request("GET", "/assets/missing.js")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"]["code"], "not_found")

    def test_index_via_symlinked_dist_dir(self):
        # macOS 临时目录 /var->/private/var、Windows 8.3 短名：
        # static_dir 经符号链接时根路径不能被误判为路径穿越
        link = Path(self.tmp.name) / "dist-link"
        try:
            link.symlink_to(self.dist, target_is_directory=True)
        except OSError:
            self.skipTest("当前环境不允许创建符号链接")
        server = api.make_server(port=0, token=TOKEN, static_dir=link)
        port = server.server_address[1]
        thread = threading.Thread(
            target=lambda: server.serve_forever(poll_interval=0.05),
            daemon=True)
        thread.start()
        try:
            for path in ("/", "/instances/detail"):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}")
                req.add_header(api.TOKEN_HEADER, TOKEN)
                with urllib.request.urlopen(req, timeout=10) as resp:
                    self.assertEqual(resp.status, 200, path)
                    self.assertIn(b"aetheris-spa", resp.read())
        finally:
            server.shutdown()
            server.server_close()

    def test_path_traversal_blocked(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=10)
        conn.request("GET", "/%2e%2e/%2e%2e/etc/passwd",
                     headers={api.TOKEN_HEADER: TOKEN})
        resp = conn.getresponse()
        body = resp.read()
        conn.close()
        self.assertIn(resp.status, (403, 404))
        self.assertNotIn(b"root:", body)


class TestTaskEvents(ApiTestCase):
    def test_task_progress_done_via_sse_replay(self):
        status, _ = self.request(
            "POST", "/api/instances",
            {"name": "测试实例", "game_version": "1.21.4"})
        self.assertEqual(status, 201)
        out = Path(self.tmp.name) / "pack.mrpack"
        status, data = self.request(
            "POST", "/api/instances/测试实例/export",
            {"out_path": str(out)})
        self.assertEqual(status, 202)
        task_id = data["task_id"]
        # 等任务结束
        for _ in range(100):
            status, data = self.request("GET", f"/api/tasks/{task_id}")
            if data["task"]["status"] != "running":
                break
            threading.Event().wait(0.05)
        self.assertEqual(data["task"]["status"], "done")
        self.assertTrue(out.is_file())
        # 连 SSE（?token=），回放里应有该任务的 progress 与 done
        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=10)
        conn.request("GET", f"/api/events?token={TOKEN}")
        resp = conn.getresponse()
        self.assertEqual(resp.status, 200)
        self.assertIn("text/event-stream",
                      resp.getheader("Content-Type"))
        events = []
        current = None
        try:
            while True:
                line = resp.readline().decode("utf-8").strip()
                if line.startswith("event:"):
                    current = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    payload = json.loads(line.split(":", 1)[1])
                    events.append((current, payload))
                    if current == "done" \
                            and payload.get("task_id") == task_id:
                        break
        finally:
            conn.close()
        kinds = [e for e, p in events if p.get("task_id") == task_id]
        self.assertIn("progress", kinds)
        self.assertIn("done", kinds)

    def test_cancel_unknown_task_404(self):
        status, data = self.request("POST", "/api/downloads/cancel",
                                    {"task_id": "nope"})
        self.assertEqual(status, 404)
        self.assertEqual(data["error"]["code"], "task_not_found")


class TestLaunchChecks(ApiTestCase):
    def _fake_installed_version(self):
        vdir = self.game_dir / "versions" / "1.21.4"
        vdir.mkdir(parents=True)
        (vdir / "1.21.4.json").write_text(json.dumps({
            "id": "1.21.4", "type": "release",
            "javaVersion": {"majorVersion": 21},
            "mainClass": "net.minecraft.client.main.Main",
            "libraries": [], "arguments": {}}), encoding="utf-8")
        (vdir / "1.21.4.jar").write_bytes(b"fake")

    def test_version_not_selected(self):
        status, data = self.request("POST", "/api/launch", {})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "version_not_selected")

    def test_version_not_installed(self):
        status, data = self.request("POST", "/api/launch",
                                    {"version": "1.21.4"})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"]["code"], "version_not_installed")
        self.assertIn("尚未安装", data["error"]["message"])

    def test_not_logged_in_then_java_then_login_required(self):
        self._fake_installed_version()
        # 即使本机只有旧 Java，未登录也应先报 not_logged_in
        # （检查顺序 版本->账户->Java，不依赖 runner 的 Java 环境）
        old_java = JavaInfo(path="/usr/bin/java", version="1.8.0",
                            major=8)
        with mock.patch.object(api, "find_java", return_value=old_java):
            status, data = self.request("POST", "/api/launch",
                                        {"version": "1.21.4"})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"]["code"], "not_logged_in")

        from mc_launcher.accounts import Account, AccountStore
        AccountStore().add(Account(kind="microsoft",
                                   display_name="Steve", uuid="abc123"))
        with mock.patch.object(api, "find_java", return_value=None):
            status, data = self.request("POST", "/api/launch",
                                        {"version": "1.21.4"})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"]["code"], "java_not_found")

        old_java = JavaInfo(path="/usr/bin/java", version="1.8.0",
                            major=8)
        with mock.patch.object(api, "find_java", return_value=old_java):
            status, data = self.request("POST", "/api/launch",
                                        {"version": "1.21.4"})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"]["code"], "java_version_too_old")

        new_java = JavaInfo(path="/usr/bin/java", version="21.0.3",
                            major=21)
        with mock.patch.object(api, "find_java", return_value=new_java):
            status, data = self.request("POST", "/api/launch",
                                        {"version": "1.21.4"})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"]["code"], "login_required")

    def test_installed_versions_list(self):
        self._fake_installed_version()
        status, data = self.request("GET", "/api/versions/installed")
        self.assertEqual(status, 200)
        self.assertEqual([v["id"] for v in data["versions"]], ["1.21.4"])
        self.assertTrue(data["versions"][0]["installed"])


class TestContentServersOptionsAccounts(ApiTestCase):
    def test_content_toggle_delete(self):
        mods = self.game_dir / "mods"
        mods.mkdir()
        (mods / "a.jar").write_bytes(b"x")
        status, data = self.request("GET", "/api/content/mods")
        self.assertEqual(status, 200)
        self.assertEqual(data["items"][0]["name"], "a.jar")
        self.assertTrue(data["items"][0]["enabled"])
        status, data = self.request("POST", "/api/content/mods/toggle",
                                    {"name": "a.jar"})
        self.assertEqual(status, 200)
        self.assertFalse(data["enabled"])
        self.assertTrue((mods / "a.jar.disabled").is_file())
        status, _ = self.request("DELETE", "/api/content/mods/a.jar")
        self.assertEqual(status, 200)
        self.assertFalse((mods / "a.jar.disabled").exists())

    def test_disabled_datapack_toggle_and_delete(self):
        # 已禁用数据包展示名不带 .disabled，启停/删除须按实际文件操作
        packs = self.game_dir / "saves" / "世界A" / "datapacks"
        packs.mkdir(parents=True)
        (self.game_dir / "saves" / "世界A" / "level.dat").write_bytes(b"x")
        import zipfile
        with zipfile.ZipFile(packs / "pack.zip.disabled", "w") as z:
            z.writestr("pack.mcmeta", '{"pack":{"pack_format":48}}')
        status, data = self.request(
            "GET", "/api/content/datapacks?world=世界A")
        self.assertEqual(status, 200)
        self.assertEqual(data["items"][0]["name"], "pack.zip")
        self.assertFalse(data["items"][0]["enabled"])
        status, data = self.request(
            "POST", "/api/content/datapacks/set-enabled",
            {"name": "pack.zip", "enabled": True, "world": "世界A"})
        self.assertEqual(status, 200)
        self.assertTrue(data["enabled"])
        self.assertTrue((packs / "pack.zip").is_file())
        status, _ = self.request(
            "POST", "/api/content/datapacks/toggle",
            {"name": "pack.zip", "world": "世界A"})
        self.assertEqual(status, 200)
        self.assertTrue((packs / "pack.zip.disabled").is_file())
        status, _ = self.request(
            "DELETE", "/api/content/datapacks/pack.zip?world=世界A")
        self.assertEqual(status, 200)
        self.assertFalse((packs / "pack.zip.disabled").exists())

    def test_servers_and_options(self):
        status, _ = self.request(
            "POST", "/api/servers",
            {"name": "示例", "address": "mc.example.com"})
        self.assertEqual(status, 201)
        status, data = self.request("GET", "/api/servers")
        self.assertEqual(data["servers"][0]["address"], "mc.example.com")
        status, _ = self.request("DELETE", "/api/servers/示例")
        self.assertEqual(status, 200)

        status, data = self.request(
            "PUT", "/api/options", {"values": {"fov": 90, "lang": "zh_cn"}})
        self.assertEqual(status, 200)
        status, data = self.request("GET", "/api/options")
        self.assertEqual(data["values"]["lang"], "zh_cn")

    def test_accounts_public_view_has_no_secrets(self):
        from mc_launcher.accounts import Account, AccountStore
        AccountStore().add(Account(kind="authlib", display_name="Alex",
                                   uuid="def456", username="a@b.c",
                                   server_url="https://example.com/api"))
        status, data = self.request("GET", "/api/accounts")
        self.assertEqual(status, 200)
        account = data["accounts"][0]
        self.assertEqual(account["name"], "Alex")
        self.assertEqual(account["kind"], "authlib")
        self.assertEqual(account["uuid"], "def456")
        for forbidden in ("token", "password", "username", "server_url"):
            self.assertNotIn(forbidden, account)

    def test_screenshot_file_service(self):
        shots = self.game_dir / "screenshots"
        shots.mkdir()
        png = bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
            "1f15c4890000000a49444154789c6360000000020001e221bc330000"
            "000049454e44ae426082")
        (shots / "shot.png").write_bytes(png)
        status, data = self.request("GET", "/api/screenshots")
        self.assertEqual(status, 200)
        self.assertEqual(data["screenshots"][0]["name"], "shot.png")
        status, body = self.request(
            "GET", "/api/screenshots/shot.png/file", raw=True)
        self.assertEqual(status, 200)
        self.assertEqual(body, png)
        # <img> 无法带头：截图文件允许 ?token=
        status, body = self.request(
            "GET", f"/api/screenshots/shot.png/file?token={TOKEN}",
            token=None, raw=True)
        self.assertEqual(status, 200)
        self.assertEqual(body, png)
        # 但截图列表 API 不接受 query token
        status, _ = self.request(
            "GET", f"/api/screenshots?token={TOKEN}", token=None)
        self.assertEqual(status, 401)


class TestServeEntrypoint(unittest.TestCase):
    def test_serve_prints_port_token_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, HOME=tmp, USERPROFILE=tmp,
                       APPDATA=str(Path(tmp) / "AppData" / "Roaming"),
                       XDG_CONFIG_HOME=str(Path(tmp) / ".config"))
            proc = subprocess.Popen(
                [sys.executable, "-m", "mc_launcher", "serve",
                 "--port", "0", "--token", "sidecar-token"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, env=env,
                cwd=str(Path(__file__).resolve().parent.parent))
            try:
                line = proc.stdout.readline()
                info = json.loads(line)
                self.assertGreater(info["port"], 0)
                self.assertEqual(info["token"], "sidecar-token")
                req = urllib.request.Request(
                    f"http://127.0.0.1:{info['port']}/api/health")
                req.add_header(api.TOKEN_HEADER, "sidecar-token")
                with urllib.request.urlopen(req, timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
            finally:
                proc.terminate()
                proc.wait(timeout=10)
                proc.stdin.close()
                proc.stdout.close()
                proc.stderr.close()

    def _spawn_serve(self, tmp, extra_args=()):
        env = dict(os.environ, HOME=tmp, USERPROFILE=tmp,
                   APPDATA=str(Path(tmp) / "AppData" / "Roaming"),
                   XDG_CONFIG_HOME=str(Path(tmp) / ".config"))
        proc = subprocess.Popen(
            [sys.executable, "-m", "mc_launcher", "serve",
             "--port", "0", "--token", "sidecar-token", *extra_args],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env=env,
            cwd=str(Path(__file__).resolve().parent.parent))
        info = json.loads(proc.stdout.readline())
        return proc, info

    def test_serve_exits_on_stdin_eof(self):
        # Tauri 关壳关 stdin -> sidecar 自行退出，防孤儿
        with tempfile.TemporaryDirectory() as tmp:
            proc, _info = self._spawn_serve(tmp)
            proc.stdin.close()
            self.assertEqual(proc.wait(timeout=10), 0)
            proc.stdout.close()
            proc.stderr.close()

    def test_serve_no_stdin_watch_stays_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc, info = self._spawn_serve(tmp, ["--no-stdin-watch"])
            try:
                proc.stdin.close()
                req = urllib.request.Request(
                    f"http://127.0.0.1:{info['port']}/api/health")
                req.add_header(api.TOKEN_HEADER, "sidecar-token")
                with urllib.request.urlopen(req, timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                self.assertIsNone(proc.poll())
            finally:
                proc.terminate()
                proc.wait(timeout=10)
                proc.stdout.close()
                proc.stderr.close()

    def test_default_static_dir_precedence(self):
        with mock.patch.dict(os.environ,
                             {"AETHERIS_FRONTEND_DIST": "/tmp/custom-dist"}):
            self.assertEqual(api.default_static_dir(),
                             Path("/tmp/custom-dist"))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AETHERIS_FRONTEND_DIST", None)
            with mock.patch.object(sys, "_MEIPASS", "/tmp/meipass",
                                   create=True):
                self.assertEqual(
                    api.default_static_dir(),
                    Path("/tmp/meipass/frontend/dist"))
            repo_dist = (Path(__file__).resolve().parent.parent
                         / "frontend" / "dist")
            self.assertEqual(api.default_static_dir(), repo_dist)


if __name__ == "__main__":
    unittest.main()

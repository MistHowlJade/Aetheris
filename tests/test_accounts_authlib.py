"""v0.10：多账户 / 皮肤披风 / authlib-injector 外置登录（mock）。"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mc_launcher import authlib
from mc_launcher.accounts import (Account, AccountStore, SkinClient,
                                  build_multipart, parse_profile_skins)
from mc_launcher.auth import AuthError

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PROFILE = {
    "id": "abc123", "name": "Steve",
    "skins": [{"id": "s1", "state": "ACTIVE",
               "url": "https://textures.example/skin.png",
               "variant": "slim"}],
    "capes": [{"id": "c1", "state": "ACTIVE", "alias": "Migrator",
               "url": "https://textures.example/cape.png"},
              {"id": "c2", "state": "INACTIVE", "alias": "Vanilla",
               "url": "https://textures.example/cape2.png"}],
}


class FakeTokenStore:
    persistent = True

    def __init__(self):
        self.data = {}

    def save_refresh_token(self, token, key="refresh_token"):
        self.data[key] = token
        return True

    def load_refresh_token(self, key="refresh_token"):
        return self.data.get(key)

    def clear(self, key="refresh_token"):
        self.data.pop(key, None)


class AccountStoreTest(unittest.TestCase):
    def test_add_switch_remove_and_no_token_on_disk(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "accounts.json"
            tokens = FakeTokenStore()
            store = AccountStore(path, token_store=tokens)
            ms = store.add(Account(kind="microsoft", display_name="Steve",
                                   uuid="u1"))
            ext = store.add(Account(kind="authlib", display_name="Alex",
                                    uuid="u2", username="alex@example.com",
                                    server_url="https://skin.example/api/yggdrasil"))
            self.assertEqual(store.active().id, ext.id)
            store.set_active(ms.id)
            reloaded = AccountStore(path, token_store=tokens)
            self.assertEqual(reloaded.active().display_name, "Steve")
            self.assertEqual(len(reloaded), 2)
            tokens.save_refresh_token("SECRET", key=ext.token_key)
            removed = reloaded.remove("Alex")
            self.assertEqual(removed.id, ext.id)
            self.assertNotIn(ext.token_key, tokens.data)  # token 一并清
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("SECRET", raw)
            self.assertNotIn("token", raw.lower().replace("token_key", ""))

    def test_same_identity_updates_not_duplicates(self):
        with tempfile.TemporaryDirectory() as td:
            store = AccountStore(Path(td) / "a.json",
                                 token_store=FakeTokenStore())
            store.add(Account(kind="microsoft", display_name="Old", uuid="u1"))
            store.add(Account(kind="microsoft", display_name="New", uuid="u1"))
            self.assertEqual(len(store), 1)
            self.assertEqual(store.active().display_name, "New")

    def test_from_dict_strips_secrets(self):
        account = Account.from_dict({"kind": "microsoft", "display_name": "S",
                                     "uuid": "u", "access_token": "SECRET",
                                     "password": "hunter2"})
        self.assertNotIn("SECRET", json.dumps(account.to_dict()))
        self.assertNotIn("hunter2", json.dumps(account.to_dict()))


class SkinClientTest(unittest.TestCase):
    def _client(self, responses):
        calls = []

        def http(method, url, headers, body):
            calls.append((method, url, headers, body))
            return responses.pop(0)
        return SkinClient("tok123", http=http,
                          http_bytes=lambda u, h: (200, PNG)), calls

    def test_parse_profile(self):
        info = parse_profile_skins(PROFILE)
        self.assertEqual(info["active_skin"]["variant"], "slim")
        self.assertEqual(info["active_cape"]["alias"], "Migrator")

    def test_no_token_clear_error(self):
        with self.assertRaises(AuthError) as ctx:
            SkinClient("").get_profile()
        self.assertIn("正版", str(ctx.exception))

    def test_get_profile_and_preview(self):
        client, calls = self._client([(200, PROFILE)])
        info = client.get_profile()
        self.assertEqual(calls[0][2]["Authorization"], "Bearer tok123")
        self.assertEqual(client.download_preview(info["active_skin"]["url"]),
                         PNG)

    def test_upload_skin_file_multipart(self):
        with tempfile.TemporaryDirectory() as td:
            skin = Path(td) / "skin.png"
            skin.write_bytes(PNG)
            client, calls = self._client([(200, PROFILE)])
            client.upload_skin_file(skin, "slim")
            method, url, headers, body = calls[0]
            self.assertEqual((method, url.split("/")[-1]), ("POST", "skins"))
            self.assertIn("multipart/form-data", headers["Content-Type"])
            self.assertIn(b'name="variant"', body)
            self.assertIn(b"slim", body)
            self.assertIn(PNG, body)
            with self.assertRaises(ValueError):
                client.upload_skin_file(skin, "wide")

    def test_set_skin_url_cape_hide_reset(self):
        client, calls = self._client([(200, PROFILE)] * 4)
        client.set_skin_url("https://example.com/s.png", "classic")
        self.assertEqual(json.loads(calls[0][3]),
                         {"variant": "classic",
                          "url": "https://example.com/s.png"})
        client.set_cape("c2")
        self.assertEqual(calls[1][0], "PUT")
        self.assertEqual(json.loads(calls[1][3]), {"capeId": "c2"})
        client.hide_cape()
        self.assertEqual(calls[2][0], "DELETE")
        client.reset_skin()
        self.assertTrue(calls[3][1].endswith("/skins/active"))

    def test_401_message(self):
        client, _ = self._client([(401, {"error": "unauthorized"})])
        with self.assertRaises(AuthError) as ctx:
            client.get_profile()
        self.assertIn("重新登录", str(ctx.exception))

    def test_build_multipart(self):
        body, ctype = build_multipart({"variant": "classic"}, "file",
                                      "s.png", PNG, boundary="B")
        self.assertIn("boundary=B", ctype)
        self.assertTrue(body.endswith(b"--B--\r\n"))


class AuthlibTest(unittest.TestCase):
    SERVER = "https://skin.example/api/yggdrasil"

    def test_normalize_requires_https(self):
        self.assertEqual(authlib.normalize_server_url(self.SERVER + "/"),
                         self.SERVER)
        with self.assertRaises(ValueError):
            authlib.normalize_server_url("http://skin.example/api")
        self.assertEqual(
            authlib.normalize_server_url("http://localhost:8080/api"),
            "http://localhost:8080/api")
        with self.assertRaises(ValueError):
            authlib.normalize_server_url("")

    def test_metadata_parse(self):
        meta = authlib.parse_metadata(self.SERVER, {
            "meta": {"serverName": "示例皮肤站",
                     "implementationName": "Yggdrasil API",
                     "implementationVersion": "1.0"},
            "skinDomains": ["skin.example"]})
        self.assertIn("示例皮肤站", meta.summary())
        with self.assertRaises(AuthError):
            authlib.parse_metadata(self.SERVER, {"hello": "world"})

    def _client(self, responses):
        calls = []

        def http(method, url, headers, body):
            calls.append((method, url, json.loads(body) if body else None))
            return responses.pop(0)
        return authlib.YggdrasilClient(self.SERVER, http=http), calls

    def test_authenticate_and_role_selection(self):
        client, calls = self._client([(200, {
            "accessToken": "at", "clientToken": "ct",
            "availableProfiles": [{"id": "u1", "name": "Alex"},
                                  {"id": "u2", "name": "Steve"}]})])
        session = client.authenticate("alex@example.com", "pw")
        self.assertTrue(calls[0][1].endswith("/authserver/authenticate"))
        self.assertEqual(calls[0][2]["username"], "alex@example.com")
        with self.assertRaises(AuthError):  # 多角色必须选
            session.to_auth_profile()
        profile = session.to_auth_profile(role="Steve")
        self.assertEqual((profile.name, profile.uuid, profile.user_type),
                         ("Steve", "u2", "mojang"))
        self.assertEqual(profile.access_token, "at")

    def test_refresh_validate_invalidate(self):
        client, calls = self._client([
            (200, {"accessToken": "at2", "clientToken": "ct",
                   "selectedProfile": {"id": "u1", "name": "Alex"}}),
            (204, {}), (403, {"error": "Forbidden"}), (204, {})])
        session = client.refresh("at", "ct",
                                 selected_profile={"id": "u1", "name": "Alex"})
        self.assertEqual(session.access_token, "at2")
        self.assertEqual(session.to_auth_profile().name, "Alex")
        self.assertTrue(client.validate("at2", "ct"))
        self.assertFalse(client.validate("bad", "ct"))
        self.assertTrue(client.invalidate("at2", "ct"))

    def test_authenticate_failure_no_password_leak(self):
        client, _ = self._client([(403, {"errorMessage": "Invalid credentials"})])
        with self.assertRaises(AuthError) as ctx:
            client.authenticate("a@b.c", "super-secret-pw")
        self.assertNotIn("super-secret-pw", str(ctx.exception))

    def test_latest_artifact_and_javaagent(self):
        artifact = authlib.parse_latest_artifact({
            "version": "1.2.8", "build_number": 56,
            "download_url": "https://authlib-injector.yushi.moe/artifact/56/authlib-injector-1.2.8.jar",
            "checksums": {"sha256": "ab" * 32}})
        self.assertEqual(artifact["version"], "1.2.8")
        self.assertEqual(
            authlib.javaagent_arg("/tmp/a.jar", self.SERVER),
            f"-javaagent:/tmp/a.jar={self.SERVER}")

    def test_download_jar_sha256_verify(self):
        payload = b"fake-jar"
        artifact = {"version": "9.9.9", "download_url": "https://x/a.jar",
                    "sha256": hashlib.sha256(payload).hexdigest()}
        with tempfile.TemporaryDirectory() as td:
            def fake_download(url, dest, progress=None):
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
                Path(dest).write_bytes(payload)
                return Path(dest)
            with mock.patch.object(authlib, "download_file",
                                   side_effect=fake_download):
                jar = authlib.download_authlib_injector(
                    Path(td), artifact=artifact)
            self.assertTrue(jar.is_file())
            # 校验失败删除
            bad = dict(artifact, version="9.9.8", sha256="00" * 32)
            with mock.patch.object(authlib, "download_file",
                                   side_effect=fake_download):
                with self.assertRaises(AuthError):
                    authlib.download_authlib_injector(Path(td), artifact=bad)
            self.assertFalse((Path(td) / "authlib-injector"
                              / "authlib-injector-9.9.8.jar").exists())


if __name__ == "__main__":
    unittest.main()

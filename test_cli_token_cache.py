# coding=utf-8
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

try:
    from http.server import BaseHTTPRequestHandler, HTTPServer
except ImportError:  # pragma: no cover - Python 2 compatibility
    from BaseHTTPServer import BaseHTTPRequestHandler, HTTPServer

import byteplussdkcore
from byteplussdkcore.auth.providers.cli_config_provider import (
    CLIConfigCredentialProvider,
    PersistentCLIConfigCredentialProvider,
    refresh_cli_credentials,
)
from byteplussdkcore.auth.providers.token_cache_store import (
    login_token_cache_path,
    remove_token_cache_file,
    save_token_cache_file,
    sso_token_cache_path,
)

_SESSION = "trn:iam::2100000000:user/python"
_BIG_INT = "12345678901234567890123"


class _TokenHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        self.server.calls += 1
        payload = self.server.on_request(self.server.calls)
        data = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        return


def _sts(ak):
    return json.dumps({"access_key_id": ak, "secret_access_key": "SK", "session_token": "ST"})


def _default_response(n):
    return {"access_token": _sts("AK{}".format(n)), "expires_in": 900, "token_type": "Bearer"}


class _BeforeRenameHook(object):
    """Runs action once, at the first os.fsync call.

    The write-back fsyncs its temp file after reloading the cache under the
    lock and before the rename, so this places a concurrent login / logout
    (which never wait for the lock) inside that window deterministically.
    The same race is reachable without hooks (see the multi-process test).
    """

    def __init__(self, test, action):
        self.action = action
        self.fired = False
        self._fsync = os.fsync
        os.fsync = self._hook
        test.addCleanup(setattr, os, "fsync", self._fsync)

    def _hook(self, fd):
        if not self.fired:
            self.fired = True
            self.action()
        return self._fsync(fd)


_MULTI_PROCESS_WORKER = """
import json, sys
from byteplussdkcore.auth.providers.cli_config_provider import refresh_cli_credentials
r = refresh_cli_credentials(config_path=sys.argv[1])
print(json.dumps({"ak": r.credentials.ak, "persisted": r.persisted,
                  "error": None if r.persist_error is None else str(r.persist_error)}))
"""


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


class _Env(object):
    """Temporary bp CLI config dir with a console-login profile and an expired cache."""

    def __init__(self, test):
        self.dir = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.dir, True)
        self.server = HTTPServer(("127.0.0.1", 0), _TokenHandler)
        self.server.calls = 0
        self.server.on_request = _default_response
        thread = threading.Thread(target=self.server.serve_forever)
        thread.daemon = True
        thread.start()
        test.addCleanup(self.server.server_close)
        test.addCleanup(self.server.shutdown)

        self.config_path = os.path.join(self.dir, "config.json")
        with open(self.config_path, "w") as f:
            json.dump({"current": "p", "profiles": {
                "p": {"mode": "console-login", "login-session": _SESSION}}}, f)
        self.cache_dir = os.path.join(self.dir, "login", "cache")
        os.makedirs(self.cache_dir)
        self.cache_path = login_token_cache_path(self.cache_dir, _SESSION)
        self.lock_path = self.cache_path + ".lock"
        self.write_expired_cache()

    def write_expired_cache(self):
        self.original = (
            '{\n  "login_session": "%s",\n'
            '  "access_token": {"access_key_id": "AK0", "secret_access_key": "SK", "session_token": "ST"},\n'
            '  "refresh_token": "RT0",\n  "id_token": "IDT",\n  "scope": "s",\n'
            '  "client_id": "c",\n  "endpoint_url": "http://127.0.0.1:%d",\n'
            '  "issued_at": "%s",\n  "expires_in": 900,\n  "token_type": "Bearer",\n'
            '  "x_unknown": {"n": %s}\n}'
        ) % (_SESSION, self.server.server_port,
             time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3600)), _BIG_INT)
        with open(self.cache_path, "w") as f:
            f.write(self.original)

    def read_cache_text(self):
        with open(self.cache_path, "r") as f:
            return f.read()

    def read_cache(self):
        return json.loads(self.read_cache_text())

    @property
    def calls(self):
        return self.server.calls


class TokenCacheHelperExportTest(unittest.TestCase):
    def test_helpers_importable_from_cli_config_provider(self):
        from byteplussdkcore.auth.providers import cli_config_provider, token_cache_store
        for name in ("login_token_cache_path", "sso_token_cache_path",
                     "save_token_cache_file", "remove_token_cache_file"):
            self.assertIs(getattr(token_cache_store, name), getattr(cli_config_provider, name))


class TokenCacheProtocolTest(unittest.TestCase):
    def setUp(self):
        self._old_no_proxy = os.environ.get("NO_PROXY")
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"
        self._old_login_dir = os.environ.pop("BYTEPLUS_LOGIN_CACHE_DIRECTORY", None)

    def tearDown(self):
        if self._old_no_proxy is None:
            os.environ.pop("NO_PROXY", None)
        else:
            os.environ["NO_PROXY"] = self._old_no_proxy
        if self._old_login_dir is not None:
            os.environ["BYTEPLUS_LOGIN_CACHE_DIRECTORY"] = self._old_login_dir

    def test_default_provider_refreshes_in_memory_only(self):
        env = _Env(self)
        for i in range(2):
            cred = CLIConfigCredentialProvider(config_path=env.config_path).get_credentials()
            self.assertEqual("AK{}".format(i + 1), cred.ak)
        self.assertEqual(2, env.calls)
        self.assertEqual(env.original, env.read_cache_text())
        self.assertEqual([os.path.basename(env.cache_path)], os.listdir(env.cache_dir))

    def test_refresh_persists_and_is_reused(self):
        env = _Env(self)
        result = refresh_cli_credentials(config_path=env.config_path)
        self.assertEqual("AK1", result.credentials.ak)
        self.assertTrue(result.refreshed)
        self.assertTrue(result.persisted)
        self.assertIsNone(result.persist_error)

        disk = env.read_cache()
        self.assertEqual({"access_key_id": "AK1", "secret_access_key": "SK", "session_token": "ST"},
                         disk["access_token"])
        self.assertEqual("IDT", disk["id_token"])
        self.assertEqual("RT0", disk["refresh_token"])
        self.assertEqual(900, disk["expires_in"])
        self.assertIn('"n": ' + _BIG_INT, env.read_cache_text())
        self.assertFalse(os.path.exists(env.lock_path))
        if os.name != "nt":
            self.assertEqual(0o600, stat.S_IMODE(os.stat(env.cache_path).st_mode))
        self.assertEqual([os.path.basename(env.cache_path)], os.listdir(env.cache_dir))

        # Later processes (explicit and default) reuse the written token.
        again = refresh_cli_credentials(config_path=env.config_path)
        self.assertFalse(again.refreshed)
        self.assertEqual("AK1", again.credentials.ak)
        self.assertEqual("AK1", CLIConfigCredentialProvider(config_path=env.config_path).get_credentials().ak)
        self.assertEqual(1, env.calls)

    def test_unknown_fields_keep_original_json_text(self):
        env = _Env(self)
        unknown = [
            ("x_decimal", "1.10000000000000000001"),
            ("x_huge", "1e400"),
            ("x_bigint", "123456789012345678901234567890"),
            ("x_nested", '{"a": null, "b": [1.50, -0.0, {"c": null}]}'),
            ("x_null", "null"),
        ]
        text = env.original.rstrip().rstrip("}").rstrip()
        text += "".join(',\n  "{}": {}'.format(k, v) for k, v in unknown) + "\n}"
        with open(env.cache_path, "w") as f:
            f.write(text)

        result = refresh_cli_credentials(config_path=env.config_path)
        self.assertTrue(result.persisted)
        disk = env.read_cache_text()
        for key, value in unknown:
            self.assertIn('"{}": {}'.format(key, value), disk)
        self.assertNotIn("Infinity", disk)
        self.assertEqual(
            {"access_key_id": "AK1", "secret_access_key": "SK", "session_token": "ST"},
            json.loads(disk)["access_token"],
        )

    def test_refresh_updates_returned_optional_fields(self):
        env = _Env(self)

        def on_request(n):
            resp = _default_response(n)
            resp.update({"refresh_token": "RT1", "id_token": "IDT1", "scope": "s1"})
            return resp
        env.server.on_request = on_request
        refresh_cli_credentials(config_path=env.config_path)
        disk = env.read_cache()
        self.assertEqual(("RT1", "IDT1", "s1"), (disk["refresh_token"], disk["id_token"], disk["scope"]))
        self.assertEqual("c", disk["client_id"])

    def test_logout_during_refresh_is_not_resurrected(self):
        env = _Env(self)

        def on_request(n):
            remove_token_cache_file(env.cache_path)
            return _default_response(n)
        env.server.on_request = on_request
        provider = PersistentCLIConfigCredentialProvider(config_path=env.config_path)
        self.assertEqual("AK1", provider.get_credentials().ak)
        self.assertIsNone(provider.last_persist_error())
        self.assertFalse(os.path.exists(env.cache_path))
        self.assertFalse(os.path.exists(env.lock_path))

        # Next renewal must not reuse the in-memory refresh_token.
        provider._delegate._expiration = time.time() - 1
        with self.assertRaises(RuntimeError) as ctx:
            provider.get_credentials()
        self.assertIn("bp login", str(ctx.exception))
        self.assertEqual(1, env.calls)

    def test_cache_updated_by_other_process_is_not_overwritten(self):
        env = _Env(self)
        other = {}

        def on_request(n):
            cache = env.read_cache()
            cache["access_token"] = json.loads(_sts("OTHER"))
            cache["issued_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            other["text"] = json.dumps(cache)
            with open(env.cache_path, "w") as f:
                f.write(other["text"])
            return _default_response(n)
        env.server.on_request = on_request
        result = refresh_cli_credentials(config_path=env.config_path)
        self.assertEqual("AK1", result.credentials.ak)
        self.assertFalse(result.persisted)
        self.assertIsNone(result.persist_error)
        self.assertEqual(other["text"], env.read_cache_text())

    def test_fresh_lock_skips_write_and_is_kept(self):
        env = _Env(self)
        with open(env.lock_path, "w") as f:
            f.write('{"token":"someone-else"}')
        result = refresh_cli_credentials(config_path=env.config_path)
        self.assertTrue(result.refreshed)
        self.assertFalse(result.persisted)
        self.assertIsNone(result.persist_error)
        self.assertEqual(env.original, env.read_cache_text())
        with open(env.lock_path, "r") as f:
            self.assertEqual('{"token":"someone-else"}', f.read())

    def test_stale_lock_is_removed_and_write_proceeds(self):
        env = _Env(self)
        with open(env.lock_path, "w") as f:
            f.write('{"token":"crashed"}')
        old = time.time() - 30
        os.utime(env.lock_path, (old, old))
        result = refresh_cli_credentials(config_path=env.config_path)
        self.assertTrue(result.persisted)
        self.assertFalse(os.path.exists(env.lock_path))
        self.assertEqual("AK1", env.read_cache()["access_token"]["access_key_id"])

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                     "requires POSIX permissions as non-root")
    def test_unwritable_directory_reports_persist_error(self):
        env = _Env(self)
        os.chmod(env.cache_dir, 0o500)
        self.addCleanup(os.chmod, env.cache_dir, 0o700)
        provider = PersistentCLIConfigCredentialProvider(config_path=env.config_path)
        self.assertEqual("AK1", provider.get_credentials().ak)
        self.assertIsNotNone(provider.last_persist_error())
        self.assertIn("could not be saved", str(provider.last_persist_error()))
        self.assertEqual(env.original, env.read_cache_text())

    def test_refresh_never_writes_config_json(self):
        env = _Env(self)
        before = _read_bytes(env.config_path)
        self.assertTrue(refresh_cli_credentials(config_path=env.config_path).persisted)
        CLIConfigCredentialProvider(config_path=env.config_path).get_credentials()
        self.assertEqual(before, _read_bytes(env.config_path))
        self.assertEqual(["config.json", "login"], sorted(os.listdir(env.dir)))

    def test_logout_after_reload_is_not_resurrected(self):
        env = _Env(self)
        _BeforeRenameHook(self, lambda: remove_token_cache_file(env.cache_path))
        result = refresh_cli_credentials(config_path=env.config_path)
        self.assertEqual("AK1", result.credentials.ak)
        self.assertFalse(result.persisted)
        self.assertIsNone(result.persist_error)
        self.assertFalse(os.path.exists(env.cache_path))
        self.assertEqual([], os.listdir(env.cache_dir))  # no temp / lock left

    def test_login_after_reload_is_not_overwritten(self):
        env = _Env(self)
        relogin = {"login_session": _SESSION, "refresh_token": "RT_RELOGIN", "x": 1}
        _BeforeRenameHook(self, lambda: save_token_cache_file(env.cache_path, relogin))
        result = refresh_cli_credentials(config_path=env.config_path)
        self.assertEqual("AK1", result.credentials.ak)
        self.assertFalse(result.persisted)
        self.assertIsNone(result.persist_error)
        self.assertEqual(relogin, env.read_cache())
        self.assertEqual([os.path.basename(env.cache_path)], os.listdir(env.cache_dir))

    def test_lock_taken_over_after_reload_skips_write(self):
        env = _Env(self)

        def take_over():
            os.remove(env.lock_path)
            with open(env.lock_path, "w") as f:
                f.write('{"token":"other"}')
        _BeforeRenameHook(self, take_over)
        result = refresh_cli_credentials(config_path=env.config_path)
        self.assertFalse(result.persisted)
        self.assertIsNone(result.persist_error)
        self.assertEqual(env.original, env.read_cache_text())
        with open(env.lock_path) as f:
            self.assertEqual('{"token":"other"}', f.read())  # not ours, kept

    def test_multi_process_refresh_keeps_cache_consistent(self):
        env = _Env(self)
        config_before = _read_bytes(env.config_path)
        proc_env = dict(os.environ)
        root = os.path.dirname(os.path.abspath(__file__))
        proc_env["PYTHONPATH"] = root + os.pathsep + proc_env.get("PYTHONPATH", "")
        procs = [subprocess.Popen([sys.executable, "-c", _MULTI_PROCESS_WORKER, env.config_path],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=proc_env)
                 for _ in range(6)]
        stop = []
        bad_reads = []

        def reader():
            while not stop:
                try:
                    json.loads(env.read_cache_text())
                except ValueError as e:
                    bad_reads.append(e)
        t = threading.Thread(target=reader)
        t.start()
        try:
            outputs = [p.communicate() for p in procs]
        finally:
            stop.append(True)
            t.join()
        results = []
        for p, (out, err) in zip(procs, outputs):
            self.assertEqual(0, p.returncode, err)
            results.append(json.loads(out.decode("utf-8").strip().splitlines()[-1]))
        for res in results:
            self.assertTrue(res["ak"].startswith("AK"))
            self.assertIsNone(res["error"])
        self.assertGreaterEqual(sum(r["persisted"] for r in results), 1)
        self.assertEqual([], bad_reads)
        text = env.read_cache_text()
        self.assertNotEqual("AK0", json.loads(text)["access_token"]["access_key_id"])
        self.assertIn('"n": ' + _BIG_INT, text)
        self.assertEqual([os.path.basename(env.cache_path)], os.listdir(env.cache_dir))
        self.assertEqual(config_before, _read_bytes(env.config_path))

    def test_login_and_logout_remove_lock(self):
        env = _Env(self)
        with open(env.lock_path, "w") as f:
            f.write('{"token":"busy"}')
        new_dir = os.path.join(env.dir, "new", "cache")
        new_path = os.path.join(new_dir, "x.json")
        save_token_cache_file(new_path, {"access_token": "a"})
        self.assertEqual({"access_token": "a"}, json.loads(open(new_path).read()))
        save_token_cache_file(env.cache_path, '{"access_token": "b"}')
        self.assertFalse(os.path.exists(env.lock_path))
        self.assertEqual({"access_token": "b"}, env.read_cache())
        with self.assertRaises(ValueError):
            save_token_cache_file(env.cache_path, "[1]")

        with open(env.lock_path, "w") as f:
            f.write('{"token":"busy"}')
        remove_token_cache_file(env.cache_path)
        self.assertFalse(os.path.exists(env.lock_path))
        self.assertFalse(os.path.exists(env.cache_path))
        remove_token_cache_file(env.cache_path)


class _FakeSsoApiClient(object):
    token_path = None
    oauth_calls = 0
    portal_tokens = []
    before_oauth_response = None

    def __init__(self, configuration):
        pass

    def _do_http_request(self, url, method="GET", data=None, headers=None, **kwargs):
        cls = _FakeSsoApiClient
        if "cloudidentity-oauth" in url:
            cls.oauth_calls += 1
            if cls.before_oauth_response:
                cls.before_oauth_response()
            return json.dumps({"access_token": "sso-at-{}".format(cls.oauth_calls), "expires_in": 900})
        token = headers.get("x-bd-cloudidentity-bearer-token")
        try:
            with open(cls.token_path) as f:
                cls.portal_tokens.append((token, json.load(f)["access_token"]))
        except IOError:  # logged out meanwhile
            cls.portal_tokens.append((token, None))
        return json.dumps({"Result": {"RoleCredentials": {
            "AccessKeyId": "AK_" + token, "SecretAccessKey": "SK", "SessionToken": "ST",
            "Expiration": int(time.time()) + 900}}})


class SsoTokenCacheProtocolTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        start_url = "https://signin.byteplus.com/sso/start"
        self.config_path = os.path.join(self.dir, "config.json")
        with open(self.config_path, "w") as f:
            json.dump({
                "current": "s",
                "profiles": {"s": {"mode": "sso", "sso-session-name": "sess",
                                   "account-id": "2100000000", "role-name": "Admin"}},
                "sso-session": {"sess": {"start-url": start_url, "region": "ap-southeast-1"}},
            }, f)
        cache_dir = os.path.join(self.dir, "sso", "cache")
        os.makedirs(cache_dir)
        self.token_path = sso_token_cache_path(cache_dir, start_url, "sess")
        with open(self.token_path, "w") as f:
            json.dump({
                "start_url": start_url, "session_name": "sess",
                "client_id": "cid", "client_secret": "csecret",
                "client_secret_expires_at": int(time.time()) + 3600,
                "access_token": "sso-at-0", "refresh_token": "sso-rt",
                "expires_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60)),
                "x_unknown": 1,
            }, f)
        _FakeSsoApiClient.token_path = self.token_path
        _FakeSsoApiClient.oauth_calls = 0
        _FakeSsoApiClient.portal_tokens = []
        _FakeSsoApiClient.before_oauth_response = None
        old_client = byteplussdkcore.ApiClient
        byteplussdkcore.ApiClient = _FakeSsoApiClient
        self.addCleanup(setattr, byteplussdkcore, "ApiClient", old_client)

    def test_default_provider_does_not_write(self):
        with open(self.token_path) as f:
            before = f.read()
        CLIConfigCredentialProvider(config_path=self.config_path).get_credentials()
        CLIConfigCredentialProvider(config_path=self.config_path).get_credentials()
        self.assertEqual(2, _FakeSsoApiClient.oauth_calls)
        with open(self.token_path) as f:
            self.assertEqual(before, f.read())
        self.assertFalse(os.path.exists(self.token_path + ".lock"))

    def test_refresh_persists_before_portal_and_is_reused(self):
        result = refresh_cli_credentials(config_path=self.config_path)
        self.assertTrue(result.refreshed)
        self.assertTrue(result.persisted)
        self.assertEqual("AK_sso-at-1", result.credentials.ak)
        # Portal was called after the OAuth token had been written back.
        self.assertEqual([("sso-at-1", "sso-at-1")], _FakeSsoApiClient.portal_tokens)
        with open(self.token_path) as f:
            disk = json.load(f)
        self.assertEqual("sso-rt", disk["refresh_token"])
        self.assertEqual(1, disk["x_unknown"])
        self.assertFalse(os.path.exists(self.token_path + ".lock"))

        cred = CLIConfigCredentialProvider(config_path=self.config_path).get_credentials()
        self.assertEqual("AK_sso-at-1", cred.ak)
        self.assertEqual(1, _FakeSsoApiClient.oauth_calls)
        with open(self.config_path) as f:
            self.assertNotIn("access-key", f.read())


    def test_refresh_never_writes_config_json(self):
        before = _read_bytes(self.config_path)
        self.assertTrue(refresh_cli_credentials(config_path=self.config_path).persisted)
        self.assertEqual(before, _read_bytes(self.config_path))

    def test_fresh_lock_skips_write_and_is_kept(self):
        before = _read_bytes(self.token_path)
        lock = self.token_path + ".lock"
        with open(lock, "w") as f:
            f.write('{"token":"someone-else"}')
        result = refresh_cli_credentials(config_path=self.config_path)
        self.assertEqual("AK_sso-at-1", result.credentials.ak)
        self.assertTrue(result.refreshed)
        self.assertFalse(result.persisted)
        self.assertIsNone(result.persist_error)
        self.assertEqual(before, _read_bytes(self.token_path))
        with open(lock) as f:
            self.assertEqual('{"token":"someone-else"}', f.read())

    def test_stale_lock_is_removed_and_write_proceeds(self):
        lock = self.token_path + ".lock"
        with open(lock, "w") as f:
            f.write('{"token":"crashed"}')
        old = time.time() - 30
        os.utime(lock, (old, old))
        result = refresh_cli_credentials(config_path=self.config_path)
        self.assertTrue(result.persisted)
        self.assertFalse(os.path.exists(lock))
        with open(self.token_path) as f:
            self.assertEqual("sso-at-1", json.load(f)["access_token"])

    def test_cache_updated_by_other_process_is_not_overwritten(self):
        with open(self.token_path) as f:
            newer = json.load(f)
        newer["access_token"] = "sso-at-other"
        newer["refresh_token"] = "sso-rt-other"

        def other_process_writes():
            with open(self.token_path, "w") as f:
                json.dump(newer, f)
        _FakeSsoApiClient.before_oauth_response = staticmethod(other_process_writes)
        result = refresh_cli_credentials(config_path=self.config_path)
        self.assertTrue(result.refreshed)
        self.assertFalse(result.persisted)
        self.assertIsNone(result.persist_error)
        with open(self.token_path) as f:
            self.assertEqual(newer, json.load(f))

    def test_logout_after_reload_is_not_resurrected(self):
        _BeforeRenameHook(self, lambda: remove_token_cache_file(self.token_path))
        result = refresh_cli_credentials(config_path=self.config_path)
        self.assertEqual("AK_sso-at-1", result.credentials.ak)
        self.assertFalse(result.persisted)
        self.assertIsNone(result.persist_error)
        self.assertFalse(os.path.exists(self.token_path))
        self.assertEqual([], os.listdir(os.path.dirname(self.token_path)))


if __name__ == "__main__":
    unittest.main()

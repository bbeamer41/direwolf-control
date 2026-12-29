"""First-login password change, password rules, and reset command."""
import contextlib
import http.client
import io
import json
import os
import re
import stat
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from packetbeam import auth, server
from packetbeam.auth import hash_password, load_env, verify_password, write_env

ROOT = Path(__file__).resolve().parents[1]


def load_helper(env):
    import importlib.util
    spec = importlib.util.spec_from_loader("pb_helper_password", loader=None)
    module = importlib.util.module_from_spec(spec)
    exec(compile((ROOT / "deploy/pb-helper").read_text(), str(ROOT / "deploy/pb-helper"), "exec"), module.__dict__)
    module.ENV = env
    return module


class PasswordFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.default_hash = hash_password("packetbeam")
        cls.existing_hash = hash_password("existing-secret")
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.env = self.dir / "control.env"
        self.conf = self.dir / "direwolf.conf"
        self.conf.write_text("MYCALL LONGTESTCALL-7\n")
        write_env(str(self.env), {
            "BIND": "0.0.0.0", "PORT": "8765", "DIREWOLF_CONF": str(self.conf),
            "PASSWORD_HASH": self.default_hash, "MUST_CHANGE_PASSWORD": "1",
        })
        self.patches = [
            mock.patch.object(server, "ENV_PATH", str(self.env)),
            mock.patch.object(server, "STATE_DIR", self.dir),
            mock.patch.object(server, "settings", {}),
            mock.patch.object(server, "sessions", auth.Sessions()),
            mock.patch.object(server, "limiter", auth.RateLimit()),
            mock.patch.object(server, "password_limiter", auth.RateLimit()),
            mock.patch.object(server.Handler, "log_message", lambda *args: None),
            mock.patch.object(server.system, "read_conf", return_value=(True, self.conf.read_text(), "")),
            mock.patch.object(server.system, "run", side_effect=self.helper),
            mock.patch.object(server.time, "sleep", lambda *_: None),
        ]
        for p in self.patches:
            p.start()
        self.helper_fails = False
        server.reload_settings()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def helper(self, args, **kwargs):
        if args != ["sudo", "-n", server.system.HELPER, "update-hash"]:
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if self.helper_fails:
            return SimpleNamespace(returncode=1, stdout="", stderr="failed")
        module = load_helper(self.env)
        with mock.patch("sys.stdin", io.StringIO(kwargs["input_text"])), \
             mock.patch.object(module.os, "chown"), contextlib.redirect_stdout(io.StringIO()):
            code = module.update_hash()
        return SimpleNamespace(returncode=code, stdout="", stderr="")

    def call(self, path, data=None, session=None, method=None, csrf=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        method = method or ("POST" if data is not None else "GET")
        headers = {}
        body = None
        if method == "POST":
            body = json.dumps(data if data is not None else {})
            headers["Content-Type"] = "application/json"
        if session:
            headers["Cookie"] = session[0]
            if csrf:
                headers["X-CSRF-Token"] = session[1]
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        result = (resp.status, dict(resp.getheaders()), raw)
        conn.close()
        return result

    def login(self, password="packetbeam"):
        status, headers, raw = self.call("/api/login", {"password": password})
        self.assertEqual(status, 200, raw)
        session = (headers["Set-Cookie"].split(";", 1)[0], json.loads(raw)["csrf"])
        return session, json.loads(raw)

    def change(self, session, new="Fresh radio 42", **extra):
        data = {"current": "packetbeam", "new": new, "confirm": new}
        data.update(extra)
        return self.call("/api/change-password", data, session)

    def test_flag_blocks_every_api_route_class(self):
        session, data = self.login()
        self.assertTrue(data["must_change_password"])
        self.assertNotIn("setup_complete", data)
        source = (ROOT / "packetbeam/server.py").read_text()
        routes = set(re.findall(r'path == "(/api/[^"]+)"', source))
        routes.update({"/api/unknown", "/api/logs", "/api/status/", "/static/app.js"})
        for path in sorted(routes):
            for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"):
                if method == "POST" and path in {"/api/change-password", "/api/password", "/api/logout"}:
                    continue
                with self.subTest(path=path, method=method):
                    status, _, raw = self.call(path, {} if method == "POST" else None, session, method=method)
                    self.assertEqual(status, 403)
                    if method != "HEAD":
                        self.assertEqual(json.loads(raw), {"error": "password_change_required"})
        server.system.run.assert_not_called()

    def test_forced_user_can_open_password_page_and_log_out(self):
        session, _ = self.login()
        status, headers, _ = self.call("/", session=session)
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/set-password")
        status, _, raw = self.call("/set-password", session=session)
        self.assertEqual(status, 200)
        self.assertIn(b"Set your password", raw)
        self.assertIn(session[1].encode(), raw)
        for asset in ("/static/app.css", "/static/set-password.js"):
            self.assertEqual(self.call(asset, session=session)[0], 200)
        self.assertEqual(self.call("/api/logout", {}, session)[0], 200)
        self.assertEqual(self.call("/api/status", session=session)[0], 401)
        self.assertEqual(self.call("/", )[0], 200)
        self.assertEqual(self.call("/api/status")[0], 401)

    def test_password_rules(self):
        cases = [
            ("short77", None), ("", None), ("x" * 257, None),
            ("packetbeam", None), ("PaCkEtBeAm", None), (" packetbeam ", None),
            ("DIREWOLFCTL", None), ("longtestcall-7", None), ("LONGTESTCALL", None),
            ("        ", None),
        ]
        for value, _ in cases:
            with self.subTest(value=value[:20]):
                self.assertIsNotNone(auth.password_problem(value, ["direwolfctl", "LONGTESTCALL-7", "LONGTESTCALL"]))
        self.assertIsNone(auth.password_problem("abcdefgh"))
        self.assertIsNone(auth.password_problem("x" * 256))

        session, _ = self.login()
        bad = [
            {"new": "1234567", "confirm": "1234567"},
            {"new": "x" * 257, "confirm": "x" * 257},
            {"new": "PACKETBEAM", "confirm": "PACKETBEAM"},
            {"new": "direwolfctl", "confirm": "direwolfctl"},
            {"new": "longtestcall-7", "confirm": "longtestcall-7"},
            {"new": "abcdefgh", "confirm": "abcdefgi"},
            {"new": "abcdefgh", "confirm": None},
            {"new": 12345678, "confirm": 12345678},
        ]
        for fields in bad:
            with self.subTest(fields=str(fields)[:60]):
                server.password_limiter.clear("127.0.0.1")
                data = {"current": "packetbeam"}
                data.update(fields)
                self.assertEqual(self.call("/api/change-password", data, session)[0], 400)
                self.assertTrue(server.must_change_password())
        self.assertEqual(load_env(str(self.env))["MUST_CHANGE_PASSWORD"], "1")

    def test_success_clears_flag_and_rotates_sessions(self):
        first, _ = self.login()
        second, _ = self.login()
        self.assertEqual(self.call("/api/change-password", {"current": "packetbeam", "new": "abcdefgh", "confirm": "abcdefgh"}, first, csrf=False)[0], 403)
        status, headers, raw = self.change(first, new="abcdefgh")
        self.assertEqual(status, 200, raw)
        data = json.loads(raw)
        new_session = (headers["Set-Cookie"].split(";", 1)[0], data["csrf"])
        self.assertNotEqual(new_session[0], first[0])
        self.assertNotEqual(new_session[1], first[1])
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        for old in (first, second):
            self.assertEqual(self.call("/api/session", session=old)[2], b'{"authenticated": false}')
        self.assertEqual(self.call("/api/help", session=new_session)[0], 200)
        saved = load_env(str(self.env))
        self.assertEqual(saved["MUST_CHANGE_PASSWORD"], "0")
        self.assertTrue(verify_password("abcdefgh", saved["PASSWORD_HASH"]))
        self.assertEqual(stat.S_IMODE(self.env.stat().st_mode), 0o600)
        self.assertFalse(server.must_change_password())
        # The old CSRF token cannot be used with the new session.
        stale = (new_session[0], first[1])
        self.assertEqual(self.call("/api/logout", {}, stale)[0], 403)
        self.assertEqual(self.call("/api/password", {"current": "abcdefgh", "new": "abcdefgh2", "confirm": "abcdefgh2"}, new_session)[0], 200)
        self.assertEqual(self.call("/api/login", {"password": "packetbeam"})[0], 401)

    def test_failed_save_keeps_flag(self):
        session, _ = self.login()
        self.helper_fails = True
        self.assertEqual(self.change(session)[0], 500)
        self.assertTrue(server.must_change_password())
        self.assertEqual(self.call("/api/status", session=session)[0], 403)

    def test_login_and_change_are_rate_limited(self):
        session, _ = self.login()
        for _ in range(auth.MAX_FAILURES):
            self.assertEqual(self.change(session, current="wrong")[0], 403)
        self.assertEqual(self.change(session)[0], 429)
        # Signing in again does not clear the password-change limit.
        other, _ = self.login()
        self.assertEqual(self.change(other)[0], 429)
        for _ in range(auth.MAX_FAILURES):
            self.assertEqual(self.call("/api/login", {"password": "wrong"})[0], 401)
        self.assertEqual(self.call("/api/login", {"password": "packetbeam"})[0], 429)

    def run_cli(self, passwords=None, argv=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(server.os, "geteuid", return_value=0), \
             mock.patch.object(server.getpass, "getpass", side_effect=passwords or []), \
             mock.patch.object(server, "restart_dashboard", return_value=True) as restart, \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = server.main(argv or ["set-password"])
        return code, out.getvalue() + err.getvalue(), restart

    def test_cli_set_password_rules(self):
        before = self.env.read_bytes()
        for value in ("1234567", "PACKETBEAM", "direwolfctl", "LONGTESTCALL-7", "z" * 257):
            with self.subTest(value=value[:20]):
                code, _, _ = self.run_cli([value, value])
                self.assertEqual(code, 1)
                self.assertEqual(self.env.read_bytes(), before)
        code, _, _ = self.run_cli(["abcdefgh", "different"])
        self.assertEqual(code, 1)
        code, _, _ = self.run_cli(["abcdefgh", "abcdefgh"])
        self.assertEqual(code, 0)
        values = load_env(str(self.env))
        self.assertTrue(verify_password("abcdefgh", values["PASSWORD_HASH"]))
        self.assertEqual(values["MUST_CHANGE_PASSWORD"], "0")

    def test_cli_reset_default(self):
        initial = self.dir / "initial-password"
        initial.write_text("old plaintext\n")
        values = load_env(str(self.env))
        values["PASSWORD_HASH"] = self.existing_hash
        values.pop("MUST_CHANGE_PASSWORD")
        write_env(str(self.env), values)
        before = self.env.read_bytes()
        code, _, restart = self.run_cli(argv=["reset-password"])
        self.assertEqual(code, 2)
        self.assertEqual(self.env.read_bytes(), before)
        restart.assert_not_called()
        code, _, restart = self.run_cli(argv=["reset-password", "--default"])
        self.assertEqual(code, 0)
        restart.assert_called_once()
        values = load_env(str(self.env))
        self.assertEqual(values["MUST_CHANGE_PASSWORD"], "1")
        self.assertTrue(verify_password("packetbeam", values["PASSWORD_HASH"]))
        self.assertFalse(verify_password("existing-secret", values["PASSWORD_HASH"]))
        self.assertEqual(values["PORT"], "8765")
        self.assertFalse(initial.exists())
        self.assertEqual(stat.S_IMODE(self.env.stat().st_mode), 0o600)

    def test_cli_restart_targets_only_dashboard(self):
        with mock.patch.object(server, "ENV_PATH", "/etc/packetbeam/control.env"), \
             mock.patch.object(server.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
            self.assertTrue(server.restart_dashboard())
        self.assertEqual(run.call_args.args[0], ["/usr/bin/systemctl", "try-restart", "packetbeam.service"])

    def test_existing_password_without_flag_still_works(self):
        write_env(str(self.env), {"DIREWOLF_CONF": str(self.conf), "PASSWORD_HASH": self.existing_hash})
        server.settings = {}
        server.reload_settings()
        session, data = self.login("existing-secret")
        self.assertFalse(data["must_change_password"])
        self.assertEqual(self.call("/api/help", session=session)[0], 200)
        self.assertEqual(self.call("/api/login", {"password": "packetbeam"})[0], 401)

    def test_flag_is_loaded_from_service_environment(self):
        self.env.unlink()
        server.settings = {}
        with mock.patch.dict(os.environ, {"PASSWORD_HASH": self.default_hash, "MUST_CHANGE_PASSWORD": "1"}):
            server.reload_settings()
        self.assertTrue(server.must_change_password())


if __name__ == "__main__":
    unittest.main()

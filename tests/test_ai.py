"""Tests for the optional Ollama AI helper.

A small mock Ollama server runs on localhost. No real Ollama, Dire Wolf,
or radio is used.
"""

import json
import socket
import stat
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request

from direwolf_control import ai, conf, server
from direwolf_control.auth import hash_password

SECRET = "42424"
CONFIG = (
    "ADEVICE plughw:CARD=Device,DEV=0\n"
    "MYCALL N0CALL\n"
    "MODEM 1200\n"
    "IGSERVER noam.aprs2.net\n"
    f"IGLOGIN N0CALL {SECRET}\n"
    f"# IGLOGIN N0CALL {SECRET}\n"
)


class MockOllama(BaseHTTPRequestHandler):
    requests = []
    redirect = False
    huge = False

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        MockOllama.requests.append(("GET", self.path, dict(self.headers), None))
        if MockOllama.redirect:
            self.send_response(302)
            self.send_header("Location", "http://8.8.8.8/")
            self.end_headers()
            return
        if self.path == "/api/version":
            body = json.dumps({"version": "0.0.0-test"}).encode()
        elif self.path == "/api/tags":
            body = json.dumps({"models": [
                {"name": "tiny-test:latest", "size": 1000, "details": {"family": "test", "parameter_size": "1B"}},
                {"name": "nomic-embed-text:latest", "details": {"family": "nomic-bert"}},
            ]}).encode()
        else:
            self.send_response(404)
            self.end_headers()
            return
        if MockOllama.huge:
            body = b"{" + b" " * (ai.MAX_JSON_BYTES + 10)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        MockOllama.requests.append(("POST", self.path, dict(self.headers), body))
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        fence = chr(96) * 3
        pieces = ["Here is a suggestion.\n", fence + "\nMYCALL N0CALL-10\n", "# PBEACON delay=1\n" + fence + "\n"]
        try:
            for piece in pieces:
                self.wfile.write((json.dumps({"message": {"role": "assistant", "content": piece}, "done": False}) + "\n").encode())
                self.wfile.flush()
                time.sleep(0.05)
            self.wfile.write((json.dumps({"message": {"role": "assistant", "content": ""}, "done": True}) + "\n").encode())
        except OSError:
            pass


def fake_resolver(mapping):
    def resolve(host, port, type=None):
        if host not in mapping:
            raise socket.gaierror("unknown")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, port)) for addr in mapping[host]]
    return resolve


class GuardTests(unittest.TestCase):
    def test_allowed_addresses(self):
        for addr in ["127.0.0.1", "127.5.5.5", "::1", "10.1.2.3", "172.16.0.1", "172.31.255.255", "192.168.1.1", "100.64.0.1", "100.127.255.254", "::ffff:10.0.0.1"]:
            self.assertTrue(ai.address_allowed(addr), addr)

    def test_rejected_addresses(self):
        for addr in ["8.8.8.8", "1.1.1.1", "169.254.1.1", "0.0.0.0", "100.63.255.255", "100.128.0.0", "172.15.255.255", "172.32.0.1", "192.0.2.1", "2001:db8::1", "fe80::1", "fc00::1", "::ffff:8.8.8.8", "not-an-ip"]:
            self.assertFalse(ai.address_allowed(addr), addr)

    def test_urls(self):
        resolver = fake_resolver({
            "ollama.lan": ["192.168.1.50"],
            "mixed.lan": ["192.168.1.50", "8.8.8.8"],
            "public.example": ["8.8.8.8"],
            "rebind.lan": ["127.0.0.1"],
        })
        ok = ai.check_url("http://ollama.lan", resolver)
        self.assertEqual(ok["ip"], "192.168.1.50")
        self.assertEqual(ok["port"], 11434)
        self.assertEqual(ai.check_url("https://ollama.lan", resolver)["port"], 443)
        self.assertEqual(ai.check_url("http://[::1]:11434")["ip"], "::1")
        self.assertEqual(ai.check_url("http://100.100.1.1:11434")["ip"], "100.100.1.1")
        for bad in [
            "http://mixed.lan:11434",
            "http://public.example",
            "http://8.8.8.8",
            "file:///etc/passwd",
            "ftp://127.0.0.1",
            "gopher://127.0.0.1",
            "http://user:pass@127.0.0.1",
            "http://127.0.0.1/?x=1",
            "http://127.0.0.1/#frag",
            "http://nowhere.invalid",
            "http://169.254.169.254/",
            "",
        ]:
            with self.assertRaises(ai.AIError, msg=bad):
                ai.check_url(bad, resolver)

    def test_decimal_and_shorthand_hosts_are_checked_after_resolution(self):
        # 134744072 is 8.8.8.8 written as a single number. Whatever the resolver returns is checked.
        try:
            target = ai.check_url("http://134744072:11434")
        except ai.AIError:
            return
        self.assertTrue(ai.address_allowed(target["ip"]))


class ContextTests(unittest.TestCase):
    def test_passcodes_removed_not_starred(self):
        text = ai.remove_passcodes(CONFIG)
        self.assertNotIn(SECRET, text)
        self.assertNotIn("********", text)
        self.assertIn("IGLOGIN N0CALL [passcode removed]", text)
        context = ai.build_context(CONFIG, [{"name": "Digirig", "ok": False, "detail": "none"}], ["log IGLOGIN N0CALL " + SECRET])
        self.assertNotIn(SECRET, context)
        self.assertIn("PROBLEM: Digirig", context)

    def test_parse_suggestion(self):
        fence = chr(96) * 3
        answer = "Change it.\n" + fence + "\nMYCALL N0CALL-10\n- # PBEACON delay=1\nIGLOGIN N0CALL 999\nrm -rf /\n" + fence + "\nMODEM 9600\n"
        found = ai.parse_suggestion(answer, conf.KNOWN_DIRECTIVES)
        self.assertEqual(found, {"MYCALL": ["MYCALL N0CALL-10"], "PBEACON": ["# PBEACON delay=1"]})
        self.assertEqual(ai.parse_suggestion("MODEM 1200", conf.KNOWN_DIRECTIVES), {"MODEM": ["MODEM 1200"]})
        self.assertEqual(ai.parse_suggestion("Nothing to change.", conf.KNOWN_DIRECTIVES), {})


class AiHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.state = Path(cls.tmp.name)
        cls.conf = cls.state / "direwolf.conf"
        cls.conf.write_text(CONFIG)
        server.STATE_DIR = cls.state
        server.settings = {"PASSWORD_HASH": hash_password("twelve chars!!"), "DIREWOLF_CONF": str(cls.conf)}
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.ollama = ThreadingHTTPServer(("127.0.0.1", 0), MockOllama)
        cls.ollama_url = f"http://127.0.0.1:{cls.ollama.server_address[1]}"
        threading.Thread(target=cls.ollama.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.ollama.shutdown()
        cls.tmp.cleanup()

    def setUp(self):
        MockOllama.requests = []
        MockOllama.redirect = False
        MockOllama.huge = False
        server.ai_limiter = ai.RequestLimiter(limit=100, window=300)
        for name in ("ai.json", "ai-token"):
            try:
                (self.state / name).unlink()
            except FileNotFoundError:
                pass
        self.conf.write_text(CONFIG)

    def call(self, path, data=None, cookie=None, csrf=None):
        headers = {}
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-CSRF-Token"] = csrf
        req = request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, headers=headers, method="POST" if data is not None else "GET")
        try:
            with request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.headers, resp.read()
        except error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    def login(self):
        status, headers, body = self.call("/api/login", {"password": "twelve chars!!"})
        self.assertEqual(status, 200)
        return headers.get("Set-Cookie").split(";", 1)[0], json.loads(body)["csrf"]

    def enable(self, cookie, csrf, **extra):
        data = {"enabled": True, "url": self.ollama_url, "model": "tiny-test:latest"}
        data.update(extra)
        return self.call("/api/ai/settings", data, cookie, csrf)

    def patches(self):
        return (
            mock.patch.object(server.system, "read_conf", side_effect=lambda: (True, self.conf.read_text(), "")),
            mock.patch.object(server.system, "write_conf", side_effect=AssertionError("AI must not save")),
            mock.patch.object(server.system, "service_action", side_effect=AssertionError("AI must not control Dire Wolf")),
            mock.patch.object(server, "health_payload", return_value={"checks": [{"name": "Digirig", "ok": True, "detail": "found"}]}),
            mock.patch.object(server, "recent_log_lines", return_value=["heard N0CALL-9"]),
        )

    def test_defaults_off_and_requires_login(self):
        status, _, _ = self.call("/api/ai/settings")
        self.assertEqual(status, 401)
        cookie, csrf = self.login()
        status, _, body = self.call("/api/ai/settings", cookie=cookie)
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertFalse(data["enabled"])
        self.assertEqual(data["url"], "http://127.0.0.1:11434")
        self.assertFalse(data["token_set"])

    def test_settings_need_csrf_and_guard_url(self):
        cookie, csrf = self.login()
        status, _, _ = self.call("/api/ai/settings", {"enabled": False, "url": self.ollama_url})
        self.assertEqual(status, 401)
        status, _, _ = self.call("/api/ai/settings", {"enabled": False, "url": self.ollama_url}, cookie)
        self.assertEqual(status, 403)
        status, _, body = self.call("/api/ai/settings", {"enabled": False, "url": "http://8.8.8.8:11434"}, cookie, csrf)
        self.assertEqual(status, 400)
        self.assertIn("not a local address", json.loads(body)["error"])
        status, _, body = self.call("/api/ai/settings", {"enabled": True, "url": self.ollama_url}, cookie, csrf)
        self.assertEqual(status, 400)
        status, _, body = self.enable(cookie, csrf, timeout=30)
        self.assertEqual(status, 200, body)
        saved = json.loads((self.state / "ai.json").read_text())
        self.assertTrue(saved["enabled"])
        self.assertEqual(saved["timeout"], 30)
        self.assertEqual(stat.S_IMODE((self.state / "ai.json").stat().st_mode), 0o600)

    def test_token_is_private_and_never_returned(self):
        cookie, csrf = self.login()
        status, _, body = self.enable(cookie, csrf, token="example-token-value")
        self.assertEqual(status, 200)
        self.assertNotIn(b"example-token-value", body)
        self.assertTrue(json.loads(body)["token_set"])
        token_file = self.state / "ai-token"
        self.assertEqual(stat.S_IMODE(token_file.stat().st_mode), 0o600)
        self.assertNotIn("example-token-value", (self.state / "ai.json").read_text())
        status, _, body = self.call("/api/ai/settings", cookie=cookie)
        self.assertNotIn(b"example-token-value", body)
        status, _, body = self.call("/api/ai/test", {"url": self.ollama_url}, cookie, csrf)
        self.assertNotIn(b"example-token-value", body)
        sent = [r for r in MockOllama.requests if r[0] == "GET"]
        self.assertTrue(sent)
        self.assertEqual(sent[0][2].get("Authorization"), "Bearer example-token-value")
        status, _, body = self.call("/api/ai/settings", {"clear_token": True}, cookie, csrf)
        self.assertFalse(json.loads(body)["token_set"])
        self.assertFalse(token_file.exists())

    def test_test_connection_unreachable_is_friendly(self):
        cookie, csrf = self.login()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            closed_port = sock.getsockname()[1]
        status, _, body = self.call("/api/ai/test", {"url": f"http://127.0.0.1:{closed_port}"}, cookie, csrf)
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertIn("not reachable", data["message"])
        status, _, _ = self.call("/api/ai/test", {"url": self.ollama_url}, cookie)
        self.assertEqual(status, 403)

    def test_test_connection_lists_models_and_redirects_and_size(self):
        cookie, csrf = self.login()
        status, _, body = self.call("/api/ai/test", {"url": self.ollama_url, "model": "missing:latest"}, cookie, csrf)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual([m["name"] for m in data["models"]], ["tiny-test:latest"])
        self.assertTrue(data["model_missing"])
        MockOllama.redirect = True
        status, _, body = self.call("/api/ai/test", {"url": self.ollama_url}, cookie, csrf)
        self.assertIn("Redirects are not followed", json.loads(body)["message"])
        MockOllama.redirect = False
        MockOllama.huge = True
        status, _, body = self.call("/api/ai/test", {"url": self.ollama_url}, cookie, csrf)
        self.assertIn("too large", json.loads(body)["message"])

    def test_context_has_no_passcode(self):
        cookie, csrf = self.login()
        patches = self.patches()
        with patches[0], patches[3], patches[4]:
            status, _, body = self.call("/api/ai/context", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertNotIn(SECRET.encode(), body)
        self.assertIn(b"passcode removed", body)

    def test_chat_streams_and_sends_no_passcode_or_tools(self):
        cookie, csrf = self.login()
        self.assertEqual(self.enable(cookie, csrf)[0], 200)
        patches = self.patches()
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            status, headers, body = self.call("/api/ai/chat", {"kind": "chat", "message": "What is my callsign?"}, cookie, csrf)
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "text/event-stream")
        self.assertGreaterEqual(body.count(b"event: token"), 3)
        self.assertIn(b"event: done", body)
        self.assertIn(b"MYCALL N0CALL-10", body)
        posted = [r for r in MockOllama.requests if r[0] == "POST" and r[1] == "/api/chat"]
        self.assertEqual(len(posted), 1)
        sent = json.dumps(posted[0][3])
        self.assertNotIn(SECRET, sent)
        self.assertNotIn("tools", posted[0][3])
        self.assertTrue(posted[0][3]["stream"])
        self.assertEqual(posted[0][3]["model"], "tiny-test:latest")
        self.assertIn("Part 97", posted[0][3]["messages"][0]["content"])

    def test_chat_requires_csrf_and_enabled(self):
        cookie, csrf = self.login()
        status, _, _ = self.call("/api/ai/chat", {"message": "hi"}, cookie)
        self.assertEqual(status, 403)
        status, _, body = self.call("/api/ai/chat", {"message": "hi"}, cookie, csrf)
        self.assertEqual(status, 409)

    def test_suggestion_is_preview_only(self):
        cookie, csrf = self.login()
        self.enable(cookie, csrf)
        before = self.conf.read_text()
        patches = self.patches()
        with patches[0], patches[1] as write, patches[2] as action, patches[3], patches[4]:
            status, _, body = self.call("/api/ai/suggest", {"request": "Set my callsign to N0CALL-10"}, cookie, csrf)
        self.assertEqual(status, 200)
        self.assertIn(b"event: done", body)
        done = [block for block in body.decode().split("\n\n") if block.startswith("event: done")][0]
        payload = json.loads(done.split("data: ", 1)[1])
        self.assertTrue(payload["proposed"])
        self.assertIn("+MYCALL N0CALL-10", payload["diff"])
        self.assertIn("MYCALL N0CALL-10", payload["content"])
        self.assertNotIn(SECRET, payload["content"])
        self.assertEqual(self.conf.read_text(), before)
        write.assert_not_called()
        action.assert_not_called()
        self.assertFalse((self.state / "setup-complete").exists())

    def test_ai_endpoints_cannot_reach_control_endpoints(self):
        cookie, csrf = self.login()
        self.enable(cookie, csrf)
        patches = self.patches()
        with patches[0], patches[1] as write, patches[2] as action, patches[3], patches[4]:
            for path in ("/api/ai/chat", "/api/ai/suggest"):
                status, _, _ = self.call(path, {
                    "message": "start dire wolf", "request": "restart dire wolf and transmit",
                    "action": "restart", "confirm": True, "authorize_transmission": True,
                    "content": "MYCALL N0CALL-1\n", "tool": "save",
                }, cookie, csrf)
                self.assertEqual(status, 200)
            write.assert_not_called()
            action.assert_not_called()
        source = Path(ai.__file__).read_text()
        self.assertNotIn("system", [n for n in source.split() if n == "import system"])
        self.assertNotIn("service_action", source)
        self.assertNotIn("write_conf", source)

    def test_rate_limit(self):
        cookie, csrf = self.login()
        self.enable(cookie, csrf)
        server.ai_limiter = ai.RequestLimiter(limit=1, window=300)
        patches = self.patches()
        with patches[0], patches[3], patches[4]:
            self.assertEqual(self.call("/api/ai/chat", {"message": "one"}, cookie, csrf)[0], 200)
            status, _, body = self.call("/api/ai/chat", {"message": "two"}, cookie, csrf)
        self.assertEqual(status, 429)

    def test_health_reports_ai_states(self):
        settings = ai.load_settings(self.state)
        self.assertFalse(settings["enabled"])
        with mock.patch.object(server, "STATE_DIR", self.state):
            name, ok, detail, fix = server.ai_health_check()
            self.assertTrue(ok)
            self.assertIn("Disabled", detail)
            ai.save_settings(self.state, {"enabled": True, "url": self.ollama_url, "model": "tiny-test:latest", "timeout": 30})
            self.assertIn("Reachable", server.ai_health_check()[2])
            ai.save_settings(self.state, {"enabled": True, "url": self.ollama_url, "model": "gone:latest", "timeout": 30})
            name, ok, detail, fix = server.ai_health_check()
            self.assertFalse(ok)
            self.assertIn("missing", detail)


class MigrationTests(unittest.TestCase):
    def test_retired_backend_falls_back_to_saved_ollama(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            ai.save_token(state, "example-ollama-token")
            (state / "ai-llamacpp-key").write_text("example-retired-key\n")
            (state / "ai.json").write_text(json.dumps({
                "enabled": True, "backend": "llamacpp", "url": "http://10.0.0.9:8081",
                "model": "/models/other.gguf", "timeout": 90,
                "backends": {
                    "ollama": {"url": "http://10.0.0.5:11434", "model": "tiny-test:latest"},
                    "llamacpp": {"url": "http://10.0.0.9:8081", "model": "/models/other.gguf"},
                },
            }))
            expected = {"enabled": True, "url": "http://10.0.0.5:11434", "model": "tiny-test:latest", "timeout": 90, "thinking": False}
            self.assertEqual(ai.load_settings(state), expected)
            ai.remove_obsolete_secrets(state)
            self.assertEqual(json.loads((state / "ai.json").read_text()), expected)
            self.assertFalse((state / "ai-llamacpp-key").exists())
            self.assertEqual(ai.load_token(state), "example-ollama-token")
            ai.remove_obsolete_secrets(state)
            self.assertEqual(ai.load_settings(state), expected)

    def test_retired_backend_without_saved_ollama_uses_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            (state / "ai.json").write_text(json.dumps({
                "enabled": True, "backend": "llamacpp", "url": "http://10.0.0.9:8081",
                "model": "/models/other.gguf", "timeout": 60,
            }))
            settings = ai.load_settings(state)
            self.assertEqual(settings, {"enabled": False, "url": ai.DEFAULT_URL, "model": "", "timeout": 60, "thinking": False})
            with self.assertRaises(ai.AIError):
                ai.validate_settings({"backend": "llamacpp"}, settings)

    def test_cleanup_keeps_ollama_settings_and_does_not_follow_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            original = {"enabled": True, "url": "http://10.0.0.5:11434", "model": "tiny-test:latest", "timeout": 120}
            (state / "ai.json").write_text(json.dumps(dict(original, backend="ollama", backends={
                "ollama": {"url": original["url"], "model": original["model"]},
                "llamacpp": {"url": "http://10.0.0.9:8081", "model": "other"},
            })))
            ai.save_token(state, "example-ollama-token")
            (state / "ai-llamacpp-key").symlink_to(state / "ai-token")
            ai.remove_obsolete_secrets(state)
            self.assertFalse((state / "ai-llamacpp-key").is_symlink())
            self.assertEqual(ai.load_token(state), "example-ollama-token")
            self.assertEqual(json.loads((state / "ai.json").read_text()), dict(original, thinking=False))

    def test_new_install_cleanup_does_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "missing"
            ai.remove_obsolete_secrets(state)
            self.assertFalse(state.exists())


if __name__ == "__main__":
    unittest.main()

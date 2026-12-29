"""Tests for the llama.cpp (llama-server) AI backend.

A small mock llama-server runs on localhost and speaks the llama-server API:
GET /health, GET /v1/models, and streaming POST /v1/chat/completions.
No real AI server, Dire Wolf, LinBPQ, or radio is used.
"""

import json
import stat
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request

from direwolf_control import ai, responder, server
from direwolf_control.auth import hash_password

API_KEY = "example-llama-key"


class MockLlama(BaseHTTPRequestHandler):
    requests = []
    loading = False
    require_key = False
    redirect = False
    huge = False
    pieces = ["Hello ", "from ", "llama.cpp."]
    stream_error = False

    def log_message(self, fmt, *args):
        pass

    def _json(self, status, payload):
        body = json.dumps(payload).encode()
        if MockLlama.huge:
            body = b"{" + b" " * (ai.MAX_JSON_BYTES + 10)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _denied(self):
        if MockLlama.require_key and self.headers.get("Authorization") != "Bearer " + API_KEY:
            self._json(401, {"error": {"message": "Invalid API Key", "type": "authentication_error"}})
            return True
        return False

    def do_GET(self):
        MockLlama.requests.append(("GET", self.path, dict(self.headers), None))
        if MockLlama.redirect:
            self.send_response(302)
            self.send_header("Location", "http://8.8.8.8/")
            self.end_headers()
            return
        if self._denied():
            return
        if self.path == "/health":
            if MockLlama.loading:
                self._json(503, {"error": {"code": 503, "message": "Loading model", "type": "unavailable_error"}})
            else:
                self._json(200, {"status": "ok"})
            return
        if self.path == "/v1/models":
            if MockLlama.loading:
                self._json(503, {"error": {"code": 503, "message": "Loading model", "type": "unavailable_error"}})
            else:
                self._json(200, {"object": "list", "data": [
                    {"id": "/models/tiny-test-Q4_K_M.gguf", "object": "model", "owned_by": "llamacpp"},
                ]})
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        MockLlama.requests.append(("POST", self.path, dict(self.headers), body))
        if self._denied():
            return
        if self.path != "/v1/chat/completions":
            self.send_response(404)
            self.end_headers()
            return
        if MockLlama.loading:
            self._json(503, {"error": {"code": 503, "message": "Loading model", "type": "unavailable_error"}})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            self.wfile.write(b": keepalive\n\n")
            self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"role": "assistant"}}]}) + "\n\n").encode())
            for piece in MockLlama.pieces:
                self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": piece}, "finish_reason": None}]}) + "\n\n").encode())
                self.wfile.flush()
                time.sleep(0.02)
            if MockLlama.stream_error:
                self.wfile.write(("data: " + json.dumps({"error": {"message": "context is full"}}) + "\n\n").encode())
            self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]}) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            pass


class LlamaClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.llama = ThreadingHTTPServer(("127.0.0.1", 0), MockLlama)
        cls.url = f"http://127.0.0.1:{cls.llama.server_address[1]}"
        threading.Thread(target=cls.llama.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.llama.shutdown()

    def setUp(self):
        MockLlama.requests = []
        MockLlama.loading = False
        MockLlama.require_key = False
        MockLlama.redirect = False
        MockLlama.huge = False
        MockLlama.stream_error = False
        MockLlama.pieces = ["Hello ", "from ", "llama.cpp."]

    def test_urls_with_and_without_v1(self):
        port = self.llama.server_address[1]
        for url in (self.url, self.url + "/", self.url + "/v1", self.url + "/v1/"):
            target = ai.check_url(url, backend="llamacpp")
            self.assertEqual(target["path"], "", url)
            self.assertEqual(target["backend"], "llamacpp")
            self.assertTrue(ai.llama_probe(url)["ok"], url)
        self.assertEqual(ai.check_url("http://127.0.0.1", backend="llamacpp")["port"], 8080)
        self.assertEqual(ai.check_url(f"http://127.0.0.1:{port}/prefix/v1", backend="llamacpp")["path"], "/prefix")
        with self.assertRaises(ai.AIError):
            ai.check_url("http://8.8.8.8:8081", backend="llamacpp")
        self.assertEqual(ai.normalize_backend("llama.cpp"), "llamacpp")
        self.assertEqual(ai.normalize_backend("Ollama"), "ollama")
        self.assertEqual(ai.backend_for("llamacpp").default_url, "http://127.0.0.1:8080")

    def test_probe_loaded_lists_models(self):
        result = ai.backend_for("llamacpp").probe(self.url)
        self.assertTrue(result["ok"])
        self.assertFalse(result["loading"])
        self.assertEqual([m["name"] for m in result["models"]], ["/models/tiny-test-Q4_K_M.gguf"])
        self.assertEqual(result["warning"], "")

    def test_probe_reports_loading(self):
        MockLlama.loading = True
        result = ai.llama_probe(self.url)
        self.assertTrue(result["reachable"])
        self.assertTrue(result["loading"])
        self.assertFalse(result["ok"])
        self.assertIn("still loading", result["message"])

    def test_probe_unreachable_and_redirect_and_size(self):
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            closed = sock.getsockname()[1]
        result = ai.llama_probe(f"http://127.0.0.1:{closed}")
        self.assertFalse(result["reachable"])
        self.assertIn("llama.cpp is not reachable", result["message"])
        MockLlama.redirect = True
        result = ai.llama_probe(self.url)
        self.assertFalse(result["ok"])
        self.assertIn("Redirects are not followed", result["message"])
        MockLlama.redirect = False
        MockLlama.huge = True
        result = ai.llama_probe(self.url)
        self.assertFalse(result["ok"])
        self.assertIn("too large", result["message"])

    def test_api_key_header(self):
        MockLlama.require_key = True
        result = ai.llama_probe(self.url)
        self.assertFalse(result["ok"])
        self.assertIn("API key", result["message"])
        result = ai.llama_probe(self.url, API_KEY)
        self.assertTrue(result["ok"])
        self.assertTrue(all(r[2].get("Authorization") == "Bearer " + API_KEY for r in MockLlama.requests[1:]))
        target = ai.check_url(self.url, backend="llamacpp")
        self.assertEqual("".join(ai.chat_stream(target, "m", [{"role": "user", "content": "hi"}], API_KEY, 10)), "Hello from llama.cpp.")
        with self.assertRaises(ai.AIError) as caught:
            list(ai.chat_stream(target, "m", [{"role": "user", "content": "hi"}], "", 10))
        self.assertIn("API key", caught.exception.message)

    def test_streaming_chat(self):
        target = ai.check_url(self.url + "/v1", backend="llamacpp")
        pieces = list(ai.chat_stream(target, "/models/tiny-test-Q4_K_M.gguf", [{"role": "user", "content": "hi"}], "", 10))
        self.assertEqual(pieces, ["Hello ", "from ", "llama.cpp."])
        post = [r for r in MockLlama.requests if r[0] == "POST"][-1]
        self.assertEqual(post[1], "/v1/chat/completions")
        self.assertTrue(post[3]["stream"])
        self.assertEqual(post[3]["model"], "/models/tiny-test-Q4_K_M.gguf")
        self.assertNotIn("Authorization", post[2])

    def test_streaming_errors_and_loading(self):
        target = ai.check_url(self.url, backend="llamacpp")
        MockLlama.loading = True
        with self.assertRaises(ai.AIError) as caught:
            list(ai.chat_stream(target, "m", [], "", 10))
        self.assertIn("still loading", caught.exception.message)
        self.assertTrue(caught.exception.loading)
        MockLlama.loading = False
        MockLlama.stream_error = True
        with self.assertRaises(ai.AIError) as caught:
            list(ai.chat_stream(target, "m", [], "", 10))
        self.assertIn("context is full", caught.exception.message)

    def test_settings_remember_each_backend_and_separate_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            (state / "ai.json").write_text(json.dumps({"enabled": True, "url": "http://10.0.0.5:11434", "model": "qwen2.5:3b", "timeout": 90}))
            old = ai.load_settings(state)
            self.assertEqual(old["backend"], "ollama")
            self.assertEqual(old["model"], "qwen2.5:3b")
            ai.save_token(state, "ollama-token", "ollama")
            switched = ai.validate_settings({"backend": "llamacpp", "url": self.url + "/v1", "model": "/models/tiny-test-Q4_K_M.gguf"}, old)
            ai.save_settings(state, switched)
            ai.save_token(state, API_KEY, "llamacpp")
            now = ai.load_settings(state)
            self.assertEqual(now["backend"], "llamacpp")
            self.assertEqual(now["url"], self.url + "/v1")
            self.assertEqual(now["timeout"], 90)
            self.assertEqual(now["backends"]["ollama"], {"url": "http://10.0.0.5:11434", "model": "qwen2.5:3b"})
            self.assertEqual(ai.load_token(state), API_KEY)
            self.assertEqual(ai.load_token(state, "ollama"), "ollama-token")
            self.assertEqual(stat.S_IMODE((state / "ai-llamacpp-key").stat().st_mode), 0o600)
            back = ai.validate_settings({"backend": "ollama"}, now)
            self.assertEqual(back["url"], "http://10.0.0.5:11434")
            self.assertEqual(back["model"], "qwen2.5:3b")
            with self.assertRaises(ai.AIError):
                ai.validate_settings({"backend": "openai"}, now)
            with self.assertRaises(ai.AIError):
                ai.validate_settings({"model": "bad\nname"}, now)


class LlamaHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.state = Path(cls.tmp.name)
        server.STATE_DIR = cls.state
        server.settings = {"PASSWORD_HASH": hash_password("twelve chars!!"), "DIREWOLF_CONF": str(cls.state / "direwolf.conf")}
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.llama = ThreadingHTTPServer(("127.0.0.1", 0), MockLlama)
        cls.url = f"http://127.0.0.1:{cls.llama.server_address[1]}"
        threading.Thread(target=cls.llama.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.llama.shutdown()
        cls.tmp.cleanup()

    def setUp(self):
        MockLlama.requests = []
        MockLlama.loading = False
        MockLlama.require_key = False
        MockLlama.pieces = ["Hello ", "from ", "llama.cpp."]
        server.ai_limiter = ai.RequestLimiter(limit=100, window=300)
        for name in ("ai.json", "ai-token", "ai-llamacpp-key", "responder.json"):
            try:
                (self.state / name).unlink()
            except FileNotFoundError:
                pass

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
            with request.urlopen(req, timeout=15) as resp:
                return resp.status, resp.read()
        except error.HTTPError as exc:
            return exc.code, exc.read()

    def login(self):
        status, headers_body = self.call("/api/login", {"password": "twelve chars!!"})
        req = request.Request(f"http://127.0.0.1:{self.port}/api/login", data=json.dumps({"password": "twelve chars!!"}).encode(),
                              headers={"Content-Type": "application/json"}, method="POST")
        with request.urlopen(req, timeout=10) as resp:
            return resp.headers.get("Set-Cookie").split(";", 1)[0], json.loads(resp.read())["csrf"]

    def use_llama(self, cookie, csrf, **extra):
        data = {"enabled": True, "backend": "llamacpp", "url": self.url + "/v1", "model": "/models/tiny-test-Q4_K_M.gguf"}
        data.update(extra)
        return self.call("/api/ai/settings", data, cookie, csrf)

    def test_settings_backend_choice_and_key_never_returned(self):
        cookie, csrf = self.login()
        status, body = self.call("/api/ai/settings", cookie=cookie)
        data = json.loads(body)
        self.assertEqual(data["backend"], "ollama")
        self.assertEqual(data["default_urls"]["llamacpp"], "http://127.0.0.1:8080")
        status, body = self.call("/api/ai/settings", {"backend": "something"}, cookie, csrf)
        self.assertEqual(status, 400)
        status, body = self.use_llama(cookie, csrf, token=API_KEY)
        self.assertEqual(status, 200, body)
        self.assertNotIn(API_KEY.encode(), body)
        data = json.loads(body)
        self.assertEqual(data["backend"], "llamacpp")
        self.assertTrue(data["token_set"])
        self.assertFalse(data["tokens_set"]["ollama"])
        self.assertEqual(stat.S_IMODE((self.state / "ai-llamacpp-key").stat().st_mode), 0o600)
        self.assertFalse((self.state / "ai-token").exists())
        self.assertNotIn(API_KEY, (self.state / "ai.json").read_text())
        status, body = self.call("/api/ai/settings", cookie=cookie)
        self.assertNotIn(API_KEY.encode(), body)

    def test_test_connection_and_port_warning(self):
        cookie, csrf = self.login()
        status, body = self.call("/api/ai/test", {"backend": "llamacpp", "url": self.url}, cookie, csrf)
        data = json.loads(body)
        self.assertTrue(data["ok"], data)
        self.assertEqual(data["models"][0]["name"], "/models/tiny-test-Q4_K_M.gguf")
        status, body = self.call("/api/ai/test", {"backend": "llamacpp", "url": "http://127.0.0.1:8080"}, cookie, csrf)
        self.assertIn("LinBPQ", json.loads(body)["warning"])
        status, body = self.call("/api/ai/test", {"backend": "other", "url": self.url}, cookie, csrf)
        self.assertEqual(status, 400)
        MockLlama.loading = True
        status, body = self.call("/api/ai/test", {"backend": "llamacpp", "url": self.url}, cookie, csrf)
        data = json.loads(body)
        self.assertTrue(data["loading"])
        self.assertIn("still loading", data["message"])

    def test_chat_explain_and_suggestion_stream_through_llama(self):
        cookie, csrf = self.login()
        self.assertEqual(self.use_llama(cookie, csrf)[0], 200)
        patches = (
            mock.patch.object(server.system, "read_conf", return_value=(True, "MYCALL N0CALL\n", "")),
            mock.patch.object(server, "health_payload", return_value={"checks": []}),
            mock.patch.object(server, "recent_log_lines", return_value=[]),
        )
        with patches[0], patches[1], patches[2]:
            status, body = self.call("/api/ai/chat", {"message": "Hello?"}, cookie, csrf)
        self.assertEqual(status, 200)
        text = body.decode()
        self.assertIn("Hello ", text)
        self.assertIn("event: done", text)
        post = [r for r in MockLlama.requests if r[0] == "POST"][-1]
        self.assertEqual(post[1], "/v1/chat/completions")
        fence = chr(96) * 3
        MockLlama.pieces = ["Try this.\n", fence + "\nMYCALL N0CALL-10\n" + fence]
        with patches[0], patches[1], patches[2]:
            status, body = self.call("/api/ai/suggest", {"request": "change callsign"}, cookie, csrf)
        self.assertEqual(status, 200)
        self.assertIn("MYCALL N0CALL-10", body.decode())
        MockLlama.loading = True
        with patches[0], patches[1], patches[2]:
            status, body = self.call("/api/ai/chat", {"message": "Hello?"}, cookie, csrf)
        self.assertIn("still loading", body.decode())

    def test_health_check_follows_backend(self):
        with mock.patch.object(server, "STATE_DIR", self.state):
            ai.save_settings(self.state, ai.validate_settings(
                {"enabled": True, "backend": "llamacpp", "url": self.url, "model": "/models/tiny-test-Q4_K_M.gguf"},
                ai.load_settings(self.state)))
            name, ok, detail, fix = server.ai_health_check()
            self.assertTrue(ok, detail)
            self.assertIn("llama.cpp model loaded", detail)
            MockLlama.loading = True
            name, ok, detail, fix = server.ai_health_check()
            self.assertFalse(ok)
            self.assertIn("still loading", detail)
            MockLlama.loading = False
            ai.save_settings(self.state, ai.validate_settings({"model": "other.gguf"}, ai.load_settings(self.state)))
            name, ok, detail, fix = server.ai_health_check()
            self.assertFalse(ok)
            self.assertIn("missing", detail)

    def test_responder_dry_run_through_llama(self):
        cookie, csrf = self.login()
        self.assertEqual(self.use_llama(cookie, csrf, enabled=False)[0], 200)
        MockLlama.pieces = ["Packet radio ", "sends data ", "over the air."]
        r = responder.Responder(self.state, lambda: ("N0CALL", 8001), lambda: False)
        with mock.patch.object(server, "get_responder", return_value=r):
            status, body = self.call("/api/responder/mode", {"mode": "dry-run"}, cookie, csrf)
            self.assertEqual(status, 200, body)
            status, body = self.call("/api/responder/simulate", {"source": "K1ABC-9", "text": "What is packet radio?"}, cookie, csrf)
        self.assertEqual(status, 200, body)
        data = json.loads(body)
        entry = data["log"][-1] if data.get("log") else data.get("entry", {})
        self.assertEqual(entry.get("result"), "dry-run", data)
        self.assertEqual(entry.get("reply"), "Packet radio sends data over the air.")
        post = [q for q in MockLlama.requests if q[0] == "POST"][-1]
        self.assertEqual(post[1], "/v1/chat/completions")
        self.assertIn("What is packet radio?", json.dumps(post[3]))
        r.stop()


if __name__ == "__main__":
    unittest.main()


"""OpenAI-compatible AI connections, tested against local mock servers only."""
import contextlib
import io
import json
import os
import socket
import ssl
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request

import test_ai
from test_service_writes import load_helper
from packetbeam.auth import hash_password
from packetbeam import ai, cloud_ai, conf, errors, responder, selftest, server, system

KEY_A = "fake-openai-key-aaaa-1111"
KEY_B = "fake-router-key-bbbb-2222"
KEY_C = "fake-custom-key-cccc-3333"


class MockAPI(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send(self, status, body, content_type="application/json", headers=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass
        self.close_connection = True

    def do_GET(self):
        state = self.server.state
        state["requests"].append(("GET", self.path, dict(self.headers), None))
        if state["get_error"]:
            status, body = state["get_error"]
            self.send(status, body)
            return
        self.send(200, {"object": "list", "data": [
            {"id": "chat-model"},
            {"id": "~provider/latest-model", "name": "Latest model"},
            {"id": "text-embedding-3-small"},
            {"id": "/models/local.gguf"},
        ]})

    def do_POST(self):
        state = self.server.state
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        state["requests"].append(("POST", self.path, dict(self.headers), body))
        if state["delay"]:
            time.sleep(state["delay"])
        if state["handler"]:
            result = state["handler"](body)
            if result is not None:
                status, payload = result[:2]
                headers = result[2] if len(result) > 2 else None
                ctype = "text/event-stream" if isinstance(payload, bytes) else "application/json"
                self.send(status, payload, ctype, headers)
                return
        deltas = state["deltas"]
        if body.get("stream"):
            chunks = [b": OPENROUTER PROCESSING\n\n"]
            for delta in deltas:
                chunks.append(("data: " + json.dumps({"choices": [{"index": 0, "delta": delta}]}) + "\n\n").encode())
            if not state["truncate"]:
                chunks.append(("data: " + json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": state["finish"]}]}) + "\n\n").encode())
                chunks.append(b"data: [DONE]\n\n")
            self.send(200, b"".join(chunks), "text/event-stream")
        else:
            content = "".join(d.get("content", "") for d in deltas if isinstance(d.get("content"), str))
            self.send(200, {"choices": [{"message": {"role": "assistant", "content": content},
                                         "finish_reason": state["finish"]}]})


def new_state():
    return {"requests": [], "handler": None, "get_error": None, "delay": 0,
            "deltas": [{"content": "Hello "}, {"content": "there."}],
            "finish": "stop", "truncate": False}


class ConnectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.mocks = []
        for _ in range(2):
            m = ThreadingHTTPServer(("127.0.0.1", 0), MockAPI)
            threading.Thread(target=m.serve_forever, daemon=True).start()
            cls.mocks.append(m)

    @classmethod
    def tearDownClass(cls):
        for m in [cls.httpd, *cls.mocks]:
            m.shutdown()
            m.server_close()

    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.base = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.state = self.base / "state"
        self.etc = self.base / "etc"
        self.state.mkdir()
        self.etc.mkdir()
        self.backups = self.state / "backups"
        self.conf = self.base / "direwolf.conf"
        self.conf.write_text(test_ai.CONFIG)
        self.stack.enter_context(mock.patch.dict(os.environ, {
            "PACKETBEAM_ENV": str(self.etc / "control.env"),
            "PACKETBEAM_STATE": str(self.state),
            "DIREWOLF_CONF": str(self.conf),
        }))
        self.stack.enter_context(mock.patch.object(server, "STATE_DIR", self.state))
        self.stack.enter_context(mock.patch.object(server, "settings", {
            "PASSWORD_HASH": hash_password("twelve chars!!"),
            "DIREWOLF_CONF": str(self.conf)}))

        self.h = load_helper()
        self.h.ENV = self.etc / "control.env"
        self.h.BACKUPS = self.backups
        self.h.load_conf_path = lambda: self.conf
        self.h._ai_key_owner = lambda: (os.getuid(), os.getgid())
        self.helper_calls = []

        def fake_helper(command, input_text="", timeout=15):
            self.helper_calls.append((command, ))
            return self.invoke(command, input_text)

        self.stack.enter_context(mock.patch.object(system, "helper", side_effect=fake_helper))
        self.stack.enter_context(mock.patch.object(system, "read_conf", side_effect=lambda: (True, self.conf.read_text(), "")))
        self.stack.enter_context(mock.patch.object(system, "service_action", side_effect=AssertionError("AI must not control the radio")))
        self.stack.enter_context(mock.patch.object(server, "health_payload", return_value={"checks": []}))
        self.stack.enter_context(mock.patch.object(server, "recent_log_lines", return_value=["heard N0CALL-9"]))
        self.stack.enter_context(mock.patch.object(server, "ai_limiter", ai.RequestLimiter(limit=1000, window=300)))
        self.stack.enter_context(mock.patch.object(server, "limiter", server.RateLimit()))

        real_resolve = cloud_ai.resolve

        def route(preset, url, key="", resolver=None, label=""):
            url = cloud_ai.normalize_url(url)
            for name, preset_data in cloud_ai.PRESETS.items():
                if preset_data["url"] and url == preset_data["url"]:
                    target = real_resolve("custom", self.url, key, label=label)
                    target["preset"] = preset
                    return target
            return real_resolve(preset, url, key, resolver=resolver, label=label)

        self.real_resolve = real_resolve
        self.stack.enter_context(mock.patch.object(cloud_ai, "resolve", side_effect=route))

        for m in self.mocks:
            m.state = new_state()
        self.api = self.mocks[0].state
        status, headers, _ = self.call("/api/login", {"password": "twelve chars!!"}, auth=False)
        self.assertEqual(status, 200)
        self.cookie = headers.get("Set-Cookie").split(";", 1)[0]
        self.csrf = json.loads(_)["csrf"]

    @property
    def url(self):
        return f"http://127.0.0.1:{self.mocks[0].server_address[1]}/v1"

    @property
    def url2(self):
        return f"http://127.0.0.1:{self.mocks[1].server_address[1]}/other/v1"

    def invoke(self, command, data):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        err = io.StringIO()
        stdin = io.TextIOWrapper(io.BytesIO((data or "").encode()), encoding="utf-8")
        with mock.patch.object(self.h.os, "geteuid", return_value=0), \
                mock.patch.object(self.h.sys, "argv", ["pb-helper", command]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(self.h.sys, "stdin", stdin):
            rc = self.h.run_main()
            out.flush()
            value = out.buffer.getvalue().decode()
        return subprocess.CompletedProcess([command], rc, value, err.getvalue())

    def call(self, path, data=None, auth=True, csrf=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Cookie"] = self.cookie
            if csrf:
                headers["X-CSRF-Token"] = self.csrf
        body = json.dumps(data).encode() if data is not None else None
        req = request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, headers=headers)
        try:
            with request.urlopen(req, timeout=15) as resp:
                return resp.status, resp.headers, resp.read()
        except error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    def post(self, path, data, status=200):
        code, _, body = self.call(path, data)
        self.assertEqual(code, status, body)
        return json.loads(body)

    def add(self, name="Custom one", preset="custom", url=None, key=None, model="chat-model"):
        connection = {"name": name, "preset": preset, "model": model}
        if preset == "custom" or url is not None:
            connection["url"] = self.url if url is None else url
        data = {"action": "save", "connection": connection}
        if key is not None:
            data["api_key"] = key
        result = self.post("/api/ai/connection", data)
        return result["connection_id"]

    def use(self, cid, **extra):
        return self.post("/api/ai/settings", dict(enabled=True, provider="openai-compatible",
                                                  active_connection=cid, **extra))

    def chat(self):
        code, _, body = self.call("/api/ai/chat", {"kind": "chat", "message": "What is APRS?"})
        self.assertEqual(code, 200, body)
        return body.decode()

    @staticmethod
    def events(stream):
        result = []
        for block in stream.strip().split("\n\n"):
            lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
            if "event" in lines:
                result.append((lines["event"], json.loads(lines.get("data", "{}"))))
        return result

    def answer(self, stream):
        return "".join(p.get("text", "") for name, p in self.events(stream) if name == "token")

    def direct(self, preset="custom", think=False, messages=None):
        target = cloud_ai.resolve(preset, self.url if preset == "custom" else cloud_ai.PRESETS[preset]["url"], KEY_A)
        thinking = []
        answer = "".join(cloud_ai.chat_stream(target, "chat-model",
                                              messages or [{"role": "user", "content": "Hello"}],
                                              KEY_A, 5, think=think, on_thinking=thinking.append))
        return answer, "".join(thinking)

    def posts(self):
        return [r for r in self.api["requests"] if r[0] == "POST"]


    def test_existing_install_stays_on_ollama(self):
        original = {"enabled": True, "url": "http://127.0.0.1:11434", "model": "qwen2.5:3b",
                    "timeout": 120, "thinking": False}
        (self.state / "ai.json").write_text(json.dumps(original))
        self.assertEqual(ai.load_settings(self.state), original)
        cid = self.add("Local", key=None)
        settings = ai.load_settings(self.state)
        self.assertEqual(settings["provider"], "ollama")
        _, _, body = self.call("/api/ai/settings")
        self.assertEqual(json.loads(body)["connections"][0]["id"], cid)
        self.assertEqual(self.api["requests"], [])

    def test_switch_between_connections_and_ollama(self):
        one = self.add("OpenAI work", "openai", key=KEY_A)
        two = self.add("Second custom", "custom", url=self.url2, key=KEY_C)
        ai.save_token(self.state, "fake-ollama-token")
        self.post("/api/ai/settings", {"enabled": True, "provider": "ollama",
                                       "url": "http://127.0.0.1:11434", "model": "tiny:latest"})
        self.use(one)
        self.assertEqual(self.answer(self.chat()), "Hello there.")
        sent = self.posts()[-1]
        self.assertEqual(sent[1], "/v1/chat/completions")
        self.assertEqual(sent[2]["Authorization"], "Bearer " + KEY_A)
        self.assertNotIn("X-Title", sent[2])

        self.use(two)
        self.assertEqual(self.answer(self.chat()), "Hello there.")
        sent2 = self.mocks[1].state["requests"][-1]
        self.assertEqual(sent2[1], "/other/v1/chat/completions")
        self.assertEqual(sent2[2]["Authorization"], "Bearer " + KEY_C)
        self.assertIn("What is APRS?", json.dumps(sent2[3]))

        local = self.add("LM Studio")
        self.use(local)
        self.chat()
        self.assertNotIn("Authorization", self.posts()[-1][2])

        result = self.post("/api/ai/settings", {"provider": "ollama"})
        self.assertEqual(result["provider"], "ollama")
        self.assertEqual(result["model"], "tiny:latest")
        self.assertEqual(len(result["connections"]), 3)
        self.post("/api/ai/settings", {"provider": "both"}, status=400)
        self.post("/api/ai/settings", {"provider": "openai-compatible", "active_connection": "0" * 16}, status=404)

    def test_edit_rename_and_remove_connection(self):
        ids = [self.add(f"Connection {i}", key=f"fake-key-number-{i:04d}") for i in range(8)]
        cid = ids[0]
        other = ids[1]
        self.use(cid)
        self.post("/api/ai/connection", {"action": "save", "connection": {
            "id": cid, "name": "Renamed", "preset": "custom", "url": self.url, "model": "another-model"}})
        settings = ai.load_settings(self.state)
        self.assertEqual(cloud_ai.selected(settings)["name"], "Renamed")
        self.assertEqual(cloud_ai.selected(settings)["model"], "another-model")
        self.assertIn(cid, cloud_ai.read_keys())

        # A saved key is never forwarded to a changed address.
        change = {"id": cid, "name": "Renamed", "preset": "custom", "url": self.url2, "model": "chat-model"}
        self.post("/api/ai/connection", {"action": "save", "connection": change}, status=400)
        result = self.post("/api/ai/test", {"provider": "openai-compatible", "connection": change})
        self.assertFalse(result["ok"])
        self.assertEqual(self.mocks[1].state["requests"], [])
        self.post("/api/ai/connection", {"action": "save", "connection": change, "api_key": KEY_C})
        self.assertEqual(cloud_ai.read_keys()[cid]["url"], self.url2)

        self.post("/api/ai/connection", {"action": "remove-key", "id": other})
        self.assertNotIn(other, cloud_ai.read_keys())

        result = self.post("/api/ai/connection", {"action": "delete", "id": cid})
        self.assertEqual(result["provider"], "ollama")
        self.assertFalse(result["enabled"])
        self.assertNotIn(cid, cloud_ai.read_keys())
        self.assertEqual(len(result["connections"]), 7)
        self.post("/api/ai/connection", {"action": "save", "connection": {
            "name": "connection 1", "preset": "custom", "url": self.url}}, status=400)

    def test_keys_are_private_and_never_leak(self):
        output = []
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
            a = self.add("OpenAI", "openai", key=KEY_A)
            b = self.add("Router", "openrouter", key=KEY_B)
            c = self.add("Custom", key=KEY_C)
            keys = cloud_ai.read_keys()
            self.assertEqual({cid: item["key"] for cid, item in keys.items()}, {a: KEY_A, b: KEY_B, c: KEY_C})
            path = self.etc / "ai-api-keys.json"
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

            for route in ("/api/ai/settings", "/api/ai/context", "/api/ai/responder", "/api/responder",
                          "/api/config", "/api/backups", "/api/status"):
                output.append(self.call(route)[2].decode())
            payload = json.loads(self.call("/api/ai/settings")[2])
            self.assertEqual([x["key_last4"] for x in payload["connections"]], ["1111", "2222", "3333"])

            self.use(a)
            # The provider echoes a key in its answer and in an error.
            self.api["deltas"] = [{"reasoning": KEY_B[:10]}, {"reasoning": KEY_B[10:]},
                                  {"content": "leaked " + KEY_A[:8]}, {"content": KEY_A[8:] + " end"}]
            self.post("/api/ai/settings", {"thinking": True})
            output.append(self.chat())
            self.api["handler"] = lambda body: (500, {"error": {"message": "bad " + KEY_A + " " + KEY_C}})
            output.append(self.chat())
            output.append(json.dumps(self.post("/api/ai/test", {"provider": "openai-compatible"})))
            self.api["get_error"] = (401, {"error": {"message": "Incorrect API key provided: " + KEY_A}})
            output.append(json.dumps(self.post("/api/ai/models", {"connection": {
                "id": a, "name": "OpenAI", "preset": "openai", "model": "chat-model"}})))

            # Pasting a key into a normal field is refused.
            result = self.post("/api/ai/connection", {"action": "save", "connection": {
                "name": KEY_A, "preset": "custom", "url": self.url}}, status=400)
            output.append(json.dumps(result))

            # Saving a configuration backs it up without copying any AI key.
            self.assertEqual(self.invoke("write-conf", "MYCALL N0CALL\n").returncode, 0)
            backups = list(self.backups.iterdir())
            self.assertTrue(backups)
            listing = self.invoke("list-backups", "").stdout
            output.append(listing)
            for backup in backups:
                output.append(backup.read_text())
                output.append(self.invoke("read-backup", backup.name).stdout)
            output.append(conf.unified_diff(conf.mask_iglogin(self.conf.read_text()),
                                            conf.mask_iglogin("MYCALL N0CALL\n"), str(self.conf)))
            output.append(self.invoke("check-ai-key", "").stdout)
            output.append(str(server.ai_health_check()))

        combined = "\n".join(output) + captured.getvalue()
        for secret in (KEY_A, KEY_B, KEY_C):
            self.assertNotIn(secret, combined)
        for file in self.base.rglob("*"):
            if file.is_file() and file != path:
                raw = file.read_bytes()
                for secret in (KEY_A, KEY_B, KEY_C):
                    self.assertNotIn(secret.encode(), raw, str(file))

    def test_secret_in_prompt_is_not_sent_to_provider(self):
        cid = self.add("Custom", key=KEY_A)
        self.use(cid)
        self.stack.enter_context(mock.patch.object(server, "recent_log_lines", return_value=["log " + KEY_A]))
        self.chat()
        self.assertNotIn(KEY_A, json.dumps(self.posts()[-1][3]))

    def test_connection_changes_require_login_and_csrf(self):
        data = {"action": "save", "connection": {"name": "X", "preset": "custom", "url": self.url}}
        self.assertEqual(self.call("/api/ai/connection", data, auth=False)[0], 401)
        self.assertEqual(self.call("/api/ai/connection", data, csrf=False)[0], 403)
        self.assertEqual(self.call("/api/ai/models", data, auth=False)[0], 401)
        for command in ({"action": "set", "id": "../../etc/passwd", "key": KEY_A, "url": self.url},
                        {"action": "set", "id": "a" * 16, "key": "bad key", "url": self.url}):
            result = self.invoke("write-ai-key", json.dumps(command))
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(KEY_A, result.stdout + result.stderr)

    def test_helper_refuses_symlinks_and_unsafe_permissions(self):
        other = self.base / "other"
        other.write_text("keep")
        path = self.etc / "ai-api-keys.json"
        path.symlink_to(other)
        result = self.invoke("write-ai-key", json.dumps(
            {"action": "set", "id": "a" * 16, "key": KEY_A, "url": self.url}))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(other.read_text(), "keep")
        self.assertNotEqual(self.invoke("check-ai-key", "").returncode, 0)
        path.unlink()

        report = selftest.Report(quiet=True)
        selftest.check_ai_key_file(report)
        self.assertEqual(report.failures, 0)
        cid = self.add("Custom", key=KEY_A)
        report = selftest.Report(quiet=True)
        selftest.check_ai_key_file(report)
        self.assertEqual((report.failures, report.passes), (0, 1))
        path.chmod(0o644)
        report = selftest.Report(quiet=True)
        selftest.check_ai_key_file(report)
        self.assertEqual(report.failures, 1)
        with self.assertRaises(ai.AIError):
            cloud_ai.read_keys()
        path.chmod(0o600)
        self.post("/api/ai/connection", {"action": "delete", "id": cid})
        self.assertFalse(path.exists())

    def test_failed_settings_save_rolls_back_key(self):
        cid = self.add("Custom", key=KEY_A)
        with mock.patch.object(ai, "save_settings", side_effect=OSError(28, "No space left on device")):
            result = self.post("/api/ai/connection", {"action": "save", "api_key": KEY_B, "connection": {
                "id": cid, "name": "Custom", "preset": "custom", "url": self.url}}, status=500)
        self.assertIn("No space left", result["error"])
        self.assertEqual(cloud_ai.read_keys()[cid]["key"], KEY_A)

    def test_models_and_openrouter_headers(self):
        cid = self.add("Router", "openrouter", key=KEY_B)
        connection = cloud_ai.find(ai.load_settings(self.state), cid)
        result = self.post("/api/ai/models", {"connection": connection})
        self.assertTrue(result["ok"], result)
        names = [m["name"] for m in result["models"]]
        self.assertIn("~provider/latest-model", names)
        self.assertIn("/models/local.gguf", names)
        self.assertNotIn("text-embedding-3-small", names)
        headers = self.api["requests"][-1][2]
        self.assertEqual(self.api["requests"][-1][1], "/v1/models")
        self.assertEqual(headers["X-Title"], "PacketBeam")
        self.assertEqual(headers["HTTP-Referer"], "https://github.com/bbeamer41/packetbeam")
        self.assertEqual(headers["Authorization"], "Bearer " + KEY_B)

    def test_connection_test_sends_one_tiny_prompt_without_station_data(self):
        connection = {"name": "Unsaved", "preset": "xai", "model": "chat-model"}
        result = self.post("/api/ai/test", {"provider": "openai-compatible", "connection": connection,
                                            "api_key": KEY_A})
        self.assertTrue(result["ok"], result)
        self.assertIn("Hello", result["message"])
        self.assertEqual(len(self.api["requests"]), 1)
        body = self.posts()[0][3]
        self.assertEqual(body["messages"], [{"role": "user", "content": "Reply with OK."}])
        self.assertLessEqual(body["max_tokens"], 64)
        self.assertFalse((self.etc / "ai-api-keys.json").exists())

    def test_error_mapping(self):
        cases = [
            (401, {"error": {"message": "bad key"}}, ["HTTP 401", "API key"]),
            (402, {"error": {"message": "payment required"}}, ["HTTP 402", "credits"]),
            (429, {"error": {"code": "insufficient_quota", "message": "You exceeded your current quota"}}, ["credits"]),
            (403, {"error": "forbidden"}, ["HTTP 403", "permission"]),
            (404, {"error": {"message": "model not found"}}, ["HTTP 404", "Load models"]),
            (429, {"error": {"message": "slow down"}}, ["HTTP 429", "Wait 7 seconds"]),
            (500, b"", ["HTTP 500", "try again"]),
            (503, [{"error": {"message": "unavailable"}}], ["HTTP 503", "temporarily"][:1] + ["temporary"]),
            (302, {"message": "redirect"}, ["redirect", "final API address"]),
        ]
        for status, body, expected in cases:
            with self.subTest(status=status, body=body):
                def handler(_body, status=status, body=body):
                    return status, {} if body == b"" else body, {"Retry-After": "7", "Location": self.url2}
                self.api["handler"] = handler
                self.api["requests"] = []
                with self.assertRaises(ai.AIError) as caught:
                    self.direct()
                for text in expected:
                    self.assertIn(text.lower(), caught.exception.message.lower())
                self.assertEqual(len(self.posts()), 1)
        self.assertEqual(self.mocks[1].state["requests"], [])

    def test_provider_401_does_not_log_out_dashboard(self):
        self.api["handler"] = lambda body: (401, {"error": {"message": "bad key"}})
        result = self.post("/api/ai/test", {"provider": "openai-compatible", "api_key": KEY_A,
                                            "connection": {"name": "X", "preset": "custom", "url": self.url, "model": "chat-model"}})
        self.assertFalse(result["ok"])
        self.assertIn("401", result["message"])

    def test_network_dns_tls_and_timeout_errors(self):
        with self.assertRaises(ai.AIError) as caught:
            self.real_resolve("custom", "https://missing.invalid/v1",
                              resolver=mock.Mock(side_effect=socket.gaierror("Name or service not known")))
        self.assertIn("DNS", caught.exception.message)
        target = self.real_resolve("custom", self.url)
        failures = [
            (ConnectionRefusedError(111, "Connection refused"), "not reachable"),
            (ssl.SSLCertVerificationError(1, "certificate verify failed"), "certificate"),
            (ssl.SSLError(1, "wrong version"), "TLS"),
            (socket.timeout(), "timed out"),
        ]
        for failure, expected in failures:
            with self.subTest(expected=expected):
                with mock.patch.object(ai._PinnedHTTP, "connect", side_effect=failure):
                    with self.assertRaises(ai.AIError) as caught:
                        list(cloud_ai.chat_stream(target, "chat-model", [{"role": "user", "content": "hi"}], "", 2))
                self.assertIn(expected.lower(), caught.exception.message.lower())
        self.api["delay"] = 1.2
        with self.assertRaises(ai.AIError) as caught:
            list(cloud_ai.chat_stream(target, "chat-model", [{"role": "user", "content": "hi"}], "", 0.2))
        self.assertIn("timed out", caught.exception.message)

    def test_url_validation_and_http_warning(self):
        for bad in ("file:///etc/passwd", "ftp://example.com/v1", "example.com/v1",
                    "https://user:pass@example.com/v1", "https://example.com/v1?key=abc"):
            with self.subTest(url=bad):
                self.post("/api/ai/connection", {"action": "save", "connection": {
                    "name": "Bad", "preset": "custom", "url": bad}}, status=400)
        resolver = test_ai.fake_resolver({"public.example": ["8.8.8.8"], "meta.example": ["169.254.169.254"]})
        target = self.real_resolve("custom", "http://public.example/v1", KEY_A, resolver=resolver)
        self.assertIn("not encrypted", target["warning"])
        self.assertEqual(self.real_resolve("custom", "https://public.example/v1", KEY_A, resolver=resolver)["warning"], "")
        self.assertEqual(self.real_resolve("custom", self.url)["warning"], "")
        with self.assertRaises(ai.AIError):
            self.real_resolve("custom", "http://meta.example/v1", resolver=resolver)

    def test_reasoning_is_separated(self):
        self.api["deltas"] = [
            {"reasoning": "first "},
            {"reasoning_content": "second "},
            {"reasoning_details": [{"type": "reasoning.text", "text": "third "},
                                   {"type": "reasoning.encrypted", "data": "encrypted"}]},
            {"content": "<thi"}, {"content": "nk>inline</think>Final "},
            {"content": [{"type": "text", "text": "answer"}]},
        ]
        answer, thinking = self.direct("openrouter", think=True)
        self.assertEqual(answer, "Final answer")
        for part in ("first", "second", "third", "inline"):
            self.assertIn(part, thinking)
        self.assertNotIn("encrypted", thinking)

        cid = self.add("Router", "openrouter", key=KEY_B)
        self.use(cid, thinking=False)
        stream = self.chat()
        self.assertEqual(self.answer(stream), "Final answer")
        self.assertNotIn("first", stream)
        with mock.patch.object(responder, "ask_model", wraps=responder.ask_model):
            reply = responder.ask_model(self.state, [{"role": "user", "content": "hello"}])
        self.assertEqual(reply, "Final answer")

    def test_reasoning_only_and_interrupted_stream(self):
        self.api["deltas"] = [{"reasoning": "still thinking"}]
        self.api["finish"] = "length"
        with self.assertRaises(ai.AIError) as caught:
            self.direct()
        self.assertIn("whole answer budget", caught.exception.message)

        self.api["deltas"] = [{"content": "partial"}]
        self.api["truncate"] = True
        with self.assertRaises(ai.AIError) as caught:
            self.direct()
        self.assertIn("before the answer", caught.exception.message)

        self.api["truncate"] = False
        self.api["handler"] = lambda body: (200, b'data: {"error":{"code":429,"message":"busy"}}\n\n')
        with self.assertRaises(ai.AIError) as caught:
            self.direct()
        self.assertIn("429", caught.exception.message)

    def test_parameter_fallbacks(self):
        def handler(body):
            if "max_tokens" in body:
                return 400, {"error": {"message": "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead.",
                                       "param": "max_tokens"}}
            if "temperature" in body:
                return 400, {"error": {"message": "Unsupported value: 'temperature' does not support 0.3 with this model. Only the default (1) value is supported.",
                                       "param": "temperature"}}
            return None
        self.api["handler"] = handler
        answer, _ = self.direct("openrouter")
        self.assertEqual(answer, "Hello there.")
        last = self.posts()[-1][3]
        self.assertIn("max_completion_tokens", last)
        self.assertNotIn("max_tokens", last)
        self.assertNotIn("temperature", last)

        self.api["requests"] = []
        self.api["handler"] = lambda body: (
            (400, {"error": {"message": "Unrecognized request argument: max_completion_tokens. Use max_tokens."}})
            if "max_completion_tokens" in body else None)
        self.direct("openai")
        self.assertIn("max_tokens", self.posts()[-1][3])

        self.api["requests"] = []
        self.api["handler"] = lambda body: (
            (400, {"error": {"message": "max_tokens is not supported"}}) if "max_tokens" in body else
            (422, {"detail": "x", "error": {"message": "streaming is not supported", "param": "stream"}}) if body.get("stream") else None)
        answer, _ = self.direct()
        self.assertEqual(answer, "Hello there.")
        last = self.posts()[-1][3]
        self.assertNotIn("max_tokens", last)
        self.assertNotIn("max_completion_tokens", last)
        self.assertFalse(last["stream"])

    def test_reasoning_parameter_fallback_and_nonstream_reply(self):
        def handler(body):
            if "reasoning" in body:
                return 400, {"error": {"message": "Reasoning is mandatory and cannot be disabled; unsupported reasoning setting"}}
            return 200, {"choices": [{"message": {"content": "Whole answer", "reasoning": "hidden"}, "finish_reason": "stop"}]}
        self.api["handler"] = handler
        answer, thinking = self.direct("openrouter", think=True)
        self.assertEqual((answer, thinking), ("Whole answer", "hidden"))

    def test_context_error_retries_with_shorter_prompt(self):
        def handler(body):
            if len(body["messages"][0]["content"]) > 3000:
                return 400, {"error": {"code": "context_length_exceeded", "message": "This model's maximum context length is 4096 tokens."}}
            return None
        self.api["handler"] = handler
        answer, _ = self.direct(messages=[{"role": "system", "content": "x" * 5000},
                                          {"role": "user", "content": "Hello"}])
        self.assertEqual(answer, "Hello there.")
        self.assertEqual(len(self.posts()), 2)

    def test_unrelated_bad_request_is_not_retried(self):
        self.api["handler"] = lambda body: (400, {"error": {"message": "The content was malformed."}})
        with self.assertRaises(ai.AIError):
            self.direct()
        self.assertEqual(len(self.posts()), 1)

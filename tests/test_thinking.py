"""Tests for Ollama thinking models. Uses a local mock server only."""

import json
import tempfile
import threading
import unittest
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import request

from direwolf_control import ai, conf, responder, server
from direwolf_control.auth import hash_password


class MockOllama(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send(self, status, body):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        state = self.server.state
        if self.path == "/api/version":
            self.send(200, {"version": "test"})
        elif self.path == "/api/tags":
            self.send(200, {"models": [
                {"name": "thinking:latest", "size": 5_000_000_000,
                 "details": {"parameter_size": "8B", "quantization_level": "Q4_K_M"},
                 "capabilities": ["completion", "thinking"]},
                {"name": "legacy:latest", "details": {"parameter_size": "3B"}},
            ]})
        else:
            self.send(404, {})

    def do_POST(self):
        state = self.server.state
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
        state["requests"].append((self.path, body))
        if self.path == "/api/show":
            if state["show"] == "missing":
                self.send(404, {"error": "not found"})
            elif state["show"] == "none":
                self.send(200, {"details": {}})
            else:
                self.send(200, {"capabilities": state["capabilities"]})
            return
        if self.path == "/api/chat":
            if "think" in body and state["reject"]:
                self.send(400, {"error": '"thinking:latest" does not support thinking'})
                return
            if state.get("context_error") and not body.get("options", {}).get("num_ctx"):
                self.send(400, {"error": "the prompt is longer than the context length currently available to the model"})
                return
            if state.get("context_error") == "always":
                self.send(400, {"error": "the prompt is longer than the context length currently available to the model"})
                return
            if state["bad_request"]:
                self.send(400, {"error": "invalid messages"})
                return
            lines = [json.dumps({"message": m, "done": False}) for m in state["chunks"]]
            lines.append(json.dumps({"message": {"content": ""}, "done": True}))
            self.send(200, ("\n".join(lines) + "\n").encode())
            return
        self.send(404, {})


class ThinkingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        self.ollama = ThreadingHTTPServer(("127.0.0.1", 0), MockOllama)
        self.mock = {
            "requests": [], "show": "ok", "capabilities": ["completion", "thinking"],
            "reject": False, "bad_request": False,
            "chunks": [{"thinking": "SECRET-REASONING "}, {"thinking": "MODEM 9600"},
                       {"content": "TXDELAY sets "}, {"content": "the delay before sending."}],
        }
        self.ollama.state = self.mock
        threading.Thread(target=self.ollama.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.ollama.server_address[1]}"
        self.target = ai.check_url(self.url)

    def tearDown(self):
        self.ollama.shutdown()
        self.ollama.server_close()
        self.tmp.cleanup()

    def chats(self):
        return [body for path, body in self.mock["requests"] if path == "/api/chat"]

    def stream(self, **kwargs):
        return "".join(ai.chat_stream(self.target, "thinking:latest", [{"role": "user", "content": "hi"}], "", 10, **kwargs))

    def save(self, thinking=False):
        ai.save_settings(self.state, {"enabled": True, "url": self.url, "model": "thinking:latest",
                                      "timeout": 30, "thinking": thinking})

    def test_default_sends_think_false_and_hides_thinking(self):
        self.assertFalse(ai.load_settings(self.state)["thinking"])
        self.assertEqual(self.stream(), "TXDELAY sets the delay before sending.")
        self.assertIs(self.chats()[-1]["think"], False)
        show = [body for path, body in self.mock["requests"] if path == "/api/show"]
        self.assertEqual(show, [{"model": "thinking:latest"}])
        for chat in self.chats():
            self.assertNotIn("tools", chat)

    def test_thinking_stream_is_separated(self):
        reasoning = []
        answer = self.stream(think=True, on_thinking=reasoning.append)
        self.assertIs(self.chats()[-1]["think"], True)
        self.assertEqual("".join(reasoning), "SECRET-REASONING MODEM 9600")
        self.assertEqual(answer, "TXDELAY sets the delay before sending.")

    def test_nonthinking_model_omits_think_but_responder_still_disables_it(self):
        self.mock["capabilities"] = ["completion"]
        self.stream(think=True)
        self.assertNotIn("think", self.chats()[-1])
        self.save(thinking=True)
        responder.ask_model(self.state, [])
        self.assertIs(self.chats()[-1]["think"], False)

    def test_older_ollama_falls_back_gracefully(self):
        for mode in ("missing", "none"):
            self.mock["show"] = mode
            self.assertEqual(self.stream(), "TXDELAY sets the delay before sending.")
            self.assertIs(self.chats()[-1]["think"], False)

    def test_400_unsupported_thinking_retries_without_field(self):
        self.mock["reject"] = True
        self.assertEqual(self.stream(), "TXDELAY sets the delay before sending.")
        chats = self.chats()
        self.assertEqual(len(chats), 2)
        self.assertIn("think", chats[0])
        self.assertNotIn("think", chats[1])

    def test_context_error_retries_once_with_larger_context(self):
        self.mock["context_error"] = True
        self.assertEqual(self.stream(), "TXDELAY sets the delay before sending.")
        chats = self.chats()
        self.assertEqual(len(chats), 2)
        self.assertNotIn("num_ctx", chats[0]["options"])
        self.assertGreaterEqual(chats[1]["options"]["num_ctx"], 8192)
        self.assertIs(chats[1]["think"], False)
        self.mock["requests"] = []
        self.mock["context_error"] = "always"
        with self.assertRaises(ai.AIError) as caught:
            self.stream()
        self.assertIn("too long for this model's context", caught.exception.message)
        self.assertEqual(len(self.chats()), 2)

    def test_other_400_errors_are_not_retried(self):
        self.mock["bad_request"] = True
        with self.assertRaises(ai.AIError) as caught:
            self.stream()
        self.assertIn("HTTP 400", caught.exception.message)
        self.assertEqual(len(self.chats()), 1)

    def test_inline_think_blocks_are_stripped_across_chunks(self):
        text = "<think>SECRET-REASONING\nMODEM 9600</think>\n\nUse TXDELAY 30.<think>more</think>"
        self.mock["chunks"] = [{"content": ch} for ch in text]
        reasoning = []
        answer = self.stream(think=True, on_thinking=reasoning.append)
        self.assertEqual(answer, "Use TXDELAY 30.")
        self.assertEqual("".join(reasoning), "SECRET-REASONING\nMODEM 9600more")
        self.assertEqual(self.stream(), "Use TXDELAY 30.")
        self.mock["chunks"] = [{"content": "Visible <th"}, {"content": "ink>unfinished MODEM 9600"}]
        self.assertEqual(self.stream(), "Visible ")
        self.mock["chunks"] = [{"content": "a < b and <thing>"}]
        self.assertEqual(self.stream(), "a < b and <thing>")

    def test_suggestions_ignore_inline_thinking(self):
        answer = "<think>\nMODEM 9600\n</think>\nTXDELAY 30"
        self.assertEqual(ai.parse_suggestion(answer, conf.KNOWN_DIRECTIVES), {"TXDELAY": ["TXDELAY 30"]})

    def test_empty_answer_after_thinking_is_an_error(self):
        for chunks in ([{"thinking": "still thinking"}], [{"content": "<think>unfinished"}],
                       [{"thinking": "thinking"}, {"content": " \n"}]):
            self.mock["chunks"] = chunks
            with self.assertRaises(ai.AIError) as caught:
                self.stream(think=True)
            self.assertIn("whole answer budget thinking", caught.exception.message)
            self.assertIn("Turn Thinking off", caught.exception.message)

    def test_responder_always_disables_thinking(self):
        sent = []
        for thinking in (True, False):
            self.save(thinking=thinking)
            r = responder.Responder(self.state, lambda: ("N0CALL", 8001), lambda: False,
                                    send_frame=lambda *args: sent.append(args))
            self.mock["chunks"] = [{"thinking": "SECRET-REASONING"},
                                   {"content": "<think>MORE-SECRET</think>Packet radio sends data by radio."}]
            entry = r.simulate("K1ABC", "What is packet radio?", str(thinking))
            self.assertIs(self.chats()[-1]["think"], False)
            self.assertEqual(entry["reply"], "Packet radio sends data by radio.")
        self.mock["chunks"] = [{"thinking": "only thinking"}]
        entry = r.simulate("K1ABC", "Another question?", "3")
        self.assertEqual(entry.get("reply", ""), "")
        self.assertEqual(sent, [])

    def test_model_picker_gets_capabilities_and_size(self):
        result = ai.probe(self.url, details=True)
        models = {m["name"]: m for m in result["models"]}
        self.assertTrue(models["thinking:latest"]["thinking"])
        self.assertEqual(models["thinking:latest"]["size"], 5_000_000_000)
        self.assertEqual(models["thinking:latest"]["quantization"], "Q4_K_M")
        self.assertTrue(models["legacy:latest"]["thinking"])
        self.mock["requests"] = []
        ai.probe(self.url)
        self.assertFalse([p for p, _ in self.mock["requests"] if p == "/api/show"])

    def test_settings_validation(self):
        current = ai.load_settings(self.state)
        values = ai.validate_settings({"thinking": True}, current)
        ai.save_settings(self.state, values)
        self.assertTrue(ai.load_settings(self.state)["thinking"])
        with self.assertRaises(ai.AIError):
            ai.validate_settings({"thinking": "yes"}, current)


class ThinkingHttpTests(ThinkingTests):
    def setUp(self):
        super().setUp()
        self.stack = ExitStack()
        self.stack.enter_context(mock.patch.object(server, "STATE_DIR", self.state))
        self.stack.enter_context(mock.patch.object(server, "settings", {
            "PASSWORD_HASH": hash_password("twelve chars!!"), "DIREWOLF_CONF": str(self.state / "direwolf.conf")}))
        self.stack.enter_context(mock.patch.object(server.system, "read_conf", return_value=(True, "MYCALL N0CALL\n", "")))
        self.stack.enter_context(mock.patch.object(server, "health_payload", return_value={"checks": []}))
        self.stack.enter_context(mock.patch.object(server, "recent_log_lines", return_value=[]))
        self.stack.enter_context(mock.patch.object(server, "ai_limiter", ai.RequestLimiter(limit=100, window=300)))
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        _, headers, body = self.call("/api/login", {"password": "twelve chars!!"})
        self.cookie = headers.get("Set-Cookie").split(";", 1)[0]
        self.csrf = json.loads(body)["csrf"]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.stack.close()
        super().tearDown()

    def call(self, path, data=None):
        headers = {"Content-Type": "application/json"}
        if getattr(self, "cookie", None):
            headers["Cookie"] = self.cookie
            headers["X-CSRF-Token"] = self.csrf
        req = request.Request(f"http://127.0.0.1:{self.httpd.server_address[1]}{path}",
                              data=None if data is None else json.dumps(data).encode(), headers=headers,
                              method="GET" if data is None else "POST")
        with request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.headers, resp.read()

    def events(self, path, data):
        _, _, body = self.call(path, data)
        result = []
        for block in body.decode().split("\n\n"):
            if not block.strip():
                continue
            lines = dict(line.split(": ", 1) for line in block.splitlines())
            result.append((lines.get("event"), json.loads(lines["data"])))
        return result

    def test_dashboard_separates_reasoning_and_hides_it_from_explain_and_suggestions(self):
        status, _, _ = self.call("/api/ai/settings", {
            "enabled": True, "url": self.url, "model": "thinking:latest", "thinking": True})
        self.assertEqual(status, 200)
        _, _, body = self.call("/api/ai/settings")
        self.assertTrue(json.loads(body)["thinking"])

        fence = chr(96) * 3
        self.mock["chunks"] = [{"thinking": "SECRET-REASONING"},
                               {"content": "<think>INLINE-SECRET\nMODEM 9600</think>\n"},
                               {"content": fence + "\nMYCALL N0CALL-10\n" + fence}]
        chat = self.events("/api/ai/chat", {"kind": "chat", "message": "Hello"})
        reasoning = "".join(d["text"] for e, d in chat if e == "thinking")
        answer = "".join(d["text"] for e, d in chat if e == "token")
        self.assertIn("SECRET-REASONING", reasoning)
        self.assertIn("INLINE-SECRET", reasoning)
        self.assertNotIn("SECRET", answer)

        for path, data in (("/api/ai/chat", {"kind": "log", "text": "some line"}),
                           ("/api/ai/suggest", {"request": "change callsign"})):
            events = self.events(path, data)
            self.assertNotIn("SECRET", json.dumps(events))
            self.assertNotIn("thinking", [e for e, _ in events])
            self.assertEqual(events[-1][0], "done")
        suggestion = events[-1][1]
        self.assertIn("MYCALL N0CALL-10", suggestion["content"])
        self.assertNotIn("MODEM 9600", suggestion["content"])

        status, _, _ = self.call("/api/ai/settings", {"thinking": False})
        self.assertEqual(status, 200)
        chat = self.events("/api/ai/chat", {"kind": "chat", "message": "Hello"})
        self.assertIs(self.chats()[-1]["think"], False)
        self.assertNotIn("SECRET", json.dumps(chat))

    def test_dashboard_reports_empty_answer(self):
        self.save(thinking=True)
        self.mock["chunks"] = [{"thinking": "thinking only"}]
        events = self.events("/api/ai/chat", {"kind": "chat", "message": "Hello"})
        self.assertEqual(events[-1][0], "error")
        self.assertIn("whole answer budget thinking", events[-1][1]["error"])


# Run the client tests once; the HTTP class only adds its own tests.
for _name in list(ThinkingTests.__dict__):
    if _name.startswith("test_") and _name not in ThinkingHttpTests.__dict__:
        setattr(ThinkingHttpTests, _name, None)


if __name__ == "__main__":
    unittest.main()

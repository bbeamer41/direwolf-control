"""The On-air test page and the Send page build valid requests. All KISS connections are mocked."""

import contextlib
import json
import shutil
import subprocess
import tempfile
import threading
import types
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request

from direwolf_control import ax25, server
from direwolf_control.auth import hash_password

ROOT = Path(__file__).resolve().parents[1]
READY = "CHANNEL 0\nMYCALL N1TEST-7\nPTT /dev/ttyUSB0 RTS\nKISSPORT 8001\n"

MESSAGE = {"kind": "message", "source": "N1TEST-7", "addressee": "K1ABC", "text": "Hello",
           "dest": "APDW18", "path": "WIDE1-1", "authorize_transmission": True}
PACKET = {"kind": "packet", "packet": "N1TEST-7>APDW18,WIDE2-1:hello", "authorize_transmission": True}


class SendFormsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        server.STATE_DIR = Path(cls.tmp.name)
        server.settings = {"PASSWORD_HASH": hash_password("twelve chars!!"),
                           "DIREWOLF_CONF": str(Path(cls.tmp.name) / "direwolf.conf")}
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def call(self, path, data, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Cookie"] = self.cookie
            headers["X-CSRF-Token"] = self.csrf
        req = request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(data).encode(), headers=headers)
        try:
            with request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.headers, json.loads(resp.read().decode())
        except error.HTTPError as exc:
            return exc.code, exc.headers, json.loads(exc.read().decode())

    def setUp(self):
        status, headers, body = self.call("/api/login", {"password": "twelve chars!!"}, auth=False)
        self.assertEqual(status, 200)
        self.cookie = headers.get("Set-Cookie").split(";", 1)[0]
        self.csrf = body["csrf"]

    def send(self, data, config=READY, running=True):
        """Post to /api/send and return (status, response, decoded frames, connection)."""
        sent = []
        sock = mock.MagicMock()
        sock.__enter__.return_value = sock
        sock.sendall.side_effect = sent.append
        conn = mock.MagicMock(return_value=sock)
        proxy = types.SimpleNamespace(**{n: getattr(server.socket, n) for n in dir(server.socket) if not n.startswith("__")})
        proxy.create_connection = conn
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(server, "socket", proxy))
            stack.enter_context(mock.patch.object(server.system, "unit_state", return_value={"running": running}))
            stack.enter_context(mock.patch.object(server.system, "read_conf", return_value=(True, config, "")))
            status, _, body = self.call("/api/send", data)
        frames = []
        for payload in sent:
            for command, raw in ax25.KissDecoder().feed(payload):
                self.assertEqual(command, 0)
                frames.append(ax25.decode_ui_frame(raw))
        if not sent:
            conn.assert_not_called()
        return status, body, frames

    def assert_frame(self, frames, dest, path, info, source="N1TEST-7"):
        self.assertEqual(frames, [{"source": source, "destination": dest, "path": path, "info": info}])

    def test_default_test_frame_uses_saved_mycall_and_no_path(self):
        status, body, frames = self.send({"kind": "test", "authorize_transmission": True})
        self.assertEqual(status, 200, body)
        self.assert_frame(frames, "TEST", [], "TEST de N1TEST-7")

    def test_test_frame_ignores_client_source_and_path(self):
        status, body, frames = self.send({
            "kind": "test", "source": "W1AW", "dest": "id", "path": "WIDE1-1,WIDE2-1",
            "channel": 1, "text": "Radio check", "authorize_transmission": True,
        }, config=READY.replace("N1TEST-7", "n1test-3"))
        self.assertEqual(status, 200, body)
        self.assert_frame(frames, "ID", [], "Radio check", source="N1TEST-3")

    def test_test_frame_refused_without_authorization(self):
        for extra in ({}, {"authorize_transmission": False}, {"authorize_transmission": "true"}):
            with self.subTest(extra=extra):
                status, body, frames = self.send({"kind": "test", **extra})
                self.assertEqual(status, 400, body)
                self.assertEqual(frames, [])

    def test_test_frame_refused_when_direwolf_stopped(self):
        status, body, frames = self.send({"kind": "test", "authorize_transmission": True}, running=False)
        self.assertEqual(status, 409, body)
        self.assertIn("not running", body["error"])
        self.assertEqual(frames, [])

    def test_test_frame_refused_with_placeholder_callsign(self):
        for call in ("", "MYCALL", "MYCALL N0CALL", "MYCALL N0CALL-7"):
            with self.subTest(call=call):
                status, body, frames = self.send({"kind": "test", "authorize_transmission": True},
                                                 config=READY.replace("MYCALL N1TEST-7", call))
                self.assertEqual(status, 409, body)
                self.assertIn("N0CALL", body["error"])
                self.assertEqual(frames, [])

    def test_test_frame_refused_without_ptt(self):
        config = READY.replace("PTT /dev/ttyUSB0 RTS", "#PTT /dev/ttyUSB0 RTS")
        status, body, frames = self.send({"kind": "test", "authorize_transmission": True}, config=config)
        self.assertEqual(status, 409, body)
        self.assertIn("PTT", body["error"])
        self.assertEqual(frames, [])

    def test_test_frame_rejects_invalid_destination_or_text(self):
        for extra in ({"dest": "TOOLONGCALL"}, {"text": "x" * 68}, {"text": "line\none"}):
            with self.subTest(extra=extra):
                status, body, frames = self.send({"kind": "test", "authorize_transmission": True, **extra})
                self.assertEqual(status, 400, body)
                self.assertEqual(frames, [])

    def test_regular_message_form_request(self):
        status, body, frames = self.send(dict(MESSAGE))
        self.assertEqual(status, 200, body)
        self.assert_frame(frames, "APDW18", ["WIDE1-1"], ":K1ABC    :Hello")

    def test_regular_raw_packet_requests(self):
        status, body, frames = self.send(dict(PACKET))
        self.assertEqual(status, 200, body)
        self.assert_frame(frames, "APDW18", ["WIDE2-1"], "hello")
        status, body, frames = self.send({"kind": "packet", "packet": "N1TEST-7>TEST:direct: text",
                                          "authorize_transmission": True})
        self.assertEqual(status, 200, body)
        self.assert_frame(frames, "TEST", [], "direct: text")

    def test_regular_forms_keep_transmission_gates(self):
        for data in (MESSAGE, PACKET):
            with self.subTest(kind=data["kind"]):
                status, _, frames = self.send({**data, "authorize_transmission": False})
                self.assertEqual((status, frames), (400, []))
                status, _, frames = self.send(dict(data), running=False)
                self.assertEqual((status, frames), (409, []))
                status, _, frames = self.send(dict(data), config=READY.replace("N1TEST-7", "N0CALL"))
                self.assertEqual((status, frames), (409, []))

    def frontend(self, action, **options):
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "frontend_send.js"), action, json.dumps(options)],
            capture_output=True, text=True, timeout=10, check=True,
        )
        return json.loads(result.stdout)

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed.")
    def test_browser_forms_produce_requests_the_server_accepts(self):
        expected = {
            "onair": ("TEST", [], "TEST de N1TEST-7"),
            "message": ("APDW18", ["WIDE1-1"], ":K1ABC    :Hello"),
            "packet": ("APDW18", ["WIDE2-1"], "hello"),
        }
        for action, frame in expected.items():
            with self.subTest(action=action):
                out = self.frontend(action)
                self.assertEqual(len(out["requests"]), 1)
                req = out["requests"][0]
                self.assertEqual((req["url"], req["method"]), ("/api/send", "POST"))
                self.assertIs(req["body"]["authorize_transmission"], True)
                status, body, frames = self.send(req["body"])
                self.assertEqual(status, 200, body)
                self.assert_frame(frames, *frame)
                if action == "onair":
                    self.assertEqual(out["preview"], "N1TEST-7>TEST:TEST de N1TEST-7")

        out = self.frontend("onair", dest="k1abc", text="Radio check")
        status, body, frames = self.send(out["requests"][0]["body"])
        self.assertEqual(status, 200, body)
        self.assert_frame(frames, "K1ABC", [], "Radio check")

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed.")
    def test_browser_sends_nothing_without_confirmation(self):
        for action, options in (
            ("onair", {"auth": False}),
            ("onair", {"steps": False}),
            ("onair", {"confirm": False}),
            ("message", {"running": False}),
            ("packet", {"running": False}),
        ):
            with self.subTest(action=action, options=options):
                self.assertEqual(self.frontend(action, **options)["requests"], [])
        for action in ("message", "packet"):
            out = self.frontend(action, auth=False)
            self.assertIs(out["requests"][0]["body"]["authorize_transmission"], False)
            status, _, frames = self.send(out["requests"][0]["body"])
            self.assertEqual((status, frames), (400, []))


if __name__ == "__main__":
    unittest.main()

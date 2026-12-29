"""The repository keeps the placeholder callsign, and the dashboard refuses to transmit with it."""

import contextlib
import json
import types
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request

from packetbeam import ax25, bbs, conf, responder, server
from packetbeam.auth import hash_password

ROOT = Path(__file__).resolve().parents[1]
# Split so this test does not itself contain the callsign it looks for.
FORBIDDEN = ("k5" + "leb").encode()


class RepositoryCallsignTests(unittest.TestCase):
    def test_tracked_tree_has_no_personal_callsign(self):
        if not (ROOT / ".git").exists():
            self.skipTest("Not running from a git checkout.")
        names = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
        found = []
        for name in filter(None, names):
            path = ROOT / name
            if FORBIDDEN in name.lower().encode():
                found.append(name)
                continue
            if path.is_symlink():
                continue
            if path.is_file() and FORBIDDEN in path.read_bytes().lower():
                found.append(name)
        self.assertEqual(found, [], "Use the placeholder N0CALL instead of a personal callsign.")

    def test_defaults_use_placeholder(self):
        self.assertEqual(bbs.DEFAULTS["node_call"], "N0CALL-7")
        self.assertEqual(bbs.DEFAULTS["bbs_call"], "N0CALL-11")
        self.assertEqual(bbs.DEFAULTS["chat_call"], "N0CALL-12")
        self.assertEqual(responder.DEFAULTS["responder_call"], "")


@contextlib.contextmanager
def fake_kiss_connection():
    """Mock only the dashboard's outgoing connection, leaving the test client's HTTP connection alone."""
    conn = mock.MagicMock()
    proxy = types.SimpleNamespace(**{name: getattr(server.socket, name) for name in dir(server.socket) if not name.startswith("__")})
    proxy.create_connection = conn
    with mock.patch.object(server, "socket", proxy):
        yield conn


class TransmitGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.state = Path(cls.tmp.name)
        server.STATE_DIR = cls.state
        server.settings = {"PASSWORD_HASH": hash_password("twelve chars!!"), "DIREWOLF_CONF": str(cls.state / "direwolf.conf")}
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def call(self, path, data=None, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Cookie"] = self.cookie
            headers["X-CSRF-Token"] = self.csrf
        body = None if data is None else json.dumps(data).encode()
        req = request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, headers=headers)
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

    def send_with(self, text, packet):
        with mock.patch.object(server.system, "unit_state", return_value={"running": True}), \
             mock.patch.object(server.system, "read_conf", return_value=(True, text, "")), \
             fake_kiss_connection() as conn:
            status, _, body = self.call("/api/send", {"kind": "packet", "packet": packet, "authorize_transmission": True})
            return status, body, conn.call_count

    def test_placeholder_detection(self):
        for call in ("", "  ", "N0CALL", "n0call", "N0CALL-7", "n0call-15", "N0CALL*"):
            self.assertTrue(conf.is_placeholder_call(call), call)
        for call in ("N1TEST", "N1TEST-7"):
            self.assertFalse(conf.is_placeholder_call(call), call)
        for text in ("", "# MYCALL N1TEST\n", "MYCALL\n", "MYCALL N0CALL\n", "CHANNEL 0\nMYCALL N1TEST\nCHANNEL 1\nMYCALL N0CALL-2\n"):
            self.assertTrue(conf.transmit_call_problem(text), text)
        self.assertEqual(conf.transmit_call_problem("MYCALL N1TEST-1\n"), "")

    def test_send_refuses_placeholder_or_missing_mycall(self):
        for text in ("KISSPORT 8001\n", "MYCALL\n", "MYCALL N0CALL\n", "MYCALL n0call-7\n",
                     "CHANNEL 0\nMYCALL N1TEST\nCHANNEL 1\nMYCALL N0CALL\n"):
            with self.subTest(text=text):
                status, body, count = self.send_with(text, "N1TEST>APDW18:hello")
                self.assertEqual(status, 409, body)
                self.assertIn("N0CALL", body["error"])
                self.assertEqual(count, 0)

    def test_send_refuses_placeholder_source(self):
        for packet in ("N0CALL>APDW18:hello", "n0call-3>APDW18:hello"):
            status, body, count = self.send_with("MYCALL N1TEST\n", packet)
            self.assertEqual(status, 409, body)
            self.assertEqual(count, 0)
        with mock.patch.object(server.system, "unit_state", return_value={"running": True}), \
             mock.patch.object(server.system, "read_conf", return_value=(True, "MYCALL N0CALL\n", "")), \
             fake_kiss_connection() as conn:
            status, _, _ = self.call("/api/send", {
                "kind": "message", "source": "N1TEST", "addressee": "K1ABC",
                "text": "test", "authorize_transmission": True,
            })
            self.assertEqual(status, 409)
            conn.assert_not_called()

    def test_send_allows_configured_callsign(self):
        status, body, count = self.send_with("MYCALL N1TEST\nPTT /dev/ttyUSB0 RTS\n", "N1TEST>APDW18:hello")
        self.assertEqual(status, 200, body)
        self.assertEqual(count, 1)

    def test_onair_test_not_ready_with_placeholder(self):
        for call in ("", "MYCALL N0CALL", "MYCALL N0CALL-7", "MYCALL N1TEST"):
            text = f"ADEVICE plughw:0,0\n{call}\nPTT /dev/ttyUSB0 RTS\n"
            with mock.patch.object(server.system, "unit_state", return_value={"running": True}), \
                 mock.patch.object(server.system, "linbpq_unit_state", return_value={"running": False}), \
                 mock.patch.object(server.system, "read_conf", return_value=(True, text, "")), \
                 mock.patch.object(server.system, "read_bpq", return_value=("live", "", "")), \
                 mock.patch.object(server.system, "bbs_stats", return_value={}):
                data = server.onair_test_payload()
            self.assertEqual(data["ready_to_transmit"], call == "MYCALL N1TEST", call)

    def test_responder_live_and_transmit_refuse_placeholder(self):
        with tempfile.TemporaryDirectory() as td:
            for mycall, custom in (("", ""), ("N0CALL", ""), ("N0CALL-15", ""), ("N0CALL", "N1TEST-15"), ("N1TEST", "N0CALL-15")):
                with self.subTest(mycall=mycall, custom=custom):
                    sent = []
                    r = responder.Responder(Path(td), lambda: (mycall, 8001), lambda: True,
                                            send_frame=lambda payload, port: sent.append(payload),
                                            ask=lambda messages: "Hello.")
                    r.settings["responder_call"] = custom
                    r.settings["mode"] = "dry-run"
                    with self.assertRaises(responder.ResponderError):
                        r.set_mode("live", responder.LIVE_PHRASE)
                    self.assertEqual(r.settings["mode"], "dry-run")
                    r.settings["mode"] = "live"
                    with self.assertRaises(responder.ResponderError):
                        r._transmit(b"x", 8001)
                    if mycall and not custom:
                        f = {"source": "K1ABC", "destination": "APDW18", "path": [],
                             "info": ax25.aprs_message_info(mycall, "Hello there?", "4")}
                        entry = r.handle_frame(f)
                        self.assertEqual(entry["result"], "skipped")
                    self.assertEqual(sent, [])

    def test_responder_checks_later_mycall_lines(self):
        saved = server._responder
        try:
            server._responder = None
            with mock.patch.dict("os.environ", {"PACKETBEAM_NO_WORKER": "1"}), \
                 mock.patch.object(server.system, "read_conf", return_value=(True, "MYCALL N1TEST\nCHANNEL 1\nMYCALL N0CALL-2\n", "")):
                r = server.get_responder()
                self.assertIn("N0CALL", r.transmit_problem())
        finally:
            server._responder = saved


if __name__ == "__main__":
    unittest.main()

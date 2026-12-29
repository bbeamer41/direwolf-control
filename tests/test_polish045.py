"""Regression tests for the 0.4.5 polish fixes."""
import contextlib
import json
import threading
import types
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock
from urllib import error, request

from packetbeam import server
from packetbeam.auth import hash_password
from pathlib import Path

from packetbeam import bbs

ROOT = Path(__file__).resolve().parents[1]


class SecretRestoreTests(unittest.TestCase):
    current = "PASSWORD=secret1\nUSER=bob,secret2\nUSER=ann,secret3\n"

    def test_unchanged_masks_restore_saved_passwords(self):
        restored, problem = bbs.restore_secrets(bbs.mask_secrets(self.current), self.current)
        self.assertIsNone(problem)
        self.assertEqual(restored, self.current)

    def test_inserted_password_mask_is_refused(self):
        proposed = "PASSWORD=********\nPASSWORD=********\nUSER=bob,********\n"
        restored, problem = bbs.restore_secrets(proposed, self.current)
        self.assertIsNotNone(problem)
        self.assertNotIn("secret2", restored.splitlines()[1])
        self.assertNotIn("PASSWORD=secret1", restored)

    def test_reordered_users_keep_their_own_passwords(self):
        proposed = "USER=ann,********\nUSER=bob,********\nPASSWORD=********\n"
        restored, problem = bbs.restore_secrets(proposed, self.current)
        self.assertIsNone(problem)
        self.assertEqual(restored, "USER=ann,secret3\nUSER=bob,secret2\nPASSWORD=secret1\n")

    def test_unknown_masked_user_is_refused(self):
        restored, problem = bbs.restore_secrets("USER=carol,********\n", self.current)
        self.assertIsNotNone(problem)
        self.assertNotIn("secret", restored)

    def test_control_characters_are_rejected(self):
        issues = bbs.validate_bpq("NODECALL=N0CALL-7\nNODEALIAS=NODE\x07\n")
        self.assertTrue(any(i["level"] == "error" and "control character" in i["message"] for i in issues))
        clean = bbs.validate_bpq("NODECALL=N0CALL-7\n")
        self.assertFalse(any("control character" in i["message"] for i in clean))


class UninstallTests(unittest.TestCase):
    def test_uninstall_removes_packetbeam_program_files(self):
        text = (ROOT / "scripts/uninstall.sh").read_text()
        self.assertIn("rm -rf /opt/packetbeam /usr/local/lib/packetbeam", text)
        self.assertNotIn("rm -rf /etc/packetbeam", text.split("PURGE")[0])


class SendPttTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        server.settings = {"PASSWORD_HASH": hash_password("twelve chars!!")}

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def call(self, path, data, cookie=None, csrf=None):
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-CSRF-Token"] = csrf
        req = request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(data).encode(), headers=headers)
        try:
            with request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.headers, json.loads(resp.read().decode())
        except error.HTTPError as exc:
            return exc.code, exc.headers, json.loads(exc.read().decode())

    def test_message_and_packet_require_active_ptt(self):
        status, headers, body = self.call("/api/login", {"password": "twelve chars!!"})
        self.assertEqual(status, 200)
        cookie = headers.get("Set-Cookie").split(";", 1)[0]
        csrf = body["csrf"]
        requests = [
            {"kind": "message", "source": "N1TEST-7", "addressee": "N1TEST", "text": "Hello", "authorize_transmission": True},
            {"kind": "packet", "packet": "N1TEST-7>APDW18:hello", "authorize_transmission": True},
        ]
        for data in requests:
            sent = []
            sock = mock.MagicMock()
            sock.__enter__.return_value = sock
            sock.sendall.side_effect = sent.append
            proxy = types.SimpleNamespace(create_connection=mock.MagicMock(return_value=sock))
            with mock.patch.object(server, "socket", proxy), \
                 mock.patch.object(server.system, "unit_state", return_value={"running": True}), \
                 mock.patch.object(server.system, "read_conf", return_value=(True, "MYCALL N1TEST-7\n#PTT /dev/ttyUSB0 RTS\nKISSPORT 8001\n", "")):
                status, _, body = self.call("/api/send", data, cookie, csrf)
            self.assertEqual(status, 409, body)
            self.assertIn("PTT", body["error"])
            self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()

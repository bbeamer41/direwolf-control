import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request

from direwolf_control import server
from direwolf_control.auth import hash_password


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.state = Path(cls.tmp.name)
        server.STATE_DIR = cls.state
        server.settings = {"PASSWORD_HASH": hash_password("twelve chars!!"), "DIREWOLF_CONF": str(cls.state / "direwolf.conf")}
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.tmp.cleanup()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def call(self, path, data=None, cookie=None, csrf=None, method=None):
        headers = {}
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-CSRF-Token"] = csrf
        req = request.Request(self.url(path), data=body, headers=headers, method=method or ("POST" if data is not None else "GET"))
        try:
            with request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.headers, resp.read()
        except error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    def login(self):
        status, headers, body = self.call("/api/login", {"password": "twelve chars!!"})
        self.assertEqual(status, 200)
        cookie = headers.get("Set-Cookie").split(";", 1)[0]
        csrf = json.loads(body)["csrf"]
        return cookie, csrf, headers.get("Set-Cookie")

    def test_login_page_and_unauth_and_headers(self):
        status, headers, body = self.call("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Direwolf Control", body)
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("frame-ancestors 'none'", headers.get("Content-Security-Policy"))
        status, _, _ = self.call("/api/status")
        self.assertEqual(status, 401)

    def test_cookie_flags_and_csrf(self):
        cookie, csrf, raw = self.login()
        self.assertIn("HttpOnly", raw)
        self.assertIn("SameSite=Strict", raw)
        status, _, _ = self.call("/api/config/preview", {"content": "MYCALL N0CALL\n"}, cookie=cookie)
        self.assertEqual(status, 403)

    def test_logout_invalidates_session(self):
        cookie, csrf, _ = self.login()
        status, _, _ = self.call("/api/logout", {}, cookie=cookie, csrf=csrf)
        self.assertEqual(status, 200)
        status, _, _ = self.call("/api/status", cookie=cookie)
        self.assertEqual(status, 401)

    def test_wizard_complete_does_not_mark_setup(self):
        marker = self.state / "setup-complete"
        if marker.exists():
            marker.unlink()
        cookie, csrf, _ = self.login()
        status, _, body = self.call("/api/wizard/complete", {}, cookie=cookie, csrf=csrf)
        self.assertEqual(status, 409)
        self.assertFalse(marker.exists())

    def test_save_uses_mock_and_marks_setup(self):
        marker = self.state / "setup-complete"
        if marker.exists():
            marker.unlink()
        cookie, csrf, _ = self.login()
        with mock.patch.object(server.system, "read_conf", return_value=(True, "MYCALL N0CALL\n", "")), \
             mock.patch.object(server.system, "write_conf", return_value=(True, "direwolf.conf.20261229-080000")) as write, \
             mock.patch.object(server.system, "unit_state", return_value={"running": False, "installed": True}):
            status, _, body = self.call(
                "/api/config/save",
                {"content": "MYCALL N0CALL\n", "confirm": True},
                cookie=cookie,
                csrf=csrf,
            )
        self.assertEqual(status, 200, body)
        write.assert_called_once()
        self.assertTrue(marker.exists())

    def test_service_requires_confirm_and_does_not_call_systemctl(self):
        cookie, csrf, _ = self.login()
        with mock.patch.object(server.system, "service_action") as action:
            status, _, _ = self.call("/api/service", {"action": "start", "confirm": False}, cookie=cookie, csrf=csrf)
            self.assertEqual(status, 400)
            action.assert_not_called()

    def test_send_requires_authorization_and_running(self):
        cookie, csrf, _ = self.login()
        status, _, _ = self.call("/api/send", {"kind": "packet", "packet": "N0CALL>APRS:hi"}, cookie=cookie, csrf=csrf)
        self.assertEqual(status, 400)
        with mock.patch.object(server.system, "unit_state", return_value={"running": False}):
            status, _, _ = self.call(
                "/api/send",
                {"kind": "packet", "packet": "N0CALL>APRS:hi", "authorize_transmission": True},
                cookie=cookie,
                csrf=csrf,
            )
        self.assertEqual(status, 409)

    def test_form_newline_rejected(self):
        cookie, csrf, _ = self.login()
        with mock.patch.object(server.system, "read_conf", return_value=(True, "MYCALL N0CALL\n", "")):
            status, _, body = self.call(
                "/api/forms/preview",
                {"lines": {"MYCALL": ["MYCALL N0CALL\nPTT /dev/ttyUSB0 RTS"]}},
                cookie=cookie,
                csrf=csrf,
            )
        self.assertEqual(status, 400, body)


if __name__ == "__main__":
    unittest.main()

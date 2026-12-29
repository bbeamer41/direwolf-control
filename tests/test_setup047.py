"""First-run setup: starter configuration, wizard steps, and missing Dire Wolf."""
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request

from packetbeam import conf, server
from packetbeam.auth import hash_password

ROOT = Path(__file__).resolve().parents[1]


class StarterConfigTests(unittest.TestCase):
    def test_defaults_are_complete_and_receive_only(self):
        text = conf.starter_config()
        for line in ("MYCALL N0CALL", "MODEM 1200", "KISSPORT 8001", "AGWPORT 0"):
            self.assertIn(line + "\n", text)
        active = conf.active_directives(text)
        for name in ("PTT", "PBEACON", "OBEACON", "TBEACON", "CBEACON", "DIGIPEAT", "IGSERVER", "IGLOGIN", "IGTXVIA"):
            self.assertNotIn(name, active)
        self.assertFalse(any(i.level == "error" for i in conf.validate(text)))

    def test_answers_are_used(self):
        text = conf.starter_config("n0call-7", "9600", "plughw:CARD=Device,DEV=0", "/dev/ttyUSB0 RTS")
        self.assertIn("MYCALL N0CALL-7\n", text)
        self.assertIn("MODEM 9600\n", text)
        self.assertIn("ADEVICE plughw:CARD=Device,DEV=0\n", text)
        self.assertIn("PTT /dev/ttyUSB0 RTS\n", text)


class SetupHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        self.conf_file = self.state / "direwolf.conf"
        self.old_state = server.STATE_DIR
        self.old_settings = server.settings
        server.STATE_DIR = self.state
        server.settings = {"PASSWORD_HASH": hash_password("twelve chars!!"), "DIREWOLF_CONF": str(self.conf_file)}
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]

        def read_conf():
            if self.conf_file.exists():
                return True, self.conf_file.read_text(), ""
            return False, "", ""

        def write_conf(text):
            self.conf_file.write_text(text)
            return True, "direwolf.conf.20261229-120000"

        self.patches = [
            mock.patch.object(server.system, "read_conf", side_effect=read_conf),
            mock.patch.object(server.system, "write_conf", side_effect=write_conf),
            mock.patch.object(server.system, "list_backups", return_value=[]),
        ]
        for patch in self.patches:
            patch.start()
        self.cookie, self.csrf = self.login()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        server.STATE_DIR = self.old_state
        server.settings = self.old_settings
        self.tmp.cleanup()

    def call(self, path, data=None, auth=True):
        headers = {}
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        if auth and getattr(self, "cookie", None):
            headers["Cookie"] = self.cookie
            headers["X-CSRF-Token"] = self.csrf
        req = request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, headers=headers,
                              method="POST" if data is not None else "GET")
        try:
            with request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def login(self):
        headers = {"Content-Type": "application/json"}
        req = request.Request(f"http://127.0.0.1:{self.port}/api/login",
                              data=json.dumps({"password": "twelve chars!!"}).encode(), headers=headers)
        with request.urlopen(req, timeout=5) as resp:
            cookie = resp.headers.get("Set-Cookie").split(";", 1)[0]
            return cookie, json.loads(resp.read())["csrf"]

    def test_wizard_preview_builds_starter_when_file_is_missing(self):
        status, data = self.call("/api/forms/preview", {"lines": {
            "MYCALL": ["MYCALL N0CALL-7"],
            "MODEM": ["MODEM 1200"],
            "ADEVICE": ["ADEVICE plughw:CARD=Device,DEV=0"],
        }})
        self.assertEqual(status, 200)
        self.assertFalse(data["exists"])
        self.assertTrue(data["starter"])
        self.assertFalse(data["unchanged"])
        content = data["content"]
        for line in ("MYCALL N0CALL-7", "MODEM 1200", "ADEVICE plughw:CARD=Device,DEV=0", "KISSPORT 8001", "AGWPORT 0"):
            self.assertIn(line + "\n", content)
        self.assertNotIn("\nPTT ", "\n" + content)
        self.assertIn("+MYCALL N0CALL-7", data["diff"])
        self.assertIn("+KISSPORT 8001", data["diff"])
        self.assertEqual(data["errors"], 0)
        self.assertFalse(self.conf_file.exists())

    def test_wizard_preview_without_answers_uses_placeholder(self):
        status, data = self.call("/api/forms/preview", {"lines": {}})
        self.assertEqual(status, 200)
        self.assertIn("MYCALL N0CALL\n", data["content"])
        self.assertIn("MODEM 1200\n", data["content"])
        self.assertFalse(data["unchanged"])

    def test_wizard_preview_rejects_invalid_callsign_for_new_file(self):
        status, data = self.call("/api/forms/preview", {"lines": {"MYCALL": ["MYCALL bad call!"]}})
        self.assertEqual(status, 400)
        self.assertIn("not a valid callsign", data["error"])

    def test_existing_file_is_edited_not_replaced_by_starter(self):
        self.conf_file.write_text("# keep me\nMYCALL N0CALL\nPTT /dev/ttyUSB0 RTS\n")
        status, data = self.call("/api/forms/preview", {"lines": {"MYCALL": ["MYCALL N0CALL-2"]}})
        self.assertEqual(status, 200)
        self.assertTrue(data["exists"])
        self.assertFalse(data["starter"])
        self.assertIn("# keep me", data["content"])
        self.assertIn("PTT /dev/ttyUSB0 RTS", data["content"])
        self.assertIn("MYCALL N0CALL-2", data["content"])
        self.assertNotIn("created by the PacketBeam setup wizard", data["content"])

    def test_starter_button_endpoint_uses_detected_audio_and_no_ptt(self):
        digirig = {"suggested_adevice": "plughw:CARD=Device,DEV=0", "suggested_ptt": "/dev/ttyUSB0 RTS"}
        with mock.patch.object(server.system, "alsa_devices", return_value={}), \
                mock.patch.object(server.system, "usb_devices", return_value=[]), \
                mock.patch.object(server.system, "serial_candidates", return_value=[]), \
                mock.patch.object(server.system, "detect_digirig", return_value=digirig):
            status, data = self.call("/api/config/starter", {})
        self.assertEqual(status, 200)
        self.assertIn("ADEVICE plughw:CARD=Device,DEV=0\n", data["content"])
        self.assertIn("MYCALL N0CALL\n", data["content"])
        self.assertNotIn("\nPTT ", "\n" + data["content"])
        self.assertFalse(self.conf_file.exists())

    def test_starter_requires_login(self):
        status, _ = self.call("/api/config/starter", {}, auth=False)
        self.assertEqual(status, 401)

    def test_saving_starter_creates_file_and_finishes_setup_without_direwolf(self):
        _, preview = self.call("/api/forms/preview", {"lines": {"MYCALL": ["MYCALL N0CALL-7"]}})
        status, session = self.call("/api/session")
        self.assertFalse(session["setup_complete"])
        installed = {"installed": False, "running": False}
        with mock.patch.object(server.system, "unit_state", return_value=installed):
            status, saved = self.call("/api/config/save", {"content": preview["content"], "confirm": True})
        self.assertEqual(status, 200, saved)
        self.assertTrue(saved["setup_complete"])
        self.assertIn("isn't installed", saved["message"])
        self.assertIn("sudo apt install direwolf", saved["message"])
        self.assertEqual(self.conf_file.read_text(), preview["content"])
        _, session = self.call("/api/session")
        self.assertTrue(session["setup_complete"])

    def test_status_reports_missing_configuration(self):
        state = {"installed": False, "running": False, "active_state": "inactive"}
        with mock.patch.object(server.system, "unit_state", return_value=dict(state)):
            status, data = self.call("/api/status")
        self.assertEqual(status, 200)
        self.assertFalse(data["conf_exists"])
        self.assertEqual(data["summary"], "Dire Wolf isn't installed on this machine.")


class FrontendSetupTests(unittest.TestCase):
    def test_wizard_has_no_password_step(self):
        js = (ROOT / "packetbeam/static/app.js").read_text()
        self.assertIn("function wizardStepsFor(mode)", js)
        self.assertIn('engine: "Packet engine"', js)
        self.assertNotIn("Password", js.split("const WIZ_LABELS = {")[1].split("};")[0])
        self.assertNotIn("wiz-new", js)
        self.assertNotIn("wiz-current", js)

    def test_pages_have_install_notice_and_starter_button(self):
        html = (ROOT / "packetbeam/static/index.html").read_text()
        self.assertEqual(html.count("dw-missing"), 3)
        self.assertIn('id="conf-starter"', html)
        js = (ROOT / "packetbeam/static/app.js").read_text()
        self.assertIn("sudo apt install direwolf", js)
        self.assertIn("will not start Dire Wolf automatically", js)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_javascript_syntax(self):
        subprocess.run(["node", "--check", str(ROOT / "packetbeam/static/app.js")], check=True)


if __name__ == "__main__":
    unittest.main()

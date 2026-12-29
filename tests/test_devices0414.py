"""Checks before starting Dire Wolf, the starter sound device, and signed-out polling."""
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib import error, request

from packetbeam.auth import hash_password
from pathlib import Path
from unittest import mock

from packetbeam import conf, devices, responder, server

ALIEN_CAPTURE = {
    "capture": [
        {"card": 1, "card_id": "sofhdadsp", "card_name": "sof-hda-dsp", "device": 0, "device_name": "HDA Analog (*)",
         "alsa": "plughw:1,0", "alsa_by_id": "plughw:CARD=sofhdadsp,DEV=0"},
        {"card": 1, "card_id": "sofhdadsp", "card_name": "sof-hda-dsp", "device": 6, "device_name": "DMIC (*)",
         "alsa": "plughw:1,6", "alsa_by_id": "plughw:CARD=sofhdadsp,DEV=6"},
    ],
    "playback": [
        {"card": 0, "card_id": "NVidia", "card_name": "HDA NVidia", "device": 3, "device_name": "HDMI 0",
         "alsa": "plughw:0,3", "alsa_by_id": "plughw:CARD=NVidia,DEV=3"},
    ],
}
STARTER_NO_AUDIO = conf.starter_config("N0CALL", "1200", "", "")


class AudioProblemTests(unittest.TestCase):
    def test_missing_adevice_with_sound_server_default_is_explained(self):
        problem = devices.audio_problem(STARTER_NO_AUDIO, ALIEN_CAPTURE, server_default=True)
        self.assertIn("no ADEVICE line", problem)
        self.assertIn("PipeWire", problem)
        self.assertIn("Audio page", problem)

    def test_missing_adevice_without_sound_server_is_allowed(self):
        self.assertEqual(devices.audio_problem(STARTER_NO_AUDIO, ALIEN_CAPTURE, server_default=False), "")

    def test_default_name_is_refused_with_sound_server(self):
        self.assertIn("desktop sound server", devices.audio_problem("ADEVICE default\n", ALIEN_CAPTURE, True))
        self.assertIn("desktop sound server", devices.audio_problem("ADEVICE pulse\n", ALIEN_CAPTURE, False))

    def test_existing_named_card_is_fine(self):
        self.assertEqual(devices.audio_problem("ADEVICE plughw:CARD=sofhdadsp,DEV=0\n", ALIEN_CAPTURE, True), "")
        self.assertEqual(devices.audio_problem("ADEVICE plughw:1,0\n", ALIEN_CAPTURE, True), "")
        self.assertEqual(devices.audio_problem("ADEVICE plughw:sofhdadsp,0\n", ALIEN_CAPTURE, True), "")

    def test_missing_card_is_explained(self):
        problem = devices.audio_problem("ADEVICE plughw:CARD=Device,DEV=0\n", ALIEN_CAPTURE, True)
        self.assertIn('"device"', problem)
        self.assertIn("not connected", problem)
        problem = devices.audio_problem("ADEVICE plughw:3,0\n", ALIEN_CAPTURE, True)
        self.assertIn("card 3", problem)

    def test_no_listed_devices_does_not_block(self):
        self.assertEqual(devices.audio_problem("ADEVICE plughw:CARD=Device,DEV=0\n", {"capture": [], "playback": []}, True), "")


class PttTests(unittest.TestCase):
    def test_missing_ptt_device(self):
        problem = devices.ptt_problem("PTT /dev/does-not-exist-packetbeam RTS\n")
        self.assertIn("/dev/does-not-exist-packetbeam", problem)
        self.assertIn("does not exist", problem)

    def test_no_ptt_or_cm108_is_fine(self):
        self.assertEqual(devices.ptt_problem("MYCALL N0CALL\n"), "")
        self.assertEqual(devices.ptt_problem("PTT CM108\n"), "")

    def test_has_active_ptt(self):
        self.assertFalse(devices.has_active_ptt(STARTER_NO_AUDIO))
        self.assertFalse(devices.has_active_ptt("#PTT /dev/ttyUSB0 RTS\n"))
        self.assertTrue(devices.has_active_ptt("PTT /dev/ttyUSB0 RTS\n"))


class StarterTests(unittest.TestCase):
    def test_starter_without_audio_warns_about_default(self):
        self.assertIn("PipeWire", STARTER_NO_AUDIO)
        self.assertNotIn("ADEVICE", conf.active_directives(STARTER_NO_AUDIO))

    def test_suggested_audio_skips_hdmi_and_uses_first_capture(self):
        with mock.patch.object(server.system, "alsa_devices", return_value=ALIEN_CAPTURE), \
             mock.patch.object(server.system, "usb_devices", return_value=[]), \
             mock.patch.object(server.system, "serial_candidates", return_value=[]):
            self.assertEqual(server.suggested_audio(), "plughw:CARD=sofhdadsp,DEV=0")

    def test_suggested_audio_prefers_digirig(self):
        with mock.patch.object(server.system, "alsa_devices", return_value=ALIEN_CAPTURE), \
             mock.patch.object(server.system, "usb_devices", return_value=[]), \
             mock.patch.object(server.system, "serial_candidates", return_value=[]), \
             mock.patch.object(server.system, "detect_digirig", return_value={"suggested_adevice": "plughw:CARD=Device,DEV=0"}):
            self.assertEqual(server.suggested_audio(), "plughw:CARD=Device,DEV=0")


class StartFailureTests(unittest.TestCase):
    def test_failed_start_reports_direwolf_reason(self):
        logs = [
            "2026-12-29T15:10:20-06:00 host direwolf[1]: Reading config file /etc/direwolf.conf",
            "2026-12-29T15:10:20-06:00 host direwolf[1]: Could not open audio device default for input",
            "2026-12-29T15:10:20-06:00 host direwolf[1]: Pointless to continue without audio device.",
        ]
        with mock.patch.object(server.system, "unit_state", return_value={"active_state": "failed"}), \
             mock.patch.object(server, "recent_log_lines", return_value=logs):
            message = server.wait_for_start_failure(0)
        self.assertIn("then stopped with an error", message)
        self.assertIn("Pointless to continue", message)
        self.assertIn("journalctl -u direwolf", message)

    def test_running_start_is_not_a_failure(self):
        with mock.patch.object(server.system, "unit_state", return_value={"active_state": "active"}):
            self.assertEqual(server.wait_for_start_failure(0), "")


class PollingTests(unittest.TestCase):
    def test_signed_out_page_stops_polling(self):
        source = (Path(__file__).resolve().parents[1] / "packetbeam" / "static" / "app.js").read_text()
        start = source.index("function showLogin()")
        body = source[start:source.index("\n}", start)]
        self.assertIn("clearInterval(respState.liveTimer)", body)
        self.assertIn("clearInterval(respState.timer)", body)


class StartHttpTests(unittest.TestCase):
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

    def call(self, path, data=None, cookie=None, csrf=None):
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-CSRF-Token"] = csrf
        req = request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(data or {}).encode(), headers=headers, method="POST")
        try:
            with request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.headers, json.loads(resp.read())
        except error.HTTPError as exc:
            return exc.code, exc.headers, json.loads(exc.read())

    def login(self):
        status, headers, body = self.call("/api/login", {"password": "twelve chars!!"})
        self.assertEqual(status, 200)
        return headers.get("Set-Cookie").split(";", 1)[0], body["csrf"]

    def start(self, text, exists=True, extra=None):
        cookie, csrf = self.login()
        body = {"action": "start", "confirm": True}
        body.update(extra or {})
        with mock.patch.object(server.system, "unit_state", return_value={"installed": True, "running": False, "active_state": "inactive"}), \
             mock.patch.object(server.system, "read_conf", return_value=(exists, text, "")), \
             mock.patch.object(server.system, "alsa_devices", return_value=ALIEN_CAPTURE), \
             mock.patch.object(server.devices, "sound_server_default", return_value=True), \
             mock.patch.object(server.system, "service_action", return_value=(True, "Dire Wolf start requested.")) as action, \
             mock.patch.object(server, "wait_for_start_failure", return_value=""), \
             mock.patch.object(server, "status_payload", return_value={}):
            status, _, data = self.call("/api/service", body, cookie, csrf)
        return status, data, action

    def test_start_refused_when_starter_has_no_sound_device(self):
        status, data, action = self.start(STARTER_NO_AUDIO)
        self.assertEqual(status, 409, data)
        self.assertIn("Dire Wolf was not started", data["error"])
        self.assertIn("no ADEVICE line", data["error"])
        action.assert_not_called()

    def test_start_refused_when_sound_card_is_missing(self):
        status, data, action = self.start("ADEVICE plughw:CARD=Device,DEV=0\nMYCALL N0CALL\n")
        self.assertEqual(status, 409, data)
        self.assertIn("not connected", data["error"])
        action.assert_not_called()

    def test_start_refused_when_config_is_missing(self):
        status, data, action = self.start("", exists=False)
        self.assertEqual(status, 409, data)
        self.assertIn("does not exist", data["error"])
        action.assert_not_called()

    def test_start_allowed_with_existing_card(self):
        status, data, action = self.start("ADEVICE plughw:CARD=sofhdadsp,DEV=0\nMYCALL N0CALL\n")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["message"], "Dire Wolf started.")
        action.assert_called_once_with("start")

    def test_start_reports_direwolf_exiting_after_launch(self):
        cookie, csrf = self.login()
        with mock.patch.object(server.system, "unit_state", return_value={"installed": True, "running": False, "active_state": "inactive"}), \
             mock.patch.object(server.system, "read_conf", return_value=(True, "ADEVICE plughw:1,0\nMYCALL N0CALL\n", "")), \
             mock.patch.object(server.system, "alsa_devices", return_value=ALIEN_CAPTURE), \
             mock.patch.object(server.system, "service_action", return_value=(True, "Dire Wolf start requested.")), \
             mock.patch.object(server, "wait_for_start_failure", return_value="Dire Wolf started and then stopped with an error, so it is not running."), \
             mock.patch.object(server, "status_payload", return_value={}):
            status, _, data = self.call("/api/service", {"action": "start", "confirm": True}, cookie, csrf)
        self.assertEqual(status, 500, data)
        self.assertIn("stopped with an error", data["message"])

    def test_wizard_starter_gets_a_sound_device_when_none_was_sent(self):
        cookie, csrf = self.login()
        with mock.patch.object(server.system, "read_conf", return_value=(False, "", "")), \
             mock.patch.object(server.system, "alsa_devices", return_value=ALIEN_CAPTURE), \
             mock.patch.object(server.system, "usb_devices", return_value=[]), \
             mock.patch.object(server.system, "serial_candidates", return_value=[]):
            status, _, data = self.call("/api/forms/preview", {"lines": {"MYCALL": ["MYCALL N0CALL"]}}, cookie, csrf)
        self.assertEqual(status, 200, data)
        self.assertIn("ADEVICE plughw:CARD=sofhdadsp,DEV=0", data["content"])

    def test_live_mode_requires_ptt(self):
        cookie, csrf = self.login()
        server._responder = None
        with mock.patch.dict("os.environ", {"PACKETBEAM_NO_WORKER": "1"}), \
             mock.patch.object(server.system, "unit_state", return_value={"running": True, "installed": True}), \
             mock.patch.object(server.system, "read_conf", return_value=(True, "MYCALL N1TEST-7\nKISSPORT 8001\n", "")):
            status, _, data = self.call("/api/responder/mode", {"mode": "live", "confirmation": responder.LIVE_PHRASE}, cookie, csrf)
        server._responder = None
        self.assertEqual(status, 400, data)
        self.assertIn("PTT", data["error"])
        self.assertIn("Live mode was not enabled", data["error"])


if __name__ == "__main__":
    unittest.main()

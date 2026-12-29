"""Tests for v0.4.15: per-machine Packet engine and Radio's built-in TNC mode."""

import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request

from packetbeam import bbs, engine, server
from packetbeam.auth import hash_password


class EngineSettingsTests(unittest.TestCase):
    def test_defaults_to_direwolf_when_file_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            loaded = engine.load_settings(Path(tmp))
            self.assertEqual(loaded["mode"], "direwolf")
            self.assertFalse(loaded["kiss_helper_enabled"])
            self.assertEqual(loaded["baud"], 9600)

    def test_validate_and_save_serial_tnc(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = engine.save_settings(Path(tmp), {
                "mode": "serial_tnc",
                "serial_device": "/dev/ttyUSB0",
                "baud": 9600,
                "radio_model": "tm_d700",
                "kiss_helper_enabled": False,
            })
            self.assertEqual(saved["mode"], "serial_tnc")
            self.assertEqual(saved["serial_device"], "/dev/ttyUSB0")
            reloaded = engine.load_settings(Path(tmp))
            self.assertEqual(reloaded, saved)

    def test_rejects_bad_mode_baud_and_device_paths(self):
        with self.assertRaises(engine.EngineError):
            engine.validate_settings({"mode": "invalid"})
        with self.assertRaises(engine.EngineError):
            engine.validate_settings({"mode": "serial_tnc", "baud": 12345})
        with self.assertRaises(engine.EngineError):
            engine.validate_settings({"mode": "serial_tnc", "serial_device": "/etc/passwd"})
        with self.assertRaises(engine.EngineError):
            engine.validate_settings({"mode": "serial_tnc", "serial_device": "/dev/../etc/passwd"})
        with self.assertRaises(engine.EngineError):
            engine.validate_settings({"mode": "serial_tnc", "serial_device": "/dev/ttyUSB0\nEXTRA"})


class SerialKissBpqTests(unittest.TestCase):
    def test_linbpq_generates_serial_kiss_async_block(self):
        station = bbs.validate_station({
            "engine": "serial_tnc",
            "serial_device": "/dev/ttyUSB0",
            "serial_baud": "9600",
            "radio_model": "tm_d700",
            "node_call": "N0CALL-7",
            "node_alias": "NODE",
            "bbs_call": "N0CALL-11",
            "bbs_alias": "BBS",
            "chat_call": "N0CALL-12",
            "chat_alias": "CHAT",
            "frequency": "145.000",
            "http_port": "8082",
            "telnet_port": "8010",
        })
        cfg = bbs.linbpq_proposal(station)
        self.assertIn("TYPE=ASYNC", cfg)
        self.assertIn("PROTOCOL=KISS", cfg)
        self.assertIn("COMPORT=/dev/ttyUSB0", cfg)
        self.assertIn("SPEED=9600", cfg)
        self.assertIn("CHANNEL=A", cfg)
        self.assertNotIn("IPADDR=127.0.0.1", cfg)
        issues = bbs.validate_bpq(cfg)
        errors = [i for i in issues if i["level"] == "error"]
        self.assertEqual(errors, [], f"Unexpected errors: {errors}")

    def test_validate_bpq_catches_bad_comport_and_missing_speed(self):
        bad = "\n".join([
            "NODECALL=N0CALL-7",
            "PORT",
            " PORTNUM=2",
            " ID=Test",
            " TYPE=ASYNC",
            " PROTOCOL=KISS",
            " COMPORT=/dev/ttyUSB0",
            " TXTAIL=100",
            "ENDPORT",
        ])
        issues = bbs.validate_bpq(bad)
        self.assertTrue(any("SPEED" in i["message"] and i["level"] == "error" for i in issues))

        bad_dev = bad.replace("COMPORT=/dev/ttyUSB0", "COMPORT=/etc/passwd\n SPEED=9600")
        issues2 = bbs.validate_bpq(bad_dev)
        self.assertTrue(any("COMPORT" in i["message"] and i["level"] == "error" for i in issues2))


class EngineHttpTests(unittest.TestCase):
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

        self.dw_state = {
            "installed": False,
            "unit_present": False,
            "running": False,
            "active_state": "failed",
            "enabled": "disabled",
            "version": None,
        }
        self.patches = [
            mock.patch.object(server.system, "unit_state", side_effect=lambda: dict(self.dw_state)),
            mock.patch.object(server.system, "read_conf", return_value=(False, "", "")),
            mock.patch.object(server.system, "read_bpq", return_value=("missing", "", "")),
            mock.patch.object(server.system, "serial_candidates", return_value=[{"path": "/dev/ttyUSB0", "label": "Prolific USB-Serial"}]),
            mock.patch.object(server.system, "alsa_devices", return_value={"capture": [], "playback": []}),
            mock.patch.object(server.system, "usb_devices", return_value=[]),
            mock.patch.object(server.system, "listening_ports", return_value=[]),
            mock.patch.object(server.system, "audio_holders", return_value=""),
            mock.patch.object(server.system, "linbpq_unit_state", return_value={
                "installed": True, "unit_present": True, "running": False,
                "active_state": "inactive", "enabled": "disabled", "version": "6.0.24",
            }),
            mock.patch.object(server.system, "service_action", return_value=(True, "stopped")),
        ]
        for p in self.patches:
            p.start()
        self.cookie, self.csrf = self.login()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        server.STATE_DIR = self.old_state
        server.settings = self.old_settings
        self.tmp.cleanup()

    def login(self):
        req = request.Request(
            f"http://127.0.0.1:{self.port}/api/login",
            data=json.dumps({"password": "twelve chars!!"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with request.urlopen(req, timeout=5) as resp:
            cookie = resp.headers.get("Set-Cookie").split(";", 1)[0]
            return cookie, json.loads(resp.read())["csrf"]

    def call(self, path, data=None, auth=True):
        headers = {}
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        if auth:
            headers["Cookie"] = self.cookie
            headers["X-CSRF-Token"] = self.csrf
        req = request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=body,
            headers=headers,
            method="POST" if data is not None else "GET",
        )
        try:
            with request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_serial_tnc_mode_skips_direwolf_preflight_and_blocks_dw_start(self):
        real_open = os.open
        opened_serial = []

        def guard_open(path, *args, **kwargs):
            if str(path).startswith("/dev/tty") or str(path).startswith("/dev/serial"):
                opened_serial.append(str(path))
            return real_open(path, *args, **kwargs)

        with mock.patch("os.open", side_effect=guard_open),              mock.patch.object(engine, "device_status", return_value=(True, "Serial device /dev/ttyUSB0 is present.")):
            st, saved = self.call("/api/engine", {
                "mode": "serial_tnc",
                "serial_device": "/dev/ttyUSB0",
                "baud": 9600,
                "radio_model": "tm_d700",
                "kiss_helper_enabled": False,
            })
            self.assertEqual(st, 200)
            self.assertTrue(saved["ok"])

            st, status = self.call("/api/status")
            self.assertEqual(st, 200)
            self.assertIn("Kenwood TM-D700", status["summary"])
            self.assertIn("/dev/ttyUSB0", status["summary"])

            st, health = self.call("/api/health")
            self.assertEqual(st, 200)
            names = {c["name"]: c for c in health["checks"]}
            self.assertNotIn("Dire Wolf installed", names)
            self.assertNotIn("Digirig", names)
            self.assertTrue(names["Packet engine"]["ok"])
            self.assertTrue(names["Serial TNC device"]["ok"])

            # Dire Wolf start/restart must be refused in serial_tnc mode.
            st, res = self.call("/api/service", {"action": "start", "confirm": True})
            self.assertEqual(st, 409)
            self.assertIn("not used", res["error"])

            # Wizard complete works without direwolf.conf in serial_tnc mode.
            st, wiz = self.call("/api/wizard/complete", {})
            self.assertEqual(st, 200)
            self.assertTrue(wiz["setup_complete"])

            # BBS preview generates serial KISS bpq32.cfg and skips Dire Wolf.
            st, prev = self.call("/api/bbs/preview", {
                "node_call": "N0CALL-7",
                "node_alias": "NODE",
                "bbs_call": "N0CALL-11",
                "bbs_alias": "BBS",
                "chat_call": "N0CALL-12",
                "chat_alias": "CHAT",
                "frequency": "145.000",
                "http_port": "8082",
                "telnet_port": "8010",
            })
            self.assertEqual(st, 200)
            self.assertTrue(prev["direwolf"]["skipped"])
            self.assertIn("COMPORT=/dev/ttyUSB0", prev["linbpq"]["content"])
            self.assertIn("SPEED=9600", prev["linbpq"]["content"])

            # Zero serial ports were opened during any of the above.
            self.assertEqual(opened_serial, [])

    def test_transmit_guards_and_kiss_helper_opt_in(self):
        self.call("/api/engine", {
            "mode": "serial_tnc",
            "serial_device": "/dev/ttyUSB0",
            "baud": 9600,
            "radio_model": "tm_d700",
            "kiss_helper_enabled": False,
        })
        # Send is refused in serial_tnc mode.
        st, res = self.call("/api/send", {
            "kind": "message",
            "source": "W1AW-7",
            "addressee": "W1AW",
            "text": "hi",
            "authorize_transmission": True,
        })
        self.assertEqual(st, 409)
        self.assertIn("LinBPQ", res["error"])

        # Responder Live mode is refused in serial_tnc mode.
        st, res = self.call("/api/responder/mode", {"mode": "live", "confirmation": "GO LIVE"})
        self.assertEqual(st, 409)

        # Enter KISS helper is refused without confirmation and while disabled.
        st, res = self.call("/api/engine/enter-kiss", {"confirm": False})
        self.assertEqual(st, 400)
        st, res = self.call("/api/engine/enter-kiss", {"confirm": True})
        self.assertEqual(st, 409)
        self.assertIn("turned off by default", res["error"])

        # TH-D74 refuses terminal KISS command even if helper is enabled.
        self.call("/api/engine", {
            "mode": "serial_tnc",
            "serial_device": "/dev/ttyUSB0",
            "baud": 9600,
            "radio_model": "th_d74",
            "kiss_helper_enabled": True,
        })
        st, res = self.call("/api/engine/enter-kiss", {"confirm": True})
        self.assertEqual(st, 409)
        self.assertIn("menu", res["error"])

        # None / monitor-only mode also blocks send and responder live.
        self.call("/api/engine", {"mode": "none"})
        st, _ = self.call("/api/send", {"kind": "test", "authorize_transmission": True})
        self.assertEqual(st, 409)
        st, _ = self.call("/api/responder/mode", {"mode": "live", "confirmation": "GO LIVE"})
        self.assertEqual(st, 409)


if __name__ == "__main__":
    unittest.main()

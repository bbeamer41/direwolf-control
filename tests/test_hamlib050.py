"""Tests for v0.5.0 Hamlib support, using a mock rigctld and fake rigctl output.

No serial port is opened and no real rigctld or radio is used.
"""
import json
import os
import socket
import socketserver
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

from packetbeam import conf, devices, hamlib

RIGCTL_LIST = """ Rig #  Mfg                    Model                   Version         Status      Macro
     1  Hamlib                 Dummy                   20240709.0      Stable      RIG_MODEL_DUMMY
     2  Hamlib                 NET rigctl              20240418.0      Stable      RIG_MODEL_NETRIGCTL
  2026  Kenwood                TM-D700                 20231001.1      Stable      RIG_MODEL_TMD700
  3073  Icom                   IC-7300                 20250107.14     Stable      RIG_MODEL_IC7300
  9999  Some Long Manufacturer Name  Odd Model         20200101.0      Beta        RIG_MODEL_ODD
"""


class MockRig(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class MockHandler(socketserver.StreamRequestHandler):
    def handle(self):
        rig = self.server.rig
        while True:
            line = self.rfile.readline()
            if not line:
                return
            cmd = line.decode().strip()
            rig["seen"].append(cmd)
            verb = cmd.split(" ")[0]
            if verb == "f":
                reply = f"{rig['freq']}\n"
            elif verb == "m":
                reply = "FM\n15000\n"
            elif verb == "t":
                reply = rig.get("ptt_reply", "0\n")
            elif verb == "F":
                if rig.get("fail_set"):
                    reply = "RPRT -9\n"
                else:
                    rig["freq"] = int(cmd.split()[1])
                    reply = "RPRT 0\n"
            else:
                reply = "RPRT -1\n"
            self.wfile.write(reply.encode())
            self.wfile.flush()


class MockRigctld:
    def __init__(self, **rig):
        self.server = MockRig(("127.0.0.1", 0), MockHandler)
        self.server.rig = {"freq": 144390000, "seen": [], **rig}
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class ModelListTests(unittest.TestCase):
    def test_parse_fixed_columns(self):
        models = hamlib.parse_model_list(RIGCTL_LIST)
        by_id = {m["id"]: m for m in models}
        self.assertEqual(len(models), 5)
        self.assertEqual(by_id[2026]["manufacturer"], "Kenwood")
        self.assertEqual(by_id[2026]["model"], "TM-D700")
        self.assertEqual(by_id[2]["model"], "NET rigctl")
        self.assertEqual(by_id[3073]["model"], "IC-7300")
        self.assertIn("2026: Kenwood TM-D700", by_id[2026]["label"])

    def test_real_rigctl_list_if_available(self):
        if not hamlib.rigctl_path():
            self.skipTest("rigctl not installed")
        models, problem = hamlib.list_models()
        self.assertEqual(problem, "")
        self.assertTrue(any(m["id"] == 2026 and "D700" in m["model"] for m in models))

    def test_missing_hamlib_explains_install(self):
        with mock.patch.object(hamlib, "rigctl_path", return_value=None):
            models, problem = hamlib.list_models()
        self.assertEqual(models, [])
        self.assertIn("not installed", problem)
        self.assertIn("sudo apt install libhamlib-utils", problem)


class SettingsTests(unittest.TestCase):
    def test_round_trip_and_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(hamlib.load_settings(Path(tmp)), hamlib.DEFAULTS)
            saved = hamlib.save_settings(Path(tmp), {"model": "2026", "device": "/dev/serial/by-id/usb-x", "baud": "9600"})
            self.assertEqual(saved, {"model": 2026, "device": "/dev/serial/by-id/usb-x", "baud": 9600})
            self.assertEqual(hamlib.load_settings(Path(tmp)), saved)

    def test_rejects_bad_values(self):
        models = hamlib.parse_model_list(RIGCTL_LIST)
        for bad in ({"model": "abc"}, {"model": 1234}, {"device": "/etc/passwd"}, {"device": "/dev/../etc/x"},
                    {"device": "/dev/ttyUSB0; rm"}, {"baud": 1234}):
            with self.subTest(bad=bad), self.assertRaises(hamlib.HamlibError):
                hamlib.validate_settings(bad, models)

    def test_device_status_does_not_open(self):
        with mock.patch("os.open", side_effect=AssertionError("opened a device")):
            ok, msg = hamlib.device_status("/dev/does-not-exist-packetbeam")
        self.assertFalse(ok)
        self.assertIn("not connected", msg)


class RigctldClientTests(unittest.TestCase):
    def test_read_radio(self):
        rig = MockRigctld()
        try:
            data = hamlib.read_radio(rig.port)
        finally:
            rig.close()
        self.assertTrue(data["reachable"])
        self.assertEqual(data["frequency_hz"], 144390000)
        self.assertEqual(data["frequency_mhz"], "144.39")
        self.assertEqual(data["mode"], "FM")
        self.assertEqual(data["ptt"], False)
        self.assertEqual(set(rig.server.rig["seen"]), {"f", "m", "t"})

    def test_ptt_not_supported(self):
        rig = MockRigctld(ptt_reply="RPRT -11\n")
        try:
            data = hamlib.read_radio(rig.port)
        finally:
            rig.close()
        self.assertIsNone(data["ptt"])
        self.assertIn("Not reported", data["ptt_text"])

    def test_set_frequency(self):
        rig = MockRigctld()
        try:
            ok, msg = hamlib.set_frequency(145000000, rig.port)
            data = hamlib.read_radio(rig.port)
        finally:
            rig.close()
        self.assertTrue(ok, msg)
        self.assertIn("Nothing was transmitted", msg)
        self.assertEqual(data["frequency_hz"], 145000000)
        self.assertNotIn("T 1", rig.server.rig["seen"])

    def test_set_frequency_rejected(self):
        rig = MockRigctld(fail_set=True)
        try:
            ok, msg = hamlib.set_frequency(145000000, rig.port)
        finally:
            rig.close()
        self.assertFalse(ok)
        self.assertIn("rejected by the radio", msg)

    def test_not_running(self):
        data = hamlib.read_radio(free_port(), timeout=1)
        self.assertFalse(data["reachable"])
        self.assertIn("Could not connect to rigctld", data["error"])

    def test_never_sends_set_ptt(self):
        rig = MockRigctld()
        try:
            with socket.create_connection(("127.0.0.1", rig.port)) as sock:
                for bad in ("T 1", "\\set_ptt 1", "w foo"):
                    with self.assertRaises(hamlib.RigctldError):
                        hamlib._command(sock, bad)
        finally:
            rig.close()
        self.assertEqual(rig.server.rig["seen"], [])
        source = (ROOT / "packetbeam" / "hamlib.py").read_text()
        self.assertEqual(hamlib.READ_COMMANDS, {"f": "get_freq", "m": "get_mode", "t": "get_ptt"})

    def test_parse_frequency(self):
        self.assertEqual(hamlib.parse_frequency("144.390"), 144390000)
        self.assertEqual(hamlib.parse_frequency("144,390 MHz"), 144390000)
        self.assertEqual(hamlib.parse_frequency("144390000"), 144390000)
        self.assertEqual(hamlib.parse_frequency("144390 kHz"), 144390000)
        for bad in ("", "abc", "0", "-5"):
            with self.subTest(bad=bad), self.assertRaises(hamlib.HamlibError):
                hamlib.parse_frequency(bad)


class PttRigValidationTests(unittest.TestCase):
    def issues(self, line):
        return [(i.level, i.message) for i in conf.validate("MYCALL N0CALL-1\n" + line + "\n")]

    def test_valid_lines(self):
        for line in ("PTT RIG 3073 /dev/ttyUSB1 19200", "PTT RIG 2 localhost:4532", "PTT RIG 2 127.0.0.1:4532",
                     "PTT RIG AUTO /dev/ttyUSB0", "PTT RIG 2026 /dev/serial/by-id/usb-dtech"):
            with self.subTest(line=line):
                self.assertFalse([i for i in self.issues(line) if i[0] == "error"], line)

    def test_invalid_lines(self):
        cases = {
            "PTT RIG IC-7300 /dev/ttyUSB1": "not a name",
            "PTT RIG 2 /dev/ttyUSB0": "host:port",
            "PTT RIG 3073": "needs a Hamlib model number and a device",
            "PTT RIG 3073 /dev/ttyUSB1 fast": "baud rate",
            "PTT RIG 3073 /dev/ttyUSB1 19200 extra": "unexpected",
            "PTT RIG 12345 /dev/ttyUSB1": "range",
        }
        for line, text in cases.items():
            with self.subTest(line=line):
                errors = [m for level, m in self.issues(line) if level == "error"]
                self.assertTrue(any(text in m for m in errors), (line, errors))

    def test_remote_rigctld_warns(self):
        warnings = [m for level, m in self.issues("PTT RIG 2 10.0.0.5:4532") if level == "warning"]
        self.assertTrue(any("not this computer" in m for m in warnings))


class PreflightTests(unittest.TestCase):
    def test_no_hamlib_build(self):
        msg = devices.ptt_rig_problem("PTT RIG 3073 /dev/ttyUSB1\n", False, "built without Hamlib")
        self.assertIn("PTT RIG", msg)
        self.assertIn("built without Hamlib", msg)

    def test_rigctld_not_running(self):
        port = free_port()
        msg = devices.ptt_rig_problem(f"PTT RIG 2 localhost:{port}\n", True)
        self.assertIn("nothing is listening", msg)

    def test_rigctld_running(self):
        rig = MockRigctld()
        try:
            msg = devices.ptt_rig_problem(f"PTT RIG 2 localhost:{rig.port}\n", True)
        finally:
            rig.close()
        self.assertEqual(msg, "")

    def test_no_rig_line(self):
        self.assertEqual(devices.ptt_rig_problem("PTT /dev/ttyUSB0 RTS\n", False), "")

    def test_direwolf_support_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "direwolf"
            fake.write_text("#!/bin/sh\n")
            supported, msg = hamlib.direwolf_hamlib_support(str(fake))
            self.assertIn(supported, (True, False, None))
        supported, msg = hamlib.direwolf_hamlib_support("/nonexistent/direwolf")
        self.assertIsNone(supported)


def load_helper():
    import types
    module = types.ModuleType("pb_helper_hamlib_test")
    path = ROOT / "deploy" / "pb-helper"
    module.__file__ = str(path)
    exec(compile(path.read_text(), str(path), "exec"), module.__dict__)
    return module


class HelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.h = load_helper()
        self.h.RIGCTLD_UNIT_PATH = Path(self.tmp.name) / "packetbeam-rigctld.service"
        self.calls = []
        self.active = "inactive"
        test = self

        def fake_systemctl(*args):
            test.calls.append(args)
            out = ""
            if args[0] == "show":
                load = "loaded" if test.h.RIGCTLD_UNIT_PATH.exists() else "not-found"
                out = f"LoadState={load}\nActiveState={test.active}\nUnitFileState=disabled\n"
            return mock.Mock(returncode=0, stdout=out, stderr="")

        self.h._rig_systemctl = fake_systemctl
        self.h._rig_port_busy = lambda: []
        # Path.exists on Python 3.14 calls os.path.exists. Keep the original
        # so this stand-in does not call itself.
        real_exists = os.path.exists
        self.patches = [mock.patch("os.path.exists", side_effect=lambda p: True if p == "/usr/bin/rigctld" else real_exists(p)),
                        mock.patch("pwd.getpwnam", return_value=object())]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def create(self, data):
        import io
        import contextlib
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(self.h.sys, "stdin", io.StringIO(json.dumps(data))), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.h.rigctld_create()
        return rc, out.getvalue(), err.getvalue()

    def test_create_writes_localhost_unit_without_starting(self):
        rc, out, err = self.create({"model": 2026, "device": "/dev/serial/by-id/usb-dtech", "baud": 9600})
        self.assertEqual(rc, 0, err)
        unit = self.h.RIGCTLD_UNIT_PATH.read_text()
        self.assertIn("-T 127.0.0.1 -t 4532", unit)
        self.assertIn("-m 2026 -r /dev/serial/by-id/usb-dtech -s 9600", unit)
        self.assertIn("User=packetbeam-rig", unit)
        self.assertIn("SupplementaryGroups=dialout", unit)
        actions = [c[0] for c in self.calls]
        self.assertNotIn("start", actions)
        self.assertNotIn("enable", actions)

    def test_create_rejects_injection(self):
        for bad in ({"model": 2026, "device": "/dev/ttyUSB0 -P x", "baud": 9600},
                    {"model": "2026\nExecStart=/bin/sh", "device": "/dev/ttyUSB0", "baud": 9600},
                    {"model": 2026, "device": "/etc/shadow", "baud": 9600},
                    {"model": 0, "device": "/dev/ttyUSB0", "baud": 9600}):
            with self.subTest(bad=bad):
                rc, out, err = self.create(bad)
                self.assertNotEqual(rc, 0)
                self.assertFalse(self.h.RIGCTLD_UNIT_PATH.exists())

    def test_create_refuses_busy_port(self):
        self.h._rig_port_busy = lambda: ["0.0.0.0:4532"]
        rc, out, err = self.create({"model": 2026, "device": "/dev/ttyUSB0", "baud": 9600})
        self.assertNotEqual(rc, 0)
        self.assertIn("already used", err)
        self.assertFalse(self.h.RIGCTLD_UNIT_PATH.exists())

    def test_start_refuses_busy_port_and_missing_unit(self):
        import io
        import contextlib
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = self.h.rigctld_action("start")
        self.assertNotEqual(rc, 0)
        self.assertIn("not been created", err.getvalue())
        self.create({"model": 2026, "device": "/dev/ttyUSB0", "baud": 9600})
        self.h._rig_port_busy = lambda: ["127.0.0.1:4532"]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = self.h.rigctld_action("start")
        self.assertNotEqual(rc, 0)
        self.assertIn("already used", err.getvalue())
        self.assertNotIn("start", [c[0] for c in self.calls])


class StaticUiTests(unittest.TestCase):
    def test_ui_has_hamlib_controls(self):
        html = (ROOT / "packetbeam" / "static" / "index.html").read_text()
        js = (ROOT / "packetbeam" / "static" / "app.js").read_text()
        for needle in ('id="hamlib-card"', 'id="hamlib-set-freq"', 'id="hamlib-model"', "Radio control (Hamlib)"):
            self.assertIn(needle, html)
        self.assertIn("Radio CAT via Hamlib", js)
        self.assertIn('"radio"', js)
        self.assertIn("confirmDialog(\"Set the radio frequency?\"", js)

    def test_installer_option_and_no_autostart(self):
        text = (ROOT / "install.sh").read_text()
        self.assertIn("--no-hamlib", text)
        self.assertIn("libhamlib-utils", text)
        self.assertNotIn("systemctl start packetbeam-rigctld", text)
        self.assertNotIn("systemctl enable packetbeam-rigctld", text)

    def test_hamlib_handlers_belong_to_the_dashboard(self):
        from packetbeam.server import Handler
        for name in ("_hamlib_settings", "_hamlib_service", "_hamlib_frequency"):
            self.assertTrue(callable(getattr(Handler, name, None)), name)

    def test_version(self):
        from packetbeam import __version__
        self.assertEqual(__version__, "0.5.1")

    def test_docs(self):
        doc = (ROOT / "docs" / "radio-control-hamlib.md").read_text()
        self.assertIn("TM-D700", doc)
        self.assertIn("Digirig", doc)
        self.assertIn("127.0.0.1", doc)


if __name__ == "__main__":
    unittest.main()

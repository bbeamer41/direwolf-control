"""Tests for v0.4.16 full deep pass fixes."""

import errno
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from packetbeam import engine, server, system

ROOT = Path(__file__).resolve().parents[1]


class DeepPass0416Tests(unittest.TestCase):
    def test_global_link_color_and_mobile_nav_in_css(self):
        css = (ROOT / "packetbeam/static/app.css").read_text(encoding="utf-8")
        self.assertIn("a { color: var(--accent-2);", css)
        self.assertIn("flex-wrap: nowrap; overflow-x: auto;", css)

    def test_conf_textarea_has_aria_label(self):
        html = (ROOT / "packetbeam/static/index.html").read_text(encoding="utf-8")
        self.assertIn('id="conf-text" aria-label=', html)

    def test_detect_digirig_handles_sparse_alsa_dict(self):
        out = system.detect_digirig({"capture": [{"card_id": "Device"}]}, [], [])
        self.assertIn("present", out)

    def test_bbs_status_recognizes_serial_kiss_port(self):
        bpq = "\n".join([
            "NODECALL=N0CALL-7",
            "PORT",
            " PORTNUM=2",
            " ID=145.000 Kenwood TM-D700",
            " TYPE=ASYNC",
            " PROTOCOL=KISS",
            " COMPORT=/dev/ttyUSB0",
            " SPEED=9600",
            " CHANNEL=A",
            " TXTAIL=100",
            "ENDPORT",
        ])
        with mock.patch.object(server, "linbpq_payload", return_value={"running": False, "active_state": "inactive"}),              mock.patch.object(server.system, "unit_state", return_value={"running": False}),              mock.patch.object(server.system, "read_bpq", return_value=("live", bpq, "")),              mock.patch.object(server.system, "read_conf", return_value=(False, "", "")),              mock.patch.object(server.system, "bbs_stats", return_value={}),              mock.patch.object(server, "recent_log_lines", return_value=[]):
            payload = server.bbs_status_payload()
        self.assertEqual(payload["kiss_link"]["transport"], "serial")
        self.assertEqual(payload["kiss_link"]["serial_device"], "/dev/ttyUSB0")
        self.assertEqual(payload["kiss_link"]["serial_baud"], "9600")
        self.assertTrue(payload["kiss_link"]["ports_match"])

    def test_recent_log_lines_uses_linbpq_in_serial_tnc_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_state = server.STATE_DIR
            server.STATE_DIR = Path(tmp)
            try:
                engine.save_settings(Path(tmp), {"mode": "serial_tnc", "serial_device": "/dev/ttyUSB0", "baud": 9600, "radio_model": "tm_d700"})
                fake = subprocess.CompletedProcess([], 0, stdout="line1\n", stderr="")
                with mock.patch.object(server.system, "run", return_value=fake) as mrun:
                    server.recent_log_lines(10)
                args = mrun.call_args[0][0]
                self.assertIn("linbpq", args)
            finally:
                server.STATE_DIR = old_state

    def test_enter_kiss_eacces_gives_dialout_explanation(self):
        with mock.patch.object(engine, "device_status", return_value=(True, "present")),              mock.patch("os.open", side_effect=PermissionError(errno.EACCES, "Permission denied")):
            ok, msg = engine.enter_kiss_mode("/dev/ttyUSB0", 9600, "tm_d700")
        self.assertFalse(ok)
        self.assertIn("dialout", msg)
        self.assertIn("direwolfctl", msg)

    def test_kiss_notes_do_not_duplicate_exit_warning(self):
        for key, preset in engine.RADIO_PRESETS.items():
            self.assertNotIn("C0 FF C0", preset["kiss_notes"], f"Duplicated exit note in {key}")
        self.assertIn("C0 FF C0", engine.KENWOOD_KISS_WARNING)


if __name__ == "__main__":
    unittest.main()

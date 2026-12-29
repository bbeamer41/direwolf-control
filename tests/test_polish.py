"""Regression tests for the 0.3.4 polish fixes."""
import json
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request

from direwolf_control import bbs, responder, server, system
from direwolf_control.auth import hash_password

HELPER = Path(__file__).resolve().parents[1] / "deploy" / "dwctl-helper"


def load_helper(tmpdir: Path):
    import importlib.util
    spec = importlib.util.spec_from_loader("dwctl_helper_polish", loader=None)
    module = importlib.util.module_from_spec(spec)
    exec(compile(HELPER.read_text(encoding="utf-8"), str(HELPER), "exec"), module.__dict__)
    module.ENV = tmpdir / "control.env"
    module.BACKUPS = tmpdir / "backups"
    return module


class ReplyTrimTests(unittest.TestCase):
    def test_prefers_complete_sentence(self):
        text = "Packet radio sends data. It is used by amateur radio operators everywhere around the world for many things."
        self.assertEqual(responder.sanitize_reply(text), "Packet radio sends data.")

    def test_ends_on_whole_word_not_joining_word(self):
        text = "APRS is a system for sending short messages and positions over packet radio, and it is used worldwide by amateurs."
        reply = responder.sanitize_reply(text)
        self.assertLessEqual(len(reply), 67)
        self.assertEqual(reply, "APRS is a system for sending short messages and positions over")

    def test_exact_limit_is_kept(self):
        text = "a" * 60 + " bcdefgh"
        self.assertEqual(len(text), 68)
        reply = responder.sanitize_reply(text)
        self.assertEqual(reply, "a" * 60)

    def test_word_longer_than_limit_is_cut(self):
        reply = responder.sanitize_reply("x" * 100)
        self.assertEqual(len(reply), 67)

    def test_short_reply_unchanged(self):
        self.assertEqual(responder.sanitize_reply("Hello from the station."), "Hello from the station.")


class SystemRunTests(unittest.TestCase):
    def test_timeout_returns_result(self):
        with mock.patch.object(system.subprocess, "run", side_effect=subprocess.TimeoutExpired("slow", 1)):
            proc = system.run(["slow"], timeout=1)
        self.assertEqual(proc.returncode, 124)
        self.assertIn("did not finish", proc.stderr)

    def test_missing_program_returns_result(self):
        proc = system.run(["/nonexistent/dwctl-program"])
        self.assertEqual(proc.returncode, 127)

    def test_invalid_utf8_is_replaced(self):
        proc = system.run(["printf", "\\377ok"])
        self.assertEqual(proc.returncode, 0)
        self.assertIn("ok", proc.stdout)


class HelperWriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.helper = load_helper(self.dir)
        self.conf = self.dir / "direwolf.conf"
        self.conf.write_text("MYCALL N0CALL\n", encoding="utf-8")
        self.helper.ENV.write_text(f"DIREWOLF_CONF={self.conf}\n", encoding="utf-8")
        self.bpq_dir = self.dir / "linbpq"
        self.bpq_dir.mkdir()
        self.helper.BPQ_CONF = self.bpq_dir / "bpq32.cfg"
        self.helper.BPQ_PROPOSED = self.bpq_dir / "bpq32.cfg.proposed"

    def tearDown(self):
        self.tmp.cleanup()

    def feed(self, data: bytes):
        import io
        return mock.patch.object(self.helper.sys, "stdin", mock.Mock(buffer=io.BytesIO(data)))

    def test_partial_writes_are_completed(self):
        real_write = self.helper.os.write

        def short_write(fd, data):
            return real_write(fd, bytes(data[:3]))

        data = ("MYCALL N0CALL\n" + "# comment line\n" * 50).encode()
        with self.feed(data), mock.patch.object(self.helper.os, "write", side_effect=short_write):
            rc = self.helper.write_conf()
        self.assertEqual(rc, 0)
        self.assertEqual(self.conf.read_bytes(), data)
        backups = list((self.dir / "backups").iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), "MYCALL N0CALL\n")

    def test_bpq_refuses_non_regular_live_file(self):
        self.helper.BPQ_CONF.mkdir()
        with self.feed(b"NODECALL=N0CALL\n"):
            rc = self.helper.write_bpq()
        self.assertEqual(rc, 2)
        self.assertTrue(self.helper.BPQ_CONF.is_dir())

    def test_bpq_write_replaces_file(self):
        self.helper.BPQ_CONF.write_text("OLD\n")
        with self.feed(b"NODECALL=N0CALL\n"), mock.patch.object(self.helper.os, "chown"):
            rc = self.helper.write_bpq()
        self.assertEqual(rc, 0)
        self.assertEqual(self.helper.BPQ_CONF.read_text(), "NODECALL=N0CALL\n")


class LineBreakTests(unittest.TestCase):
    def test_unicode_separators_count_as_line_breaks(self):
        for ch in ("\n", "\r", "\x00", "\x85", "\u2028", "\u2029", "\x0b"):
            self.assertTrue(server.has_line_break("MYCALL N0CALL" + ch + "PTT GPIO 1"), repr(ch))
        self.assertFalse(server.has_line_break("MYCALL N0CALL"))

    def test_bbs_values_reject_unicode_separators(self):
        with self.assertRaises(bbs.BBSError):
            bbs._clean("NODE\u2028PASSWORD=x")


class LoginOriginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        server.STATE_DIR = Path(cls.tmp.name)
        server.settings = {"PASSWORD_HASH": hash_password("twelve chars!!"), "DIREWOLF_CONF": str(Path(cls.tmp.name) / "direwolf.conf")}
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.tmp.cleanup()

    def login(self, extra):
        headers = {"Content-Type": "application/json", **extra}
        req = request.Request(f"http://127.0.0.1:{self.port}/api/login", data=json.dumps({"password": "twelve chars!!"}).encode(), headers=headers)
        try:
            with request.urlopen(req, timeout=5) as resp:
                return resp.status
        except error.HTTPError as exc:
            return exc.code

    def test_cross_site_origin_rejected(self):
        self.assertEqual(self.login({"Origin": "http://evil.example"}), 403)
        self.assertEqual(self.login({"Sec-Fetch-Site": "cross-site"}), 403)
        self.assertEqual(self.login({"Origin": "null"}), 403)

    def test_same_origin_and_no_origin_allowed(self):
        self.assertEqual(self.login({"Origin": f"http://127.0.0.1:{self.port}", "Sec-Fetch-Site": "same-origin"}), 200)
        self.assertEqual(self.login({}), 200)


if __name__ == "__main__":
    unittest.main()

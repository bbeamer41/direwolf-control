"""Tests for v0.4.0: BBS & link tools, LinBPQ guided editor, on-air test prep, and hardening."""

import io
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib import error, request

from direwolf_control import ax25, bbs, server
from direwolf_control.auth import hash_password

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "deploy" / "dwctl-helper"
SUDOERS = ROOT / "deploy" / "sudoers-direwolfctl"
UNINSTALL = ROOT / "scripts" / "uninstall.sh"

SAMPLE_BPQ = """; Sample LinBPQ config
SIMPLE

NODECALL=N0CALL-7
NODEALIAS=NODE
IDINTERVAL=0
BTINTERVAL=0
NODESINTERVAL=0
LOCATOR=NONE

CTEXT:
Welcome to NODE.
***

PASSWORD=supersecretpw

PORT
 PORTNUM=1
 ID=Telnet and Web
 DRIVER=TELNET
 CONFIG
  HTTPPORT=8080
  TCPPORT=8010
  USER=sysop,supersecretpw,N0CALL,,SYSOP
ENDPORT

PORT
 PORTNUM=2
 ID=145.000 1200bd Dire Wolf
 TYPE=ASYNC
 PROTOCOL=KISS
 IPADDR=127.0.0.1
 TCPPORT=8001
 FRACK=7000
 RESPTIME=1500
 RETRIES=10
 MAXFRAME=2
 PACLEN=128
 TXDELAY=300
 SLOTTIME=100
 PERSIST=64
 DIGIFLAG=0
ENDPORT

APPLICATION 1,BBS,,N0CALL-11,BBS,200
APPLICATION 2,CHAT,,N0CALL-12,CHAT,255
"""


def load_helper(tmpdir: Path):
    import importlib.util
    spec = importlib.util.spec_from_loader("dwctl_helper_v04", loader=None)
    module = importlib.util.module_from_spec(spec)
    exec(compile(HELPER.read_text(encoding="utf-8"), str(HELPER), "exec"), module.__dict__)
    module.ENV = tmpdir / "control.env"
    module.BACKUPS = tmpdir / "backups"
    return module


class HardeningV04Tests(unittest.TestCase):
    def test_kiss_decoder_drops_oversized_frame_and_recovers(self):
        dec = ax25.KissDecoder(max_frame=16)
        big = bytes([ax25.FEND, 0x00]) + b"A" * 30 + bytes([ax25.FEND])
        good = bytes([ax25.FEND, 0x00]) + b"HELLO" + bytes([ax25.FEND])
        frames = dec.feed(big + good)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0], (0x00, b"HELLO"))

    def test_bounded_server_returns_503_when_full(self):
        httpd = server.BoundedThreadingHTTPServer(("127.0.0.1", 0), server.Handler, max_threads=1)
        port = httpd.server_address[1]
        # Exhaust the single slot before connecting
        self.assertTrue(httpd._thread_slots.acquire(blocking=False))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                sock.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
                resp = sock.recv(512)
            self.assertIn(b"503 Service Unavailable", resp)
        finally:
            httpd._thread_slots.release()
            httpd.shutdown()
            httpd.server_close()

    def test_sudoers_has_no_read_backup_star_wildcard(self):
        text = SUDOERS.read_text(encoding="utf-8")
        self.assertNotIn("read-backup *", text)
        self.assertIn("read-backup direwolf.conf.[0-9]", text)
        self.assertIn("read-backup bpq32.cfg.[0-9]", text)
        self.assertIn("dwctl-helper bbs-stats", text)

    def test_uninstall_script_exists_and_executable(self):
        self.assertTrue(UNINSTALL.is_file())
        self.assertTrue(os.access(UNINSTALL, os.X_OK))
        text = UNINSTALL.read_text(encoding="utf-8")
        self.assertIn("--purge", text)
        self.assertIn("direwolf-control.service", text)


class BpqEditorAndActivityTests(unittest.TestCase):
    def test_parse_bpq_extracts_fields_without_secrets(self):
        parsed = bbs.parse_bpq(SAMPLE_BPQ)
        self.assertEqual(parsed["nodecall"], "N0CALL-7")
        self.assertEqual(parsed["nodealias"], "NODE")
        self.assertEqual(parsed["http_port"], "8080")
        self.assertEqual(parsed["telnet_port"], "8010")
        self.assertTrue(parsed["kiss_present"])
        self.assertEqual(parsed["kiss"]["txdelay"], "300")
        self.assertEqual(parsed["kiss"]["txtail"], "")
        self.assertEqual(len(parsed["applications"]), 2)
        self.assertNotIn("supersecretpw", json.dumps(parsed))

    def test_validate_bpq_warns_when_txtail_missing_or_low(self):
        issues = bbs.validate_bpq(SAMPLE_BPQ)
        self.assertTrue(any("TXTAIL" in i["message"] and i["level"] == "warning" for i in issues))
        updated = bbs.apply_bpq_fields(SAMPLE_BPQ, {"kiss": {"txtail": "100"}})
        issues2 = bbs.validate_bpq(updated)
        self.assertFalse(any("TXTAIL" in i["message"] for i in issues2))

    def test_apply_bpq_fields_updates_and_preserves_secrets(self):
        updated = bbs.apply_bpq_fields(SAMPLE_BPQ, {
            "nodecall": "N0CALL-9",
            "nodealias": "TESTND",
            "locator": "AA00AA",
            "idinterval": "15",
            "kiss": {"txtail": "100", "persist": "80"},
            "applications": ["APPLICATION 1,BBS,,N0CALL-11,BBS,200"],
        })
        self.assertIn("NODECALL=N0CALL-9", updated)
        self.assertIn("NODEALIAS=TESTND", updated)
        self.assertIn("LOCATOR=AA00AA", updated)
        self.assertIn("IDINTERVAL=15", updated)
        self.assertIn("TXTAIL=100", updated)
        self.assertIn("PERSIST=80", updated)
        self.assertIn("PASSWORD=supersecretpw", updated)
        self.assertIn("Welcome to NODE.", updated)
        self.assertNotIn("APPLICATION 2", updated)

    def test_apply_bpq_fields_rejects_bad_input_and_line_breaks(self):
        with self.assertRaises(bbs.BBSError):
            bbs.apply_bpq_fields(SAMPLE_BPQ, {"nodealias": "TOOLONG"})
        with self.assertRaises(bbs.BBSError):
            bbs.apply_bpq_fields(SAMPLE_BPQ, {"nodecall": "N0CALL-7\nIDINTERVAL=1"})
        with self.assertRaises(bbs.BBSError):
            bbs.apply_bpq_fields(SAMPLE_BPQ, {"kiss": {"persist": "999"}})
        with self.assertRaises(bbs.BBSError):
            bbs.apply_bpq_fields(SAMPLE_BPQ, {"locator": "AA00\u2028BAD"})

    def test_parse_direwolf_activity_and_mheard(self):
        logs = [
            "2026-12-29T11:48:21-06:00 host direwolf[123]: N0CALL-1 audio level = 55(15/10)",
            "2026-12-29T11:48:21-06:00 host direwolf[123]: [0.4] N0CALL-1>N0CALL-7,DIGI*:(SABM cmd, p=1)",
            "2026-12-29T11:48:22-06:00 host direwolf[123]: [0.4] N0CALL-7>N0CALL-1:(UA res, f=1)",
        ]
        act = bbs.parse_direwolf_activity(logs)
        self.assertEqual(len(act["heard"]), 2)
        self.assertEqual(len(act["connects"]), 2)
        self.assertEqual(act["connects"][0]["kind"], "UA")
        self.assertEqual(act["connects"][1]["kind"], "SABM")
        heard_by_call = {h["call"]: h for h in act["heard"]}
        self.assertEqual(heard_by_call["N0CALL-1"]["audio_level"], 55)

        mh = bbs.parse_mheard("Port:1\nPort:2\n1798557888 3 N0CALL-5 Dec 29 15:24:48 ||\n")
        self.assertEqual(len(mh), 1)
        self.assertEqual(mh[0]["call"], "N0CALL-5")
        self.assertEqual(mh[0]["port"], "2")

    def test_connect_instructions(self):
        parsed = bbs.parse_bpq(SAMPLE_BPQ)
        info = bbs.connect_instructions(parsed, "145.000")
        self.assertEqual(info["node_call"], "N0CALL-7")
        self.assertTrue(any("145.000" in s for s in info["steps"]))
        self.assertTrue(any("C N0CALL-7" in s for s in info["steps"]))

    def test_helper_bbs_stats_reads_files_safely(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            helper = load_helper(d)
            bpq_dir = d / "linbpq"
            (bpq_dir / "Mail").mkdir(parents=True)
            (bpq_dir / "logs").mkdir(parents=True)
            helper.BPQ_CONF = bpq_dir / "bpq32.cfg"
            helper.BPQ_CONF.write_text(SAMPLE_BPQ, encoding="utf-8")
            (bpq_dir / "MHSave.txt").write_text("Port:2\n100 1 N0CALL-1 Dec 29 12:00:00 ||\n", encoding="utf-8")
            (bpq_dir / "DIRMES.SYS").write_bytes(b"0" * 308)
            (bpq_dir / "Mail" / "m_000001.mes").write_text("hi", encoding="utf-8")
            (bpq_dir / "Mail" / "m_000002.mes").write_text("hi2", encoding="utf-8")
            (bpq_dir / "logs" / "log_261229_BBS.txt").write_text("261229 12:00:00 ! Mail Starting\n", encoding="utf-8")

            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rc = helper.bbs_stats()
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertTrue(data["installed"])
            self.assertEqual(data["mail_count"], 2)
            self.assertTrue(data["dirmes_present"])
            self.assertIn("N0CALL-1", data["mheard_raw"])
            self.assertEqual(len(data["bbs_log"]), 1)


class V04HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.state = Path(cls.tmp.name)
        server.STATE_DIR = cls.state
        server.settings = {
            "PASSWORD_HASH": hash_password("twelve chars!!"),
            "DIREWOLF_CONF": str(cls.state / "direwolf.conf"),
        }
        cls.httpd = server.BoundedThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def call(self, path, data=None, cookie=None, csrf=None):
        headers = {}
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-CSRF-Token"] = csrf
        req = request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, headers=headers, method="POST" if data is not None else "GET")
        try:
            with request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.headers, json.loads(resp.read().decode())
        except error.HTTPError as exc:
            return exc.code, exc.headers, json.loads(exc.read().decode())

    def login(self):
        st, headers, body = self.call("/api/login", {"password": "twelve chars!!"})
        self.assertEqual(st, 200)
        return headers.get("Set-Cookie").split(";", 1)[0], body["csrf"]

    def test_v04_endpoints(self):
        cookie, csrf = self.login()
        with mock.patch.object(server.system, "read_bpq", return_value=("live", SAMPLE_BPQ, "")),              mock.patch.object(server.system, "read_conf", return_value=(True, "ADEVICE plughw:0,0\nMYCALL N1TEST-7\nKISSPORT 8001\n", "")),              mock.patch.object(server.system, "list_backups", return_value=["bpq32.cfg.20261229-120000", "direwolf.conf.20261229-120000"]),              mock.patch.object(server.system, "unit_state", return_value={"installed": True, "running": True, "active_state": "active"}),              mock.patch.object(server.system, "linbpq_unit_state", return_value={"installed": True, "unit_present": True, "running": False, "active_state": "inactive"}),              mock.patch.object(server.system, "bbs_stats", return_value={"installed": True, "mheard_raw": "", "mail_count": 3, "dirmes_present": True, "kiss_tcp_established": False, "bbs_log": []}),              mock.patch.object(server, "recent_log_lines", return_value=[]):

            st, _, cfg = self.call("/api/linbpq/config", cookie=cookie)
            self.assertEqual(st, 200)
            self.assertNotIn("supersecretpw", cfg["content"])
            self.assertEqual(cfg["backups"], ["bpq32.cfg.20261229-120000"])

            st, _, prev = self.call("/api/linbpq/forms/preview", {"fields": {"kiss": {"txtail": "100"}}}, cookie=cookie, csrf=csrf)
            self.assertEqual(st, 200)
            self.assertIn("+ TXTAIL=100", prev["diff"])
            self.assertNotIn("supersecretpw", prev["content"])

            st, _, bbs_st = self.call("/api/bbs/status", cookie=cookie)
            self.assertEqual(st, 200)
            self.assertEqual(bbs_st["mail_count"], 3)
            self.assertTrue(bbs_st["kiss_link"]["ports_match"])

            # On-air test preflight must report ready_to_transmit False when PTT is missing
            st, _, test_st = self.call("/api/onair-test", cookie=cookie)
            self.assertEqual(st, 200)
            self.assertFalse(test_st["ptt_configured"])
            self.assertFalse(test_st["ready_to_transmit"])

            # Cross-file backup preview is rejected
            st, _, _ = self.call("/api/backup/preview", {"name": "bpq32.cfg.20261229-120000"}, cookie=cookie, csrf=csrf)
            self.assertEqual(st, 400)
            st, _, _ = self.call("/api/linbpq/backup/preview", {"name": "direwolf.conf.20261229-120000"}, cookie=cookie, csrf=csrf)
            self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main()

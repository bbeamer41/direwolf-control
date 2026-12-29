"""Tests for the BBS station helpers and LinBPQ dashboard endpoints.

No service is started and nothing transmits.
"""

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib import error, request

from packetbeam import bbs, server
from packetbeam.auth import hash_password

BPQ = bbs.linbpq_proposal(bbs.validate_station({}), "s3cret-value")


class BBSTests(unittest.TestCase):
    def test_defaults_are_placeholders(self):
        s = bbs.validate_station({})
        self.assertEqual(s["node_call"], "N0CALL-7")
        self.assertTrue(s["receive_only"])

    def test_rejects_bad_input(self):
        for bad in (
            {"node_call": "not a call"},
            {"bbs_call": "N0CALL-7"},
            {"node_alias": "TOOLONGALIAS"},
            {"frequency": "abc"},
            {"locator": "ZZ99"},
            {"node_call": "N0CALL\nPTT x"},
            {"http_port": "8010"},
            {"kiss_port": "0"},
        ):
            with self.assertRaises(bbs.BBSError, msg=bad):
                bbs.validate_station(bad)

    def test_receive_only_comments_ptt(self):
        s = bbs.validate_station({"ptt": "/dev/serial/by-id/example RTS", "receive_only": True})
        text = bbs.direwolf_proposal(s)
        self.assertIn("#PTT /dev/serial/by-id/example RTS", text)
        self.assertNotIn("\nPTT ", text)
        s = bbs.validate_station({"ptt": "/dev/serial/by-id/example RTS", "receive_only": False})
        self.assertIn("\nPTT /dev/serial/by-id/example RTS", bbs.direwolf_proposal(s))

    def test_direwolf_proposal_has_no_beacons_or_igate(self):
        text = bbs.direwolf_proposal(bbs.validate_station({}))
        for word in ("PBEACON", "DIGIPEAT", "IGSERVER"):
            self.assertNotIn("\n" + word, text)
        self.assertIn("KISSPORT 8001", text)
        self.assertIn("MYCALL N0CALL-7", text)

    def test_linbpq_proposal(self):
        self.assertIn("PROTOCOL=KISS", BPQ)
        self.assertIn("IPADDR=127.0.0.1", BPQ)
        self.assertIn("TCPPORT=8001", BPQ)
        for key in ("IDINTERVAL=0", "BTINTERVAL=0", "NODESINTERVAL=0"):
            self.assertIn(key, BPQ)
        self.assertIn("\nLOCATOR=NONE", BPQ)
        self.assertEqual(bbs.bpq_kiss_target(BPQ), ("127.0.0.1", 8001))
        self.assertEqual(bbs.validate_bpq(BPQ), [])

    def test_mask_and_restore_secrets(self):
        masked = bbs.mask_secrets(BPQ)
        self.assertNotIn("s3cret-value", masked)
        self.assertIn("PASSWORD=********", masked)
        self.assertEqual(bbs.restore_secrets(masked, BPQ), (BPQ, None))
        changed = masked.replace("MAXSESSIONS=10", "MAXSESSIONS=5")
        restored, problem = bbs.restore_secrets(changed, BPQ)
        self.assertIsNone(problem)
        self.assertIn("s3cret-value", restored)
        self.assertIn("MAXSESSIONS=5", restored)

    def test_node_alias_length_limit(self):
        base = "NODECALL=N0CALL-7\n"
        ok = bbs.validate_bpq(base + "NODEALIAS=ABC123\n")
        self.assertFalse(any("NODEALIAS" in i["message"] for i in ok))
        bad = bbs.validate_bpq(base + "NODEALIAS=ABCDEFG\n")
        self.assertTrue(any(i["level"] == "error" and "at most 6" in i["message"] for i in bad))
        inline = bbs.validate_bpq(base + "nodealias = ABCDEF ; comment that is long\n")
        self.assertFalse(any("NODEALIAS" in i["message"] for i in inline))
        self.assertEqual(bbs.validate_station({"node_alias": "abc123"})["node_alias"], "ABC123")
        with self.assertRaisesRegex(bbs.BBSError, "at most 6"):
            bbs.validate_station({"node_alias": "ABCDEFG"})

    def test_locator_and_port_description(self):
        private = bbs.linbpq_proposal(bbs.validate_station({"locator": "AA00AA"}))
        self.assertIn("\nLOCATOR=NONE\n", private)
        self.assertNotIn("AA00AA", private)
        public = bbs.linbpq_proposal(bbs.validate_station({"locator": "AA00AA", "publish_locator": True}))
        self.assertIn("\nLOCATOR=AA00AA\n", public)
        self.assertEqual(bbs.validate_bpq(public), [])
        with self.assertRaises(bbs.BBSError):
            bbs.validate_station({"publish_locator": True})
        self.assertTrue(any("LOCATOR" in i["message"] for i in bbs.validate_bpq("NODECALL=N0CALL\nLOCATOR=bad\n")))
        long_id = bbs.validate_bpq("NODECALL=N0CALL\nPORT\n ID=" + "x" * 31 + "\nENDPORT\n")
        self.assertTrue(any("truncate" in i["message"] for i in long_id))

    def test_validate_bpq_errors(self):
        issues = bbs.validate_bpq("SIMPLE\nPORT\nENDPORT\n")
        self.assertTrue(any(i["level"] == "error" and "NODECALL" in i["message"] for i in issues))
        issues = bbs.validate_bpq("NODECALL=N0CALL\nPORT\n")
        self.assertTrue(any("ENDPORT" in i["message"] for i in issues))


class BPQHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.state = Path(cls.tmp.name)
        server.STATE_DIR = cls.state
        server._responder = None
        server.settings = {"PASSWORD_HASH": hash_password("twelve chars!!"), "DIREWOLF_CONF": str(cls.state / "direwolf.conf")}
        (cls.state / "direwolf.conf").write_text("MYCALL N0CALL\n")
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.tmp.cleanup()

    def call(self, path, data=None, cookie=None, csrf=None):
        headers = {"Content-Type": "application/json"} if data is not None else {}
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-CSRF-Token"] = csrf
        req = request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(data).encode() if data is not None else None, headers=headers, method="POST" if data is not None else "GET")
        try:
            with request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def login(self):
        req = request.Request(f"http://127.0.0.1:{self.port}/api/login", data=json.dumps({"password": "twelve chars!!"}).encode(), headers={"Content-Type": "application/json"})
        with request.urlopen(req, timeout=5) as resp:
            return resp.headers.get("Set-Cookie").split(";", 1)[0], json.loads(resp.read())["csrf"]

    def test_linbpq_endpoints(self):
        self.assertEqual(self.call("/api/linbpq")[0], 401)
        cookie, csrf = self.login()
        with mock.patch.object(server.system, "read_bpq", return_value=("proposed", BPQ, "")), \
                mock.patch.object(server.system, "read_conf", return_value=(True, "MYCALL N0CALL\n", "")), \
                mock.patch.object(server.system, "linbpq_unit_state", return_value={"installed": True, "version": "6.0.26.1", "unit_present": True, "active_state": "inactive", "enabled": "disabled", "running": False}), \
                mock.patch.object(server.system, "linbpq_service_action") as action, \
                mock.patch.object(server.system, "write_bpq", return_value=(True, "bpq32.cfg.backup")) as write:
            status, body = self.call("/api/linbpq", cookie=cookie)
            self.assertEqual(status, 200)
            self.assertNotIn("s3cret-value", json.dumps(body))
            self.assertEqual(body["config_source"], "proposed")

            self.assertEqual(self.call("/api/linbpq/service", {"action": "start", "confirm": True}, cookie)[0], 403)
            status, body = self.call("/api/linbpq/service", {"action": "start"}, cookie, csrf)
            self.assertEqual(status, 400)
            action.assert_not_called()

            status, body = self.call("/api/bbs/preview", {"node_call": "N0CALL-7", "ptt": "/dev/x RTS"}, cookie, csrf)
            self.assertEqual(status, 200)
            self.assertIn("direwolf", body)
            self.assertNotIn("s3cret-value", json.dumps(body))
            status, body = self.call("/api/bbs/preview", {"node_call": "??"}, cookie, csrf)
            self.assertEqual(status, 400)

            masked = bbs.mask_secrets(BPQ).replace("MAXSESSIONS=10", "MAXSESSIONS=4")
            status, body = self.call("/api/linbpq/preview", {"content": masked}, cookie, csrf)
            self.assertEqual(status, 200)
            self.assertNotIn("s3cret-value", body["diff"])
            status, body = self.call("/api/linbpq/save", {"content": masked}, cookie, csrf)
            self.assertEqual(status, 400)
            write.assert_not_called()
            status, body = self.call("/api/linbpq/save", {"content": masked, "confirm": True}, cookie, csrf)
            self.assertEqual(status, 200)
            saved = write.call_args[0][0]
            self.assertIn("s3cret-value", saved)
            self.assertIn("MAXSESSIONS=4", saved)

            status, body = self.call("/api/health", cookie=cookie)
            names = [c["name"] for c in body["checks"]]
            for name in ("LinBPQ installed", "Dire Wolf KISS port configured", "LinBPQ KISS connection", "LinBPQ port conflicts"):
                self.assertIn(name, names)


if __name__ == "__main__":
    unittest.main()

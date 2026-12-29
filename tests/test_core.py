import unittest

from direwolf_control import ax25, conf
from direwolf_control.auth import hash_password, verify_password
from direwolf_control.server import client_allowed, classify_log, restore_masked_passcode


class ConfTests(unittest.TestCase):
    def test_unknown_directive_is_warning(self):
        issues = conf.validate("MYCALL N0CALL\nNOTAREAL 1\n")
        self.assertTrue(any(i.level == "warning" and "NOTAREAL" in i.message for i in issues))
        self.assertFalse(any(i.level == "error" for i in issues))

    def test_bad_call_and_port(self):
        issues = conf.validate("MYCALL !!!\nKISSPORT nope\n")
        self.assertGreaterEqual(sum(i.level == "error" for i in issues), 2)

    def test_mask_iglogin(self):
        masked = conf.mask_iglogin("IGLOGIN N0CALL 12345\nMYCALL N0CALL\n")
        self.assertIn("********", masked)
        self.assertNotIn("12345", masked)
        self.assertIn("MYCALL N0CALL", masked)

    def test_restore_masked(self):
        current = "IGLOGIN N0CALL 12345\n"
        proposed = "IGLOGIN N0CALL ********\nMODEM 1200\n"
        restored = restore_masked_passcode(proposed, current)
        self.assertIn("12345", restored)

    def test_replace_directive(self):
        text = "MYCALL N0CALL\n# PTT CM108\n"
        updated = conf.replace_directives(text, {"MYCALL": ["MYCALL N0CALL-1"], "ADEVICE": ["ADEVICE plughw:CARD=Device,DEV=0"]})
        self.assertIn("MYCALL N0CALL-1", updated)
        self.assertNotIn("MYCALL N0CALL\n", updated)
        self.assertIn("# PTT CM108", updated)
        self.assertIn("ADEVICE plughw:CARD=Device,DEV=0", updated)


class AuthTests(unittest.TestCase):
    def test_password_roundtrip(self):
        stored = hash_password("correct horse battery")
        self.assertTrue(verify_password("correct horse battery", stored))
        self.assertFalse(verify_password("wrong", stored))


class AccessTests(unittest.TestCase):
    def test_private_clients(self):
        for addr in ("127.0.0.1", "10.1.2.10", "192.168.1.4", "172.16.5.1", "100.64.1.2", "::1"):
            self.assertTrue(client_allowed(addr), addr)
        for addr in ("8.8.8.8", "1.1.1.1", "2001:4860:4860::8888"):
            self.assertFalse(client_allowed(addr), addr)


class PacketTests(unittest.TestCase):
    def test_kiss_and_message(self):
        info = ax25.aprs_message_info("N0CALL", "hello")
        self.assertTrue(info.startswith(":N0CALL"))
        frame = ax25.ui_frame("N0CALL-7", "APDW18", ["WIDE1-1"], info)
        wrapped = ax25.kiss_wrap(frame)
        self.assertEqual(wrapped[0], 0xC0)
        self.assertEqual(wrapped[-1], 0xC0)
        source, dest, path, body = ax25.parse_tnc2("N0CALL>APRS,WIDE1-1:hello")
        self.assertEqual(source, "N0CALL")
        self.assertEqual(dest, "APRS")
        self.assertEqual(path, ["WIDE1-1"])
        self.assertEqual(body, "hello")

    def test_audio_level(self):
        event = classify_log("[0.4] N0CALL>APRS:hello audio level = 72(19/15)")
        self.assertEqual(event["level"]["rec"], 72)
        self.assertEqual(event["kind"], "packet")


if __name__ == "__main__":
    unittest.main()

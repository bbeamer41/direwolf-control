import io
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from direwolf_control import conf
from direwolf_control.auth import RateLimit, Sessions, hash_password, verify_password
from direwolf_control.server import Handler


HELPER = Path(__file__).resolve().parents[1] / "deploy" / "dwctl-helper"


def load_helper(tmpdir: Path):
    import importlib.util
    spec = importlib.util.spec_from_loader("dwctl_helper", loader=None)
    module = importlib.util.module_from_spec(spec)
    source = HELPER.read_text(encoding="utf-8")
    exec(compile(source, str(HELPER), "exec"), module.__dict__)
    module.ENV = tmpdir / "control.env"
    module.BACKUPS = tmpdir / "backups"
    return module


class HelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.helper = load_helper(self.dir)
        self.conf = self.dir / "direwolf.conf"
        self.conf.write_text("MYCALL N0CALL\n", encoding="utf-8")
        self.helper.ENV.write_text(f"DIREWOLF_CONF={self.conf}\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_creates_backup_and_replaces_content(self):
        stdin = io.BytesIO(b"MYCALL N0CALL\n")
        with mock.patch.object(self.helper.sys, "stdin", mock.Mock(buffer=stdin)):
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                rc = self.helper.write_conf()
                name = out.getvalue().strip()
        self.assertEqual(rc, 0)
        self.assertEqual(self.conf.read_text(encoding="utf-8"), "MYCALL N0CALL\n")
        backup = self.dir / "backups" / name
        self.assertTrue(backup.is_file())
        self.assertEqual(backup.read_text(encoding="utf-8"), "MYCALL N0CALL\n")
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.dir / "backups").stat().st_mode), 0o700)

    def test_refuses_symlink_config(self):
        target = self.dir / "elsewhere.conf"
        target.write_text("MYCALL N0CALL\n", encoding="utf-8")
        self.conf.unlink()
        self.conf.symlink_to(target)
        stdin = io.BytesIO(b"MYCALL N0CALL\n")
        with mock.patch.object(self.helper.sys, "stdin", mock.Mock(buffer=stdin)):
            rc = self.helper.write_conf()
        self.assertEqual(rc, 2)
        self.assertEqual(target.read_text(encoding="utf-8"), "MYCALL N0CALL\n")

    def test_rejects_bad_backup_name(self):
        self.assertEqual(self.helper.read_backup("../control.env"), 2)
        self.assertEqual(self.helper.read_backup("direwolf.conf.evil"), 2)

    def test_same_second_backups_are_unique(self):
        names = []
        for text in (b"MYCALL N0CALL\n", b"MYCALL N0CALL-1\n"):
            stdin = io.BytesIO(text)
            with mock.patch.object(self.helper.sys, "stdin", mock.Mock(buffer=stdin)):
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                    self.assertEqual(self.helper.write_conf(), 0)
                    names.append(out.getvalue().strip())
        self.assertEqual(len(set(names)), 2)


class SessionTests(unittest.TestCase):
    def test_logout_and_drop_all(self):
        sessions = Sessions()
        token, csrf = sessions.create()
        self.assertIsNotNone(sessions.get(token))
        sessions.drop(token)
        self.assertIsNone(sessions.get(token))
        token, _ = sessions.create()
        sessions.drop_all()
        self.assertIsNone(sessions.get(token))

    def test_idle_timeout(self):
        sessions = Sessions()
        token, _ = sessions.create()
        sessions._sessions[token]["seen"] -= 60 * 60 + 5
        self.assertIsNone(sessions.get(token))

    def test_rate_limit(self):
        limiter = RateLimit()
        for _ in range(5):
            limiter.fail("10.0.0.8")
        self.assertTrue(limiter.blocked("10.0.0.8"))
        limiter.clear("10.0.0.8")
        self.assertFalse(limiter.blocked("10.0.0.8"))

    def test_long_password_rejected(self):
        stored = hash_password("a" * 12)
        self.assertFalse(verify_password("a" * 300, stored))


class FormInjectionTests(unittest.TestCase):
    def test_replace_keeps_internal_newline_if_not_rejected_earlier(self):
        # The HTTP layer rejects line breaks. This documents that a newline
        # inside a replacement would otherwise become a second directive.
        updated = conf.replace_directives("MYCALL N0CALL\n", {"MYCALL": ["MYCALL N0CALL\nPTT /dev/ttyUSB0 RTS"]})
        self.assertIn("PTT /dev/ttyUSB0 RTS", updated)


class MaskTests(unittest.TestCase):
    def test_commented_passcode_masked(self):
        masked = conf.mask_iglogin("# IGLOGIN N0CALL 12345\n")
        self.assertNotIn("12345", masked)
        self.assertIn("********", masked)


if __name__ == "__main__":
    unittest.main()

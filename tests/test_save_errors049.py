"""Regression tests for first saves and readable configuration save errors."""
import errno
import io
import os
import subprocess

REAL_RUN = subprocess.run
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_service_writes import call, load_helper


class SaveErrorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.settings = root / "settings"
        self.etc = root / "etc"
        self.bpqdir = root / "linbpq"
        for d in (self.settings, self.etc, self.bpqdir):
            d.mkdir()
        self.h = h = load_helper()
        h.ENV = self.settings / "control.env"
        h.BACKUPS = root / "backups"
        self.conf = self.etc / "direwolf.conf"
        h.ENV.write_text(f"DIREWOLF_CONF={self.conf}\n", encoding="utf-8")
        h.BPQ_CONF = self.bpqdir / "bpq32.cfg"
        h.BPQ_PROPOSED = self.bpqdir / "bpq32.cfg.proposed"
        h._bpq_owner = lambda: (os.getuid(), os.getgid())
        self.secret = "MYCALL N0CALL\nIGLOGIN N0CALL 12345\n"

    def tearDown(self):
        self.tmp.cleanup()

    def invoke(self, name, data=None):
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            rc, out = call(self.h, name, self.secret if data is None else data)
        return rc, out, err.getvalue()

    def restrict(self, directory):
        real = self.h._write_exclusive

        def write(path, data, mode):
            if Path(path).parent == directory:
                raise OSError(errno.EROFS, "Read-only file system", str(path))
            return real(path, data, mode)
        return mock.patch.object(self.h, "_write_exclusive", side_effect=write)

    def runner(self, args, **kwargs):
        # Run the temporary unit's program locally as the current test user.
        self.assertIn("--property=ProtectSystem=strict", args)
        self.assertIn("--property=ProtectHome=yes", args)
        command = list(args[args.index("/usr/bin/python3"):])
        command[-3] = str(os.getuid())
        command[-2] = str(os.getgid())
        return REAL_RUN(command, **kwargs)

    def test_first_save_uses_strict_temporary_unit(self):
        seen = []
        staged = self.settings / "staged"
        staged.write_text(self.secret, encoding="utf-8")

        def capture(args, **kwargs):
            seen.extend(args)
            return subprocess.CompletedProcess(args, 0, b"", b"")

        with mock.patch.object(self.h.subprocess, "run", side_effect=capture):
            self.h._delegate_conf_write(staged, Path("/etc/direwolf.conf"), 0o644, 0, 0, True)
        self.assertIn("--property=ProtectSystem=strict", seen)
        self.assertIn("--property=ReadWritePaths=/etc", seen)
        self.assertNotIn("12345", " ".join(seen))

        with self.restrict(self.etc), mock.patch.object(self.h.subprocess, "run", side_effect=self.runner):
            rc, backup, error = self.invoke("write_conf")
        self.assertEqual(rc, 0, error)
        self.assertEqual(self.conf.read_text(), self.secret)
        self.assertEqual((self.h.BACKUPS / backup).read_bytes(), b"# No previous configuration existed.\n")

    def test_delegated_error_names_path_and_reason(self):
        failed = subprocess.CompletedProcess(
            [], 1, b"", b"PACKETBEAM_WRITE_ERROR: Read-only file system (/etc/.direwolf.conf.tmp)\n")
        with self.restrict(self.etc), mock.patch.object(self.h.subprocess, "run", return_value=failed):
            rc, _, error = self.invoke("write_conf")
        self.assertEqual(rc, 1)
        self.assertIn(str(self.conf), error)
        self.assertIn("Read-only file system", error)
        self.assertNotIn("12345", error)
        self.assertFalse(self.conf.exists())

    def test_real_delegated_process_reports_symlink_refusal(self):
        staged = self.settings / "staged"
        staged.write_text(self.secret, encoding="utf-8")
        other = self.settings / "other"
        other.write_text("unchanged", encoding="utf-8")
        self.conf.symlink_to(other)
        with mock.patch.object(self.h.subprocess, "run", side_effect=self.runner):
            with self.assertRaises(OSError) as caught:
                self.h._delegate_conf_write(staged, self.conf, 0o644, os.getuid(), os.getgid(), False)
        self.assertIn("refusing to write a symlink", str(caught.exception))
        self.assertNotIn("12345", str(caught.exception))
        self.assertEqual(other.read_text(), "unchanged")

    def test_direct_and_timeout_errors_are_readable(self):
        with mock.patch.object(self.h, "_write_exclusive", side_effect=lambda p, d, m:
                               self._raise_or_write(p, d, m)):
            rc, _, error = self.invoke("write_conf")
        self.assertEqual(rc, 1)
        self.assertIn(f"Could not save the configuration to {self.conf}", error)
        self.assertIn("No space left on device", error)

        with self.restrict(self.etc), mock.patch.object(
                self.h.subprocess, "run",
                side_effect=subprocess.TimeoutExpired(["systemd-run", "private-argument"], 12)):
            rc, _, error = self.invoke("write_conf")
        self.assertEqual(rc, 1)
        self.assertIn("timed out after 12 seconds", error)
        self.assertIn(str(self.conf), error)
        self.assertNotIn("private-argument", error)

    def test_backup_failure_leaves_both_configurations_unchanged(self):
        self.conf.write_text("MYCALL N0CALL", encoding="utf-8")
        self.h.BPQ_CONF.write_text("ORIGINAL", encoding="utf-8")
        for name, path in (("write_conf", self.conf), ("write_bpq", self.h.BPQ_CONF)):
            with self.subTest(name=name):
                before = path.read_bytes()
                with self.restrict(self.h.BACKUPS):
                    rc, _, error = self.invoke(name)
                self.assertEqual(rc, 1)
                self.assertIn("nothing was saved", error)
                self.assertIn(str(self.h.BACKUPS), error)
                self.assertIn("Read-only file system", error)
                self.assertEqual(path.read_bytes(), before)

    def test_linbpq_normal_first_and_later_saves(self):
        rc, first, error = self.invoke("write_bpq")
        self.assertEqual(rc, 0, error)
        self.assertEqual(self.h.BPQ_CONF.read_text(), self.secret)
        self.assertEqual((self.h.BACKUPS / first).read_text(), "# No previous LinBPQ configuration existed." + chr(10))
        rc, second, error = self.invoke("write_bpq", "SECOND")
        self.assertEqual(rc, 0, error)
        self.assertEqual((self.h.BACKUPS / second).read_text(), self.secret)

    def test_linbpq_read_only_directory_uses_temporary_unit(self):
        with self.restrict(self.bpqdir), mock.patch.object(self.h.subprocess, "run", side_effect=self.runner):
            rc, _, error = self.invoke("write_bpq")
            self.assertEqual(rc, 0, error)
            self.assertEqual(self.h.BPQ_CONF.read_text(), self.secret)
            rc, backup, error = self.invoke("write_bpq", "SECOND")
        self.assertEqual(rc, 0, error)
        self.assertEqual(self.h.BPQ_CONF.read_text(), "SECOND")
        self.assertEqual((self.h.BACKUPS / backup).read_text(), self.secret)
        self.assertEqual([p.name for p in self.settings.iterdir()], ["control.env"])

    def test_linbpq_error_names_path_and_reason(self):
        failed = subprocess.CompletedProcess([], 1, b"", b"PACKETBEAM_WRITE_ERROR: Permission denied")
        with self.restrict(self.bpqdir), mock.patch.object(self.h.subprocess, "run", return_value=failed):
            rc, _, error = self.invoke("write_bpq")
        self.assertEqual(rc, 1)
        self.assertEqual(error.strip(),
                         f"Could not save the LinBPQ configuration to {self.h.BPQ_CONF}: Permission denied. Check the file's owner and permissions, or ask an administrator to fix them.")


    def _raise_or_write(self, path, data, mode):
        if Path(path).parent == self.etc:
            raise OSError(errno.ENOSPC, "No space left on device", str(self.conf))
        return load_helper()._write_exclusive(path, data, mode)


if __name__ == "__main__":
    unittest.main()

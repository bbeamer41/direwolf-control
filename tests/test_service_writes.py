"""The installed service must allow every write made by the root helper."""
import errno
import io
import os
import shlex
import stat
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

try:
    import test_install
except ImportError:
    from tests import test_install

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "deploy" / "pb-helper"


def load_helper(path=HELPER):
    module = types.ModuleType("pb_helper_permissions")
    exec(compile(Path(path).read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
    return module


def parse_unit(path):
    """Parse a systemd unit into its service properties, retaining repeated values."""
    section = None
    result = {}
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        if section == "Service" and "=" in line:
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if not value:
                result[key] = []
            else:
                result.setdefault(key, []).append(value)
    return result


def covered(path, writable):
    path = Path(path)
    for entry in writable:
        value = entry[1:] if entry.startswith("-") else entry
        allowed = Path(value)
        if path == allowed or allowed in path.parents:
            return True
    return False


def call(helper, name, data):
    stdin = io.TextIOWrapper(io.BytesIO(data.encode("utf-8")), encoding="utf-8")
    with mock.patch.object(helper.sys, "stdin", stdin), \
            mock.patch("sys.stdout", new_callable=io.StringIO) as out:
        rc = getattr(helper, name)()
    return rc, out.getvalue().strip()


class InstalledUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = test_install.InstallerTests("test_fresh_install_custom_port")
        cls.fixture.setUp()
        try:
            result = cls.fixture.run_install("--port", str(test_install.free_port()))
            if result.returncode != 0:
                raise AssertionError(result.stdout + result.stderr)
            cls.prefix = cls.fixture.prefix
            cls.unit = parse_unit(cls.prefix / "etc/systemd/system/packetbeam.service")
            cls.helper = load_helper(cls.prefix / "usr/local/lib/packetbeam/pb-helper")
            cls.writable = [
                item
                for value in cls.unit.get("ReadWritePaths", [])
                for item in shlex.split(value)
            ]
        except BaseException:
            cls.fixture.tearDown()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.fixture.tearDown()

    def test_installed_unit_keeps_system_protection(self):
        self.assertEqual(self.unit.get("ProtectSystem"), ["full"])
        self.assertEqual(self.unit.get("NoNewPrivileges"), ["no"])
        normalized = {item.lstrip("-") for item in self.writable}
        self.assertFalse(normalized & {"/", "/etc", "/usr", "/boot", "/usr/local"})

    def test_every_helper_write_target_is_writable(self):
        h = self.helper
        # Use the settings created by this test installation, not the host's settings.
        h.ENV = self.prefix / "etc/packetbeam/control.env"
        conf = h.load_conf_path()
        h.ENV = Path("/etc/packetbeam/control.env")

        directory_targets = {
            "password file replacement": h.ENV.parent,
            "old initial password removal": h.ENV.with_name("initial-password").parent,
            "Dire Wolf backups": h.BACKUPS,
            "LinBPQ backups": h.BACKUPS,
            "LinBPQ configuration replacement": h.BPQ_CONF.parent,
            "Dire Wolf staging file": h.ENV.parent,
        }
        for label, directory in directory_targets.items():
            with self.subTest(target=label, path=str(directory)):
                self.assertTrue(covered(directory, self.writable),
                                f"{label}: {directory} is not covered by ReadWritePaths")

        self.assertTrue(covered(conf, self.writable),
                        f"{conf} is not covered by ReadWritePaths")
        self.assertTrue(covered(Path("/etc/systemd/system"), self.writable),
                        "The radio control service file directory is not covered by ReadWritePaths")
        if not covered(conf.parent, self.writable):
            self.assertTrue(callable(getattr(h, "_write_conf_in_protected_dir", None)))

    def test_helper_path_constants_are_all_accounted_for(self):
        h = self.helper
        known = {"ENV", "BACKUPS", "BPQ_CONF", "BPQ_PROPOSED", "RIGCTLD_UNIT_PATH"}
        constants = {name for name, value in vars(h).items()
                     if name.isupper() and isinstance(value, Path)}
        self.assertEqual(constants, known,
                         "A helper path was added; check that the service unit allows writing it.")

    def test_absent_optional_radio_paths_do_not_prevent_startup(self):
        self.assertIn("-/etc/direwolf.conf", self.writable)
        self.assertIn("-/opt/linbpq", self.writable)

    def test_selftest_script_is_executable(self):
        path = ROOT / "scripts" / "selftest-writes.sh"
        self.assertTrue(path.is_file())
        self.assertTrue(path.stat().st_mode & stat.S_IXUSR)
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


class ProtectedDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.settings = root / "packetbeam"
        self.etc = root / "etc"
        self.settings.mkdir()
        self.etc.mkdir()
        self.helper = load_helper()
        self.helper.ENV = self.settings / "control.env"
        self.helper.BACKUPS = root / "backups"
        self.conf = self.etc / "direwolf.conf"
        self.helper.ENV.write_text(f"DIREWOLF_CONF={self.conf}\n", encoding="utf-8")
        real_write = self.helper._write_exclusive

        def restricted_write(path, data, mode):
            if Path(path).parent == self.etc:
                raise OSError(errno.EROFS, "Read-only file system")
            return real_write(path, data, mode)

        self.patch = mock.patch.object(self.helper, "_write_exclusive", side_effect=restricted_write)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def existing(self):
        self.conf.write_text("MYCALL N0CALL\n# original longer content\n", encoding="utf-8")
        self.conf.chmod(0o640)

    def assert_no_staging(self):
        self.assertEqual([p.name for p in self.settings.iterdir()], ["control.env"])

    def test_existing_file_is_backed_up_and_saved_in_place(self):
        self.existing()
        before = self.conf.stat()
        rc, backup = call(self.helper, "write_conf", "MYCALL N0CALL-1\n")
        self.assertEqual(rc, 0)
        self.assertEqual(self.conf.read_text(), "MYCALL N0CALL-1\n")
        self.assertEqual((self.helper.BACKUPS / backup).read_text(),
                         "MYCALL N0CALL\n# original longer content\n")
        after = self.conf.stat()
        self.assertEqual((before.st_ino, before.st_uid, before.st_gid, stat.S_IMODE(before.st_mode)),
                         (after.st_ino, after.st_uid, after.st_gid, stat.S_IMODE(after.st_mode)))
        self.assert_no_staging()

    def test_failed_in_place_write_restores_original(self):
        self.existing()
        original = self.conf.read_bytes()
        real = self.helper._pwrite_all
        calls = []

        def fail_once(fd, data):
            calls.append(data)
            if len(calls) == 1:
                os.pwrite(fd, b"X", 0)
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(fd, data)

        with mock.patch.object(self.helper, "_pwrite_all", side_effect=fail_once), \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            rc, _ = call(self.helper, "write_conf", "MYCALL N0CALL-1\n")
        self.assertEqual(rc, 1)
        self.assertEqual(self.conf.read_bytes(), original)
        self.assert_no_staging()

    def test_other_write_errors_do_not_fall_back(self):
        self.existing()
        original = self.conf.read_bytes()
        writer = self.helper._write_exclusive

        def write(path, data, mode):
            if Path(path).parent == self.etc:
                raise PermissionError(errno.EACCES, "Permission denied")
            return writer(path, data, mode)

        with mock.patch.object(self.helper, "_write_conf_in_protected_dir") as fallback, \
                mock.patch.object(self.helper, "_write_exclusive", side_effect=write), \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            rc, _ = call(self.helper, "write_conf", "MYCALL N0CALL-1\n")
        self.assertEqual(rc, 1)
        fallback.assert_not_called()
        self.assertEqual(self.conf.read_bytes(), original)

    def run_local(self, data):
        real_run = subprocess.run

        def delegated(args, **kwargs):
            index = args.index("/usr/bin/python3")
            command = list(args[index:])
            self.assertEqual(command[-5], str(self.conf))
            self.assertIn("--property=ProtectSystem=strict", args)
            self.assertIn("--property=ReadWritePaths=" + str(self.etc), args)
            command[-3] = str(os.getuid())
            command[-2] = str(os.getgid())
            return real_run(command, **kwargs)

        with mock.patch.object(self.helper.subprocess, "run", side_effect=delegated):
            return call(self.helper, "write_conf", data)

    def test_missing_configuration_is_created_and_can_be_saved_again(self):
        rc, _ = self.run_local("MYCALL N0CALL\n")
        self.assertEqual(rc, 0)
        self.assertEqual(self.conf.read_text(), "MYCALL N0CALL\n")
        real_open = os.open

        def restricted_open(path, flags, *args, **kwargs):
            if Path(path) == self.conf and flags & os.O_RDWR:
                raise OSError(errno.EROFS, "Read-only file system")
            return real_open(path, flags, *args, **kwargs)

        with mock.patch.object(self.helper.os, "open", side_effect=restricted_open):
            rc, backup = self.run_local("MYCALL N0CALL-1\n")
        self.assertEqual(rc, 0)
        self.assertEqual(self.conf.read_text(), "MYCALL N0CALL-1\n")
        self.assertEqual((self.helper.BACKUPS / backup).read_text(), "MYCALL N0CALL\n")
        self.assert_no_staging()

    def test_delegated_failure_is_reported(self):
        with mock.patch.object(self.helper.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 1)), \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            rc, _ = call(self.helper, "write_conf", "MYCALL N0CALL\n")
        self.assertEqual(rc, 1)
        self.assertFalse(self.conf.exists())
        self.assert_no_staging()


if __name__ == "__main__":
    unittest.main()

"""Installer migration and port handling."""
import os
import shutil
import socket
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install.sh"


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-install-"))
        self.fakebin = self.tmp / "bin"
        self.fakebin.mkdir()
        self.log = self.tmp / "systemctl.log"
        self._write_fake("systemctl", "#!/bin/sh\necho \"$*\" >> \"$SYSTEMCTL_LOG\"\nif [ \"$1\" = show ]; then echo 0; fi\nexit 0\n")
        self._write_fake("visudo", "#!/bin/sh\nexit 0\n")
        self._write_fake("useradd", "#!/bin/sh\nexit 0\n")
        self._write_fake("usermod", "#!/bin/sh\nexit 0\n")
        self.prefix = self.tmp / "root"
        self.prefix.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_fake(self, name, text):
        path = self.fakebin / name
        path.write_text(text)
        path.chmod(0o755)

    def run_install(self, *args, port_busy=None):
        env = os.environ.copy()
        env["PATH"] = str(self.fakebin) + os.pathsep + env.get("PATH", "")
        env["PACKETBEAM_ROOT"] = str(self.prefix)
        env["SYSTEMCTL_LOG"] = str(self.log)
        cmd = ["unshare", "-r", "bash", str(INSTALL), *args]
        return subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True)

    def old_install(self, port="8766"):
        etc = self.prefix / "etc/direwolf-control"
        state = self.prefix / "var/lib/direwolf-control"
        etc.mkdir(parents=True)
        state.mkdir(parents=True)
        (state / "backups").mkdir()
        env = etc / "control.env"
        env.write_text(
            "BIND=0.0.0.0\nPORT=%s\nDIREWOLF_CONF=/etc/direwolf.conf\nPASSWORD_HASH=pbkdf2_sha256$600000$00$11\n" % port
        )
        env.chmod(0o600)
        initial = etc / "initial-password"
        initial.write_text("not-a-real-password\n")
        initial.chmod(0o600)
        token = state / "ai-token"
        token.write_text("token-placeholder\n")
        token.chmod(0o600)
        ai = state / "ai.json"
        ai.write_text('{"enabled": true, "model": "qwen2.5:3b"}\n')
        ai.chmod(0o600)
        backup = state / "backups" / "direwolf.conf.20261229-120000"
        backup.write_text("MYCALL N0CALL\n")
        backup.chmod(0o600)
        state.chmod(0o750)
        etc.chmod(0o750)
        unit = self.prefix / "etc/systemd/system/direwolf-control.service"
        unit.parent.mkdir(parents=True)
        unit.write_text("[Unit]\nDescription=old\n")
        helper = self.prefix / "usr/local/lib/direwolf-control"
        helper.mkdir(parents=True)
        (helper / "dwctl-helper").write_text("old\n")
        app = self.prefix / "opt/direwolf-control"
        app.mkdir(parents=True)
        (app / "marker").write_text("old\n")
        cli = self.prefix / "usr/local/bin/direwolf-control"
        cli.parent.mkdir(parents=True)
        cli.write_text("old cli\n")
        return env

    def test_fresh_install_custom_port(self):
        port = free_port()
        result = self.run_install("--port", str(port))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        env = (self.prefix / "etc/packetbeam/control.env").read_text()
        self.assertIn("PORT=%s\n" % port, env)
        self.assertIn(":%s " % port, result.stdout)
        self.assertTrue((self.prefix / "usr/local/bin/packetbeam").exists())
        alias = self.prefix / "usr/local/bin/direwolf-control"
        self.assertTrue(alias.is_symlink())
        self.assertEqual(os.readlink(alias), "packetbeam")
        self.assertTrue((self.prefix / "etc/systemd/system/packetbeam.service").exists())
        self.assertTrue((self.prefix / "usr/local/lib/packetbeam/pb-helper").exists())

    def test_upgrade_keeps_saved_port(self):
        port = free_port()
        first = self.run_install("--port", str(port))
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        second = self.run_install()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        env = (self.prefix / "etc/packetbeam/control.env").read_text()
        self.assertIn("PORT=%s\n" % port, env)
        self.assertIn(":%s " % port, second.stdout)
        self.assertIn("Keeping the existing dashboard password.", second.stdout)

    def test_migration_preserves_password_and_state(self):
        old_env = self.old_install("8766")
        before = old_env.read_bytes()
        mode_before = stat.S_IMODE(old_env.stat().st_mode)
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        new_env = self.prefix / "etc/packetbeam/control.env"
        self.assertEqual(new_env.read_bytes(), before)
        self.assertEqual(stat.S_IMODE(new_env.stat().st_mode), mode_before)
        self.assertEqual(stat.S_IMODE(new_env.stat().st_mode), 0o600)
        self.assertFalse((self.prefix / "etc/direwolf-control").exists())
        self.assertFalse((self.prefix / "var/lib/direwolf-control").exists())
        self.assertFalse((self.prefix / "etc/systemd/system/direwolf-control.service").exists())
        self.assertFalse((self.prefix / "opt/direwolf-control").exists())
        self.assertFalse((self.prefix / "usr/local/lib/direwolf-control").exists())
        state = self.prefix / "var/lib/packetbeam"
        self.assertEqual((state / "ai.json").read_text(), '{"enabled": true, "model": "qwen2.5:3b"}\n')
        self.assertEqual(stat.S_IMODE((state / "ai-token").stat().st_mode), 0o600)
        self.assertTrue((state / "backups" / "direwolf.conf.20261229-120000").exists())
        self.assertEqual(stat.S_IMODE((self.prefix / "etc/packetbeam/initial-password").stat().st_mode), 0o600)
        self.assertIn("PORT=8766\n", new_env.read_text())
        self.assertIn(":8766 ", result.stdout)
        log = self.log.read_text()
        self.assertIn("stop direwolf-control.service", log)
        self.assertIn("disable direwolf-control.service", log)
        self.assertIn("restart packetbeam.service", log)
        alias = self.prefix / "usr/local/bin/direwolf-control"
        self.assertTrue(alias.is_symlink())
        self.assertEqual(os.readlink(alias), "packetbeam")

        again = self.run_install()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(new_env.read_bytes(), before)
        self.assertIn(":8766 ", again.stdout)

    def test_port_conflict_uses_configured_port(self):
        port = free_port()
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(1)
        try:
            self.old_install(str(port))
            result = self.run_install()
        finally:
            listener.close()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Port %s is already in use" % port, result.stderr)
        # Migration already moved settings before the conflict check, and kept them.
        self.assertTrue((self.prefix / "etc/packetbeam/control.env").exists() or (self.prefix / "etc/direwolf-control/control.env").exists())

    def test_invalid_port_rejected(self):
        result = self.run_install("--port", "70000")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Invalid port", result.stderr)
        result = self.run_install("--port", "abc")
        self.assertEqual(result.returncode, 2)


    def test_new_install_uses_default_password_and_requires_change(self):
        from packetbeam.auth import load_env, verify_password
        port = free_port()
        result = self.run_install("--port", str(port))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        etc = self.prefix / "etc/packetbeam"
        env = etc / "control.env"
        values = load_env(str(env))
        self.assertEqual(values["MUST_CHANGE_PASSWORD"], "1")
        self.assertTrue(values["PASSWORD_HASH"].startswith("pbkdf2_sha256$"))
        self.assertTrue(verify_password("packetbeam", values["PASSWORD_HASH"]))
        self.assertFalse((etc / "initial-password").exists())
        self.assertEqual(sorted(x.name for x in etc.iterdir()), ["control.env"])
        self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)
        self.assertIn("Log in with the default password: packetbeam", result.stdout)
        self.assertIn("You must change this password", result.stdout)

        # Upgrading before the first password change keeps the requirement.
        before = env.read_bytes()
        again = self.run_install()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(env.read_bytes(), before)

    def test_upgrade_keeps_existing_password_unflagged(self):
        from packetbeam.auth import hash_password, load_env, verify_password
        port = free_port()
        etc = self.prefix / "etc/packetbeam"
        etc.mkdir(parents=True)
        env = etc / "control.env"
        env.write_text("BIND=0.0.0.0\nPORT=%s\nDIREWOLF_CONF=/etc/direwolf.conf\nPASSWORD_HASH=%s\n"
                       % (port, hash_password("existing-secret")))
        env.chmod(0o600)
        before = env.read_bytes()
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(env.read_bytes(), before)
        values = load_env(str(env))
        self.assertNotIn("MUST_CHANGE_PASSWORD", values)
        self.assertTrue(verify_password("existing-secret", values["PASSWORD_HASH"]))
        self.assertNotIn("default password: packetbeam", result.stdout)
        self.assertIn("Log in with your existing dashboard password.", result.stdout)


if __name__ == "__main__":
    unittest.main()

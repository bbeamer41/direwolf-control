"""Installer handling of Dire Wolf and LinBPQ, with apt, curl, and systemctl mocked."""
import hashlib
import os
import socket
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install.sh"


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class RadioInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pb-radio-"))
        self.prefix = self.tmp / "root"
        self.prefix.mkdir()
        self.fakebin = self.tmp / "bin"
        self.fakebin.mkdir()
        self.log = self.tmp / "commands.log"
        self.downloads = self.tmp / "downloads"
        self.downloads.mkdir()
        (self.downloads / "linbpq64").write_bytes(b"fake linbpq binary\n")
        with zipfile.ZipFile(self.downloads / "HTMLPages.zip", "w") as zf:
            zf.writestr("index.htmlx", "pages")
        self.sha = hashlib.sha256((self.downloads / "linbpq64").read_bytes()).hexdigest()
        self.html_sha = hashlib.sha256((self.downloads / "HTMLPages.zip").read_bytes()).hexdigest()
        self.write_fake("systemctl", '''#!/bin/sh
echo "systemctl $*" >> "$CMD_LOG"
case "$1" in
  is-active)
    unit=""
    for arg in "$@"; do case "$arg" in *.service) unit="$arg" ;; esac; done
    [ -f "$STATE_DIR_TEST/$unit.active" ] && exit 0
    exit 3 ;;
  is-enabled) if [ -f "$STATE_DIR_TEST/$2.enabled" ]; then echo enabled; else echo disabled; fi; exit 0 ;;
  show) echo 0 ;;
esac
exit 0
''')
        self.write_fake("visudo", "#!/bin/sh\nexit 0\n")
        self.write_fake("useradd", "#!/bin/sh\necho \"useradd $*\" >> \"$CMD_LOG\"\nexit 0\n")
        self.write_fake("usermod", "#!/bin/sh\necho \"usermod $*\" >> \"$CMD_LOG\"\nexit 0\n")
        self.write_fake("apt-get", '''#!/bin/sh
echo "apt-get $*" >> "$CMD_LOG"
for arg in "$@"; do
  if [ "$arg" = direwolf ]; then
    mkdir -p "$PACKETBEAM_ROOT/usr/bin" "$PACKETBEAM_ROOT/usr/lib/systemd/system"
    printf '#!/bin/sh\\nexit 0\\n' > "$PACKETBEAM_ROOT/usr/bin/direwolf"
    chmod 755 "$PACKETBEAM_ROOT/usr/bin/direwolf"
    echo '[Service]' > "$PACKETBEAM_ROOT/usr/lib/systemd/system/direwolf.service"
  fi
done
exit 0
''')
        self.write_fake("curl", '''#!/bin/sh
echo "curl $*" >> "$CMD_LOG"
out=""
url=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -*) shift ;;
    *) url="$1"; shift ;;
  esac
done
name=${url##*/}
cp "$DOWNLOADS/$name" "$out"
''')
        # Pretend the machine is x86_64 and that direwolf is absent unless the test creates it.
        self.write_fake("uname", "#!/bin/sh\nif [ \"$1\" = -m ]; then echo x86_64; else /usr/bin/uname \"$@\"; fi\n")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_fake(self, name, text):
        path = self.fakebin / name
        path.write_text(text)
        path.chmod(0o755)

    def run_install(self, *args):
        env = os.environ.copy()
        env["PATH"] = str(self.fakebin) + os.pathsep + env.get("PATH", "")
        env["PACKETBEAM_ROOT"] = str(self.prefix)
        env["PACKETBEAM_TEST_RADIO"] = "1"
        env["CMD_LOG"] = str(self.log)
        env["SYSTEMCTL_LOG"] = str(self.log)
        env["DOWNLOADS"] = str(self.downloads)
        env["PACKETBEAM_HTML_SHA256"] = self.html_sha
        env["STATE_DIR_TEST"] = str(self.tmp)
        # The pinned checksum is for the real download. Tests supply the fake file's checksum.
        if "--linbpq-sha256" not in args and "--no-linbpq" not in args:
            args = (*args, "--linbpq-sha256", self.sha)
        cmd = ["unshare", "-r", "bash", str(INSTALL), "--port", str(free_port()), *args]
        return subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True)

    def commands(self):
        return self.log.read_text() if self.log.exists() else ""

    def test_fresh_install_adds_stopped_direwolf_and_linbpq(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Dire Wolf:  installed, stopped", result.stdout)
        self.assertIn("LinBPQ:     installed, stopped", result.stdout)
        self.assertTrue((self.prefix / "usr/bin/direwolf").exists())
        self.assertFalse((self.prefix / "etc/direwolf.conf").exists())
        binary = self.prefix / "opt/linbpq/linbpq"
        self.assertEqual(binary.read_bytes(), b"fake linbpq binary\n")
        self.assertTrue((self.prefix / "opt/linbpq/HTML/index.htmlx").exists())
        self.assertFalse((self.prefix / "opt/linbpq/bpq32.cfg").exists())
        self.assertTrue((self.prefix / "etc/systemd/system/linbpq.service").exists())
        log = self.commands()
        self.assertIn("systemctl stop direwolf.service", log)
        self.assertIn("systemctl disable direwolf.service", log)
        self.assertIn("systemctl stop linbpq.service", log)
        self.assertIn("systemctl disable linbpq.service", log)
        self.assertNotIn("systemctl start direwolf", log)
        self.assertNotIn("systemctl start linbpq", log)
        self.assertNotIn("dialout", log)
        marker = (self.prefix / "var/lib/packetbeam/radio-software-installed-by-packetbeam").read_text()
        self.assertIn("direwolf", marker)
        self.assertIn("linbpq", marker)
        self.assertFalse((self.prefix / "usr/sbin/policy-rc.d").exists())

    def test_existing_radio_software_is_untouched(self):
        dw = self.prefix / "usr/bin/direwolf"
        dw.parent.mkdir(parents=True)
        dw.write_text("existing direwolf\n")
        dw.chmod(0o755)
        bpq = self.prefix / "opt/linbpq"
        bpq.mkdir(parents=True)
        (bpq / "linbpq").write_text("existing linbpq\n")
        (bpq / "bpq32.cfg").write_text("NODECALL=N0CALL\n")
        (self.tmp / "direwolf.service.active").write_text("")
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Dire Wolf:  already present, untouched (running", result.stdout)
        self.assertIn("LinBPQ:     already present, untouched", result.stdout)
        self.assertEqual(dw.read_text(), "existing direwolf\n")
        self.assertEqual((bpq / "linbpq").read_text(), "existing linbpq\n")
        self.assertEqual((bpq / "bpq32.cfg").read_text(), "NODECALL=N0CALL\n")
        log = self.commands()
        self.assertNotIn("apt-get", log)
        self.assertNotIn("curl", log)
        self.assertNotIn("stop direwolf.service", log)
        self.assertNotIn("disable direwolf.service", log)
        self.assertNotIn("stop linbpq.service", log)
        self.assertFalse((self.prefix / "var/lib/packetbeam/radio-software-installed-by-packetbeam").exists())

    def test_skip_flags(self):
        result = self.run_install("--no-direwolf", "--no-linbpq")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Dire Wolf:  skipped (--no-direwolf)", result.stdout)
        self.assertIn("LinBPQ:     skipped (--no-linbpq)", result.stdout)
        self.assertFalse((self.prefix / "opt/linbpq").exists())
        self.assertNotIn("apt-get", self.commands())

    def test_bad_checksum_does_not_install_linbpq(self):
        result = self.run_install("--no-direwolf", "--linbpq-sha256", "0" * 64)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("did not match its checksum", result.stdout)
        self.assertFalse((self.prefix / "opt/linbpq/linbpq").exists())

    def test_upgrade_replaces_binary_but_keeps_config(self):
        bpq = self.prefix / "opt/linbpq"
        bpq.mkdir(parents=True)
        (bpq / "linbpq").write_text("old linbpq\n")
        (bpq / "bpq32.cfg").write_text("NODECALL=N0CALL\n")
        result = self.run_install("--no-direwolf", "--upgrade-linbpq")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("LinBPQ:     upgraded", result.stdout)
        self.assertEqual((bpq / "linbpq").read_bytes(), b"fake linbpq binary\n")
        self.assertEqual((bpq / "linbpq.previous").read_text(), "old linbpq\n")
        self.assertEqual((bpq / "bpq32.cfg").read_text(), "NODECALL=N0CALL\n")

    def test_upgrade_refuses_while_linbpq_is_running(self):
        bpq = self.prefix / "opt/linbpq"
        bpq.mkdir(parents=True)
        (bpq / "linbpq").write_text("old linbpq\n")
        (self.tmp / "linbpq.service.active").write_text("")
        result = self.run_install("--no-direwolf", "--upgrade-linbpq")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("LinBPQ is running", result.stdout)
        self.assertEqual((bpq / "linbpq").read_text(), "old linbpq\n")

    def test_second_run_leaves_freshly_installed_software_alone(self):
        first = self.run_install()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.log.write_text("")
        second = self.run_install()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("Dire Wolf:  already present, untouched", second.stdout)
        self.assertIn("LinBPQ:     already present, untouched", second.stdout)
        self.assertNotIn("apt-get", self.commands())
        self.assertNotIn("curl", self.commands())


class HttpPortTests(unittest.TestCase):
    def test_busy_8080_selects_next_free_port(self):
        from unittest import mock
        from packetbeam import server
        station = {"http_port": "8080", "telnet_port": "8010", "kiss_port": "8001"}
        with mock.patch.object(server.system, "listening_ports", return_value=[{"port": 8080}, {"port": 8081}]):
            note = server.choose_free_http_port(station, {}, "missing")
        self.assertEqual(station["http_port"], "8082")
        self.assertIn("8080 is already used", note)
        self.assertIn("8082", note)

    def test_free_8080_and_existing_config_are_unchanged(self):
        from unittest import mock
        from packetbeam import server
        station = {"http_port": "8080", "telnet_port": "8010", "kiss_port": "8001"}
        with mock.patch.object(server.system, "listening_ports", return_value=[]):
            self.assertEqual(server.choose_free_http_port(station, {}, "missing"), "")
        self.assertEqual(station["http_port"], "8080")
        with mock.patch.object(server.system, "listening_ports", return_value=[{"port": 8080}]):
            self.assertEqual(server.choose_free_http_port(station, {}, "live"), "")
        self.assertEqual(station["http_port"], "8080")


if __name__ == "__main__":
    unittest.main()

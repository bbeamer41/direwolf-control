"""Sudo rules and permission checks work with both sudo and sudo-rs."""
import ast
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_http
import test_install
from test_service_writes import load_helper
from packetbeam import selftest, server, system

ROOT = Path(__file__).resolve().parents[1]
DW = "direwolf.conf.20261229-120000"
BPQ = "bpq32.cfg.20261229-120001"


class SudoRulesTests(unittest.TestCase):
    def test_sudoers_uses_only_exact_commands_and_the_fixed_helper(self):
        commands = []
        for line in (ROOT / "deploy/sudoers-packetbeam").read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            prefix = "direwolfctl ALL=(root) NOPASSWD: "
            self.assertTrue(line.startswith(prefix), line)
            command = line[len(prefix):]
            commands.append(command)
            self.assertNotRegex(command, r"[*?\[\],!^]")
            self.assertNotIn("ALL", command.split())
        helpers = [c for c in commands if "pb-helper" in c]
        self.assertEqual(helpers, [system.HELPER])
        for command in selftest.privileged_commands():
            with self.subTest(command=command):
                if command[0] == system.HELPER:
                    self.assertIn(system.HELPER, commands)
                else:
                    self.assertIn(" ".join(command), commands)

    def test_selftest_covers_every_helper_command(self):
        tree = ast.parse((ROOT / "deploy/pb-helper").read_text())
        helper_commands = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.Compare) and isinstance(node.left, ast.Name)
                    and node.left.id == "cmd" and isinstance(node.comparators[0], ast.Constant)):
                helper_commands.add(node.comparators[0].value)
        checked = {c[1] for c in selftest.privileged_commands() if c[0] == system.HELPER}
        self.assertTrue(helper_commands)
        self.assertEqual(checked, helper_commands)


class BackupHelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.h = load_helper()
        self.h.BACKUPS = self.base / "backups"
        self.h.BACKUPS.mkdir()
        self.h.ENV = self.base / "control.env"

    def tearDown(self):
        self.tmp.cleanup()

    def invoke(self, *args, data=""):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        err = io.StringIO()
        stdin = io.TextIOWrapper(io.BytesIO(data.encode()), encoding="utf-8")
        with mock.patch.object(self.h.os, "geteuid", return_value=0), \
                mock.patch.object(sys, "argv", ["pb-helper", *args]), \
                mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err), \
                mock.patch.object(sys, "stdin", stdin):
            rc = self.h.run_main()
            out.flush()
            value = out.buffer.getvalue().decode()
        return rc, value, err.getvalue()

    def test_lists_and_reads_direwolf_and_linbpq_backups(self):
        names = []
        for base in ("direwolf.conf", "bpq32.cfg"):
            for suffix in ("", "-1", "-10", "-999"):
                name = f"{base}.20261229-120000{suffix}"
                (self.h.BACKUPS / name).write_text("content " + name)
                names.append(name)
        (self.h.BACKUPS / "linbpq.service.20261229-v0.3.0").write_text("private")
        rc, listing, err = self.invoke("list-backups")
        self.assertEqual(rc, 0, err)
        self.assertEqual(set(listing.splitlines()), set(names))
        for name in names:
            with mock.patch.object(system, "run", side_effect=lambda args, **kw: self._via(args)):
                self.assertEqual(system.read_backup(name), (True, "content " + name))

    def _via(self, args):
        rc, out, err = self.invoke(*args[3:])
        return subprocess.CompletedProcess(args, rc, out, err)

    def test_rejects_traversal_unknown_commands_and_extra_arguments(self):
        secret = self.base / "secret"
        secret.write_text("secret content")
        bad = [
            "../secret", "/etc/shadow", str(secret), "..", "", DW + "/../../secret",
            DW + "\n", "-" + DW, "direwolf.conf.*", "bpq32.cfg.20261229-120000-1000",
            "linbpq.service.20261229-v0.3.0", "direwolf.conf.２０２６１２２９-120000",
        ]
        for name in bad:
            with self.subTest(name=name):
                rc, out, err = self.invoke("read-backup", name)
                self.assertEqual(rc, 2)
                self.assertEqual(out, "")
                self.assertIn("backup name is not valid", err)
                with mock.patch.object(system, "run") as run:
                    ok, message = system.read_backup(name)
                self.assertFalse(ok)
                run.assert_not_called()
                self.assertIn("Choose", message)
        for args in ([], ["sh", "-c", "id"], ["read-conf", "/etc/shadow"],
                     ["read-backup"], ["read-backup", DW, BPQ], ["write-conf", "/etc/other"]):
            with self.subTest(args=args):
                rc, out, err = self.invoke(*args)
                self.assertEqual(rc, 2)
                self.assertEqual(out, "")
                self.assertTrue(err)

    def test_refuses_symbolic_links(self):
        secret = self.base / "secret"
        secret.write_text("secret content")
        (self.h.BACKUPS / DW).symlink_to(secret)
        rc, out, err = self.invoke("read-backup", DW)
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertIn("symbolic link", err)
        real = self.base / "real"
        real.mkdir()
        (real / BPQ).write_text("secret content")
        link = self.base / "linked"
        link.symlink_to(real)
        self.h.BACKUPS = link
        rc, out, err = self.invoke("read-backup", BPQ)
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")

    def test_write_probes_change_nothing(self):
        conf = self.base / "direwolf.conf"
        conf.write_text("MYCALL N0CALL\n")
        for command, (data, expected) in selftest.WRITE_PROBES.items():
            with self.subTest(command=command):
                rc, out, err = self.invoke(command, data=data)
                self.assertEqual(rc, 2, err)
                self.assertIn(expected, err)
        self.assertEqual(list(self.h.BACKUPS.iterdir()), [])
        self.assertFalse(self.h.ENV.exists())


class SelfTestTests(unittest.TestCase):
    def simulate(self, denied=(), backups=(DW, BPQ)):
        calls = []

        def fake(args, input_text="", timeout=10):
            calls.append((list(args), input_text))

            def result(rc=0, out="", err=""):
                return subprocess.CompletedProcess(args, rc, out, err)

            if args == ["sudo", "--version"]:
                return result(out="sudo-rs test\n")
            if args[:3] == ["sudo", "-n", "-l"]:
                command = args[3:]
                if len(command) > 1 and command[1] in denied:
                    return result(1)
                return result(out=" ".join(command))
            self.assertEqual(args[:3], ["sudo", "-n", system.HELPER],
                             "The self-test must not execute service commands")
            command = args[3:]
            if command[0] in denied:
                return result(1, err="sudo: I'm sorry direwolfctl. I'm afraid I can't do that")
            name = command[0]
            outputs = {
                "read-conf": "OK\nprivate configuration\n",
                "read-bpq": "LIVE\nprivate bpq\n",
                "bbs-stats": "{}",
                "check-ai-key": "MISSING",
                "holders": "",
                "list-backups": "".join(b + "\n" for b in backups),
            }
            if name in outputs:
                return result(out=outputs[name])
            if name in selftest.WRITE_PROBES:
                return result(2, err=selftest.WRITE_PROBES[name][1])
            if name == "read-backup":
                if command[1] in backups:
                    return result(out="private backup")
                if command[1].startswith(".."):
                    return result(2, err="the backup name is not valid")
                return result(1, err="the file was not found")
            return result(2, err="The PacketBeam helper does not support the command")

        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as etc, \
                mock.patch.dict(os.environ, {"PACKETBEAM_ENV": os.path.join(etc, "control.env")}), \
                mock.patch.object(selftest, "_call", side_effect=fake), \
                mock.patch.object(selftest, "check_helper_files", side_effect=lambda r: (r.ok("files"), True)[1]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            report = selftest.run_checks()
        return report, calls, out.getvalue() + err.getvalue()

    def test_passes_without_printing_saved_content(self):
        report, calls, output = self.simulate()
        self.assertEqual(report.failures, 0, output)
        self.assertNotIn("private", output)
        reads = [args[-1] for args, _ in calls if len(args) > 3 and args[3] == "read-backup"]
        self.assertIn(DW, reads)
        self.assertIn(BPQ, reads)

    def test_new_machine_without_backups_passes(self):
        report, _, output = self.simulate(backups=())
        self.assertEqual(report.failures, 0, output)

    def test_denied_backup_preview_is_reported(self):
        report, _, output = self.simulate(denied=("read-backup",))
        self.assertGreater(report.failures, 0)
        self.assertIn("FAIL Could not read /var/lib/packetbeam/backups/" + DW, output)
        self.assertIn("I'm afraid I can't do that", output)
        self.assertIn("/etc/sudoers.d/direwolfctl", output)

    def test_health_check_reports_denial(self):
        denied = subprocess.CompletedProcess([], 1, "", "")
        with mock.patch.object(selftest, "_call", return_value=denied):
            name, ok, detail, fix = selftest.health_check()
        self.assertFalse(ok)
        self.assertIn("read-conf", detail)
        self.assertIn("self-test", fix)

    def test_missing_helper_is_reported(self):
        report = selftest.Report(quiet=True)
        with mock.patch.object(system, "HELPER", "/nonexistent-packetbeam/pb-helper"):
            self.assertFalse(selftest.check_helper_files(report))
        self.assertIn("/nonexistent-packetbeam/pb-helper", report.messages[0])

    def test_installed_command_ignores_another_copy_in_current_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            other = base / "packetbeam"
            other.mkdir()
            (other / "__init__.py").write_text("raise RuntimeError('wrong copy')\n")
            wrapper = base / "packetbeam-cli"
            source = (ROOT / "deploy/packetbeam").read_text()
            wrapper.write_text(source.replace("/opt/packetbeam", str(ROOT)))
            proc = subprocess.run(["sh", str(wrapper), "--help"], cwd=base,
                                  capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("self-test", proc.stdout)

            child = base / "runuser"
            child.write_text('#!/bin/sh\nshift 3\nexec "$@"\n')
            child.chmod(0o755)
            real_run = subprocess.run
            def launch(args, **kwargs):
                result = real_run([str(child), *args[1:]], **kwargs, capture_output=True, text=True)
                self.assertNotIn("No module named", result.stderr)
                self.assertNotIn("wrong copy", result.stderr)
                self.child_result = result
                return result

            # Start the child as a non-service user: it should reach the CLI and
            # explain which account is required, proving the module was loaded.
            uid = os.geteuid()
            fake_service = type("Account", (), {"pw_uid": uid + 100000})()
            with mock.patch.object(selftest.shutil, "which", return_value=str(child)), \
                    mock.patch.object(selftest.pwd, "getpwnam", return_value=fake_service), \
                    mock.patch.object(selftest.os, "geteuid", return_value=0), \
                    mock.patch.object(selftest.subprocess, "run", side_effect=launch):
                self.assertEqual(selftest.cli([]), 1)
            if uid != 0:
                self.assertIn("Could not run the self-test:", self.child_result.stderr)
                self.assertRegex(self.child_result.stderr, "must run as root or as|service account direwolfctl does not exist")

    def test_cli_rejects_arguments(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(server.main(["self-test", "extra"]), 2)
        self.assertIn("Usage: sudo packetbeam self-test", err.getvalue())


class SudoErrorTests(unittest.TestCase):
    def test_sudo_and_sudo_rs_denials_explain_the_problem(self):
        for message in (
            "sudo: I'm sorry direwolfctl. I'm afraid I can't do that",
            "Sorry, user direwolfctl is not allowed to execute '/usr/local/lib/packetbeam/pb-helper read-backup'.",
            "sudo: a password is required",
        ):
            with self.subTest(message=message):
                def fake(args, **kwargs):
                    return subprocess.CompletedProcess(args, 1, "private content", message)
                with mock.patch.object(system.subprocess, "run", side_effect=fake):
                    ok, text = system.read_backup(DW)
                self.assertFalse(ok)
                self.assertIn(DW, text)
                self.assertIn(system.HELPER, text)
                self.assertIn(message, text)
                self.assertIn("/etc/sudoers.d/direwolfctl", text)
                self.assertIn("sudo packetbeam self-test", text)
                self.assertNotIn("private content", text)
                self.assertEqual(server.friendly_conf_error(text), text)


class BackupApiTests(unittest.TestCase):
    setUpClass = classmethod(test_http.HttpTests.setUpClass.__func__)
    tearDownClass = classmethod(test_http.HttpTests.tearDownClass.__func__)
    call = test_http.HttpTests.call
    url = test_http.HttpTests.url
    login = test_http.HttpTests.login

    def test_each_page_lists_its_own_backups_and_previews_them(self):
        token = self.login()
        cookie, csrf = token[0], token[1]

        def fake(args, **kwargs):
            command = args[3:]
            if command == ["list-backups"]:
                out = chr(10).join([DW, BPQ])
            elif command == ["read-backup", DW]:
                out = "MYCALL N0CALL\n"
            elif command == ["read-backup", BPQ]:
                out = "NODECALL=N0CALL\nPASSWORD=secretbpq\n"
            elif command == ["read-conf"]:
                out = "MISSING\n"
            else:
                self.fail(f"Unexpected command {args}")
            return subprocess.CompletedProcess(args, 0, out, "")

        with mock.patch.object(system, "run", side_effect=fake), \
                mock.patch.object(system, "read_bpq", return_value=("missing", "", "")):
            st, _, body = self.call("/api/backups", cookie=cookie)
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(body)["backups"], [DW])
            st, _, body = self.call("/api/linbpq/config", cookie=cookie)
            self.assertEqual(json.loads(body)["backups"], [BPQ])
            for path, name in (("/api/backup/preview", DW), ("/api/linbpq/backup/preview", BPQ)):
                st, _, body = self.call(path, {"name": name}, cookie=cookie, csrf=csrf)
                self.assertEqual(st, 200, body)
                self.assertNotIn("secretbpq", body.decode() if isinstance(body, bytes) else json.dumps(body))


class InstallerSudoTests(unittest.TestCase):
    setUp = test_install.InstallerTests.setUp
    tearDown = test_install.InstallerTests.tearDown
    _write_fake = test_install.InstallerTests._write_fake
    run_install = test_install.InstallerTests.run_install

    def test_invalid_new_rules_keep_previous_rules(self):
        first = self.run_install("--port", str(test_install.free_port()))
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        path = self.prefix / "etc/sudoers.d/direwolfctl"
        path.chmod(0o640)
        path.write_text("# previous rules\n")
        self._write_fake("visudo", "#!/bin/sh\necho syntax error >&2\nexit 1\n")
        result = self.run_install()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(path.read_text(), "# previous rules\n")
        self.assertIn("The previous rules were kept", result.stderr)
        self.assertEqual([p.name for p in path.parent.iterdir()], ["direwolfctl"])

    def test_failed_final_check_restores_previous_rules(self):
        first = self.run_install("--port", str(test_install.free_port()))
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        path = self.prefix / "etc/sudoers.d/direwolfctl"
        path.chmod(0o640)
        path.write_text("# previous rules\n")
        self._write_fake("visudo", '#!/bin/sh\n[ "$1" = -c ] && exit 1\nexit 0\n')
        result = self.run_install()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(path.read_text(), "# previous rules\n")
        self.assertIn("previous PacketBeam rules were restored", result.stderr)


class HelperOutputOrderTests(unittest.TestCase):
    def test_configuration_header_comes_before_content_with_buffered_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            conf = base / "direwolf.conf"
            content = b"MYCALL N0CALL" + bytes([10])
            conf.write_bytes(content)
            code = (
                "import os, sys, types\n"
                "from pathlib import Path\n"
                "h = types.ModuleType('h')\n"
                "exec(compile(Path(sys.argv[1]).read_text(), sys.argv[1], 'exec'), h.__dict__)\n"
                "h.load_conf_path = lambda: Path(sys.argv[2])\n"
                "h.read_conf()\n"
            )
            proc = subprocess.run([sys.executable, "-c", code, str(ROOT / "deploy/pb-helper"), str(conf)],
                                  capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, b"OK" + bytes([10]) + content)


if __name__ == "__main__":
    unittest.main()

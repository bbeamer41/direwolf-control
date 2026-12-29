"""Check that the dashboard service account can run every privileged command it needs.

The check never changes configuration or passwords, never controls a service,
never opens a radio device, and never prints the contents of saved files.
"""
from __future__ import annotations

import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from . import errors, system

SERVICE_USER = "direwolfctl"
READ_COMMANDS = ("read-conf", "list-backups", "holders", "read-bpq", "bbs-stats", "check-ai-key")
# Each write command rejects this input before touching any file.
WRITE_PROBES = {
    "write-conf": ("\x00", "NUL byte"),
    "write-bpq": ("\x00", "NUL byte"),
    "update-hash": ("packetbeam-self-test-invalid-hash\n", "password hash sent to the helper is invalid"),
    "write-ai-key": ("packetbeam-self-test-invalid-key\n", "API key request sent to the helper is invalid"),
}
BACKUP_RE = re.compile(r"(?:direwolf\.conf|bpq32\.cfg)\.[0-9]{8}-[0-9]{6}(?:-[0-9]{1,3})?")


def _permissions() -> list[list[str]]:
    commands = []
    for unit in ("direwolf.service", "packetbeam.service", "linbpq.service"):
        for action in ("start", "stop", "restart"):
            commands.append(["/usr/bin/systemctl", action, unit])
        commands.append(["/usr/bin/systemctl", "--no-pager", "status", unit])
    commands.append(["/usr/bin/journalctl", "-u", "direwolf", "--no-pager", "-n", "300", "-o", "short-iso"])
    commands.append(["/usr/bin/journalctl", "-u", "direwolf", "-f", "--no-pager", "-n", "80", "-o", "short-iso"])
    return commands


def privileged_commands() -> list[list[str]]:
    """Every privileged command form used by the dashboard, with sample backup names."""
    helper = system.HELPER
    commands = [[helper, c] for c in ("read-conf", "write-conf", "list-backups")]
    for base in ("direwolf.conf", "bpq32.cfg"):
        for suffix in ("", "-1", "-10", "-999"):
            commands.append([helper, "read-backup", f"{base}.20000101-000000{suffix}"])
    for c in ("holders", "update-hash", "read-bpq", "write-bpq", "bbs-stats", "write-ai-key", "check-ai-key",
                   "rigctld-create", "rigctld-start", "rigctld-stop", "rigctld-enable", "rigctld-disable", "rigctld-remove"):
        commands.append([helper, c])
    return commands + _permissions()


def _call(args: list[str], input_text: str = "", timeout: float = 10) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(args, input=input_text, text=True, encoding="utf-8", errors="replace",
                              capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"the command did not finish within {timeout:g} seconds")
    except OSError as exc:
        return subprocess.CompletedProcess(args, 127, "", errors.reason(exc))


class Report:
    def __init__(self, quiet: bool = False):
        self.failures = 0
        self.passes = 0
        self.messages: list[str] = []
        self.quiet = quiet

    def ok(self, text: str) -> None:
        self.passes += 1
        if not self.quiet:
            print(f"PASS {text}", flush=True)

    def fail(self, text: str) -> None:
        self.failures += 1
        text = errors.redact(text)
        self.messages.append(text)
        if not self.quiet:
            print(f"FAIL {text}", file=sys.stderr, flush=True)


def _detail(proc: subprocess.CompletedProcess) -> str:
    detail = errors.redact(proc.stderr or "")
    return detail or f"exit code {proc.returncode}, and sudo or the command gave no further details"


def check_helper_files(report: Report) -> bool:
    """The helper runs as root, so only root may be able to change it or its directories."""
    path = Path(system.HELPER)
    ok = True
    for item in [path, *path.parents]:
        try:
            info = os.lstat(item)
        except OSError as exc:
            report.fail(f"Could not inspect {item}: {errors.reason(exc)}. "
                        "Reinstall PacketBeam with sudo ./install.sh to restore the helper.")
            return False
        if stat.S_ISLNK(info.st_mode):
            report.fail(f"{item} is a symbolic link. PacketBeam requires the root helper and its directories "
                        "to be real files and directories. Replace the link and reinstall PacketBeam.")
            return False
        if info.st_uid != 0 or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            report.fail(f"{item} is not safe for the root helper: it must be owned by root and must not be "
                        "writable by its group or by other users. Fix its owner and permissions, then reinstall PacketBeam.")
            ok = False
    try:
        mode = os.lstat(path).st_mode
        if not stat.S_ISREG(mode) or not mode & stat.S_IXUSR:
            report.fail(f"{path} is not an executable regular file. Reinstall PacketBeam with sudo ./install.sh.")
            ok = False
    except OSError as exc:
        report.fail(f"Could not inspect {path}: {errors.reason(exc)}. Reinstall PacketBeam with sudo ./install.sh.")
        ok = False
    if ok:
        report.ok(f"{path} is owned by root and cannot be changed by other users")
    return ok


def check_permissions(report: Report, commands: list[list[str]]) -> None:
    """Ask sudo whether each command is allowed, without executing it."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda c: _call(["sudo", "-n", "-l", *c]), commands))
    for command, proc in zip(commands, results):
        shown = " ".join(command)
        if proc.returncode == 0:
            report.ok(f"sudo allows {shown}")
        else:
            detail = errors.redact((proc.stderr or "") + " " + (proc.stdout or ""))
            reason = detail or "sudo did not find a rule that allows this command"
            if proc.returncode in (124, 127):
                reason = _detail(proc)
            report.fail(f"The {SERVICE_USER} account could not get permission to run {shown} as root: {errors.end(reason)} "
                        f"Check /etc/sudoers.d/direwolfctl with sudo visudo -c. Run sudo ./install.sh from the PacketBeam source again to restore the rules.")


def run_checks() -> Report:
    report = Report()
    version = _call(["sudo", "--version"])
    first = (version.stdout or "").splitlines()
    print(f"Checking PacketBeam permissions as {SERVICE_USER} ({first[0] if first else 'sudo version unavailable'}).")
    if not check_helper_files(report):
        return report

    check_permissions(report, privileged_commands())
    h = ["sudo", "-n", system.HELPER]

    backups: list[str] = []
    for command in READ_COMMANDS:
        proc = _call([*h, command], timeout=30 if command == "holders" else 15)
        if proc.returncode != 0:
            report.fail(f"Could not run {system.HELPER} {command} through sudo: {errors.end(_detail(proc))} {system.SUDO_FIX}")
            continue
        valid = True
        if command == "read-conf":
            valid = proc.stdout.startswith(("OK\n", "MISSING\n"))
        elif command == "read-bpq":
            valid = proc.stdout.startswith(("LIVE\n", "PROPOSED\n", "MISSING\n"))
        elif command == "check-ai-key":
            valid = proc.stdout.strip() in {"OK", "MISSING"}
        elif command == "bbs-stats":
            import json
            try:
                valid = isinstance(json.loads(proc.stdout), dict)
            except ValueError:
                valid = False
        elif command == "list-backups":
            backups = [line for line in proc.stdout.splitlines() if line]
            valid = all(BACKUP_RE.fullmatch(name) for name in backups)
        if valid:
            report.ok(f"{command} ran through sudo")
        else:
            report.fail(f"{system.HELPER} {command} ran through sudo but returned an unexpected response. "
                        f"The dashboard and helper may be different versions. Reinstall PacketBeam. {errors.LOG_HINT}")

    for base in ("direwolf.conf", "bpq32.cfg"):
        matching = [name for name in backups if BACKUP_RE.fullmatch(name) and name.startswith(base + ".")]
        if matching:
            name = matching[0]
            proc = _call([*h, "read-backup", name])
            if proc.returncode == 0:
                report.ok(f"read-backup opened /var/lib/packetbeam/backups/{name}")
            else:
                report.fail(f"Could not read /var/lib/packetbeam/backups/{name} with {system.HELPER} read-backup: "
                            f"{errors.end(_detail(proc))} {system.SUDO_FIX}")
        else:
            name = f"{base}.20000101-000000"
            proc = _call([*h, "read-backup", name])
            if proc.returncode == 1 and "the file was not found" in (proc.stderr or ""):
                report.ok(f"read-backup ran through sudo (there is no {base} backup yet)")
            else:
                report.fail(f"Could not check backup previews with {system.HELPER} read-backup {name}: "
                            f"{errors.end(_detail(proc))} {system.SUDO_FIX}")

    for command, (data, expected) in WRITE_PROBES.items():
        proc = _call([*h, command], input_text=data, timeout=20)
        if proc.returncode == 2 and expected in (proc.stderr or ""):
            report.ok(f"{command} ran through sudo and rejected a harmless invalid input; nothing was changed")
        else:
            report.fail(f"Could not verify {system.HELPER} {command} through sudo with an invalid test input: "
                        f"{errors.end(_detail(proc))} Reload the dashboard to check the current files. {system.SUDO_FIX}")

    for args, marker in (
        (["read-backup", "../../etc/shadow"], "backup name is not valid"),
        (["packetbeam-self-test-unknown"], "does not support the command"),
    ):
        proc = _call([*h, *args])
        if proc.returncode == 2 and marker in (proc.stderr or ""):
            report.ok(f"helper refused invalid request: {' '.join(args)}")
        else:
            report.fail(f"Could not confirm that {system.HELPER} refuses the invalid request {' '.join(args)}: "
                        f"exit code {proc.returncode}, {_detail(proc)}. "
                        f"Check the helper version and permissions. {system.SUDO_FIX}")
    check_ai_key_file(report)
    return report


def check_ai_key_file(report: Report) -> None:
    """Verify as the service account that the API key file can be read. Never print keys."""
    from . import ai, cloud_ai
    path = cloud_ai.key_path()
    try:
        directory = os.lstat(path.parent)
        if not stat.S_ISDIR(directory.st_mode):
            raise OSError(f"{path.parent} is not a real directory")
        if not os.access(path.parent, os.X_OK):
            raise PermissionError(13, "Permission denied", str(path.parent))
        if os.path.lexists(path):
            info = os.lstat(path)
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.geteuid():
                report.fail(f"Could not use {path}: the API key file must be a regular file owned by {SERVICE_USER} "
                            f"with permissions 0600. An administrator can check it with: sudo ls -l {path}")
                return
            cloud_ai.read_keys(path)
            report.ok(f"{path} is private and readable by {SERVICE_USER}")
        else:
            # The first key save creates the file through the helper.
            report.ok(f"{path.parent} can be entered by {SERVICE_USER}; {path.name} will be created when the first API key is saved")
    except (OSError, ai.AIError) as exc:
        detail = exc.message if isinstance(exc, ai.AIError) else errors.describe(
            f"Could not reach the API key file {path}", exc,
            "Run sudo ./install.sh from the PacketBeam source again to restore the directory permissions.")
        report.fail(detail)


def health_check() -> tuple:
    """A small read-only permission check for the dashboard's Health check page."""
    report = Report(quiet=True)
    h = system.HELPER
    commands = [[h, c] for c in ("read-conf", "write-conf", "list-backups", "holders", "update-hash",
                               "read-bpq", "write-bpq", "bbs-stats", "write-ai-key", "check-ai-key")]
    commands += [[h, "read-backup", "direwolf.conf.20000101-000000"],
                 [h, "read-backup", "bpq32.cfg.20000101-000000"]]
    check_permissions(report, commands)
    check_ai_key_file(report)
    if report.failures:
        more = f" ({len(report.messages) - 1} more permission check(s) failed.)" if len(report.messages) > 1 else ""
        return ("Dashboard permissions", False, report.messages[0] + more,
                "Run sudo packetbeam self-test on this computer for the full list of blocked commands.")
    return ("Dashboard permissions", True,
            "sudo allows the dashboard to read and save configurations and to preview backups.", "")


def cli(argv: list[str]) -> int:
    if argv:
        print(f"Could not run the self-test: unexpected argument {argv[0]!r}. Usage: sudo packetbeam self-test",
              file=sys.stderr)
        return 2
    try:
        service = pwd.getpwnam(SERVICE_USER)
    except KeyError:
        print(f"Could not run the self-test: the service account {SERVICE_USER} does not exist on this computer. "
              "Install PacketBeam with sudo ./install.sh, then try again.", file=sys.stderr)
        return 1
    uid = os.geteuid()
    if uid == 0:
        runuser = shutil.which("runuser") or next(
            (p for p in ("/usr/sbin/runuser", "/sbin/runuser") if os.path.exists(p)), None)
        if not runuser:
            print("Could not run the self-test: /usr/sbin/runuser was not found, so PacketBeam cannot switch to "
                  f"{SERVICE_USER}. Install the util-linux package and try again.", file=sys.stderr)
            return 1
        app = str(Path(__file__).resolve().parent.parent)
        env = ["/usr/bin/env", "-i", "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
               "LC_ALL=C.UTF-8", "PYTHONDONTWRITEBYTECODE=1", f"PYTHONPATH={app}"]
        try:
            return subprocess.run([runuser, "-u", SERVICE_USER, "--", *env,
                                   sys.executable, "-I", "-c",
                                   "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                                   "runpy.run_module('packetbeam', run_name='__main__', alter_sys=True)",
                                   app, "self-test"],
                                  cwd=app, check=False).returncode
        except OSError as exc:
            print(errors.describe(f"Could not run the self-test as {SERVICE_USER} with {runuser}", exc,
                                  "Check that the account exists and retry with sudo packetbeam self-test."),
                  file=sys.stderr)
            return 1
    if uid != service.pw_uid:
        print(f"Could not run the self-test: it must run as root or as the {SERVICE_USER} service account, "
              "because it checks that account's sudo rules. Run: sudo packetbeam self-test", file=sys.stderr)
        return 1
    os.environ["LC_ALL"] = "C.UTF-8"
    report = run_checks()
    if report.failures:
        print(f"Self-test failed: {report.failures} check(s) failed and {report.passes} passed. "
              "See the FAIL lines above for the reason and the next step.", file=sys.stderr)
        return 1
    print(f"Self-test passed: {report.passes} checks. No settings were changed and no service was started or stopped.")
    return 0

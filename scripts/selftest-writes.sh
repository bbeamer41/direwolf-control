#!/usr/bin/env python3
"""Verify PacketBeam helper writes under the running service's systemd restrictions.

Run as an administrator:
    sudo ./scripts/selftest-writes.sh

All writes go to temporary scratch files, which are removed afterwards.
Live passwords and radio configuration files are not changed.
This script does not start, stop, or restart Dire Wolf or LinBPQ.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import types
from pathlib import Path

HELPER = Path("/usr/local/lib/packetbeam/pb-helper")
UNIT = "packetbeam.service"
SANDBOX = (
    "ProtectSystem", "ProtectHome", "PrivateTmp", "ProtectKernelTunables",
    "ProtectKernelModules", "ProtectControlGroups", "LockPersonality",
    "RestrictRealtime", "RestrictSUIDSGID", "SystemCallArchitectures",
)


def load_helper():
    module = types.ModuleType("pb_helper_selftest")
    module.__file__ = str(HELPER)
    exec(compile(HELPER.read_text(encoding="utf-8"), str(HELPER), "exec"), module.__dict__)
    return module


def read_only(path):
    return bool(os.statvfs(path).f_flag & os.ST_RDONLY)


def invoke(module, name, data):
    raw = data.encode("utf-8") if isinstance(data, str) else data
    stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    old = sys.stdin
    try:
        sys.stdin = stdin
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = getattr(module, name)()
    finally:
        sys.stdin = old
    if rc != 0:
        raise RuntimeError(f"{name} failed with exit code {rc}: {err.getvalue().strip()}")
    return out.getvalue().strip()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def snapshot(paths):
    result = {}
    for p in paths:
        p = Path(p)
        if p.is_symlink():
            result[str(p)] = ["symlink", os.readlink(p)]
        elif p.is_file():
            st = p.stat()
            result[str(p)] = [hashlib.sha256(p.read_bytes()).hexdigest(), st.st_uid, st.st_gid,
                              stat.S_IMODE(st.st_mode), st.st_ino]
        else:
            result[str(p)] = None
    return result


def show(prop):
    return subprocess.check_output(
        ["/usr/bin/systemctl", "show", UNIT, "-p", prop, "--value"], text=True
    ).strip()


def check_bpq(h, bpq, backups):
    bpq.write_text("SCRATCH=before\n", encoding="utf-8")
    h.BPQ_CONF = bpq
    h.BPQ_PROPOSED = bpq.with_name("bpq32.cfg.proposed")
    h._bpq_owner = lambda: (0, 0)
    name = invoke(h, "write_bpq", "SCRATCH=after\n")
    require(bpq.read_text() == "SCRATCH=after\n", "scratch LinBPQ file was not updated")
    require((backups / name).read_text() == "SCRATCH=before\n", "LinBPQ backup is wrong")


def worker(manifest_path, phase):
    m = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    h = load_helper()
    settings = Path(m["settings"])
    backups = Path(m["backups"])
    h.ENV = settings / "control.env"
    h.BACKUPS = backups
    conf = Path(m["conf"])

    def point(target):
        lines = [line for line in h.ENV.read_text(encoding="utf-8").splitlines()
                 if not line.startswith("DIREWOLF_CONF=")]
        lines.append("DIREWOLF_CONF=" + str(target))
        h.ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if phase == "live":
        require(os.readlink("/proc/self/ns/mnt") == os.readlink(f"/proc/{m['pid']}/ns/mnt"),
                "not running in the PacketBeam service mount namespace")
        print("PASS entered the running packetbeam.service mount namespace", flush=True)

        h.ENV.write_text("PORT=8765\nMUST_CHANGE_PASSWORD=1\n", encoding="utf-8")
        os.chmod(h.ENV, 0o600)
        test_hash = "pbkdf2_sha256$600000$" + "0" * 32 + "$" + "1" * 64
        invoke(h, "update_hash", test_hash + "\n")
        saved = h.ENV.read_text(encoding="utf-8")
        require("PASSWORD_HASH=" + test_hash in saved and "MUST_CHANGE_PASSWORD=0" in saved,
                "scratch password file was not updated")
        st = h.ENV.stat()
        require(st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o600,
                "scratch password file has unexpected ownership or permissions")
        print("PASS update-hash saved a scratch password file in /etc/packetbeam", flush=True)

        # Save, read and remove fake API keys through the same helper functions.
        import pwd
        service = pwd.getpwnam("direwolfctl")
        ai_keys = settings / "ai-api-keys.json"
        fake_keys = {
            "0000000000000001": "packetbeam-selftest-fake-key-one",
            "0000000000000002": "packetbeam-selftest-fake-key-two",
        }
        output = ""
        for cid, fake in fake_keys.items():
            output += invoke(h, "write_ai_key", json.dumps({
                "action": "set", "id": cid, "key": fake, "url": "http://127.0.0.1:1234/v1"}))
        st = ai_keys.stat()
        require((st.st_uid, stat.S_IMODE(st.st_mode)) == (service.pw_uid, 0o600),
                "scratch API key file has unexpected ownership or permissions")
        saved = json.loads(ai_keys.read_text(encoding="utf-8"))
        require({cid: item["key"] for cid, item in saved.items()} == fake_keys,
                "scratch API keys were not saved separately")
        output += invoke(h, "check_ai_key", "")
        require(not any(fake in output for fake in fake_keys.values()),
                "the API key helper returned a key")

        # The live directory must allow only traversal for the service account.
        require(not read_only(Path("/etc/packetbeam")), "/etc/packetbeam is on a read-only mount")
        traverse = subprocess.run(
            ["/usr/bin/sudo", "-n", "-u", "direwolfctl", "--", "/usr/bin/test", "-x", "/etc/packetbeam"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
        require(traverse.returncode == 0,
                "direwolfctl cannot enter /etc/packetbeam to read its API key file: " + traverse.stderr.strip())

        # Temporarily let the service account enter only this scratch directory.
        os.chown(settings, 0, service.pw_gid)
        os.chmod(settings, 0o710)
        try:
            read_as_service = subprocess.run(
                ["/usr/bin/sudo", "-n", "-u", "direwolfctl", "--", "/usr/bin/test", "-r", str(ai_keys)],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
            require(read_as_service.returncode == 0, "direwolfctl cannot read the scratch API key file")
        finally:
            os.chmod(settings, 0o700)
            os.chown(settings, 0, 0)
        for cid in fake_keys:
            invoke(h, "write_ai_key", json.dumps({"action": "remove", "id": cid}))
        require(not ai_keys.exists(), "scratch API key file was not removed")
        print("PASS AI API keys were saved separately with mode 0600, read by direwolfctl, and removed", flush=True)

        if m.get("bpq"):
            check_bpq(h, Path(m["bpq"]), backups)
            print("PASS write-bpq saved and backed up a scratch file in /opt/linbpq", flush=True)

        created = conf.with_name("created.conf")
        point(created)
        invoke(h, "write_conf", "MYCALL N0CALL\n")
        require(created.read_text() == "MYCALL N0CALL\n", "missing scratch configuration was not created")
        name = invoke(h, "write_conf", "MYCALL N0CALL-1\n")
        require(created.read_text() == "MYCALL N0CALL-1\n", "new scratch configuration was not updated")
        require((backups / name).read_text() == "MYCALL N0CALL\n", "Dire Wolf backup is wrong")
        print("PASS write-conf created and updated a missing scratch configuration under /etc", flush=True)

        # The default file is directly in /etc, which behaves differently from
        # a subdirectory. Use a unique scratch name and never the live file.
        direct = Path(m["direct_conf"])
        point(direct)
        name = invoke(h, "write_conf", "MYCALL N0CALL\n")
        require(direct.read_text() == "MYCALL N0CALL\n", "missing configuration directly in /etc was not created")
        require((backups / name).read_text() == "# No previous configuration existed.\n", "first-save backup is wrong")
        name = invoke(h, "write_conf", "MYCALL N0CALL-1\n")
        require(direct.read_text() == "MYCALL N0CALL-1\n", "configuration directly in /etc was not updated")
        require((backups / name).read_text() == "MYCALL N0CALL\n", "second direct-save backup is wrong")
        print("PASS write-conf created, backed up, and updated a scratch configuration directly in /etc", flush=True)

        bpq_dir = Path(m["bpq"] or m["fallback_bpq"]).parent
        first_bpq = bpq_dir / "first-bpq32.cfg"
        h.BPQ_CONF = first_bpq
        h.BPQ_PROPOSED = bpq_dir / "first-bpq32.cfg.proposed"
        h._bpq_owner = lambda: (0, 0)
        name = invoke(h, "write_bpq", "SCRATCH=first\n")
        require(first_bpq.read_text() == "SCRATCH=first\n", "missing LinBPQ configuration was not created")
        require((backups / name).read_text() == "# No previous LinBPQ configuration existed.\n",
                "first LinBPQ backup is wrong")
        first_bpq.unlink()
        real_write = h._write_exclusive

        def restricted_write(path, data, mode):
            if Path(path).parent == bpq_dir:
                import errno
                raise OSError(errno.EROFS, "Read-only file system", str(path))
            return real_write(path, data, mode)

        h._write_exclusive = restricted_write
        try:
            invoke(h, "write_bpq", "SCRATCH=delegated\n")
        finally:
            h._write_exclusive = real_write
        require(first_bpq.read_text() == "SCRATCH=delegated\n", "LinBPQ fallback did not create the configuration")
        print("PASS write-bpq created a missing scratch LinBPQ configuration, including in a read-only directory", flush=True)

        live = Path(m["live_conf"])
        if live.is_file() and not read_only(live):
            print(f"PASS {live} is on a writable mount (checked without writing)", flush=True)
        elif live.is_file():
            raise RuntimeError(f"{live} is on a read-only mount")
        else:
            print(f"INFO {live} does not exist; the first save will create it", flush=True)

        if show("ProtectSystem") in {"full", "yes", "strict"}:
            require(read_only("/etc"), "/etc itself is no longer read-only")
            print("PASS /etc remains read-only outside the allowed paths", flush=True)

        as_service = ["/usr/bin/sudo", "-n", "-u", "direwolfctl", "--", "/usr/bin/sudo", "-n"]
        for label, args, allowed in (
            ("systemctl status direwolf.service",
             ["/usr/bin/systemctl", "--no-pager", "status", "direwolf.service"], {0, 3, 4}),
            ("systemctl status linbpq.service",
             ["/usr/bin/systemctl", "--no-pager", "status", "linbpq.service"], {0, 3, 4}),
            ("journalctl",
             ["/usr/bin/journalctl", "-u", "direwolf", "--no-pager", "-n", "300", "-o", "short-iso"], {0}),
        ):
            proc = subprocess.run(as_service + args, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=15)
            require(proc.returncode in allowed, f"{label} failed: {proc.stderr.strip()}")
            # systemctl status also returns 1-4 for sudo errors in some cases; sudo writes to stderr.
            require("sudo:" not in proc.stderr, f"{label} failed: {proc.stderr.strip()}")
            print(f"PASS direwolfctl can run sudo {label}", flush=True)

        for action in ("start", "stop", "restart"):
            command = f"/usr/bin/systemctl {action} direwolf.service"
            proc = subprocess.run(
                ["/usr/bin/sudo", "-n", "-u", "direwolfctl", "--", "/usr/bin/sudo", "-n", "-l",
                 *command.split()],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
            require(proc.returncode == 0, f"sudo permission is missing for {command}")
            print(f"PASS sudo permission remains for {command} (not executed)", flush=True)
        return 0

    if phase == "existing":
        point(conf)
        before = os.lstat(conf)
        first = "MYCALL N0CALL\n# scratch configuration\n"
        second = "MYCALL N0CALL\n"
        name1 = invoke(h, "write_conf", first)
        require(conf.read_text() == first, "scratch Dire Wolf configuration was not updated")
        require((backups / name1).read_text() == "MYCALL N0CALL-2\n", "Dire Wolf backup is wrong")
        name2 = invoke(h, "write_conf", second)
        require(conf.read_text() == second, "scratch Dire Wolf configuration was not truncated")
        require((backups / name2).read_text() == first, "second Dire Wolf backup is wrong")
        after = os.lstat(conf)
        require((before.st_uid, before.st_gid, stat.S_IMODE(before.st_mode)) ==
                (after.st_uid, after.st_gid, stat.S_IMODE(after.st_mode)),
                "Dire Wolf configuration ownership or permissions changed")
        if show("ProtectSystem") in {"full", "yes", "strict"}:
            require(read_only(conf.parent), "scratch configuration directory should remain read-only")
        print("PASS write-conf saved and backed up an existing scratch configuration under the installed service restrictions",
              flush=True)
        if not m.get("bpq"):
            check_bpq(h, Path(m["fallback_bpq"]), backups)
            print("PASS write-bpq saved and backed up a scratch LinBPQ file (LinBPQ is not installed)", flush=True)
        return 0
    raise RuntimeError("unknown self-test phase")


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        try:
            return worker(sys.argv[2], sys.argv[3])
        except Exception as exc:
            print(f"FAIL {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            return 1
    if len(sys.argv) > 1:
        print(__doc__.strip() if sys.argv[1] in {"-h", "--help"} else "Unknown option.",
              file=sys.stdout if sys.argv[1] in {"-h", "--help"} else sys.stderr)
        return 0 if sys.argv[1] in {"-h", "--help"} else 2
    if os.geteuid() != 0:
        print("Please run this script as root: sudo ./scripts/selftest-writes.sh", file=sys.stderr)
        return 1

    pid = int(show("MainPID") or "0")
    if pid <= 0:
        print("packetbeam.service is not running.", file=sys.stderr)
        return 1

    installed = load_helper()
    live_conf = installed.load_conf_path()
    live_paths = [installed.ENV, live_conf, installed.BPQ_CONF, installed.BPQ_PROPOSED,
                  installed.ENV.parent / "ai-api-keys.json"]
    before = snapshot(live_paths)
    live_backups = set(os.listdir(installed.BACKUPS)) if installed.BACKUPS.is_dir() else set()

    created = []
    direct_conf = None

    def scratch(parent, prefix="packetbeam-selftest-"):
        path = Path(tempfile.mkdtemp(prefix="." + prefix, dir=parent))
        os.chmod(path, 0o700)
        created.append(path)
        return path

    def interrupted(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    rc = 1
    try:
        settings = scratch(installed.ENV.parent)
        backups = scratch(installed.BACKUPS)
        etc = scratch("/etc")
        candidate = Path("/etc") / (etc.name + "-direwolf.conf")
        require(not os.path.lexists(candidate), "scratch configuration path already exists")
        require(candidate != live_conf, "scratch configuration matches the live path")
        direct_conf = candidate
        conf = etc / "direwolf.conf"
        conf.write_text("MYCALL N0CALL-2\n", encoding="utf-8")
        os.chmod(conf, 0o640)
        if installed.BPQ_CONF.parent.is_dir() and not installed.BPQ_CONF.parent.is_symlink():
            bpq_dir = scratch(installed.BPQ_CONF.parent)
            bpq = bpq_dir / "bpq32.cfg"
            fallback = None
        else:
            bpq = None
            fallback = scratch("/opt") / "bpq32.cfg"

        runner = settings / "selftest.py"
        shutil.copyfile(Path(__file__).resolve(), runner)
        os.chmod(runner, 0o700)
        manifest = settings / "manifest.json"
        manifest.write_text(json.dumps({
            "pid": pid,
            "settings": str(settings),
            "backups": str(backups),
            "conf": str(conf),
            "direct_conf": str(direct_conf),
            "bpq": str(bpq) if bpq else None,
            "fallback_bpq": str(fallback) if fallback else None,
            "live_conf": str(live_conf),
        }), encoding="utf-8")

        live = subprocess.run(
            ["/usr/bin/nsenter", "--target", str(pid), "--mount", "--",
             "/usr/bin/python3", "-I", str(runner), "--worker", str(manifest), "live"],
            stdin=subprocess.DEVNULL, timeout=90)
        if live.returncode != 0:
            return 1

        # Use a second unit with the installed restrictions to test an existing
        # Dire Wolf file without writing to the live configuration.
        cmd = ["/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect"]
        for prop in SANDBOX:
            value = show(prop)
            if value:
                cmd += ["-p", f"{prop}={value}"]
        writable = ["/etc/packetbeam", "/var/lib/packetbeam", str(conf)]
        if fallback:
            writable.append(str(fallback.parent))
        for path in writable:
            cmd += ["-p", f"ReadWritePaths={path}"]
        cmd += ["/usr/bin/python3", "-I", str(runner), "--worker", str(manifest), "existing"]
        existing = subprocess.run(cmd, stdin=subprocess.DEVNULL, timeout=90)
        rc = existing.returncode
    except KeyboardInterrupt:
        print("Self-test interrupted.", file=sys.stderr)
        rc = 1
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"FAIL {type(exc).__name__}: {exc}", file=sys.stderr)
        rc = 1
    finally:
        if direct_conf is not None:
            direct_conf.unlink(missing_ok=True)
        for path in reversed(created):
            shutil.rmtree(path, ignore_errors=True)
        remaining = [str(path) for path in created if path.exists()]
        if remaining:
            print("FAIL could not remove scratch directories: " + ", ".join(remaining), file=sys.stderr)
            rc = 1
        if snapshot(live_paths) != before:
            print("FAIL a live password or configuration file changed during the self-test.", file=sys.stderr)
            rc = 1
        else:
            print("PASS live password and configuration files are unchanged", flush=True)
        current_backups = set(os.listdir(installed.BACKUPS)) if installed.BACKUPS.is_dir() else set()
        if current_backups != live_backups:
            print("INFO the list of live backups changed during the self-test", flush=True)

    if rc == 0:
        print("All PacketBeam write checks passed. Scratch files were removed.")
    return rc


if __name__ == "__main__":
    sys.exit(main())

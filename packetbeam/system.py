"""Inspect the host and run the dashboard's limited privileged operations.

Device detection only lists devices and reads system metadata. It never opens
a serial port, plays audio, or writes to a PTT device, because opening a serial
port can toggle control lines and key a radio.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from . import errors

HELPER = "/usr/local/lib/packetbeam/pb-helper"
UNIT = "direwolf.service"


SUDO_FIX = (
    "Run sudo packetbeam self-test on this computer to see which commands are blocked. "
    "To restore the rules in /etc/sudoers.d/direwolfctl, run sudo ./install.sh from the PacketBeam source again."
)


def _with_sudo_fix(proc: subprocess.CompletedProcess) -> str:
    """Explain a sudo failure with the command that was attempted."""
    args = list(proc.args) if isinstance(proc.args, (list, tuple)) else []
    command = args[2:] if args[1:2] == ["-n"] else args[1:]
    shown = " ".join(command) if command else "the requested command"
    detail = (proc.stderr or "").strip() or f"sudo exited with code {proc.returncode} without an error message"
    if "sudo packetbeam self-test" in detail:
        return detail
    return (f"Could not run {shown} as root through sudo: {errors.end(detail)} "
            f"The command may be missing from the sudo rules, or the helper may be missing or misconfigured. "
            + SUDO_FIX)


def sudo_denied(stderr: str) -> bool:
    """Return whether sudo itself refused to run a command (classic sudo and sudo-rs)."""
    for line in (stderr or "").splitlines():
        low = line.strip().lower()
        if low.startswith("sudo:") or low.startswith("sorry, user "):
            return True
    return False


def run(args: list[str], timeout: float = 8, input_text: str | None = None) -> subprocess.CompletedProcess:
    """Run a command from an argument list without a shell, capturing its output and enforcing a timeout."""
    try:
        proc = subprocess.run(
            args,
            input=input_text,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0 and args and Path(args[0]).name == "sudo" and sudo_denied(proc.stderr or ""):
            proc.stderr = errors.redact(_with_sudo_fix(proc))
        return proc
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"{Path(args[0]).name} did not finish in time ({timeout:g} seconds). Check whether the command is still running or the service is busy, then try again.")
    except OSError as exc:
        return subprocess.CompletedProcess(args, 127, "", errors.describe(f"Could not run {args[0]}", exc, "Check that the program is installed."))


def direwolf_installed() -> bool:
    """Return whether the Dire Wolf program is present."""
    return shutil.which("direwolf") is not None or Path("/usr/bin/direwolf").exists()


def package_version() -> str | None:
    """Read the installed Debian or Ubuntu package version without running Dire Wolf."""
    if not shutil.which("dpkg-query"):
        return None
    proc = run(["dpkg-query", "-W", "-f=${Version}", "direwolf"])
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip()
    return None


def unit_state() -> dict:
    """Read the Dire Wolf systemd state without changing the service."""
    proc = run([
        "systemctl", "show", UNIT,
        "-p", "LoadState", "-p", "ActiveState", "-p", "SubState",
        "-p", "UnitFileState", "-p", "MainPID", "-p", "FragmentPath",
    ])
    data = {}
    for line in proc.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            data[key] = value
    load = data.get("LoadState", "not-found")
    active = data.get("ActiveState", "inactive")
    return {
        "installed": direwolf_installed(),
        "version": package_version(),
        "unit_present": load not in {"not-found", ""},
        "load_state": load,
        "active_state": active,
        "sub_state": data.get("SubState", ""),
        "enabled": data.get("UnitFileState", ""),
        "running": active == "active",
        "main_pid": data.get("MainPID", "0"),
    }


def _failure(proc: subprocess.CompletedProcess, action: str) -> str:
    """Describe a failed system command using only its error output."""
    detail = (proc.stderr or "").strip()
    if sudo_denied(detail) or "sudo packetbeam self-test" in detail:
        return errors.redact(f"{action}: {_with_sudo_fix(proc)}")
    if not detail or errors.is_bare(detail):
        suffix = f" ({detail})" if detail else ""
        detail = (f"The command exited with code {proc.returncode} without explaining why{suffix}. "
                  f"{errors.LOG_HINT}")
        return f"{action}: {detail}"
    return errors.redact(detail)


def service_action(action: str) -> tuple[bool, str]:
    """Start, stop, or restart only the Dire Wolf service through the allowed sudo rules."""
    if action not in {"start", "stop", "restart"}:
        return False, "Unknown action."
    proc = run(["sudo", "-n", "/usr/bin/systemctl", action, UNIT], timeout=30)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if not detail:
            detail = f"systemctl {action} {UNIT} exited with code {proc.returncode} without an error message."
        return False, errors.redact(f"Could not {action} Dire Wolf ({UNIT}): {detail}")
    return True, f"Dire Wolf {action} requested."


def helper(command: str, input_text: str | None = None, timeout: float = 15) -> subprocess.CompletedProcess:
    """Call one command on the fixed root helper. Configuration and password data go through standard input."""
    return run(["sudo", "-n", HELPER, command], timeout=timeout, input_text=input_text)


def read_conf() -> tuple[bool, str, str]:
    """Return (exists, text, error)."""
    proc = helper("read-conf")
    if proc.returncode != 0:
        return False, "", _failure(proc, "Could not read the Dire Wolf configuration")
    text = proc.stdout
    if text.startswith("MISSING\n"):
        return False, "", ""
    if text.startswith("OK\n"):
        return True, text[3:], ""
    return True, text, ""


def write_conf(text: str) -> tuple[bool, str]:
    """Save the configuration through the root helper, which creates a backup first.

    Returns success and either the backup name or an error message.
    """
    proc = helper("write-conf", input_text=text, timeout=20)
    if proc.returncode != 0:
        return False, _failure(proc, "Could not save the Dire Wolf configuration")
    return True, proc.stdout.strip()


def list_backups() -> list[str]:
    """Return available configuration backup names, or an empty list if listing fails."""
    proc = helper("list-backups")
    if proc.returncode != 0:
        return []
    return [line for line in proc.stdout.splitlines() if line.strip()]


def read_backup(name: str) -> tuple[bool, str]:
    """Read a backup after checking that its name matches the helper's naming scheme."""
    if not re.fullmatch(r"(?:direwolf\.conf|bpq32\.cfg)\.[0-9]{8}-[0-9]{6}(?:-[0-9]{1,3})?", name):
        return False, ("Could not read the backup from /var/lib/packetbeam/backups: the backup name is not valid. "
                       "Choose a direwolf.conf or bpq32.cfg backup from the list in the dashboard.")
    proc = run(["sudo", "-n", HELPER, "read-backup", name], timeout=10)
    if proc.returncode != 0:
        return False, _failure(proc, f"Could not read the backup {name}")
    return True, proc.stdout


def audio_holders() -> str:
    """Describe processes that currently use sound, serial, or HID devices."""
    proc = helper("holders")
    if proc.returncode != 0:
        return ""
    return proc.stdout


_CARD_RE = re.compile(
    r"^card\s+(\d+):\s+(\S+)\s+\[(.*?)\],\s+device\s+(\d+):\s+(.*)$"
)


def _parse_alsa(output: str, direction: str) -> list[dict]:
    """Parse arecord or aplay output into device records.

    Both a numeric ALSA name and a name based on the card ID are returned.
    The card ID is usually more stable across reboots and USB changes.
    """
    devices = []
    for line in output.splitlines():
        match = _CARD_RE.match(line.strip())
        if not match:
            continue
        card, card_id, card_name, device, dev_name = match.groups()
        devices.append({
            "direction": direction,
            "card": int(card),
            "card_id": card_id,
            "card_name": card_name,
            "device": int(device),
            "device_name": dev_name.strip(),
            "alsa": f"plughw:{card},{device}",
            "alsa_by_id": f"plughw:CARD={card_id},DEV={device}",
        })
    return devices


def alsa_devices() -> dict:
    """List capture and playback devices without recording or playing any sound."""
    capture = run(["arecord", "-l"]) if shutil.which("arecord") else None
    playback = run(["aplay", "-l"]) if shutil.which("aplay") else None
    return {
        "capture": _parse_alsa(capture.stdout, "capture") if capture else [],
        "playback": _parse_alsa(playback.stdout, "playback") if playback else [],
        "capture_raw": (capture.stdout + capture.stderr).strip() if capture else "arecord is not installed.",
        "playback_raw": (playback.stdout + playback.stderr).strip() if playback else "aplay is not installed.",
    }


def usb_devices() -> list[dict]:
    """Read USB device information from sysfs and identify C-Media audio and CP210x serial devices."""
    base = Path("/sys/bus/usb/devices")
    found = []
    if not base.exists():
        return found
    for entry in sorted(base.iterdir()):
        vendor = entry / "idVendor"
        product = entry / "idProduct"
        if not vendor.exists() or not product.exists():
            continue
        try:
            vid = vendor.read_text().strip().lower()
            pid = product.read_text().strip().lower()
        except OSError:
            continue
        name = ""
        prod = entry / "product"
        if prod.exists():
            try:
                name = prod.read_text().strip()
            except OSError:
                name = ""
        kind = None
        if vid == "0d8c":
            kind = "cm108-audio"
        elif vid == "10c4" and pid in {"ea60", "ea70"}:
            kind = "cp210x-serial"
        found.append({
            "vendor": vid,
            "product_id": pid,
            "name": name,
            "kind": kind,
        })
    return found


def serial_candidates() -> list[dict]:
    """List serial device paths, preferring stable /dev/serial/by-id links.

    No serial device is opened.
    """
    found = []
    by_id = Path("/dev/serial/by-id")
    if by_id.is_dir():
        for entry in sorted(by_id.iterdir()):
            try:
                target = os.path.realpath(entry)
            except OSError:
                target = str(entry)
            name = entry.name
            found.append({
                "path": str(entry),
                "target": target,
                "name": name,
                "digirig": "cp210" in name.lower() or "10c4" in name.lower(),
            })
    for pattern in ("ttyUSB*", "ttyACM*"):
        for path in sorted(Path("/dev").glob(pattern)):
            if any(item["target"] == str(path) for item in found):
                continue
            found.append({
                "path": str(path),
                "target": str(path),
                "name": path.name,
                "digirig": False,
            })
    return found


def detect_digirig(audio: dict, usb: list[dict], serial: list[dict]) -> dict:
    """Suggest audio and PTT settings when Digirig-like USB devices are present.

    A standard Digirig uses RTS on its separate CP210x serial port. CM108 PTT is
    suggested only when matching audio is present without that serial adapter.
    """
    cm108 = [d for d in usb if d.get("kind") == "cm108-audio"]
    cp210 = [d for d in usb if d.get("kind") == "cp210x-serial"]
    audio_match = None
    for dev in audio.get("capture", []):
        blob = f"{dev.get('card_id', '')} {dev.get('card_name', '')} {dev.get('device_name', '')}".lower()
        if any(token in blob for token in ("usb", "c-media", "cm108", "digirig")):
            audio_match = dev
            break
    serial_match = next((s for s in serial if s.get("digirig")), None)
    if serial_match is None and cp210 and serial:
        serial_match = serial[0]
    present = bool(cm108 or cp210)
    return {
        "present": present,
        "cm108": bool(cm108),
        "cp210x": bool(cp210),
        "audio": audio_match,
        "serial": serial_match,
        "suggested_adevice": (audio_match or {}).get("alsa_by_id") if audio_match else None,
        "suggested_ptt": f"{serial_match['path']} RTS" if serial_match else ("CM108" if cm108 and not cp210 else None),
        "note": (
            "A Digirig usually shows up as a C-Media USB audio device plus a CP210x serial port. "
            "PTT is normally RTS on that serial port."
            if present else
            "No Digirig was detected. Plug it in, then refresh this page. The built-in sound card is not a radio interface."
        ),
    }


def listening_ports() -> list[dict]:
    """List listening TCP sockets so the health check can report possible port conflicts."""
    proc = run(["ss", "-ltn"])
    ports = []
    for line in proc.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 4:
            continue
        local = parts[3]
        if ":" not in local:
            continue
        port = local.rsplit(":", 1)[-1]
        if port.isdigit():
            ports.append({"local": local, "port": int(port)})
    return ports


def group_members(group: str) -> list[str]:
    """Return the explicitly listed members of a Linux group."""
    proc = run(["getent", "group", group])
    if proc.returncode != 0:
        return []
    parts = proc.stdout.strip().split(":")
    if len(parts) < 4 or not parts[3]:
        return []
    return [m for m in parts[3].split(",") if m]


def user_groups(user: str) -> list[str]:
    """Return the Linux groups assigned to a user account."""
    proc = run(["id", "-nG", user])
    if proc.returncode != 0:
        return []
    return proc.stdout.split()


LINBPQ_UNIT = "linbpq.service"


def linbpq_installed() -> bool:
    """Return whether the LinBPQ program is present."""
    return Path("/opt/linbpq/linbpq").exists() or shutil.which("linbpq") is not None


def linbpq_version() -> str | None:
    """Read the LinBPQ version string from the installed binary without running it."""
    path = Path("/opt/linbpq/linbpq")
    try:
        data = path.read_bytes()
    except OSError:
        return None
    match = re.search(rb"\x00(6\.\d+\.\d+(?:\.\d+)?)\x00", data)
    return match.group(1).decode() if match else None


def linbpq_unit_state() -> dict:
    """Read the LinBPQ systemd state without changing the service."""
    proc = run([
        "systemctl", "show", LINBPQ_UNIT,
        "-p", "LoadState", "-p", "ActiveState", "-p", "SubState",
        "-p", "UnitFileState", "-p", "MainPID",
    ])
    data = {}
    for line in proc.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            data[key] = value
    load = data.get("LoadState", "not-found")
    active = data.get("ActiveState", "inactive")
    return {
        "installed": linbpq_installed(),
        "version": linbpq_version(),
        "unit_present": load not in {"not-found", ""},
        "active_state": active,
        "enabled": data.get("UnitFileState", ""),
        "running": active == "active",
    }


def linbpq_service_action(action: str) -> tuple[bool, str]:
    """Start, stop, or restart only the LinBPQ service through the allowed sudo rules."""
    if action not in {"start", "stop", "restart"}:
        return False, "Unknown action."
    proc = run(["sudo", "-n", "/usr/bin/systemctl", action, LINBPQ_UNIT], timeout=30)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if not detail:
            detail = f"systemctl {action} {LINBPQ_UNIT} exited with code {proc.returncode} without an error message."
        return False, errors.redact(f"Could not {action} LinBPQ ({LINBPQ_UNIT}): {detail}")
    return True, f"LinBPQ {action} requested."


def read_bpq() -> tuple[str, str, str]:
    """Return (source, text, error). Source is live, proposed, or missing."""
    proc = helper("read-bpq")
    if proc.returncode != 0:
        return "missing", "", _failure(proc, "Could not read the LinBPQ configuration /opt/linbpq/bpq32.cfg")
    label, _, rest = proc.stdout.partition("\n")
    if label == "MISSING":
        return "missing", "", ""
    if label in {"LIVE", "PROPOSED"}:
        return label.lower(), rest, ""
    return "missing", "", f"Could not read /opt/linbpq/bpq32.cfg: the PacketBeam helper {HELPER} returned an unrecognized response. Reinstall PacketBeam to make sure the dashboard and helper are the same version."


def write_bpq(text: str) -> tuple[bool, str]:
    """Save the LinBPQ configuration through the root helper, which creates a backup first."""
    proc = helper("write-bpq", input_text=text, timeout=20)
    if proc.returncode != 0:
        return False, _failure(proc, "Could not save the LinBPQ configuration /opt/linbpq/bpq32.cfg")
    return True, proc.stdout.strip()


def tcp_reachable(host: str, port: int, timeout: float = 1.5) -> bool:
    """Return whether a TCP connection can be opened. Sends no data."""
    import socket
    if host not in {"127.0.0.1", "localhost", "::1"}:
        host = "127.0.0.1"
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def bbs_stats() -> dict:
    """Read LinBPQ BBS stats via the root helper. Strictly read-only."""
    import json
    proc = helper("bbs-stats", timeout=10)
    if proc.returncode != 0:
        return {
            "installed": False,
            "mheard_raw": "",
            "mail_count": 0,
            "dirmes_present": False,
            "kiss_tcp_established": False,
            "bbs_log": [],
        }
    try:
        data = json.loads(proc.stdout)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}

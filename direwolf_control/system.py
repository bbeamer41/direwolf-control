"""Host inspection and the narrow privileged operations."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

HELPER = "/usr/local/lib/direwolf-control/dwctl-helper"
UNIT = "direwolf.service"


def run(args: list[str], timeout: float = 8, input_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        input=input_text,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def direwolf_installed() -> bool:
    return shutil.which("direwolf") is not None or Path("/usr/bin/direwolf").exists()


def package_version() -> str | None:
    if not shutil.which("dpkg-query"):
        return None
    proc = run(["dpkg-query", "-W", "-f=${Version}", "direwolf"])
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip()
    return None


def unit_state() -> dict:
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


def service_action(action: str) -> tuple[bool, str]:
    if action not in {"start", "stop", "restart"}:
        return False, "Unknown action."
    proc = run(["sudo", "-n", "/usr/bin/systemctl", action, UNIT], timeout=30)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "systemctl failed").strip()
        return False, detail
    return True, f"Dire Wolf {action} requested."


def helper(command: str, input_text: str | None = None, timeout: float = 15) -> subprocess.CompletedProcess:
    return run(["sudo", "-n", HELPER, command], timeout=timeout, input_text=input_text)


def read_conf() -> tuple[bool, str, str]:
    """Return (exists, text, error)."""
    proc = helper("read-conf")
    if proc.returncode != 0:
        return False, "", (proc.stderr or proc.stdout or "Could not read the configuration.").strip()
    text = proc.stdout
    if text.startswith("MISSING\n"):
        return False, "", ""
    if text.startswith("OK\n"):
        return True, text[3:], ""
    return True, text, ""


def write_conf(text: str) -> tuple[bool, str]:
    proc = helper("write-conf", input_text=text, timeout=20)
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or "Could not save the configuration.").strip()
    return True, proc.stdout.strip()


def list_backups() -> list[str]:
    proc = helper("list-backups")
    if proc.returncode != 0:
        return []
    return [line for line in proc.stdout.splitlines() if line.strip()]


def read_backup(name: str) -> tuple[bool, str]:
    if not re.fullmatch(r"direwolf\.conf\.[0-9]{8}-[0-9]{6}(?:-[0-9]{1,3})?", name):
        return False, "Invalid backup name."
    proc = run(["sudo", "-n", HELPER, "read-backup", name], timeout=10)
    if proc.returncode != 0:
        return False, (proc.stderr or "Could not read backup.").strip()
    return True, proc.stdout


def audio_holders() -> str:
    proc = helper("holders")
    if proc.returncode != 0:
        return ""
    return proc.stdout


_CARD_RE = re.compile(
    r"^card\s+(\d+):\s+(\S+)\s+\[(.*?)\],\s+device\s+(\d+):\s+(.*)$"
)


def _parse_alsa(output: str, direction: str) -> list[dict]:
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
    capture = run(["arecord", "-l"]) if shutil.which("arecord") else None
    playback = run(["aplay", "-l"]) if shutil.which("aplay") else None
    return {
        "capture": _parse_alsa(capture.stdout, "capture") if capture else [],
        "playback": _parse_alsa(playback.stdout, "playback") if playback else [],
        "capture_raw": (capture.stdout + capture.stderr).strip() if capture else "arecord is not installed.",
        "playback_raw": (playback.stdout + playback.stderr).strip() if playback else "aplay is not installed.",
    }


def usb_devices() -> list[dict]:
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
    cm108 = [d for d in usb if d.get("kind") == "cm108-audio"]
    cp210 = [d for d in usb if d.get("kind") == "cp210x-serial"]
    audio_match = None
    for dev in audio.get("capture", []):
        blob = f"{dev['card_id']} {dev['card_name']} {dev['device_name']}".lower()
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
    proc = run(["getent", "group", group])
    if proc.returncode != 0:
        return []
    parts = proc.stdout.strip().split(":")
    if len(parts) < 4 or not parts[3]:
        return []
    return [m for m in parts[3].split(",") if m]


def user_groups(user: str) -> list[str]:
    proc = run(["id", "-nG", user])
    if proc.returncode != 0:
        return []
    return proc.stdout.split()

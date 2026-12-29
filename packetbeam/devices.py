"""Check that the sound and PTT devices named in direwolf.conf can be used by the Dire Wolf service.

These checks only list devices and read file information. They never open a
sound device or a serial port, because opening a serial port can toggle its
control lines and key a radio.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from . import conf

# ALSA names that go through the desktop sound server instead of a sound card.
SOUND_SERVER_NAMES = {"default", "sysdefault", "pulse", "pipewire"}

SOUND_SERVER_HINT = (
    "The Dire Wolf service runs as the direwolf system user, which cannot reach the desktop sound server "
    "(PipeWire or PulseAudio), so Dire Wolf stops with \"Could not open audio device default\". "
    "Choose the radio's sound device by name on the Audio page, for example ADEVICE plughw:CARD=Device,DEV=0 for a Digirig."
)


def sound_server_default() -> bool:
    """True when the ALSA default device is routed through PipeWire or PulseAudio."""
    paths = [Path("/etc/asound.conf"), Path.home() / ".asoundrc"]
    for folder in (Path("/etc/alsa/conf.d"), Path("/usr/share/alsa/alsa.conf.d")):
        try:
            paths.extend(sorted(folder.glob("*.conf")))
        except OSError:
            pass
    for path in paths:
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        if re.search(r"(?im)^\s*pcm\.!default\b", text) and re.search(r"(?i)type\s+(pipewire|pulse)", text):
            return True
    return False


def _cards(devices: dict) -> tuple[set[int], set[str]]:
    numbers, ids = set(), set()
    for direction in ("capture", "playback"):
        for dev in devices.get(direction, []) or []:
            numbers.add(int(dev["card"]))
            ids.add(str(dev["card_id"]).lower())
    return numbers, ids


def audio_problem(text: str, devices: dict, server_default: bool | None = None) -> str:
    """Return why Dire Wolf could not open its sound device, or an empty string."""
    lines = conf.active_directives(text or "").get("ADEVICE", [])
    names: list[str] = []
    for item in lines:
        names.extend(item["args"][:2])
    if not names:
        if server_default is None:
            server_default = sound_server_default()
        if server_default:
            return ("direwolf.conf has no ADEVICE line, so Dire Wolf uses the default sound device. " + SOUND_SERVER_HINT)
        return ""
    numbers, ids = _cards(devices)
    listed = bool(numbers or ids)
    for name in names:
        low = name.strip().lower()
        if low in SOUND_SERVER_NAMES or low.startswith(("pulse:", "pipewire:")):
            if server_default is None:
                server_default = sound_server_default()
            if low in {"default", "sysdefault"} and not server_default:
                continue
            return f"ADEVICE {name} uses the desktop sound server. " + SOUND_SERVER_HINT
        if low in {"-", "stdin", "udp"} or low.startswith("udp:") or low.endswith(".wav"):
            continue
        match = re.match(r"^(?:plug)?hw:([^,]+)(?:,(\d+))?", low)
        if not match or not listed:
            continue
        card = match.group(1)
        if card.startswith("card="):
            card_id = card[5:]
            if card_id not in ids:
                return (f"ADEVICE {name} names the sound card \"{card_id}\", which is not connected to this machine. "
                        "Plug in the radio interface, then choose it again on the Audio page.")
        elif card.isdigit():
            if int(card) not in numbers:
                return (f"ADEVICE {name} names sound card {card}, which does not exist on this machine. "
                        "Card numbers can change after a reboot, so prefer a name such as plughw:CARD=Device,DEV=0. "
                        "Choose the device again on the Audio page.")
        elif card not in ids:
            return (f"ADEVICE {name} names the sound card \"{card}\", which is not connected to this machine. "
                    "Plug in the radio interface, then choose it again on the Audio page.")
    return ""


def _serial_paths(args: list[str]) -> list[str]:
    return [a for a in args if a.startswith("/dev/")]


def ptt_problem(text: str) -> str:
    """Return why a configured PTT serial device is missing, or an empty string."""
    for item in conf.active_directives(text or "").get("PTT", []):
        for path in _serial_paths(item["args"]):
            if not os.path.exists(path):
                return (f"The PTT device {path} in direwolf.conf does not exist. The radio interface may be unplugged, "
                        "or its name may have changed. Check the serial ports on the Audio page, and prefer a stable "
                        "/dev/serial/by-id name.")
    return ""


def ptt_serial_warning(text: str) -> str:
    """Warn when a PTT line uses the DTech USB serial adapter used by the Kenwood TM-D700."""
    for item in conf.active_directives(text or "").get("PTT", []):
        for path in _serial_paths(item["args"]):
            names = [path]
            try:
                names.append(os.path.realpath(path))
            except OSError:
                pass
            by_id = Path("/dev/serial/by-id")
            try:
                for entry in by_id.iterdir():
                    if os.path.realpath(entry) in names or str(entry) == path:
                        names.append(entry.name)
            except OSError:
                pass
            if any("dtech" in n.lower() for n in names):
                return (f"The PTT line uses {path}, which is the DTech USB serial adapter. On a machine where that adapter "
                        "connects a Kenwood TM-D700, Dire Wolf opening it could interfere with the radio's serial connection. "
                        "Continue only if you chose this port for PTT on purpose.")
    return ""


def has_active_ptt(text: str) -> bool:
    """True when direwolf.conf has an uncommented PTT line with a method."""
    return any(item["args"] for item in conf.active_directives(text or "").get("PTT", []))


def ptt_rig_lines(text: str) -> list[list[str]]:
    """Return the arguments of active PTT RIG (Hamlib) lines."""
    return [item["args"] for item in conf.active_directives(text or "").get("PTT", [])
            if item["args"] and item["args"][0].upper() == "RIG"]


def ptt_rig_problem(text: str, hamlib_supported: bool | None, support_message: str = "") -> str:
    """Explain why a PTT RIG line would stop Dire Wolf from starting, or return an empty string."""
    lines = ptt_rig_lines(text)
    if not lines:
        return ""
    if hamlib_supported is False:
        return "direwolf.conf uses PTT RIG (radio CAT via Hamlib). " + support_message
    for args in lines:
        if len(args) >= 3 and args[1] == "2":
            host, _, port = args[2].rpartition(":")
            host = host.strip("[]").lower()
            if host in {"localhost", "127.0.0.1", "::1"} and port.isdigit():
                import socket
                try:
                    with socket.create_connection(("127.0.0.1" if host == "localhost" else host, int(port)), timeout=1.0):
                        pass
                except OSError:
                    return (f"direwolf.conf uses PTT RIG 2 {args[2]}, but nothing is listening on port {port} of this computer. "
                            "Dire Wolf needs rigctld running there to key the radio. Start the radio control service in the "
                            "Radio control (Hamlib) section on the Status page, or change the PTT line.")
    return ""

"""Per-machine packet engine settings: Dire Wolf, radio built-in KISS TNC, or none.

Existing installs without an engine.json file default to "direwolf".
Nothing in this module opens a serial port unless the user explicitly invokes
the opt-in manual KISS initialization helper and confirms it.
"""

from __future__ import annotations

import json
import os
import re
import stat
import time
from pathlib import Path

MODES = ("direwolf", "serial_tnc", "none")

MODE_INFO = {
    "direwolf": {
        "label": "Dire Wolf (sound card such as a Digirig)",
        "short": "Dire Wolf",
        "description": "Use Dire Wolf as a software TNC with a USB sound card interface such as a Digirig.",
    },
    "serial_tnc": {
        "label": "Radio's built-in TNC (KISS over serial)",
        "short": "Radio built-in TNC",
        "description": "Use a radio that has its own hardware TNC connected over a serial or USB-serial cable. Dire Wolf is not needed or started.",
    },
    "none": {
        "label": "None / monitor only",
        "short": "None (monitor only)",
        "description": "Do not run Dire Wolf or a serial TNC on this machine. Packet transmission is disabled.",
    },
}

BAUD_RATES = (1200, 4800, 9600, 19200, 38400, 57600)

RADIO_PRESETS = {
    "tm_d700": {
        "name": "Kenwood TM-D700",
        "default_baud": 9600,
        "needs_terminal_kiss": True,
        "kiss_notes": (
            "Put the TM-D700 into TNC PKT mode from the front panel, then from a serial terminal at 9600 baud "
            "send KISS ON followed by RESTART."
        ),
    },
    "tm_d710": {
        "name": "Kenwood TM-D710 / TM-D710G",
        "default_baud": 9600,
        "needs_terminal_kiss": True,
        "kiss_notes": (
            "Select TNC PACKET12 (or PACKET96) on the control head, connect to the control-head PC port at 9600 baud, "
            "and send KISS ON followed by RESTART."
        ),
    },
    "th_d72": {
        "name": "Kenwood TH-D72A",
        "default_baud": 9600,
        "needs_terminal_kiss": True,
        "kiss_notes": (
            "Press TNC until PACKET12 appears on the display, connect over USB at 9600 baud, and send KISS ON "
            "followed by RESTART."
        ),
    },
    "th_d74": {
        "name": "Kenwood TH-D74A / TH-D75A",
        "default_baud": 9600,
        "needs_terminal_kiss": False,
        "kiss_notes": (
            "Enable KISS mode directly in the radio menu (Menu 983 / KISS TNC) over USB or Bluetooth. "
            "No terminal KISS ON command is needed once KISS mode is turned on in the menu."
        ),
    },
    "generic": {
        "name": "Generic KISS TNC",
        "default_baud": 9600,
        "needs_terminal_kiss": True,
        "kiss_notes": (
            "Put your TNC into KISS mode according to its manual before starting LinBPQ. "
            "Many serial TNCs enter KISS mode with KISS ON followed by RESTART."
        ),
    },
}

PORT_SHARING_WARNING = (
    "Only one program can use a serial port at a time. Close any other radio launcher, "
    "CAT control tool, or terminal using this port before starting LinBPQ."
)

KENWOOD_KISS_WARNING = (
    "PacketBeam never sends commands to your radio automatically. "
    "Leaving KISS mode later requires sending the KISS exit escape sequence (hex C0 FF C0) or power-cycling the radio."
)

DEFAULTS = {
    "mode": "direwolf",
    "serial_device": "",
    "baud": 9600,
    "radio_model": "tm_d700",
    "kiss_helper_enabled": False,
}

SERIAL_PATH_RE = re.compile(r"^/dev/[A-Za-z0-9_./:@+-]+$")


class EngineError(ValueError):
    """Invalid packet engine setting or action, with a plain-language message."""


def settings_path(state_dir: Path) -> Path:
    return Path(state_dir) / "engine.json"


def _clean_device(raw) -> str:
    text = "" if raw is None else str(raw).strip()
    if not text:
        return ""
    if any(ch in text for ch in "\r\n\x00\t ") or ".." in text:
        raise EngineError("The serial device path is not valid. Choose a device under /dev/serial/by-id or /dev/ttyUSB*.")
    if len(text) > 200 or not SERIAL_PATH_RE.fullmatch(text):
        raise EngineError("The serial device path must start with /dev/ and contain only safe path characters.")
    return text


def validate_settings(data: dict) -> dict:
    """Validate and normalize packet engine settings."""
    if not isinstance(data, dict):
        raise EngineError("Engine settings must be a JSON object.")
    mode = str(data.get("mode", DEFAULTS["mode"]) or DEFAULTS["mode"]).strip().lower()
    if mode not in MODES:
        raise EngineError("Choose a valid packet engine: direwolf, serial_tnc, or none.")
    radio_model = str(data.get("radio_model", DEFAULTS["radio_model"]) or DEFAULTS["radio_model"]).strip().lower()
    if radio_model not in RADIO_PRESETS:
        raise EngineError("Choose a supported radio preset or Generic KISS TNC.")
    raw_baud = data.get("baud", RADIO_PRESETS[radio_model]["default_baud"])
    try:
        baud = int(raw_baud)
    except (TypeError, ValueError):
        raise EngineError(f"Baud rate must be one of: {', '.join(str(b) for b in BAUD_RATES)}.")
    if baud not in BAUD_RATES:
        raise EngineError(f"Baud rate must be one of: {', '.join(str(b) for b in BAUD_RATES)}.")
    serial_device = _clean_device(data.get("serial_device", ""))
    kiss_helper_enabled = bool(data.get("kiss_helper_enabled", False))
    return {
        "mode": mode,
        "serial_device": serial_device,
        "baud": baud,
        "radio_model": radio_model,
        "kiss_helper_enabled": kiss_helper_enabled,
    }


def load_settings(state_dir: Path) -> dict:
    """Load saved packet engine settings, defaulting to Dire Wolf for existing installs."""
    path = settings_path(state_dir)
    if not path.is_file():
        return dict(DEFAULTS)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return validate_settings(raw)
    except (OSError, ValueError, TypeError, EngineError):
        return dict(DEFAULTS)


def save_settings(state_dir: Path, data: dict) -> dict:
    """Validate and atomically save packet engine settings."""
    clean = validate_settings(data)
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    path = settings_path(state_dir)
    tmp = path.with_name(".engine.json.tmp")
    tmp.write_text(json.dumps(clean, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o640)
    os.replace(tmp, path)
    return clean


def device_status(device: str) -> tuple[bool, str]:
    """Check whether a serial device path exists without opening it."""
    if not device:
        return False, "No serial device is selected."
    try:
        st = os.stat(device)
    except FileNotFoundError:
        return False, f"Serial device {device} is not currently connected."
    except OSError as exc:
        return False, f"Could not check serial device {device}: {exc.strerror or exc}."
    if not stat.S_ISCHR(st.st_mode):
        return False, f"{device} exists, but it is not a serial character device."
    return True, f"Serial device {device} is present."


def preset_info(radio_model: str) -> dict:
    return RADIO_PRESETS.get(radio_model, RADIO_PRESETS["generic"])


def enter_kiss_mode(device: str, baud: int, radio_model: str) -> tuple[bool, str]:
    """Explicitly send KISS ON / RESTART to a serial TNC after user confirmation.

    Never called automatically. Only sends local serial commands to the TNC;
    it does not key the radio or transmit over RF.
    """
    device = _clean_device(device)
    if not device:
        raise EngineError("Choose a serial device before using the Enter KISS mode helper.")
    if baud not in BAUD_RATES:
        raise EngineError(f"Baud rate must be one of: {', '.join(str(b) for b in BAUD_RATES)}.")
    preset = RADIO_PRESETS.get(radio_model)
    if not preset:
        raise EngineError("Choose a supported radio preset.")
    if not preset["needs_terminal_kiss"]:
        return False, (
            f"{preset['name']} enables KISS mode from the radio's own menu rather than a terminal command. "
            "No serial command was sent."
        )
    ok, msg = device_status(device)
    if not ok:
        return False, msg + " Plug in the cable and try again."

    import termios

    baud_map = {
        1200: termios.B1200,
        4800: termios.B4800,
        9600: termios.B9600,
        19200: termios.B19200,
        38400: termios.B38400,
        57600: termios.B57600,
    }
    fd = None
    try:
        fd = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        attrs = termios.tcgetattr(fd)
        # Raw 8N1 serial without echo or modem-control hangup.
        attrs[0] = 0
        attrs[1] = 0
        attrs[2] = (attrs[2] & ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.CRTSCTS)) | termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[3] = 0
        speed = baud_map[baud]
        attrs[4] = speed
        attrs[5] = speed
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        os.write(fd, b"\rKISS ON\r")
        time.sleep(0.25)
        os.write(fd, b"RESTART\r")
        termios.tcdrain(fd)
    except OSError as exc:
        import errno as _errno
        if exc.errno in (_errno.EACCES, _errno.EPERM):
            return False, (
                f"Permission denied opening {device}: {exc.strerror or exc}. "
                "The PacketBeam service user (direwolfctl) is intentionally not in the dialout group so it cannot touch serial ports by accident. "
                "Either send KISS ON and RESTART from a serial terminal as your own user, or add direwolfctl to the dialout group if you want to use this helper."
            )
        return False, (
            f"Could not send KISS ON / RESTART to {device} at {baud} baud: {exc.strerror or exc}. "
            "Check that the cable is connected and that no other program (such as a radio launcher) is using the port."
        )
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    return True, (
        f"Sent KISS ON and RESTART to {device} at {baud} baud ({preset['name']}). "
        "Wait a moment for the TNC to restart, then start LinBPQ when you are ready. "
        "Remember: to leave KISS mode later, send hex C0 FF C0 or power-cycle the radio."
    )

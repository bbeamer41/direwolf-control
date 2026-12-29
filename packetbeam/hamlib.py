"""Hamlib radio control support: rig model list, rigctld status, and read-only radio queries.

PacketBeam talks to a local rigctld daemon over TCP on 127.0.0.1 only. It reads
the frequency, mode and PTT state, and it can set the frequency after the user
confirms. It never sends a command that keys the radio: the only commands this
module can send are get_freq, get_mode, get_ptt and set_freq.

Nothing here opens a serial port. Serial devices are only listed by name.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import stat
import subprocess
from pathlib import Path

RIGCTLD_HOST = "127.0.0.1"
RIGCTLD_PORT = 4532
RIGCTLD_UNIT = "packetbeam-rigctld.service"
RIGCTLD_USER = "packetbeam-rig"

BAUD_RATES = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)

HAMLIB_PACKAGE = "libhamlib-utils"
INSTALL_HINT = f"Install the Hamlib tools with: sudo apt install {HAMLIB_PACKAGE}"

PORT_SHARING_WARNING = (
    "Only one program can use a serial port at a time. If rigctld uses the radio's CAT port, "
    "close any other program that uses that port first, such as a radio launcher, another CAT program, "
    "or a serial terminal. Likewise, stop rigctld before using that program."
)

SECURITY_NOTE = (
    "rigctld accepts commands from any program on this computer and has no password. "
    "PacketBeam always starts it listening on 127.0.0.1 only, so other computers on your network cannot reach it. "
    "Any local program or user on this computer could still ask it to change the frequency or key the radio, "
    "so run it only on a computer you trust, and stop it when you do not need it."
)

TM_D700_NOTE = (
    "Kenwood TM-D700 with a Digirig: let the Digirig handle audio and PTT (RTS on the Digirig serial port), "
    "and use the separate USB-serial cable on the radio's COM port for CAT through rigctld. "
    "Do not use PTT RIG for this setup, because the Digirig already keys the radio."
)

# The only rigctld commands PacketBeam may send. Anything that keys the radio
# (set_ptt, "T") is deliberately absent, and _command refuses it.
READ_COMMANDS = {"f": "get_freq", "m": "get_mode", "t": "get_ptt"}
SET_FREQ_COMMAND = "F"

DEVICE_RE = re.compile(r"^/dev/[A-Za-z0-9_./:@+-]+$")
NET_DEVICE_RE = re.compile(r"^(?:localhost|127\.0\.0\.1|[A-Za-z0-9.-]+):[0-9]{1,5}$")

DEFAULTS = {"model": 0, "device": "", "baud": 9600}


class HamlibError(ValueError):
    """Invalid radio control setting or request, with a plain-language message."""


def settings_path(state_dir: Path) -> Path:
    return Path(state_dir) / "hamlib.json"


def rigctl_path() -> str | None:
    """Find the rigctl program, which provides the list of supported radios."""
    override = os.environ.get("PACKETBEAM_RIGCTL")
    if override:
        return override if os.path.exists(override) else None
    return shutil.which("rigctl")


def rigctld_path() -> str | None:
    override = os.environ.get("PACKETBEAM_RIGCTLD")
    if override:
        return override if os.path.exists(override) else None
    return shutil.which("rigctld")


def hamlib_version() -> str:
    path = rigctl_path()
    if not path:
        return ""
    try:
        proc = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    first = (proc.stdout or proc.stderr).strip().splitlines()
    return first[0].strip() if first else ""


def parse_model_list(text: str) -> list[dict]:
    """Parse the table printed by 'rigctl -l' into model records."""
    models = []
    lines = text.splitlines()
    columns = None
    for line in lines:
        if "Mfg" in line and "Model" in line and "Macro" in line:
            columns = [line.index(name) for name in ("Mfg", "Model", "Version", "Status", "Macro")]
            break
    for line in lines:
        if not line.strip() or ("Mfg" in line and "Macro" in line):
            continue
        if columns and len(line) > columns[3]:
            number = line[:columns[0]].strip()
            mfg = line[columns[0]:columns[1]].strip()
            model = line[columns[1]:columns[2]].strip()
            version = line[columns[2]:columns[3]].strip()
            rest = line[columns[3]:].split()
            status = rest[0] if rest else ""
        else:
            parts = line.split()
            if len(parts) < 4:
                continue
            number, mfg, model = parts[0], parts[1], parts[2]
            version, status = "", parts[-2] if len(parts) > 3 else ""
        if not number.isdigit():
            continue
        models.append({
            "id": int(number),
            "manufacturer": mfg,
            "model": model,
            "version": version,
            "status": status,
            "label": f"{number}: {mfg} {model}".replace("  ", " ").strip() + (f" ({status})" if status else ""),
        })
    return models


def list_models() -> tuple[list[dict], str]:
    """Return (models, problem). Runs 'rigctl -l', which lists models and does not touch a radio."""
    path = rigctl_path()
    if not path:
        return [], (
            "The Hamlib tools are not installed on this machine, so PacketBeam cannot list radio models "
            f"or run rigctld. {INSTALL_HINT}. Dire Wolf's own PTT RIG support does not need these tools, "
            "but the radio model list and the radio control service do."
        )
    try:
        proc = subprocess.run([path, "-l"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], f"Could not list Hamlib radio models with {path} -l: {exc}. Check that the Hamlib tools work by running: rigctl -l"
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
        return [], f"Could not list Hamlib radio models: {path} -l failed ({detail}). Try running rigctl -l yourself, or reinstall with: sudo apt install --reinstall {HAMLIB_PACKAGE}"
    models = parse_model_list(proc.stdout)
    if not models:
        return [], f"{path} -l ran but printed no radio models that PacketBeam could read. Check its output with: rigctl -l"
    return models, ""


def direwolf_hamlib_support(binary: str | None = None) -> tuple[bool | None, str]:
    """Check whether the installed Dire Wolf was built with Hamlib, by reading its linked libraries.

    Returns (supported, message). supported is None when Dire Wolf is not installed or cannot be checked.
    """
    binary = binary or shutil.which("direwolf") or ("/usr/local/bin/direwolf" if os.path.exists("/usr/local/bin/direwolf") else None)
    if not binary or not os.path.exists(binary):
        return None, "Dire Wolf is not installed, so PacketBeam cannot check whether it supports PTT RIG."
    ldd = shutil.which("ldd")
    if not ldd:
        return None, "The ldd tool is not available, so PacketBeam cannot check whether Dire Wolf supports Hamlib."
    try:
        proc = subprocess.run([ldd, binary], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"Could not check whether {binary} supports Hamlib: {exc}."
    text = (proc.stdout or "") + (proc.stderr or "")
    if "not a dynamic executable" in text or "statically linked" in text:
        return None, f"{binary} is statically linked, so PacketBeam cannot tell whether it includes Hamlib. Try a PTT RIG line and watch the Dire Wolf log."
    if re.search(r"libhamlib", text):
        return True, f"This Dire Wolf ({binary}) is built with Hamlib, so it supports PTT RIG."
    return False, (
        f"This Dire Wolf ({binary}) was built without Hamlib, so it will refuse a PTT RIG line and stop with "
        "\"PTT with RIG is only available when hamlib support is enabled\". Use another PTT method, or install a Dire Wolf build that includes Hamlib."
    )


def validate_settings(data: dict, models: list[dict] | None = None) -> dict:
    """Validate radio control settings chosen in the dashboard."""
    if not isinstance(data, dict):
        raise HamlibError("Radio control settings must be a JSON object.")
    try:
        model = int(data.get("model", 0) or 0)
    except (TypeError, ValueError):
        raise HamlibError("Choose a radio model from the Hamlib list. The model is a number, for example 2026 for the Kenwood TM-D700.")
    if model < 0 or model > 99999:
        raise HamlibError(f"Hamlib model {model} is not a valid model number. Choose a radio from the list.")
    if model and models:
        if not any(m["id"] == model for m in models):
            raise HamlibError(f"Hamlib model {model} is not in this machine's list of supported radios. Search the list and choose a radio from it.")
    device = "" if data.get("device") is None else str(data.get("device")).strip()
    if device:
        if any(ch in device for ch in "\r\n\x00\t ") or ".." in device or len(device) > 200:
            raise HamlibError("The CAT serial device path is not valid. Choose a device from the list.")
        if not (DEVICE_RE.fullmatch(device) or NET_DEVICE_RE.fullmatch(device)):
            raise HamlibError("The CAT device must be a path under /dev/, such as /dev/serial/by-id/..., or host:port for a network radio.")
    try:
        baud = int(data.get("baud", 9600) or 9600)
    except (TypeError, ValueError):
        raise HamlibError(f"The CAT baud rate must be one of: {', '.join(map(str, BAUD_RATES))}.")
    if baud not in BAUD_RATES:
        raise HamlibError(f"The CAT baud rate {baud} is not supported. Choose one of: {', '.join(map(str, BAUD_RATES))}.")
    return {"model": model, "device": device, "baud": baud}


def load_settings(state_dir: Path) -> dict:
    path = settings_path(state_dir)
    if not path.is_file():
        return dict(DEFAULTS)
    try:
        return validate_settings(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return dict(DEFAULTS)


def save_settings(state_dir: Path, data: dict, models: list[dict] | None = None) -> dict:
    clean = validate_settings(data, models)
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    path = settings_path(state_dir)
    tmp = path.with_name(".hamlib.json.tmp")
    tmp.write_text(json.dumps(clean, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o640)
    os.replace(tmp, path)
    return clean


def device_status(device: str) -> tuple[bool, str]:
    """Check that the CAT device exists, without opening it."""
    if not device:
        return False, "No CAT serial device is selected."
    if NET_DEVICE_RE.fullmatch(device) and not device.startswith("/dev/"):
        return True, f"{device} is a network address, so there is no local serial device to check."
    try:
        st = os.stat(device)
    except FileNotFoundError:
        return False, f"The CAT device {device} is not connected. Plug in the cable, then refresh the device list."
    except OSError as exc:
        return False, f"Could not check the CAT device {device}: {exc.strerror or exc}."
    if not stat.S_ISCHR(st.st_mode):
        return False, f"{device} exists, but it is not a serial device."
    return True, f"The CAT device {device} is present."


def port_listeners(port: int = RIGCTLD_PORT) -> list[str]:
    """Return the local addresses listening on a TCP port, from ss. Read-only."""
    ss = shutil.which("ss")
    if not ss:
        return []
    try:
        proc = subprocess.run([ss, "-ltnH"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[3].rsplit(":", 1)[-1] == str(port):
            found.append(parts[3])
    return found


def unit_state() -> dict:
    """Read the PacketBeam rigctld service state without changing it."""
    try:
        proc = subprocess.run(
            ["systemctl", "show", RIGCTLD_UNIT, "-p", "LoadState", "-p", "ActiveState", "-p", "UnitFileState", "-p", "MainPID"],
            capture_output=True, text=True, timeout=8, check=False)
        out = proc.stdout
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    data = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    load = data.get("LoadState", "not-found")
    active = data.get("ActiveState", "inactive")
    return {
        "created": load not in {"not-found", ""},
        "running": active == "active",
        "active_state": active,
        "enabled": data.get("UnitFileState", "") or "disabled",
    }


# ---------------------------------------------------------------------------
# rigctld client (TCP, localhost only)
# ---------------------------------------------------------------------------

class RigctldError(Exception):
    """rigctld could not be reached or returned an error."""


def _command(sock: socket.socket, command: str) -> list[str]:
    """Send one allowed rigctld command and return the reply lines."""
    verb = command.split(" ", 1)[0]
    if verb not in READ_COMMANDS and verb != SET_FREQ_COMMAND:
        raise RigctldError(f"PacketBeam refused to send the rigctld command {verb!r}, because it only reads the radio and sets the frequency.")
    sock.sendall((command + "\n").encode("ascii"))
    buf = b""
    want = 2 if verb == "m" else 1
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
        lines = buf.decode("utf-8", "replace").splitlines()
        if buf.endswith(b"\n") and (len(lines) >= want or (lines and lines[0].startswith("RPRT"))):
            break
        if len(buf) > 65536:
            break
    if not buf:
        raise RigctldError("rigctld closed the connection without answering.")
    return [line.strip() for line in buf.decode("utf-8", "replace").splitlines() if line.strip()]


def _connect(port: int, timeout: float) -> socket.socket:
    try:
        return socket.create_connection((RIGCTLD_HOST, port), timeout=timeout)
    except OSError as exc:
        raise RigctldError(
            f"Could not connect to rigctld at {RIGCTLD_HOST}:{port}: {exc.strerror or exc}. "
            "Start the radio control service from the Radio control section, and check that it listens on this port."
        ) from exc


_ERRORS = {
    "-1": "invalid parameter",
    "-2": "invalid configuration",
    "-4": "not implemented by this radio",
    "-5": "communication timed out",
    "-6": "I/O error on the serial port",
    "-8": "protocol error (the radio did not answer as expected)",
    "-9": "command rejected by the radio",
    "-11": "function not available for this radio",
    "-20": "the radio is not powered on",
}


def _rprt_message(line: str, what: str) -> str:
    code = line.split()[1] if len(line.split()) > 1 else "?"
    meaning = _ERRORS.get(code, "an error")
    return (f"rigctld could not {what}: it answered {line} ({meaning}). "
            "Check that the radio is on, the CAT cable is connected, and the model and baud rate match the radio's settings.")


def read_radio(port: int = RIGCTLD_PORT, timeout: float = 3.0) -> dict:
    """Read frequency, mode and PTT state from rigctld. Read-only commands only."""
    result = {"reachable": False, "frequency_hz": None, "frequency_mhz": "", "mode": "", "passband": "",
              "ptt": None, "ptt_text": "", "error": ""}
    try:
        with _connect(port, timeout) as sock:
            sock.settimeout(timeout)
            lines = _command(sock, "f")
            if lines[0].startswith("RPRT"):
                result["reachable"] = True
                result["error"] = _rprt_message(lines[0], "read the frequency")
                return result
            try:
                hz = float(lines[0])
            except ValueError:
                result["reachable"] = True
                result["error"] = f"rigctld answered the frequency request with unexpected text: {lines[0][:80]!r}."
                return result
            result["reachable"] = True
            result["frequency_hz"] = int(round(hz))
            result["frequency_mhz"] = f"{hz / 1e6:.6f}".rstrip("0").rstrip(".")
            try:
                lines = _command(sock, "m")
                if not lines[0].startswith("RPRT"):
                    result["mode"] = lines[0]
                    if len(lines) > 1:
                        result["passband"] = lines[1]
            except (RigctldError, OSError):
                pass
            try:
                lines = _command(sock, "t")
                if lines[0].startswith("RPRT"):
                    result["ptt_text"] = "Not reported by this radio"
                else:
                    value = lines[0].split()[0]
                    result["ptt"] = value != "0"
                    result["ptt_text"] = "Transmitting (PTT on)" if result["ptt"] else "Receiving (PTT off)"
            except (RigctldError, OSError):
                result["ptt_text"] = "Unknown"
    except RigctldError as exc:
        result["error"] = str(exc)
    except socket.timeout:
        result["error"] = f"rigctld at {RIGCTLD_HOST}:{port} did not answer in time. The radio may be off or not responding over CAT."
    except OSError as exc:
        result["error"] = f"Lost the connection to rigctld at {RIGCTLD_HOST}:{port}: {exc.strerror or exc}."
    return result


def parse_frequency(value) -> int:
    """Accept a frequency in MHz (for example 144.390) or in Hz (144390000) and return Hz."""
    text = "" if value is None else str(value).strip().lower().replace(",", ".")
    unit = ""
    for suffix in ("mhz", "khz", "hz"):
        if text.endswith(suffix):
            unit = suffix
            text = text[: -len(suffix)].strip()
            break
    try:
        number = float(text)
    except ValueError:
        raise HamlibError("Enter the frequency as a number, in MHz (for example 144.390) or in Hz (for example 144390000).")
    if unit == "mhz" or (not unit and number < 10000):
        hz = number * 1e6
    elif unit == "khz":
        hz = number * 1e3
    else:
        hz = number
    hz = int(round(hz))
    if hz < 1000 or hz > 10_000_000_000:
        raise HamlibError(f"The frequency {value} is outside the range PacketBeam accepts (1 kHz to 10 GHz).")
    return hz


def set_frequency(hz: int, port: int = RIGCTLD_PORT, timeout: float = 4.0) -> tuple[bool, str]:
    """Set the radio frequency through rigctld. Does not transmit."""
    try:
        with _connect(port, timeout) as sock:
            sock.settimeout(timeout)
            lines = _command(sock, f"{SET_FREQ_COMMAND} {int(hz)}")
    except RigctldError as exc:
        return False, str(exc)
    except socket.timeout:
        return False, f"rigctld at {RIGCTLD_HOST}:{port} did not answer the set frequency request in time."
    except OSError as exc:
        return False, f"Lost the connection to rigctld at {RIGCTLD_HOST}:{port}: {exc.strerror or exc}."
    if lines[0] == "RPRT 0":
        return True, f"rigctld set the frequency to {hz / 1e6:.6f}".rstrip("0").rstrip(".") + " MHz. Nothing was transmitted."
    return False, _rprt_message(lines[0], "set the frequency")


# ---------------------------------------------------------------------------
# Dire Wolf PTT RIG lines
# ---------------------------------------------------------------------------

def ptt_rig_line(model, device: str, baud=None) -> str:
    """Build the arguments of a Dire Wolf 'PTT RIG' line."""
    parts = ["RIG", str(model).strip(), str(device).strip()]
    if baud not in (None, "", 0, "0"):
        parts.append(str(baud).strip())
    return " ".join(p for p in parts if p)

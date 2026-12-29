"""Plain-English error messages for the dashboard and command line.

Errors describe the operation, the underlying reason and, when known, the next
step. They never include saved passwords, access tokens or APRS-IS passcodes.
"""
from __future__ import annotations

import errno
import json
import os
import re
import socket
import subprocess
import sys
import traceback
from pathlib import Path

LOG_HINT = "Check the dashboard log with: journalctl -u packetbeam"
HIDDEN = "[hidden]"
BARE_EXCEPTION = re.compile(
    r"^(?:.*:\s*)?(?:[A-Za-z_]\w*\.)*(?:[A-Z]\w*(?:Error|Exception|Expired)|Exception|error)\.?$"
)

_HINTS = {
    errno.EACCES: "Check the owner and permissions of this file or device.",
    errno.EPERM: "Check the owner and permissions of this file or device.",
    errno.EROFS: "The filesystem or the service sandbox does not allow writing here. Re-run PacketBeam's installer to restore its service settings, and check whether the disk is mounted read-only.",
    errno.ENOSPC: "Free some disk space and try again.",
    errno.EDQUOT: "Free some disk space and try again.",
    errno.ENOENT: "Check that the file, directory, program or device exists.",
    errno.EADDRINUSE: "Another program is already using this port. Choose a different port or stop the program using it.",
    errno.EADDRNOTAVAIL: "Check that the address belongs to this computer.",
    errno.EBUSY: "Another program is using this device. Close that program and try again.",
    errno.ECONNREFUSED: "Nothing is listening at that address. Check that the service is running and uses this port.",
    errno.ECONNRESET: "The other program closed the connection. Check that it is still running and try again.",
    errno.ETIMEDOUT: "Check the network connection and that the service is running, then try again.",
    errno.EHOSTUNREACH: "Check the network connection and the address.",
    errno.ENETUNREACH: "Check the network connection and the address.",
    errno.EEXIST: "Another file already exists at this path. Reload and try again.",
    errno.ELOOP: "The path is a symbolic link. Replace it with a regular file.",
    errno.EIO: "Check the device connection and the system log.",
    errno.ENODEV: "Connect the device and check that it appears on this computer.",
    errno.EMFILE: "Close unused connections or restart the PacketBeam dashboard.",
    errno.EISDIR: "The path is a directory, but a file was expected.",
    errno.ENOTDIR: "Part of the path is not a directory. Check the path.",
}


def api_keys() -> list[str]:
    """Read saved AI API keys only so they can be removed from messages."""
    path = Path(os.environ.get("PACKETBEAM_ENV", "/etc/packetbeam/control.env")).parent / "ai-api-keys.json"
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as handle:
            import stat
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return []
            data = json.loads(handle.read().decode("utf-8"))
        if isinstance(data, dict):
            return [item["key"] for item in data.values()
                    if isinstance(item, dict) and isinstance(item.get("key"), str) and item["key"]]
    except (OSError, ValueError, UnicodeDecodeError):
        pass
    return []


def known_secrets() -> list[str]:
    """Collect stored secret values so they can be removed from error messages."""
    found: list[str] = []
    env = Path(os.environ.get("PACKETBEAM_ENV", "/etc/packetbeam/control.env"))
    state = Path(os.environ.get("PACKETBEAM_STATE", "/var/lib/packetbeam"))
    values = os.environ
    conf = Path(values.get("DIREWOLF_CONF", "/etc/direwolf.conf"))

    def read(path: Path) -> str:
        try:
            if path.is_file():
                with path.open("r", encoding="utf-8", errors="replace") as f:
                    return f.read(300 * 1024)
        except OSError:
            pass
        return ""

    settings = read(env)
    match = re.search(r"(?m)^DIREWOLF_CONF=(/.+)$", settings)
    if match:
        conf = Path(match.group(1).strip().strip('"'))
    for text in (settings,):
        found.extend(m.group(1).strip() for m in re.finditer(r"(?m)^PASSWORD_HASH=(.+)$", text))
    if values.get("PASSWORD_HASH"):
        found.append(values["PASSWORD_HASH"])
    found.append(read(state / "ai-token").strip())
    found.extend(api_keys())
    found.extend(secrets_in(read(conf)))
    found.extend(secrets_in(read(Path("/opt/linbpq/bpq32.cfg"))))
    return [s for s in found if s and s != "********" and s != "-1"]


def secrets_in(text: str) -> list[str]:
    """Extract secret values from Dire Wolf or LinBPQ configuration text."""
    found = []
    for pattern in (
        r"(?im)(?:^|\s)#?\s*IGLOGIN\s+\S+\s+(\S+)",
        r"(?im)^\s*PASSWORD\s*=\s*([^,\r\n]+)",
        r"(?im)^\s*USER\s*=\s*[^,\r\n]*,([^,\r\n]+)",
    ):
        found.extend(m.group(1).strip() for m in re.finditer(pattern, text))
    return found


def redact(text: object, extra: list[str] | tuple[str, ...] = ()) -> str:
    """Remove credentials from an error message and collapse it onto one line."""
    value = str(text)
    secrets = set(known_secrets())
    secrets.update(s for s in extra if isinstance(s, str) and len(s) >= 1)
    for secret in sorted(secrets, key=len, reverse=True):
        if len(secret) >= 3:
            value = value.replace(secret, HIDDEN)
        elif secret:
            value = re.sub(r"(?<![\w])" + re.escape(secret) + r"(?![\w])", HIDDEN, value)
    value = re.sub(r"pbkdf2_sha256\$[0-9]+\$[0-9a-f]+\$[0-9a-f]+", HIDDEN, value)
    value = re.sub(r"(?i)(IGLOGIN\s+\S+\s+)(\S+)", lambda m: m.group(1) + HIDDEN, value)
    value = re.sub(
        r"(?i)\b(password|passwd|passcode|token|api[_-]?key|secret|authorization)\b(\s*[=:]\s*)(?:Bearer\s+)?([^\s,;]+)",
        lambda m: m.group(1) + m.group(2) + HIDDEN, value)
    value = re.sub(r"(?i)\bBearer\s+[^\s,;]+", "Bearer " + HIDDEN, value)
    value = re.sub(r"(https?://)[^/@\s]+:[^/@\s]+@", lambda m: m.group(1) + HIDDEN + "@", value)
    value = re.sub(r"(?im)(\bUSER\s*=\s*[^,\r\n]*,)([^,\r\n]+)", lambda m: m.group(1) + HIDDEN, value)
    value = "".join(c if c.isprintable() else " " for c in value)
    return " ".join(value.split())


def request_secrets(data: dict | None) -> list[str]:
    """Get secrets supplied in a request, only for removing them from an error."""
    if not isinstance(data, dict):
        return []
    found: list[str] = []
    for key in ("password", "current", "new", "token", "passcode", "api_key"):
        value = data.get(key)
        if isinstance(value, str) and value:
            found.append(value)
            if value.strip() and value.strip() != value:
                found.append(value.strip())
    for key in ("content", "text"):
        value = data.get(key)
        if isinstance(value, str):
            found.extend(s for s in secrets_in(value) if len(s) >= 3 and s not in ("********", "-1"))
    return found


def reason(exc: BaseException) -> str:
    """Return the underlying reason for an exception without including command arguments."""
    if isinstance(exc, subprocess.TimeoutExpired):
        return f"the operation timed out after {exc.timeout:g} seconds"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "the operation timed out"
    if isinstance(exc, OSError) and exc.strerror:
        text = exc.strerror
        if exc.filename:
            text += f" ({exc.filename})"
        return text
    if isinstance(exc, UnicodeError):
        return "the text contains characters that could not be read or encoded"
    if isinstance(exc, json.JSONDecodeError):
        return f"invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
    message = getattr(exc, "message", None)
    try:
        text = str(message) if isinstance(message, str) and message else str(exc)
    except Exception:
        text = ""
    return text or "the system gave no further details"


def hint(exc: BaseException) -> str:
    """Suggest a next step for a common operating-system error."""
    if isinstance(exc, OSError) and exc.errno in _HINTS:
        return _HINTS[exc.errno]
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return "Check that the service or device is responding, then try again."
    return ""


def end(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def describe(action: str, exc: BaseException, fallback: str = "") -> str:
    """Describe a failed operation, its reason, and what to do next."""
    next_step = hint(exc) or fallback
    result = end(f"{action}: {reason(exc)}")
    if next_step:
        result += " " + next_step
    return redact(result)


def unexpected(action: str, exc: BaseException, extra: list[str] | tuple[str, ...] = ()) -> str:
    """Describe an unexpected error and tell the user where to find the log."""
    result = end(redact(f"{action}: {type(exc).__name__}: {reason(exc)}", extra))
    next_step = hint(exc)
    if next_step:
        result += " " + next_step
    return result + " " + LOG_HINT


def log_unexpected(message: str, exc: BaseException) -> None:
    """Log the error and stack locations without local variables or raw exception text."""
    frames = traceback.extract_tb(exc.__traceback__)
    where = " <- ".join(f"{Path(f.filename).name}:{f.lineno} in {f.name}" for f in reversed(frames[-8:]))
    sys.stderr.write(message + (f" [{where}]" if where else "") + "\n")


def is_bare(message: object) -> bool:
    """Return whether a message is empty or consists only of an exception name."""
    if not isinstance(message, str):
        return True
    text = message.strip()
    return not text or bool(BARE_EXCEPTION.fullmatch(text))


def api_message(message: object, status: int, method: str, path: str, extra=()) -> str:
    """Make sure an API error always contains an explanation."""
    if message == "password_change_required":
        return message  # A protocol value that sends the browser to the password page.
    if is_bare(message):
        name = str(message).strip() if isinstance(message, str) else ""
        detail = f" ({name.rstrip('.')})" if name else ""
        return redact(
            f"PacketBeam could not complete {method} {path}: the server returned HTTP {status} "
            f"without explaining the cause{detail}. Reload the page to check the current state. {LOG_HINT}",
            extra)
    return redact(message, extra)

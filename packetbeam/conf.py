"""Parse, validate, mask, and update direwolf.conf text.

Validation is intentionally conservative: unknown directives are warnings,
not errors, because Dire Wolf gains directives over time. Argument checks
cover the settings a newcomer is most likely to mistype.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

# Directives recognized by Dire Wolf 1.8 (from src/config.c), plus a few
# historical spellings that still appear in older files.
KNOWN_DIRECTIVES = {
    "ACHANNELS", "ADEVICE", "AGWPORT", "ARATE", "BEACON", "CBEACON",
    "CDIGIPEAT", "CDIGIPEATER", "CHANNEL", "CM108", "CWOPSERVER", "DCD",
    "DEDUPE", "DIGIPEAT", "DIGIPEATER", "DNSSD", "DNSSDNAME", "DTMF",
    "DWAIT", "EMAXFRAME", "FILTER", "FIX_BITS", "FRACK", "FULLDUP",
    "FX25TX", "GPSD", "GPSNMEA", "IBEACON", "ICHANNEL", "IGFILTER",
    "IGLOGIN", "IGSERVER", "IGTXLIMIT", "IGTXVIA", "IL2PTX", "KISSCOPY",
    "KISSPORT", "LOGDIR", "LOGFILE", "MAXFRAME", "MAXV22", "MODEM",
    "MYCALL", "NCHANNEL", "NULLMODEM", "OBEACON", "PACLEN", "PAIDEVICE",
    "PAODEVICE", "PASSALL", "PBEACON", "PERSIST", "PTT", "REGEN", "RETRY",
    "SATGATE", "SERIALKISS", "SERIALKISSPOLL", "SLOTTIME", "SMARTBEACON",
    "SMARTBEACONING", "SPEECH", "TBEACON", "TTAMBIG", "TTCMD", "TTCORRAL",
    "TTERR", "TTGRID", "TTMACRO", "TTMGRS", "TTMHEAD", "TTOBJ", "TTPOINT",
    "TTSATSQ", "TTSTATUS", "TTUSNG", "TTUTM", "TTVECTOR", "TXDELAY",
    "TXINH", "TXTAIL", "UDP", "V20", "V26A", "V26B", "WAYPOINT",
    "AGWPE", "KISS", "FX25AUTO",
}

BEACON_DIRECTIVES = {"PBEACON", "OBEACON", "TBEACON", "CBEACON", "IBEACON", "BEACON"}
DIGI_DIRECTIVES = {"DIGIPEAT", "DIGIPEATER", "CDIGIPEAT", "CDIGIPEATER", "FILTER"}
IGATE_DIRECTIVES = {"IGSERVER", "IGLOGIN", "IGTXVIA", "IGFILTER", "IGTXLIMIT", "SATGATE"}

CALL_RE = re.compile(r"^[A-Z0-9]{1,6}(?:-(?:[0-9]|1[0-5]))?$", re.I)
PORT_DIRECTIVES = {"KISSPORT", "AGWPORT"}
INT_DIRECTIVES = {
    "ACHANNELS", "CHANNEL", "ARATE", "TXDELAY", "TXTAIL", "SLOTTIME",
    "PERSIST", "DWAIT", "FRACK", "RETRY", "PACLEN", "MAXFRAME", "EMAXFRAME",
}

MAX_CONF_BYTES = 256 * 1024


@dataclass
class Issue:
    """A validation error or warning. Line 0 refers to the whole file."""
    line: int
    level: str  # "error" or "warning"
    message: str

    def as_dict(self) -> dict:
        return {"line": self.line, "level": self.level, "message": self.message}


@dataclass
class ParsedLine:
    """One configuration line, preserving the original text for display."""
    number: int
    raw: str
    directive: str | None
    args: list[str] = field(default_factory=list)
    commented: bool = False


def split_args(rest: str) -> list[str]:
    """Split arguments, keeping quoted strings together and dropping comments."""
    args: list[str] = []
    buf: list[str] = []
    quote = None
    i = 0
    while i < len(rest):
        ch = rest[i]
        if quote:
            if ch == quote:
                quote = None
            else:
                buf.append(ch)
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            break
        elif ch.isspace():
            if buf:
                args.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
        i += 1
    if buf:
        args.append("".join(buf))
    return args


def parse_lines(text: str) -> list[ParsedLine]:
    """Parse configuration text into numbered lines, leaving comments and blank lines inactive."""
    parsed: list[ParsedLine] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            parsed.append(ParsedLine(number, raw, None, commented=stripped.startswith("#")))
            continue
        parts = stripped.split(None, 1)
        directive = parts[0].upper()
        rest = parts[1] if len(parts) > 1 else ""
        parsed.append(ParsedLine(number, raw, directive, split_args(rest)))
    return parsed


def _port_ok(value: str) -> bool:
    """Return True for a TCP port number. Dire Wolf uses 0 to disable a port."""
    if not value.isdigit():
        return False
    port = int(value)
    return 0 <= port <= 65535


def _check_ptt_rig(number: int, args: list[str]) -> list[Issue]:
    """Validate Dire Wolf's Hamlib PTT syntax: PTT RIG <model|AUTO> <device|host:port> [baud].

    Dire Wolf 1.8.1 requires a rig number, not a name. Model 2 (Hamlib NET rigctl)
    takes host:port, such as localhost:4532, to use a running rigctld.
    """
    issues: list[Issue] = []
    if args[0].upper() != "RIG":
        return issues
    usage = "Use PTT RIG <model number> <serial device> [baud], or PTT RIG 2 localhost:4532 to use rigctld."
    if len(args) < 3:
        issues.append(Issue(number, "error", "PTT RIG needs a Hamlib model number and a device. " + usage))
        return issues
    model = args[1]
    if model.upper() != "AUTO" and not model.isdigit():
        issues.append(Issue(
            number, "error",
            f"PTT RIG needs a Hamlib model number, not a name ({model}). "
            "For example, 3073 is the Icom IC-7300 and 2 means rigctld. " + usage,
        ))
    elif model.isdigit() and not 1 <= int(model) <= 9999:
        issues.append(Issue(number, "error", f"PTT RIG model number {model} is outside the range 1 to 9999. " + usage))
    device = args[2]
    if model == "2":
        match = re.fullmatch(r"(\[[0-9A-Fa-f:]+\]|[A-Za-z0-9.-]+):([0-9]{1,5})", device)
        if not match:
            issues.append(Issue(
                number, "error",
                f"PTT RIG 2 connects to rigctld, so the device must be host:port, for example localhost:4532, not {device}.",
            ))
        elif not 1 <= int(match.group(2)) <= 65535:
            issues.append(Issue(number, "error", f"PTT RIG 2 port {match.group(2)} is not a TCP port from 1 to 65535."))
        else:
            host = match.group(1).strip("[]").lower()
            if host not in {"localhost", "127.0.0.1", "::1"}:
                issues.append(Issue(
                    number, "warning",
                    f"PTT RIG 2 points to rigctld on {host}, not this computer. PacketBeam's own rigctld service listens only on 127.0.0.1.",
                ))
    elif not device.startswith("/dev/"):
        issues.append(Issue(
            number, "warning",
            f"PTT RIG device {device} is not a path under /dev/. Use the radio's CAT serial device, for example /dev/serial/by-id/..., or PTT RIG 2 localhost:4532 for rigctld.",
        ))
    if len(args) > 3 and not args[3].isdigit():
        issues.append(Issue(number, "error", f"PTT RIG baud rate {args[3]} is not a number, for example 19200."))
    if len(args) > 4:
        issues.append(Issue(number, "error", f"PTT RIG has an unexpected extra value {args[4]}. " + usage))
    return issues


def validate(text: str) -> list[Issue]:
    """Check configuration text without running Dire Wolf or writing files.

    Errors prevent saving. Warnings are shown to the user but still allow saving.
    """
    issues: list[Issue] = []
    if "\x00" in text:
        issues.append(Issue(0, "error", "The file contains a NUL byte and is not a text configuration."))
        return issues
    if len(text.encode("utf-8", "replace")) > MAX_CONF_BYTES:
        issues.append(Issue(0, "error", "The configuration is larger than 256 KB."))
        return issues

    saw_mycall = False
    for item in parse_lines(text):
        if item.directive is None:
            continue
        d = item.directive
        args = item.args
        if d not in KNOWN_DIRECTIVES:
            issues.append(Issue(
                item.number, "warning",
                f"Unknown directive {d}. Dire Wolf may reject it or ignore it. Check the spelling.",
            ))
            continue
        if d == "MYCALL":
            saw_mycall = True
            if not args:
                issues.append(Issue(item.number, "error", "MYCALL needs a callsign, for example MYCALL N0CALL-7."))
            elif not CALL_RE.match(args[0]):
                issues.append(Issue(
                    item.number, "error",
                    f"MYCALL {args[0]} is not a valid callsign. Use 1 to 6 letters or digits, optionally followed by -0 through -15.",
                ))
            elif args[0].upper().startswith("N0CALL"):
                issues.append(Issue(
                    item.number, "warning",
                    "MYCALL is still the placeholder N0CALL. Set your own callsign before transmitting.",
                ))
        elif d in PORT_DIRECTIVES:
            if not args:
                issues.append(Issue(item.number, "error", f"{d} needs a TCP port number."))
            elif not _port_ok(args[0]):
                issues.append(Issue(item.number, "error", f"{d} port {args[0]} is not a number from 0 to 65535."))
            elif len(args) > 1 and not args[1].isdigit():
                issues.append(Issue(item.number, "error", f"{d} channel {args[1]} is not a number."))
        elif d in INT_DIRECTIVES:
            if args and not re.fullmatch(r"-?\d+", args[0]) and d != "MODEM":
                # CHANNEL and ACHANNELS must be integers. Timing values are integers too.
                if d in {"ACHANNELS", "CHANNEL"}:
                    issues.append(Issue(item.number, "error", f"{d} needs a whole number."))
        elif d == "MODEM":
            if not args:
                issues.append(Issue(item.number, "error", "MODEM needs a speed such as 1200."))
        elif d == "ADEVICE":
            if not args:
                issues.append(Issue(item.number, "error", "ADEVICE needs an audio device, or a receive device and a transmit device."))
        elif d == "PTT":
            if not args:
                issues.append(Issue(item.number, "error", "PTT needs a method, for example PTT /dev/ttyUSB0 RTS."))
            else:
                issues.extend(_check_ptt_rig(item.number, args))
        elif d == "IGLOGIN":
            if len(args) < 2:
                issues.append(Issue(item.number, "error", "IGLOGIN needs a callsign and an APRS-IS passcode."))
            elif not CALL_RE.match(args[0]):
                issues.append(Issue(item.number, "error", f"IGLOGIN callsign {args[0]} is not valid."))
        elif d == "IGSERVER":
            if not args:
                issues.append(Issue(item.number, "error", "IGSERVER needs a host name."))
        elif d == "DIGIPEAT" or d == "DIGIPEATER":
            if len(args) < 4:
                issues.append(Issue(
                    item.number, "warning",
                    f"{d} usually has from-channel, to-channel, alias, and pattern.",
                ))
        elif d in BEACON_DIRECTIVES and d != "BEACON":
            if not args:
                issues.append(Issue(item.number, "warning", f"{d} has no options. A beacon usually includes a delay and interval."))
        elif d == "BEACON":
            issues.append(Issue(
                item.number, "warning",
                "BEACON is the old beacon command. Use PBEACON, OBEACON, TBEACON, or CBEACON.",
            ))
    if not saw_mycall:
        issues.append(Issue(0, "warning", "No MYCALL line was found. Dire Wolf needs your callsign before it can transmit."))
    return issues


def mask_iglogin(text: str) -> str:
    """Replace the APRS-IS passcode on IGLOGIN lines with asterisks."""
    out = []
    for raw in text.splitlines(keepends=True):
        ending = ""
        body = raw
        if body.endswith("\r\n"):
            ending = "\r\n"
            body = body[:-2]
        elif body.endswith("\n"):
            ending = "\n"
            body = body[:-1]
        stripped = body.lstrip()
        candidate = stripped[1:].lstrip() if stripped.startswith("#") else stripped
        if candidate.upper().startswith("IGLOGIN"):
            match = re.match(r"^(\s*#?\s*IGLOGIN\s+\S+\s+)(\S+)(.*)$", body, re.I)
            if match:
                body = match.group(1) + "********" + match.group(3)
        out.append(body + ending)
    return "".join(out)


def unified_diff(old: str, new: str, path: str) -> str:
    """Return a unified diff between the current file and a proposed version."""
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)
    diff = difflib.unified_diff(old_lines, new_lines, fromfile=path, tofile=path + " (proposed)")
    return "".join(diff)


def active_directives(text: str) -> dict[str, list[dict]]:
    """Group uncommented configuration lines by uppercase directive name."""
    found: dict[str, list[dict]] = {}
    for item in parse_lines(text):
        if item.directive is None:
            continue
        found.setdefault(item.directive, []).append({
            "line": item.number,
            "args": item.args,
            "raw": item.raw,
        })
    return found


def is_placeholder_call(call: str) -> bool:
    """True for an empty callsign or the N0CALL placeholder, with or without an SSID."""
    base = (call or "").strip().upper().rstrip("*").split("-", 1)[0].strip()
    return not base or base == "N0CALL"


def transmit_call_problem(text: str) -> str:
    """Return a reason to refuse transmission if direwolf.conf has no usable MYCALL."""
    items = active_directives(text or "").get("MYCALL", [])
    if not items or any(not item["args"] or is_placeholder_call(item["args"][0]) for item in items):
        return "MYCALL in direwolf.conf is empty or still the placeholder N0CALL. Set your own callsign before transmitting."
    return ""


def kiss_port(text: str) -> int:
    """Return the first valid KISSPORT value, or Dire Wolf's default of 8001. Zero means disabled."""
    for item in parse_lines(text):
        if item.directive == "KISSPORT" and item.args and item.args[0].isdigit():
            port = int(item.args[0])
            if port == 0:
                return 0
            return port
    return 8001


def log_targets(text: str) -> list[tuple[str, str]]:
    """Return (kind, path) for LOGDIR or LOGFILE."""
    targets = []
    for item in parse_lines(text):
        if item.directive in {"LOGDIR", "LOGFILE"} and item.args:
            targets.append((item.directive, item.args[0]))
    return targets


def replace_directives(text: str, replacements: dict[str, list[str] | None]) -> str:
    """Replace active lines for given directives.

    replacements maps a directive to the full replacement lines, or None to
    remove those lines. Directives that are absent are appended. Comments and
    unrelated lines are preserved. Only uncommented lines are replaced.
    """
    lines = text.splitlines(keepends=True)
    if text and not text.endswith("\n") and lines:
        # splitlines(keepends=True) keeps the last line without newline.
        pass
    newline = "\n"
    if "\r\n" in text:
        newline = "\r\n"

    pending = {k.upper(): v for k, v in replacements.items()}
    seen: set[str] = set()
    out: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        directive = None
        if stripped and not stripped.startswith("#"):
            directive = stripped.split(None, 1)[0].upper()
        if directive in pending:
            if directive not in seen:
                seen.add(directive)
                new_lines = pending[directive]
                if new_lines:
                    for nl in new_lines:
                        out.append(nl.rstrip("\r\n") + newline)
            # Drop additional old active lines for this directive.
            continue
        out.append(raw if raw.endswith("\n") else raw + newline)

    for directive, new_lines in pending.items():
        if directive in seen or not new_lines:
            continue
        if out and not out[-1].endswith("\n"):
            out[-1] += newline
        if out and out[-1].strip():
            out.append(newline)
        for nl in new_lines:
            out.append(nl.rstrip("\r\n") + newline)
    return "".join(out)


def set_single(text: str, directive: str, line: str | None) -> str:
    """Replace all active lines for one directive, or remove them when line is None."""
    return replace_directives(text, {directive: None if line is None else [line]})


STARTER_MODEMS = {"1200", "9600", "300"}


def starter_config(mycall: str = "", modem: str = "1200", audio: str = "", ptt: str = "") -> str:
    """Return a complete, receive-only starter configuration for a new installation.

    The callsign falls back to the placeholder N0CALL. PTT is written only when
    one was chosen. No beacons, digipeating, or iGate settings are included.
    """
    call = (mycall or "").strip().upper() or "N0CALL"
    speed = (modem or "").strip() or "1200"
    lines = [
        "# Dire Wolf configuration created by the PacketBeam setup wizard.",
        "# Review it before starting Dire Wolf. Saving it does not start Dire Wolf.",
        "",
    ]
    if audio.strip():
        lines.append("# Sound device used for receiving and transmitting.")
        lines.append("ADEVICE " + audio.strip())
    else:
        lines.append("# No sound device was chosen, so Dire Wolf would use the default sound device.")
        lines.append("# On most desktops the default goes through PipeWire or PulseAudio, which the")
        lines.append("# Dire Wolf service cannot use, and Dire Wolf stops with an error.")
        lines.append("# Choose the radio interface on the Audio page, for example:")
        lines.append("# ADEVICE plughw:CARD=Device,DEV=0")
    lines += [
        "ACHANNELS 1",
        "CHANNEL 0",
        "",
        "MYCALL " + call,
        "MODEM " + speed,
        "",
    ]
    if ptt.strip():
        lines.append("PTT " + ptt.strip())
    else:
        lines.append("# No PTT device chosen, so Dire Wolf cannot key the radio.")
        lines.append("# Add a PTT line, for example PTT /dev/ttyUSB0 RTS, before transmitting.")
    lines += [
        "",
        "TXDELAY 30",
        "TXTAIL 10",
        "",
        "# Other programs, such as PacketBeam, connect to Dire Wolf over KISS TCP.",
        "KISSPORT 8001",
        "# The AGW port is disabled.",
        "AGWPORT 0",
        "",
        "# No beacons, no digipeating, and no APRS-IS iGate.",
        "",
    ]
    return "\n".join(lines)

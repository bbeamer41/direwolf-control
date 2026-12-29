"""BBS station settings: LinBPQ node, BBS, and chat on top of Dire Wolf.

Builds proposed configuration text for Dire Wolf and LinBPQ from a few
station details, and checks LinBPQ configuration text. Nothing here starts
a service or transmits.
"""

from __future__ import annotations

import re

from . import engine

CALL_RE = re.compile(r"^[A-Z0-9]{3,6}(?:-(?:[1-9]|1[0-5]))?$")
ALIAS_RE = re.compile(r"^[A-Z0-9]{1,6}$")
FREQ_RE = re.compile(r"^\d{2,4}(?:\.\d{1,4})?$")
LOCATOR_RE = re.compile(r"^[A-R]{2}\d{2}(?:[A-X]{2}(?:\d{2})?)?$")
PORT_RE = re.compile(r"^\d{1,5}$")

DEFAULTS = {
    "node_call": "N0CALL-7",
    "node_alias": "NODE",
    "bbs_call": "N0CALL-11",
    "bbs_alias": "BBS",
    "chat_call": "N0CALL-12",
    "chat_alias": "CHAT",
    "frequency": "145.000",
    "locator": "",
    "audio": "plughw:CARD=Device,DEV=0",
    "ptt": "",
    "kiss_port": "8001",
    "http_port": "8080",
    "telnet_port": "8010",
    "receive_only": True,
    "publish_locator": False,
    "engine": "direwolf",
    "serial_device": "",
    "serial_baud": "9600",
    "radio_model": "tm_d700",
}


class BBSError(ValueError):
    """A station setting that cannot be used, with a message for the user."""


def _clean(value, limit: int = 200) -> str:
    text = "" if value is None else str(value)
    if any(ch in text for ch in "\r\n\x00\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"):
        raise BBSError("Values must be a single line.")
    text = text.strip()
    if len(text) > limit:
        raise BBSError("A value is too long.")
    return text


def validate_station(data: dict) -> dict:
    """Validate wizard input and return normalized station settings."""
    values = dict(DEFAULTS)
    for key in DEFAULTS:
        if key in data and data[key] is not None:
            values[key] = data[key]
    out: dict = {}
    for key, label in (
        ("node_call", "node"), ("bbs_call", "BBS"), ("chat_call", "chat"),
    ):
        call = _clean(values[key]).upper()
        if not CALL_RE.fullmatch(call):
            raise BBSError(f"The {label} callsign is not valid. Example: N0CALL-7.")
        out[key] = call
    if len({out["node_call"], out["bbs_call"], out["chat_call"]}) != 3:
        raise BBSError("The node, BBS, and chat callsigns must be different. Use different SSIDs.")
    for key, label in (
        ("node_alias", "node"), ("bbs_alias", "BBS"), ("chat_alias", "chat"),
    ):
        alias = _clean(values[key]).upper()
        if key == "node_alias" and len(alias) > 6:
            raise BBSError("The node alias must be at most 6 characters. LinBPQ rejects longer node aliases.")
        if alias and not ALIAS_RE.fullmatch(alias):
            raise BBSError(f"The {label} alias must be 1 to 6 letters or digits.")
        out[key] = alias
    aliases = [a for a in (out["node_alias"], out["bbs_alias"], out["chat_alias"]) if a]
    if len(set(aliases)) != len(aliases):
        raise BBSError("The aliases must be different from each other.")
    freq = _clean(values["frequency"])
    if not FREQ_RE.fullmatch(freq):
        raise BBSError("Enter the frequency in MHz, for example 145.000.")
    out["frequency"] = freq
    locator = _clean(values["locator"]).upper()
    if locator and not LOCATOR_RE.fullmatch(locator):
        raise BBSError("The locator must be a Maidenhead grid square, for example AA00AA.")
    out["locator"] = locator
    out["publish_locator"] = bool(values["publish_locator"])
    if out["publish_locator"] and not locator:
        raise BBSError("Enter a locator to show this node on the public BPQ node map.")
    eng_mode = _clean(values.get("engine", "direwolf")).lower() or "direwolf"
    if eng_mode not in engine.MODES:
        raise BBSError("Choose a valid packet engine: direwolf, serial_tnc, or none.")
    out["engine"] = eng_mode
    radio_model = _clean(values.get("radio_model", "tm_d700")).lower() or "tm_d700"
    if radio_model not in engine.RADIO_PRESETS:
        raise BBSError("Choose a supported radio preset or Generic KISS TNC.")
    out["radio_model"] = radio_model

    if eng_mode == "serial_tnc":
        serial_dev = _clean(values.get("serial_device", ""))
        if not serial_dev or not engine.SERIAL_PATH_RE.fullmatch(serial_dev) or ".." in serial_dev:
            raise BBSError("Choose a serial device under /dev/ (for example /dev/ttyUSB0 or /dev/serial/by-id/...).")
        out["serial_device"] = serial_dev
        raw_baud = _clean(values.get("serial_baud", "9600"))
        if not raw_baud.isdigit() or int(raw_baud) not in engine.BAUD_RATES:
            raise BBSError("Choose a serial baud rate from: " + ", ".join(str(b) for b in engine.BAUD_RATES) + ".")
        out["serial_baud"] = str(int(raw_baud))
        out["audio"] = _clean(values.get("audio", ""))
        out["ptt"] = _clean(values.get("ptt", ""))
        ports = {}
        for key, label in (("http_port", "HTTP"), ("telnet_port", "telnet")):
            port = _clean(values[key])
            if not PORT_RE.fullmatch(port) or not 1 <= int(port) <= 65535:
                raise BBSError(f"The {label} port must be a number from 1 to 65535.")
            ports[key] = int(port)
        if ports["http_port"] == ports["telnet_port"]:
            raise BBSError("The HTTP and telnet ports must be different.")
        out["kiss_port"] = _clean(values.get("kiss_port", "8001")) or "8001"
        out.update({k: str(v) for k, v in ports.items()})
    else:
        audio = _clean(values["audio"])
        if not audio or not re.fullmatch(r"[A-Za-z0-9_:.,=/-]+", audio):
            raise BBSError("Choose an audio device, for example plughw:CARD=Device,DEV=0.")
        out["audio"] = audio
        ptt = _clean(values["ptt"])
        if ptt and not re.fullmatch(r"[A-Za-z0-9_:.,=/-]+(?: (?:RTS|DTR))?(?: -(?:RTS|DTR))*", ptt):
            raise BBSError("The PTT setting contains characters that are not allowed.")
        out["ptt"] = ptt
        out["serial_device"] = _clean(values.get("serial_device", ""))
        out["serial_baud"] = _clean(values.get("serial_baud", "9600")) or "9600"
        ports = {}
        for key, label in (("kiss_port", "KISS"), ("http_port", "HTTP"), ("telnet_port", "telnet")):
            port = _clean(values[key])
            if not PORT_RE.fullmatch(port) or not 1 <= int(port) <= 65535:
                raise BBSError(f"The {label} port must be a number from 1 to 65535.")
            ports[key] = int(port)
        if len(set(ports.values())) != 3:
            raise BBSError("The KISS, HTTP, and telnet ports must be different.")
        out.update({k: str(v) for k, v in ports.items()})
    out["receive_only"] = bool(values["receive_only"])
    return out


def direwolf_proposal(station: dict, current: str = "") -> str:
    """Return a complete proposed direwolf.conf for the BBS station."""
    s = station
    lines = [
        "# Dire Wolf configuration for a packet BBS station, proposed by PacketBeam.",
        "# Dire Wolf is the TNC. LinBPQ connects to it over KISS TCP and supplies its own callsigns.",
        "",
        f"ADEVICE {s['audio']}",
        "ACHANNELS 1",
        "CHANNEL 0",
        "",
        "# In KISS mode Dire Wolf passes through the frames LinBPQ builds, so this",
        "# callsign is not put on LinBPQ packets. It is the node callsign so that",
        "# anything Dire Wolf sends itself is identified as the node.",
        f"MYCALL {s['node_call']}",
        f"MODEM 1200   # {s['frequency']} MHz, 1200 baud AFSK",
        "",
    ]
    if s["receive_only"]:
        lines.append("# RECEIVE-ONLY: PTT is commented out, so Dire Wolf cannot key the radio.")
        if s["ptt"]:
            lines.append(f"#PTT {s['ptt']}")
    elif s["ptt"]:
        lines.append(f"PTT {s['ptt']}")
    else:
        lines.append("# No PTT device chosen. Dire Wolf cannot key the radio until one is set.")
    lines += [
        "",
        "TXDELAY 30",
        "TXTAIL 10",
        "",
        "# Dire Wolf listens for KISS clients on all network interfaces.",
        f"KISSPORT {s['kiss_port']}",
        "AGWPORT 0",
        "",
        "# No beacons, no digipeating, no APRS iGate.",
        "",
    ]
    return "\n".join(lines)


def linbpq_port_section(station: dict) -> str:
    """Return the LinBPQ radio PORT block for either Dire Wolf KISS TCP or a serial KISS TNC."""
    s = station
    if s.get("engine") == "serial_tnc":
        preset = engine.preset_info(s.get("radio_model", "generic"))
        port_id = f"{s['frequency']} {preset['name']}"[:30]
        return "\n".join([
            "PORT",
            " PORTNUM=2",
            f" ID={port_id}",
            " TYPE=ASYNC",
            " PROTOCOL=KISS",
            f" COMPORT={s['serial_device']}",
            f" SPEED={s['serial_baud']}",
            " CHANNEL=A",
            " FRACK=7000",
            " RESPTIME=1500",
            " RETRIES=10",
            " MAXFRAME=2",
            " PACLEN=128",
            " TXDELAY=300",
            " TXTAIL=100",
            " SLOTTIME=100",
            " PERSIST=64",
            " DIGIFLAG=0",
            "ENDPORT",
        ]) + "\n"
    return "\n".join([
        "PORT",
        " PORTNUM=2",
        f" ID={s['frequency']} 1200bd Dire Wolf",
        " TYPE=ASYNC",
        " PROTOCOL=KISS",
        " IPADDR=127.0.0.1",
        f" TCPPORT={s['kiss_port']}",
        " FRACK=7000",
        " RESPTIME=1500",
        " RETRIES=10",
        " MAXFRAME=2",
        " PACLEN=128",
        " TXDELAY=300",
        " TXTAIL=100",
        " SLOTTIME=100",
        " PERSIST=64",
        " DIGIFLAG=0",
        "ENDPORT",
    ]) + "\n"


def linbpq_proposal(station: dict, password: str = "") -> str:
    """Return a complete proposed bpq32.cfg. The password is inserted only on the target."""
    s = station
    pw = password or "<sysop password>"
    node_alias = s["node_alias"] or s["node_call"]
    if s.get("publish_locator") and s["locator"]:
        locator_line = "; Report this node to the public BPQ node map.\nLOCATOR=" + s["locator"]
    else:
        locator_line = "; LOCATOR=NONE keeps this node off the public BPQ node map.\nLOCATOR=NONE"
    parts = [
        "; LinBPQ configuration for a packet BBS station, proposed by PacketBeam.",
        "",
        "SIMPLE",
        "",
        f"NODECALL={s['node_call']}",
    ]
    if s["node_alias"]:
        parts.append(f"NODEALIAS={s['node_alias']}")
    parts += [
        "",
        "; No traffic originated by LinBPQ on its own.",
        "IDINTERVAL=0",
        "BTINTERVAL=0",
        "NODESINTERVAL=0",
        "",
        locator_line,
        "",
        "FULL_CTEXT=1",
        "ENABLE_LINKED=A",
        "",
        "CTEXT:",
        f"Welcome to the {node_alias} node.",
        "***",
        "",
        f"PASSWORD={pw}",
        "",
        "PORT",
        " PORTNUM=1",
        " ID=Telnet and Web",
        " DRIVER=TELNET",
        " CONFIG",
        "  LOGGING=1",
        f"  HTTPPORT={s['http_port']}",
        f"  TCPPORT={s['telnet_port']}",
        "  MAXSESSIONS=10",
        "  CloseOnDisconnect=1",
        f"  USER=sysop,{pw},{s['node_call'].split('-')[0]},,SYSOP",
        "ENDPORT",
        "",
        linbpq_port_section(s).rstrip("\n"),
        "",
        f"APPLICATION 1,BBS,,{s['bbs_call']}" + (f",{s['bbs_alias']}" if s["bbs_alias"] else "") + ",200",
        f"APPLICATION 2,CHAT,,{s['chat_call']}" + (f",{s['chat_alias']}" if s["chat_alias"] else "") + ",255",
        "",
        "LINMAIL",
        "LINCHAT",
        "",
    ]
    return "\n".join(parts)


# ------------------------------------------------------------------ bpq32.cfg checks

SECRET_LINE = re.compile(r"(?im)^(\s*(?:PASSWORD\s*=\s*|USER\s*=\s*[^,\r\n]*,))([^,\r\n]*)")


def mask_secrets(text: str) -> str:
    """Hide the node sysop password and telnet user passwords."""
    return SECRET_LINE.sub(lambda m: m.group(1) + "********", text)


def _secret_entries(text: str) -> list[tuple[str, str, str]]:
    """Return (kind, identity, value) for each password line, in file order."""
    entries = []
    for match in SECRET_LINE.finditer(text):
        prefix = match.group(1)
        if prefix.lstrip().upper().startswith("USER"):
            identity = prefix.split("=", 1)[1].rsplit(",", 1)[0].strip().casefold()
            entries.append(("user", identity, match.group(2)))
        else:
            entries.append(("password", "", match.group(2)))
    return entries


def restore_secrets(proposed: str, current: str) -> tuple[str, str | None]:
    """Put back saved passwords where the proposal still shows the mask.

    A masked USER line is matched to the saved user of the same name. Masked
    PASSWORD lines are matched in order, and only when the number of PASSWORD
    lines is unchanged. If a mask cannot be matched safely, the text is returned
    with an error so the caller can refuse to save it.
    """
    saved = _secret_entries(current)
    saved_passwords = [value for kind, _, value in saved if kind == "password"]
    saved_users: dict[str, list[str]] = {}
    for kind, identity, value in saved:
        if kind == "user":
            saved_users.setdefault(identity, []).append(value)
    proposed_passwords = sum(1 for kind, _, _ in _secret_entries(proposed) if kind == "password")
    password_index = 0
    problem = None

    def repl(match: re.Match) -> str:
        nonlocal password_index, problem
        prefix = match.group(1)
        masked = match.group(2) == "********"
        if prefix.lstrip().upper().startswith("USER"):
            identity = prefix.split("=", 1)[1].rsplit(",", 1)[0].strip().casefold()
            if not masked:
                return match.group(0)
            values = saved_users.get(identity) or []
            if len(values) != 1:
                problem = "A hidden user password could not be matched to the saved configuration. Type that password again, then save."
                return match.group(0)
            return prefix + values[0]
        if not masked:
            password_index += 1
            return match.group(0)
        if proposed_passwords != len(saved_passwords) or password_index >= len(saved_passwords):
            problem = "A hidden node password could not be matched because the PASSWORD lines changed. Type the password again, then save."
            password_index += 1
            return match.group(0)
        value = saved_passwords[password_index]
        password_index += 1
        return prefix + value

    return SECRET_LINE.sub(repl, proposed), problem


def _active_lines(text: str) -> list[tuple[int, str]]:
    out = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith(";") or line.startswith("#"):
            continue
        out.append((number, line))
    return out


def validate_bpq(text: str) -> list[dict]:
    """Return issues in LinBPQ configuration text. Level is error or warning."""
    issues: list[dict] = []

    def add(level: str, line: int, message: str) -> None:
        issues.append({"level": level, "line": line, "message": message})

    if "\x00" in text:
        add("error", 0, "The file contains a NUL byte.")
    if any((ord(ch) < 32 and ch not in "\t\n\r") or ord(ch) == 127 for ch in text):
        add("error", 0, "The file contains a control character that is not allowed.")
    active = _active_lines(text)
    node = [n for n, l in active if l.upper().startswith("NODECALL")]
    if not node:
        add("error", 0, "NODECALL is missing.")
    else:
        value = active[[n for n, _ in active].index(node[0])][1].split("=", 1)
        call = value[1].strip().upper() if len(value) == 2 else ""
        if not CALL_RE.fullmatch(call):
            add("error", node[0], "NODECALL is not a valid callsign.")
    for number, line in active:
        body = line.split(";", 1)[0].strip()
        m = re.match(r"(?i)^(NODEALIAS|LOCATOR|ID)\s*=\s*(.*)$", body)
        if m:
            key, value = m.group(1).upper(), m.group(2).strip()
            if key == "NODEALIAS":
                if len(value) > 6:
                    add("error", number, f"NODEALIAS is {len(value)} characters. LinBPQ allows at most 6 characters for the node alias.")
                elif not value or not re.fullmatch(r"[A-Za-z0-9]+", value):
                    add("error", number, "NODEALIAS must be 1 to 6 letters or digits.")
            elif key == "LOCATOR":
                if value.upper() != "NONE" and not LOCATOR_RE.fullmatch(value.upper()):
                    add("error", number, "LOCATOR must be a Maidenhead grid square, for example AA00AA, or NONE.")
            elif key == "ID" and len(value) > 30:
                add("warning", number, "Port ID is longer than 30 characters. LinBPQ will truncate it.")
    ports = sum(1 for _, l in active if l.upper() == "PORT")
    ends = sum(1 for _, l in active if l.upper() == "ENDPORT")
    if ports != ends:
        add("error", 0, f"There are {ports} PORT lines but {ends} ENDPORT lines.")
    if not any("PROTOCOL=KISS" in l.upper().replace(" ", "") for _, l in active):
        add("warning", 0, "No KISS port was found, so LinBPQ may not be connected to Dire Wolf or a serial TNC.")
    for number, line in active:
        upper = line.upper().replace(" ", "")
        for key in ("HTTPPORT=", "TCPPORT=", "FBBPORT="):
            if upper.startswith(key):
                value = upper.split("=", 1)[1]
                if not value.isdigit() or not 1 <= int(value) <= 65535:
                    add("error", number, f"{key[:-1]} must be a port number from 1 to 65535.")
    for number, line in active:
        body = _strip_comment(line)
        if "=" in body:
            k, v = [x.strip() for x in body.split("=", 1)]
            uk = k.upper()
            if uk in INT_RANGES:
                lo, hi, msg = INT_RANGES[uk]
                if not v.isdigit() or not lo <= int(v) <= hi:
                    add("error", number, msg)
            elif uk == "COMPORT":
                if not v or not engine.SERIAL_PATH_RE.fullmatch(v) or ".." in v:
                    add("error", number, "COMPORT must be a serial device path under /dev/, for example /dev/ttyUSB0.")
            elif uk == "SPEED":
                if not v.isdigit() or int(v) not in engine.BAUD_RATES:
                    add("error", number, "SPEED must be a standard serial baud rate: " + ", ".join(str(b) for b in engine.BAUD_RATES) + ".")
        elif body.upper().startswith("APPLICATION "):
            parts = [x.strip() for x in body[len("APPLICATION "):].split(",")]
            if not parts or not parts[0].isdigit() or not 1 <= int(parts[0]) <= 32:
                add("error", number, "APPLICATION number must be from 1 to 32.")
            elif len(parts) < 2 or not parts[1]:
                add("error", number, "APPLICATION is missing a command name, for example BBS.")
    parsed = parse_bpq(text)
    for pt in parsed.get("ports", []):
        if pt.get("is_kiss"):
            has_serial = bool(pt.get("comport"))
            has_tcp = bool(pt.get("ipaddr") or pt.get("tcpport"))
            if has_serial and has_tcp:
                add("warning", pt.get("line", 0), "KISS port sets both COMPORT (serial) and IPADDR/TCPPORT (TCP). Use one transport per port.")
            elif has_serial and not pt.get("speed"):
                add("error", pt.get("line", 0), "Serial KISS port sets COMPORT without SPEED. Add SPEED=9600 (or your TNC's baud rate).")
            elif not has_serial and not has_tcp:
                add("warning", pt.get("line", 0), "KISS port has neither COMPORT (serial) nor IPADDR/TCPPORT (TCP).")
    if parsed["kiss_present"]:
        txtail = parsed["kiss"].get("txtail", "")
        if not txtail:
            add("warning", 0, "KISS port has no TXTAIL set; LinBPQ defaults to 30 ms, which can clip the end of packets. 50 to 100 ms (for example TXTAIL=100) is safer.")
        elif txtail.isdigit() and int(txtail) < 50:
            add("warning", 0, f"KISS TXTAIL is {txtail} ms, which may be too short for some radios. 50 to 100 ms is typical.")
    if not any(l.upper().startswith("PASSWORD") for _, l in active):
        add("warning", 0, "No node sysop PASSWORD is set.")
    return issues


def bpq_kiss_target(text: str) -> tuple[str, int] | None:
    """Return (address, port) of the first KISS TCP port in bpq32.cfg, if any."""
    in_port = False
    kiss = False
    addr = "127.0.0.1"
    port = 0
    for _, line in _active_lines(text):
        upper = line.upper().replace(" ", "")
        if upper == "PORT":
            in_port, kiss, addr, port = True, False, "127.0.0.1", 0
            continue
        if upper == "ENDPORT":
            if in_port and kiss and port:
                return addr, port
            in_port = False
            continue
        if not in_port or "=" not in upper:
            continue
        key, value = upper.split("=", 1)
        if key == "PROTOCOL" and value == "KISS":
            kiss = True
        elif key == "IPADDR":
            addr = value
        elif key == "TCPPORT" and value.isdigit():
            port = int(value)
    return None


def bpq_listen_ports(text: str) -> list[int]:
    """Return TCP ports LinBPQ listens on for telnet, web, and FBB."""
    ports = []
    for _, line in _active_lines(text):
        upper = line.upper().replace(" ", "")
        for key in ("HTTPPORT=", "FBBPORT="):
            if upper.startswith(key) and upper.split("=", 1)[1].isdigit():
                ports.append(int(upper.split("=", 1)[1]))
        if upper.startswith("TCPPORT=") and upper.split("=", 1)[1].isdigit():
            ports.append(int(upper.split("=", 1)[1]))
    return ports


# ------------------------------------------------------------------ guided bpq32.cfg editor

INT_RANGES = {
    "IDINTERVAL": (0, 1440, "IDINTERVAL must be a whole number of minutes (0 to 1440)."),
    "BTINTERVAL": (0, 1440, "BTINTERVAL must be a whole number of minutes (0 to 1440)."),
    "NODESINTERVAL": (0, 1440, "NODESINTERVAL must be a whole number of minutes (0 to 1440)."),
    "TXDELAY": (0, 2550, "TXDELAY must be 0 to 2550 milliseconds."),
    "TXTAIL": (0, 2550, "TXTAIL must be 0 to 2550 milliseconds (50 to 100 ms is typical)."),
    "PERSIST": (0, 255, "PERSIST must be a number from 0 to 255."),
    "SLOTTIME": (0, 2550, "SLOTTIME must be 0 to 2550 milliseconds."),
    "FRACK": (1000, 60000, "FRACK must be 1000 to 60000 milliseconds."),
    "RESPTIME": (0, 30000, "RESPTIME must be 0 to 30000 milliseconds."),
    "RETRIES": (1, 30, "RETRIES must be 1 to 30."),
    "MAXFRAME": (1, 7, "MAXFRAME must be 1 to 7."),
    "PACLEN": (32, 256, "PACLEN must be 32 to 256 bytes."),
    "DIGIFLAG": (0, 255, "DIGIFLAG must be 0 (off) to 255."),
}

KISS_GUIDED_KEYS = ("IPADDR", "TCPPORT", "TXDELAY", "TXTAIL", "PERSIST", "SLOTTIME", "FRACK", "RESPTIME", "RETRIES", "MAXFRAME", "PACLEN", "DIGIFLAG")


def _strip_comment(line: str) -> str:
    return line.split(";", 1)[0].strip()


def parse_bpq(text: str) -> dict:
    """Parse structured fields, ports, applications, and AXIP links from bpq32.cfg.

    Read-only; passwords and USER lines are intentionally omitted.
    """
    top: dict[str, str] = {
        "nodecall": "",
        "nodealias": "",
        "locator": "",
        "idinterval": "",
        "btinterval": "",
        "nodesinterval": "",
    }
    ports: list[dict] = []
    applications: list[dict] = []
    axip_maps: list[dict] = []
    in_port = False
    in_config = False
    cur_port: dict | None = None
    in_multiline = False

    for number, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if in_multiline:
            if stripped == "***":
                in_multiline = False
            continue
        if not stripped or stripped.startswith(";") or stripped.startswith("#"):
            continue
        body = _strip_comment(stripped)
        if not body:
            continue
        upper = body.upper()
        if upper in {"CTEXT:", "INFOMSG:", "BTEXT:", "IDMSG:", "ROUTES:"}:
            in_multiline = True
            continue
        if upper == "PORT":
            in_port = True
            in_config = False
            cur_port = {
                "line": number,
                "portnum": "",
                "id": "",
                "driver": "",
                "type": "",
                "protocol": "",
                "ipaddr": "",
                "tcpport": "",
                "comport": "",
                "speed": "",
                "channel": "",
                "httpport": "",
                "fbbport": "",
                "txdelay": "",
                "txtail": "",
                "persist": "",
                "slottime": "",
                "frack": "",
                "resptime": "",
                "retries": "",
                "maxframe": "",
                "paclen": "",
                "digiflag": "",
                "is_kiss": False,
                "is_telnet": False,
                "is_axip": False,
                "maps": [],
            }
            continue
        if upper == "ENDPORT":
            if in_port and cur_port is not None:
                ports.append(cur_port)
            in_port = False
            in_config = False
            cur_port = None
            continue
        if in_port and cur_port is not None:
            if upper == "CONFIG":
                in_config = True
                continue
            if in_config and cur_port["is_axip"] and upper.startswith("MAP "):
                parts = body.split()
                entry = {
                    "call": parts[1] if len(parts) > 1 else "",
                    "host": parts[2] if len(parts) > 2 else "",
                    "raw": body,
                }
                cur_port["maps"].append(entry)
                axip_maps.append(entry)
                continue
            if "=" in body:
                key, val = [x.strip() for x in body.split("=", 1)]
                ukey = key.upper()
                if ukey in {"PASSWORD", "USER"}:
                    continue
                if ukey == "PORTNUM":
                    cur_port["portnum"] = val
                elif ukey == "ID":
                    cur_port["id"] = val
                elif ukey == "DRIVER":
                    cur_port["driver"] = val
                    if val.upper() == "TELNET":
                        cur_port["is_telnet"] = True
                    elif "AXIP" in val.upper():
                        cur_port["is_axip"] = True
                elif ukey == "DLLNAME" and "AXIP" in val.upper():
                    cur_port["is_axip"] = True
                elif ukey == "TYPE":
                    cur_port["type"] = val
                elif ukey == "PROTOCOL":
                    cur_port["protocol"] = val
                    if val.upper() == "KISS":
                        cur_port["is_kiss"] = True
                elif ukey.lower() in cur_port:
                    cur_port[ukey.lower()] = val
            continue

        if upper.startswith("APPLICATION "):
            rest = body[len("APPLICATION "):].strip()
            parts = [x.strip() for x in rest.split(",")]
            applications.append({
                "line": number,
                "number": parts[0] if len(parts) > 0 else "",
                "cmd": parts[1] if len(parts) > 1 else "",
                "ccmd": parts[2] if len(parts) > 2 else "",
                "call": parts[3] if len(parts) > 3 else "",
                "alias": parts[4] if len(parts) > 4 else "",
                "quality": parts[5] if len(parts) > 5 else "",
                "raw": body,
            })
            continue
        if "=" in body:
            key, val = [x.strip() for x in body.split("=", 1)]
            ukey = key.upper()
            if ukey in {"PASSWORD", "USER"}:
                continue
            if ukey.lower() in top:
                top[ukey.lower()] = val

    kiss_port = next((pt for pt in ports if pt["is_kiss"]), None)
    telnet_port = next((pt for pt in ports if pt["is_telnet"]), None)
    return {
        **top,
        "ports": ports,
        "kiss": {k.lower(): (kiss_port[k.lower()] if kiss_port else "") for k in KISS_GUIDED_KEYS},
        "kiss_present": kiss_port is not None,
        "http_port": (telnet_port["httpport"] if telnet_port else ""),
        "telnet_port": (telnet_port["tcpport"] if telnet_port else ""),
        "applications": applications,
        "axip_present": any(pt["is_axip"] for pt in ports),
        "axip_maps": axip_maps,
    }


def _check_int(name: str, raw: str) -> str:
    val = _clean(raw, 20)
    if val == "":
        return ""
    if not val.isdigit():
        raise BBSError(INT_RANGES[name][2])
    lo, hi, msg = INT_RANGES[name]
    num = int(val)
    if not lo <= num <= hi:
        raise BBSError(msg)
    return str(num)


def apply_bpq_fields(text: str, fields: dict) -> str:
    """Apply validated guided-editor fields to bpq32.cfg, preserving comments and secrets.

    Raises BBSError if any guided value is invalid or contains a line break.
    """
    if not isinstance(fields, dict):
        raise BBSError("No fields were provided.")

    top_updates: dict[str, str] = {}
    if "nodecall" in fields:
        call = _clean(fields["nodecall"], 20).upper()
        if not CALL_RE.fullmatch(call):
            raise BBSError("NODECALL is not a valid callsign. Example: N0CALL-7.")
        top_updates["NODECALL"] = call
    if "nodealias" in fields:
        alias = _clean(fields["nodealias"], 20).upper()
        if len(alias) > 6:
            raise BBSError("NODEALIAS must be at most 6 characters. LinBPQ rejects longer node aliases.")
        if not alias or not ALIAS_RE.fullmatch(alias):
            raise BBSError("NODEALIAS must be 1 to 6 letters or digits.")
        top_updates["NODEALIAS"] = alias
    if "locator" in fields:
        loc = _clean(fields["locator"], 20).upper()
        if loc and loc != "NONE" and not LOCATOR_RE.fullmatch(loc):
            raise BBSError("LOCATOR must be a Maidenhead grid square, for example AA00AA, or NONE.")
        top_updates["LOCATOR"] = loc or "NONE"
    for key in ("IDINTERVAL", "BTINTERVAL", "NODESINTERVAL"):
        if key.lower() in fields:
            v = _check_int(key, fields[key.lower()])
            if v != "":
                top_updates[key] = v

    kiss_updates: dict[str, str] = {}
    kiss_in = fields.get("kiss")
    if isinstance(kiss_in, dict):
        if "ipaddr" in kiss_in:
            ip = _clean(kiss_in["ipaddr"], 64)
            if ip and not re.fullmatch(r"[A-Za-z0-9.:-]+", ip):
                raise BBSError("KISS IPADDR contains characters that are not allowed.")
            if ip:
                kiss_updates["IPADDR"] = ip
        if "tcpport" in kiss_in:
            tp = _clean(kiss_in["tcpport"], 10)
            if tp:
                if not tp.isdigit() or not 1 <= int(tp) <= 65535:
                    raise BBSError("KISS TCPPORT must be a port number from 1 to 65535.")
                kiss_updates["TCPPORT"] = tp
        for key in ("TXDELAY", "TXTAIL", "PERSIST", "SLOTTIME", "FRACK", "RESPTIME", "RETRIES", "MAXFRAME", "PACLEN", "DIGIFLAG"):
            if key.lower() in kiss_in:
                v = _check_int(key, kiss_in[key.lower()])
                if v != "":
                    kiss_updates[key] = v

    app_lines: list[str] | None = None
    if "applications" in fields:
        raw_apps = fields["applications"]
        if not isinstance(raw_apps, list):
            raise BBSError("Applications must be a list.")
        app_lines = []
        seen_nums: set[int] = set()
        for entry in raw_apps:
            if isinstance(entry, str):
                line = _clean(entry, 200)
                if not line:
                    continue
                if not line.upper().startswith("APPLICATION "):
                    raise BBSError("Each application line must start with APPLICATION.")
                app_lines.append(line)
            elif isinstance(entry, dict):
                num = _clean(entry.get("number", ""), 5)
                cmd = _clean(entry.get("cmd", ""), 20)
                ccmd = _clean(entry.get("ccmd", ""), 60)
                call = _clean(entry.get("call", ""), 20).upper()
                alias = _clean(entry.get("alias", ""), 20).upper()
                qual = _clean(entry.get("quality", ""), 5)
                if not num and not cmd and not call:
                    continue
                if not num.isdigit() or not 1 <= int(num) <= 32:
                    raise BBSError("Application number must be from 1 to 32.")
                if int(num) in seen_nums:
                    raise BBSError(f"Duplicate application number {num}.")
                seen_nums.add(int(num))
                if not cmd or not re.fullmatch(r"[A-Za-z0-9_-]{1,12}", cmd):
                    raise BBSError("Application command must be 1 to 12 letters or digits, for example BBS.")
                if call and not CALL_RE.fullmatch(call):
                    raise BBSError(f"Application callsign {call} is not valid.")
                if alias and not re.fullmatch(r"[A-Za-z0-9]{1,8}", alias):
                    raise BBSError(f"Application alias {alias} must be 1 to 8 letters or digits.")
                if qual and (not qual.isdigit() or not 0 <= int(qual) <= 255):
                    raise BBSError("Application quality must be 0 to 255.")
                app_lines.append(f"APPLICATION {num},{cmd},{ccmd},{call},{alias},{qual}".rstrip(","))
            else:
                raise BBSError("Invalid application entry.")

    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()

    kiss_range: tuple[int, int] | None = None
    in_port = False
    port_start = -1
    port_is_kiss = False
    for idx, raw in enumerate(lines):
        body = _strip_comment(raw.strip())
        u = body.upper()
        if u == "PORT":
            in_port = True
            port_start = idx
            port_is_kiss = False
        elif u == "ENDPORT" and in_port:
            if port_is_kiss and kiss_range is None:
                kiss_range = (port_start, idx)
            in_port = False
        elif in_port and u.replace(" ", "") == "PROTOCOL=KISS":
            port_is_kiss = True

    out: list[str] = []
    seen_top: set[str] = set()
    seen_kiss: set[str] = set()
    apps_inserted = False
    in_multiline = False
    in_port = False

    for idx, raw in enumerate(lines):
        stripped = raw.strip()
        if in_multiline:
            out.append(raw)
            if stripped == "***":
                in_multiline = False
            continue
        body = _strip_comment(stripped)
        upper = body.upper()
        if upper in {"CTEXT:", "INFOMSG:", "BTEXT:", "IDMSG:", "ROUTES:"}:
            in_multiline = True
            out.append(raw)
            continue
        if upper == "PORT":
            in_port = True
            out.append(raw)
            continue
        if upper == "ENDPORT":
            if kiss_range and idx == kiss_range[1] and kiss_updates:
                for k, v in kiss_updates.items():
                    if k not in seen_kiss:
                        out.append(f" {k}={v}")
                        seen_kiss.add(k)
            in_port = False
            out.append(raw)
            continue

        if kiss_range and kiss_range[0] < idx < kiss_range[1] and "=" in body and not stripped.startswith(";"):
            key = body.split("=", 1)[0].strip().upper()
            if key in kiss_updates:
                indent = raw[: len(raw) - len(raw.lstrip(" \t"))] or " "
                out.append(f"{indent}{key}={kiss_updates[key]}")
                seen_kiss.add(key)
                continue

        if not in_port and body and not stripped.startswith(";"):
            if upper.startswith("APPLICATION ") and app_lines is not None:
                if not apps_inserted:
                    out.extend(app_lines)
                    apps_inserted = True
                continue
            if "=" in body:
                key = body.split("=", 1)[0].strip().upper()
                if key in top_updates:
                    if key not in seen_top:
                        out.append(f"{key}={top_updates[key]}")
                        seen_top.add(key)
                    continue

        out.append(raw)

    missing_top = [f"{k}={v}" for k, v in top_updates.items() if k not in seen_top]
    if missing_top:
        insert_at = next((i for i, l in enumerate(out) if _strip_comment(l.strip()).upper() == "PORT"), len(out))
        out[insert_at:insert_at] = missing_top + [""]

    if app_lines is not None and not apps_inserted and app_lines:
        if out and out[-1].strip():
            out.append("")
        out.extend(app_lines)

    return newline.join(out) + newline


# ------------------------------------------------------------------ activity & heard parsers

DW_FRAME_RE = re.compile(
    r"^(?P<ts>\S+).*?direwolf\[\d+\]:\s+\[\d+\.\d+\]\s+"
    r"(?P<src>[A-Z0-9]{2,6}(?:-\d{1,2})?)>(?P<dst>[A-Z0-9]{2,6}(?:-\d{1,2})?)"
    r"(?:,(?P<via>[^:]+))?:(?P<rest>.*)$"
)
DW_LEVEL_RE = re.compile(
    r"direwolf\[\d+\]:\s+(?:Digipeater\s+)?(?P<call>[A-Z0-9]{2,6}(?:-\d{1,2})?)\s+audio level\s*=\s*(?P<level>\d+)"
)
DW_SESSION_RE = re.compile(r"^\((?P<kind>SABME|SABM|UA|DISC|DM)\b")


def parse_direwolf_activity(log_lines: list[str], max_heard: int = 30, max_connects: int = 25) -> dict:
    """Extract stations heard and recent AX.25 connect/disconnect frames from Dire Wolf journal lines."""
    heard: dict[str, dict] = {}
    connects: list[dict] = []
    last_levels: dict[str, int] = {}

    for line in log_lines:
        lm = DW_LEVEL_RE.search(line)
        if lm:
            last_levels[lm.group("call").upper()] = int(lm.group("level"))
            continue
        fm = DW_FRAME_RE.match(line)
        if not fm:
            continue
        ts = fm.group("ts")
        src = fm.group("src").upper()
        dst = fm.group("dst").upper()
        via = (fm.group("via") or "").strip()
        rest = fm.group("rest").strip()
        entry = heard.get(src)
        if entry is None:
            entry = {
                "call": src,
                "packets": 0,
                "last_seen": ts,
                "last_dst": dst,
                "via": via,
                "audio_level": last_levels.get(src),
            }
            heard[src] = entry
        entry["packets"] += 1
        entry["last_seen"] = ts
        entry["last_dst"] = dst
        if via:
            entry["via"] = via
        if src in last_levels:
            entry["audio_level"] = last_levels[src]

        sm = DW_SESSION_RE.match(rest)
        if sm:
            connects.append({
                "time": ts,
                "source": src,
                "destination": dst,
                "kind": sm.group("kind"),
                "via": via,
            })

    heard_list = sorted(heard.values(), key=lambda x: x["last_seen"], reverse=True)[:max_heard]
    return {
        "heard": heard_list,
        "connects": list(reversed(connects[-max_connects:])),
    }


def parse_mheard(text: str) -> list[dict]:
    """Parse LinBPQ MHSave.txt into a list of heard stations."""
    rows: list[dict] = []
    port = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("Port:"):
            port = line.split(":", 1)[1].strip()
            continue
        parts = line.split()
        if len(parts) >= 3:
            call = parts[2]
            when = " ".join(parts[3:6]) if len(parts) >= 6 else ""
            rows.append({
                "port": port,
                "call": call,
                "packets": int(parts[1]) if parts[1].isdigit() else 0,
                "last_seen": when,
            })
    return rows


def connect_instructions(parsed: dict, frequency: str = "") -> dict:
    """Build plain-language instructions for connecting to this packet BBS."""
    node_call = parsed.get("nodecall") or "N0CALL-7"
    node_alias = parsed.get("nodealias") or ""
    apps = parsed.get("applications") or []
    bbs_app = next((a for a in apps if a.get("cmd", "").upper() == "BBS"), None)
    chat_app = next((a for a in apps if a.get("cmd", "").upper() == "CHAT"), None)
    freq_note = f" on {frequency} MHz (1200 baud packet)" if frequency else " on your station's packet frequency (1200 baud)"
    steps = [
        f"Tune your packet radio{freq_note}.",
        f"Connect to the node: C {node_call}" + (f" (or C {node_alias})" if node_alias else ""),
    ]
    if bbs_app:
        direct = f", or connect directly to {bbs_app['call']}" if bbs_app.get("call") else ""
        steps.append(f"Once connected to the node, type {bbs_app['cmd']} to enter the BBS{direct}.")
    if chat_app:
        direct = f" (or connect directly to {chat_app['call']})" if chat_app.get("call") else ""
        steps.append(f"Type {chat_app['cmd']} to join chat{direct}.")
    steps.append("Type ? for node help, or B to disconnect cleanly.")
    return {
        "node_call": node_call,
        "node_alias": node_alias,
        "bbs_call": (bbs_app.get("call") if bbs_app else ""),
        "chat_call": (chat_app.get("call") if chat_app else ""),
        "steps": steps,
    }

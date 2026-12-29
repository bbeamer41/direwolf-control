"""BBS station settings: LinBPQ node, BBS, and chat on top of Dire Wolf.

Builds proposed configuration text for Dire Wolf and LinBPQ from a few
station details, and checks LinBPQ configuration text. Nothing here starts
a service or transmits.
"""

from __future__ import annotations

import re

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
    "frequency": "144.990",
    "locator": "",
    "audio": "plughw:CARD=Device,DEV=0",
    "ptt": "",
    "kiss_port": "8001",
    "http_port": "8080",
    "telnet_port": "8010",
    "receive_only": True,
    "publish_locator": False,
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
        raise BBSError("Enter the frequency in MHz, for example 144.990.")
    out["frequency"] = freq
    locator = _clean(values["locator"]).upper()
    if locator and not LOCATOR_RE.fullmatch(locator):
        raise BBSError("The locator must be a Maidenhead grid square, for example AA00AA.")
    out["locator"] = locator
    out["publish_locator"] = bool(values["publish_locator"])
    if out["publish_locator"] and not locator:
        raise BBSError("Enter a locator to show this node on the public BPQ node map.")
    audio = _clean(values["audio"])
    if not audio or not re.fullmatch(r"[A-Za-z0-9_:.,=/-]+", audio):
        raise BBSError("Choose an audio device, for example plughw:CARD=Device,DEV=0.")
    out["audio"] = audio
    ptt = _clean(values["ptt"])
    if ptt and not re.fullmatch(r"[A-Za-z0-9_:.,=/-]+(?: (?:RTS|DTR))?(?: -(?:RTS|DTR))*", ptt):
        raise BBSError("The PTT setting contains characters that are not allowed.")
    out["ptt"] = ptt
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
        "# Dire Wolf configuration for a packet BBS station, proposed by Direwolf Control.",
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
    """Return the LinBPQ radio PORT block that connects to Dire Wolf over KISS TCP."""
    s = station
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
        "; LinBPQ configuration for a packet BBS station, proposed by Direwolf Control.",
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


def restore_secrets(proposed: str, current: str) -> str:
    """Put back saved passwords where the proposal still shows the mask."""
    current_values = [m.group(2) for m in SECRET_LINE.finditer(current)]
    index = 0

    def repl(match: re.Match) -> str:
        nonlocal index
        value = current_values[index] if index < len(current_values) else ""
        index += 1
        if match.group(2) == "********":
            return match.group(1) + value
        return match.group(0)

    return SECRET_LINE.sub(repl, proposed)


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
        add("warning", 0, "No KISS port was found, so LinBPQ may not be connected to Dire Wolf.")
    for number, line in active:
        upper = line.upper().replace(" ", "")
        for key in ("HTTPPORT=", "TCPPORT=", "FBBPORT="):
            if upper.startswith(key):
                value = upper.split("=", 1)[1]
                if not value.isdigit() or not 1 <= int(value) <= 65535:
                    add("error", number, f"{key[:-1]} must be a port number from 1 to 65535.")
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

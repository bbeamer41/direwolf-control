"""Build AX.25 UI frames and KISS encapsulation for APRS.

These functions only encode data. Sending the resulting bytes to Dire Wolf
is handled by the server after the user authorizes a transmission.
"""

from __future__ import annotations

import re

FEND = 0xC0
FESC = 0xDB
TFEND = 0xDC
TFESC = 0xDD

CALL_RE = re.compile(r"^[A-Z0-9]{1,6}(?:-(?:[0-9]|1[0-5]))?$", re.I)


class PacketError(ValueError):
    """Raised when a callsign, path, or packet body cannot be encoded."""
    pass


def parse_call(value: str) -> tuple[str, int]:
    """Split a callsign such as N0CALL-10 into an uppercase callsign and an SSID from 0 to 15."""
    value = value.strip().upper()
    if value.endswith("*"):
        value = value[:-1]
    if not CALL_RE.match(value):
        raise PacketError(f"{value or '(empty)'} is not a valid callsign.")
    if "-" in value:
        call, ssid = value.split("-", 1)
        return call, int(ssid)
    return value, 0


def encode_address(call: str, ssid: int, last: bool, repeated: bool = False) -> bytes:
    """Encode one seven-byte AX.25 address.

    Each address character is shifted left by one bit. The lowest bit of the
    SSID byte marks the final address in the header.
    """
    call = call.upper()
    if not re.fullmatch(r"[A-Z0-9]{1,6}", call):
        raise PacketError(f"{call} is not a valid callsign.")
    padded = call.ljust(6)
    out = bytearray((ord(ch) << 1) & 0xFE for ch in padded)
    ssid_byte = 0x60 | ((ssid & 0x0F) << 1)
    if repeated:
        ssid_byte |= 0x80
    if last:
        ssid_byte |= 0x01
    out.append(ssid_byte)
    return bytes(out)


def ui_frame(source: str, dest: str, path: list[str], info: str) -> bytes:
    """Build an AX.25 unnumbered information frame.

    AX.25 stores the destination address before the source address, followed
    by up to eight digipeaters. Dire Wolf adds the frame check sequence itself.
    """
    src_call, src_ssid = parse_call(source)
    dst_call, dst_ssid = parse_call(dest)
    digis = [parse_call(p) for p in path]
    if len(digis) > 8:
        raise PacketError("An AX.25 path can have at most 8 digipeaters.")
    addresses = [(dst_call, dst_ssid, False), (src_call, src_ssid, False)]
    addresses.extend((c, s, False) for c, s in digis)
    frame = bytearray()
    for index, (call, ssid, repeated) in enumerate(addresses):
        frame.extend(encode_address(call, ssid, last=index == len(addresses) - 1, repeated=repeated))
    frame.append(0x03)  # UI
    frame.append(0xF0)  # no layer 3
    try:
        frame.extend(info.encode("latin-1"))
    except UnicodeEncodeError as exc:
        raise PacketError("Packet text must be plain ASCII or Latin-1.") from exc
    if len(info) > 256:
        raise PacketError("Packet text is longer than 256 characters.")
    return bytes(frame)


def kiss_wrap(frame: bytes, channel: int = 0) -> bytes:
    """Wrap a frame for a KISS TCP connection.

    FEND bytes delimit the frame, so any FEND or FESC byte inside the data must
    be escaped. The command byte holds the radio channel in its upper four bits.
    """
    if not 0 <= channel <= 15:
        raise PacketError("KISS channel must be 0 through 15.")
    out = bytearray([FEND, (channel & 0x0F) << 4])
    for byte in frame:
        if byte == FEND:
            out.extend((FESC, TFEND))
        elif byte == FESC:
            out.extend((FESC, TFESC))
        else:
            out.append(byte)
    out.append(FEND)
    return bytes(out)


def parse_tnc2(line: str) -> tuple[str, str, list[str], str]:
    """Parse SOURCE>DEST,PATH:information into its four parts.

    Only the first colon separates the header because APRS information can
    contain additional colons.
    """
    line = line.strip()
    if ">" not in line or ":" not in line:
        raise PacketError("Use TNC2 format, for example N0CALL>APDW18,WIDE1-1:hello.")
    header, info = line.split(":", 1)
    source, rest = header.split(">", 1)
    parts = [p.strip() for p in rest.split(",") if p.strip()]
    if not parts:
        raise PacketError("The packet needs a destination.")
    dest = parts[0]
    path = parts[1:]
    parse_call(source)
    parse_call(dest)
    for hop in path:
        parse_call(hop)
    return source.strip(), dest, path, info


def aprs_message_info(addressee: str, text: str, msgid: str | None = None) -> str:
    """Build an APRS message body. The addressee field is always nine characters wide."""
    addressee = addressee.strip().upper()
    parse_call(addressee)
    if not text:
        raise PacketError("The message text is empty.")
    if len(text) > 67:
        raise PacketError("APRS messages are limited to 67 characters.")
    if any(ch in text for ch in "\r\n"):
        raise PacketError("Message text cannot contain line breaks.")
    body = f":{addressee:<9}:{text}"
    if msgid:
        if not re.fullmatch(r"[A-Za-z0-9]{1,5}", msgid):
            raise PacketError("Message ID must be 1 to 5 letters or digits.")
        body += "{" + msgid
    return body


def decode_address(data: bytes) -> tuple[str, int, bool, bool]:
    """Decode one seven-byte AX.25 address into (call, ssid, repeated, last)."""
    if len(data) != 7:
        raise PacketError("An AX.25 address is seven bytes.")
    call = "".join(chr(b >> 1) for b in data[:6]).rstrip()
    ssid_byte = data[6]
    return call, (ssid_byte >> 1) & 0x0F, bool(ssid_byte & 0x80), bool(ssid_byte & 0x01)


def format_call(call: str, ssid: int) -> str:
    return f"{call}-{ssid}" if ssid else call


def decode_ui_frame(frame: bytes) -> dict | None:
    """Decode an AX.25 UI frame into source, destination, path, and information.

    Returns None for frames that are not UI frames or are malformed.
    """
    addresses = []
    offset = 0
    while True:
        if offset + 7 > len(frame) or len(addresses) >= 10:
            return None
        try:
            address = decode_address(frame[offset:offset + 7])
        except PacketError:
            return None
        addresses.append(address)
        offset += 7
        if address[3]:
            break
    if len(addresses) < 2 or offset + 2 > len(frame):
        return None
    control, pid = frame[offset], frame[offset + 1]
    if control != 0x03 or pid != 0xF0:
        return None
    info = frame[offset + 2:]
    dest, src = addresses[0], addresses[1]
    path = [format_call(a[0], a[1]) + ("*" if a[2] else "") for a in addresses[2:]]
    return {
        "destination": format_call(dest[0], dest[1]),
        "source": format_call(src[0], src[1]),
        "path": path,
        "info": info.decode("latin-1"),
    }


class KissDecoder:
    """Reassemble KISS frames from a TCP byte stream."""

    def __init__(self, max_frame: int = 4096):
        self.max_frame = max_frame
        self._buf = bytearray()
        self._in_frame = False
        self._escape = False
        self._overflow = False

    def feed(self, data: bytes) -> list[tuple[int, bytes]]:
        """Add received bytes and return complete (command, payload) frames.

        Frames longer than max_frame are dropped rather than delivered truncated.
        """
        frames = []
        for byte in data:
            if byte == FEND:
                if self._in_frame and self._buf and not self._overflow:
                    frames.append((self._buf[0], bytes(self._buf[1:])))
                self._buf = bytearray()
                self._in_frame = True
                self._escape = False
                self._overflow = False
                continue
            if not self._in_frame or self._overflow:
                continue
            if self._escape:
                if byte == TFEND:
                    byte = FEND
                elif byte == TFESC:
                    byte = FESC
                self._escape = False
            elif byte == FESC:
                self._escape = True
                continue
            if len(self._buf) < self.max_frame:
                self._buf.append(byte)
            else:
                self._overflow = True
        return frames


def parse_aprs_message(info: str) -> dict | None:
    """Parse an APRS message information field.

    Format: ':' + addressee (9 characters) + ':' + text, optionally followed by
    '{' and a message number. Returns None if the field is not a message.
    """
    if not info.startswith(":") or len(info) < 11 or info[10] != ":":
        return None
    addressee = info[1:10].strip().upper()
    body = info[11:]
    msgid = None
    if "{" in body:
        text, _, tail = body.rpartition("{")
        if tail and re.fullmatch(r"[A-Za-z0-9]{1,5}", tail):
            msgid = tail
            body = text
    kind = "message"
    ack = re.fullmatch(r"(ack|rej)([A-Za-z0-9]{1,5})", body.strip(), re.I)
    if ack:
        kind = ack.group(1).lower()
    return {"addressee": addressee, "text": body.rstrip(), "msgid": msgid, "kind": kind}


def ack_info(addressee: str, msgid: str) -> str:
    """Build an APRS message acknowledgment body."""
    addressee = addressee.strip().upper()
    parse_call(addressee)
    if not re.fullmatch(r"[A-Za-z0-9]{1,5}", msgid or ""):
        raise PacketError("Message ID must be 1 to 5 letters or digits.")
    return f":{addressee:<9}:ack{msgid}"

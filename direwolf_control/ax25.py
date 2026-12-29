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

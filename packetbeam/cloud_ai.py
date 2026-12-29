"""Optional OpenAI-compatible AI connections for the AI helper.

Like the Ollama helper, this module only sends text and returns a reply.
API keys live in one private file, keyed by connection id, and are never
included in settings.
"""
from __future__ import annotations

import copy
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import stat
import time
from pathlib import Path

from . import ai, errors, system

PRESETS = {
    "openai": {"label": "OpenAI", "url": "https://api.openai.com/v1", "key_required": True},
    "xai": {"label": "xAI Grok", "url": "https://api.x.ai/v1", "key_required": True},
    "openrouter": {"label": "OpenRouter", "url": "https://openrouter.ai/api/v1", "key_required": True},
    "custom": {"label": "Custom base URL", "url": "", "key_required": False},
}
KEY_FILE = "ai-api-keys.json"
MAX_KEY_LEN = 2048
MAX_MODELS_BYTES = 16 * 1024 * 1024
TAILSCALE6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")
ID_RE = re.compile(r"^[0-9a-f]{16}$")


def key_path() -> Path:
    return Path(os.environ.get("PACKETBEAM_ENV", "/etc/packetbeam/control.env")).parent / KEY_FILE


def valid_model(model) -> bool:
    return (isinstance(model, str) and 0 < len(model) <= 256
            and all(ord(c) > 32 and ord(c) != 127 and c.isprintable() for c in model))


def check_preset(preset) -> str:
    if not isinstance(preset, str) or preset not in PRESETS:
        raise ai.AIError("Unknown OpenAI-compatible service. Choose OpenAI, xAI Grok, OpenRouter or Custom base URL.", 400)
    return preset


def check_id(connection_id) -> str:
    if not isinstance(connection_id, str) or not ID_RE.fullmatch(connection_id):
        raise ai.AIError("The AI connection identifier is not valid. Reload the page and choose a saved connection.", 400)
    return connection_id


def normalize_url(url) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ai.AIError("The API address is empty. Enter a base URL, for example http://127.0.0.1:1234/v1.", 400)
    url = url.strip()
    if len(url) > 300 or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url) or "\\" in url:
        raise ai.AIError("The API address is not valid because it is too long or contains spaces or backslashes. "
                         "Enter an address such as https://example.com/v1.", 400)
    try:
        parts = ai.urlsplit(url)
        port = parts.port
    except ValueError:
        raise ai.AIError("The API address or its port is not valid. Check the address and use a port from 1 to 65535.", 400) from None
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ai.AIError("The API address needs http:// or https:// and a host name, for example https://example.com/v1.", 400)
    if parts.username is not None or parts.password is not None:
        raise ai.AIError("The API address contains a user name or password. Remove it and enter the API key in the API key field.", 400)
    if parts.query or parts.fragment or "?" in url or "#" in url:
        raise ai.AIError("The API address contains a query or a # fragment. Enter only the base URL and put the key in the API key field.", 400)
    if port is not None and not 1 <= port <= 65535:
        raise ai.AIError("The API port is not valid. Use a port from 1 to 65535.", 400)
    path = parts.path.rstrip("/")
    if path.endswith("/chat/completions"):
        path = path[:-len("/chat/completions")]
    if ".." in path.split("/"):
        raise ai.AIError("The API address contains '..' in its path. Enter the base URL directly, for example https://example.com/v1.", 400)
    try:
        url.encode("ascii")
    except UnicodeEncodeError:
        raise ai.AIError("The API address contains non-ASCII characters. Use the encoded host name or an IP address.", 400) from None
    return f"{parts.scheme}://{parts.netloc}{path}"


def _ip(addr: str):
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip


def is_local(addr: str) -> bool:
    ip = _ip(addr)
    return ai.address_allowed(str(ip)) or (ip.version == 6 and ip in TAILSCALE6)


def http_warning(url: str) -> str:
    return (f"Warning: {url} uses HTTP, which is not encrypted, and this address is not on your local network. "
            "Your API key, questions and station information can be read by others on the network path. Use https:// instead.")


def resolve(preset: str, url: str, key: str = "", resolver=None, label: str = "") -> dict:
    check_preset(preset)
    url = normalize_url(url)
    label = label or PRESETS[preset]["label"]
    parts = ai.urlsplit(url)
    host = parts.hostname
    port = parts.port or (443 if parts.scheme == "https" else 80)
    resolver = resolver or socket.getaddrinfo
    try:
        infos = resolver(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError) as exc:
        raise ai.AIError(f"Could not connect to {label} at {url}: DNS could not look up {host} ({errors.redact(errors.reason(exc), [key] if key else [])}). "
                         "Check the spelling of the address and this computer's internet connection and DNS settings.") from None
    addresses: list[str] = []
    for info in infos:
        addr = info[4][0]
        if addr not in addresses:
            addresses.append(addr)
    if not addresses:
        raise ai.AIError(f"Could not connect to {label} at {url}: DNS returned no addresses for {host}. Check the address and DNS settings.")
    warning = ""
    for addr in addresses:
        ip = _ip(addr)
        local = is_local(addr)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or (not local and not ip.is_global):
            raise ai.AIError(f"Could not connect to {label} at {url}: {host} points to {addr}, a link-local, reserved or otherwise blocked address. "
                             "Use a public API address or a server on your home network or Tailscale.", 400)
        if parts.scheme == "http" and not local:
            warning = http_warning(url)
    return {"scheme": parts.scheme, "host": host, "port": port, "path": parts.path.rstrip("/"),
            "ip": addresses[0], "ips": addresses, "url": url, "preset": preset, "label": label,
            "warning": warning}


def connection_warning(connection: dict) -> str:
    """Warn about unencrypted public HTTP without doing a DNS lookup."""
    url = connection.get("url", "")
    try:
        parts = ai.urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return ""
    if parts.scheme != "http":
        return ""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if host == "localhost" or host.endswith((".localhost", ".local", ".lan", ".home.arpa", ".ts.net")) or "." not in host:
            return ""
        return http_warning(url)
    return "" if is_local(host) else http_warning(url)


def clean_connection(raw) -> dict:
    if not isinstance(raw, dict):
        raise ai.AIError("The AI connection is not valid. Reload the page and enter the connection again.", 400)
    preset = check_preset(raw.get("preset", "custom"))
    name = raw.get("name", "")
    if not isinstance(name, str):
        raise ai.AIError("The connection name must be text.", 400)
    name = name.strip()
    if not name or len(name) > 80 or any(not c.isprintable() for c in name):
        raise ai.AIError("Enter a connection name of 1 to 80 characters, for example My OpenRouter.", 400)
    url = raw.get("url")
    if (url is None or url == "") and preset != "custom":
        url = PRESETS[preset]["url"]
    url = normalize_url(url)
    model = raw.get("model", "")
    if model is None:
        model = ""
    if not isinstance(model, str):
        raise ai.AIError("The model name must be text. Choose a model with Load models or type its name.", 400)
    model = model.strip()
    if model and not valid_model(model):
        raise ai.AIError("The model name is not valid: it contains spaces or control characters, or is longer than 256 characters. "
                         "Choose a model with Load models.", 400)
    result = {"name": name, "preset": preset, "url": url, "model": model}
    if raw.get("id"):
        result["id"] = check_id(raw["id"])
    return result


def clean_connections(raw) -> list[dict]:
    result = []
    seen = set()
    if isinstance(raw, list):
        for item in raw:
            try:
                connection = clean_connection(item)
            except ai.AIError:
                continue
            cid = connection.get("id")
            if cid and cid not in seen:
                seen.add(cid)
                result.append(connection)
    return result


# ---------------------------------------------------------------- keys

def validate_key(key) -> str:
    if not isinstance(key, str):
        raise ai.AIError("The API key was not saved because it is not text. Paste the key from your provider into the API key field.", 400)
    key = key.strip()
    if not key or len(key) > MAX_KEY_LEN or any(ord(c) < 33 or ord(c) > 126 for c in key):
        raise ai.AIError(f"The API key was not saved because it is empty, longer than {MAX_KEY_LEN} characters, or contains spaces or unsupported characters. "
                         "Copy only the key from your provider and paste it again.", 400)
    return key


def read_keys(path: Path | None = None) -> dict:
    path = Path(path) if path is not None else key_path()
    next_step = "Run sudo packetbeam self-test on this computer."
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ai.AIError(errors.describe(f"Could not read the API key file {path}", exc, next_step), 500) from None
    try:
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode) or stat.S_IMODE(os.fstat(handle.fileno()).st_mode) != 0o600:
                raise ai.AIError(f"Could not use the API key file {path}: it must be a regular file with permissions 0600. " + next_step, 500)
            raw = handle.read()
    except OSError as exc:
        raise ai.AIError(errors.describe(f"Could not read the API key file {path}", exc, next_step), 500) from None
    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError()
        for cid, item in data.items():
            if (not ID_RE.fullmatch(cid) or not isinstance(item, dict) or not isinstance(item.get("key"), str)
                    or not isinstance(item.get("url"), str)):
                raise ValueError()
    except (ValueError, UnicodeDecodeError):
        raise ai.AIError(f"Could not read the API key file {path}: its contents are not in the expected format. "
                         "An administrator can check the file or move it aside and enter the keys again.", 500) from None
    return data


def update_key(connection: dict, action: str, key: str = "") -> None:
    cid = check_id(connection.get("id"))
    request = {"action": action, "id": cid}
    if action == "set":
        request["key"] = validate_key(key)
        request["url"] = normalize_url(connection["url"])
    proc = system.helper("write-ai-key", json.dumps(request))
    if proc.returncode != 0:
        what = "save" if action == "set" else "remove"
        detail = errors.redact((proc.stderr or "").strip() or f"the helper exited with code {proc.returncode}",
                               [key] if key else [])
        raise ai.AIError(f"Could not {what} the API key for {connection.get('name', 'this connection')} in {key_path()}: "
                         f"{errors.end(detail)} Run sudo packetbeam self-test on this computer to check permissions.", 500)


def require_key(connection: dict, typed=None, remove: bool = False) -> str:
    if typed:
        return validate_key(typed)
    name = connection["name"]
    item = None
    if connection.get("id") and not remove:
        item = read_keys().get(connection["id"])
    if item and item.get("key"):
        if item.get("url") != connection["url"]:
            raise ai.AIError(f"The saved API key for {name} belongs to a different address, so PacketBeam did not send it to {connection['url']}. "
                             "Enter the API key for this address, or remove the saved key.", 400)
        return item["key"]
    if PRESETS[connection["preset"]]["key_required"]:
        raise ai.AIError(f"No API key is saved for {name}. Edit this connection on the AI helper page and enter its API key.", 400)
    return ""


def public_connections(settings: dict) -> dict:
    try:
        keys = read_keys()
        error = ""
    except ai.AIError as exc:
        keys = {}
        error = exc.message
    result = []
    for connection in clean_connections(settings.get("connections")):
        item = keys.get(connection["id"]) or {}
        key = item.get("key", "")
        result.append(dict(connection, key_saved=bool(key), key_last4=key[-4:] if len(key) >= 12 else "",
                           warning=connection_warning(connection)))
    return {"connections": result, "key_error": error}


def scrub(text: str, extra=()) -> str:
    found = set(errors.api_keys())
    found.update(s for s in extra if isinstance(s, str) and s)
    for secret in sorted(found, key=len, reverse=True):
        text = text.replace(secret, errors.HIDDEN)
    return text


def check_no_api_key(connection: dict, extra=()) -> None:
    """Prevent an API key pasted into a public field from being saved as a plain setting."""
    found = [s for s in list(errors.api_keys()) + list(extra) if isinstance(s, str) and len(s) >= 3]
    for field, label in (("name", "Connection name"), ("url", "Base URL"), ("model", "Default model"), ("token", "Access token")):
        value = connection.get(field)
        if isinstance(value, str) and value:
            if field != "token" and any(secret in value for secret in found):
                raise ai.AIError(f"The {label} field contains an API key, so nothing was saved there. "
                                 "Remove the key from that field and enter it only in the API key field.", 400)


# ---------------------------------------------------------------- settings

def active(settings: dict) -> bool:
    return settings.get("provider") == "openai-compatible"


def find(settings: dict, connection_id) -> dict:
    check_id(connection_id)
    for connection in clean_connections(settings.get("connections")):
        if connection["id"] == connection_id:
            return connection
    raise ai.AIError("That AI connection no longer exists. Reload the page and choose another AI source.", 404)


def selected(settings: dict) -> dict:
    cid = settings.get("active_connection")
    if not cid:
        raise ai.AIError("No OpenAI-compatible connection is selected. Add a connection or choose Ollama in the AI helper settings.", 400)
    return find(settings, cid)


def validate_ready(settings: dict, require_credentials: bool = True) -> None:
    connection = selected(settings)
    if not connection["model"]:
        raise ai.AIError(f"Could not use {connection['name']}: no default model is selected. "
                         "Edit the connection, select Load models and choose a model, or type its name.", 400)
    if require_credentials:
        require_key(connection)


def _unique_name(connections: list[dict], connection: dict) -> None:
    for other in connections:
        if other["id"] != connection["id"] and other["name"].casefold() == connection["name"].casefold():
            raise ai.AIError(f"Another AI connection is already named {connection['name']}. Choose a different name.", 400)


def save_connection(state_dir: Path, data: dict) -> tuple[str, str]:
    """Add or edit one connection. The caller holds the settings lock."""
    incoming = data.get("connection")
    connection = clean_connection(incoming)
    settings = ai.load_settings(state_dir)
    connections = clean_connections(settings.get("connections"))
    existing = None
    if connection.get("id"):
        existing = find(settings, connection["id"])
    else:
        used = {c["id"] for c in connections} | set(read_keys())
        cid = secrets.token_hex(8)
        while cid in used:
            cid = secrets.token_hex(8)
        connection["id"] = cid
    key = data.get("api_key")
    has_key = key is not None and key != ""
    if has_key:
        key = validate_key(key)
    remove = data.get("remove_key") is True
    if has_key and remove:
        raise ai.AIError("The connection was not saved because the request both enters and removes an API key. "
                         "Enter a new key or remove the saved one, then save again.", 400)
    check_no_api_key(connection, [key] if has_key else [])
    _unique_name(connections, connection)

    previous = read_keys().get(connection["id"])
    if previous and previous.get("url") != connection["url"] and not has_key and not remove:
        raise ai.AIError(f"Could not change the address of {connection['name']}: its saved API key was not sent or moved to a different address. "
                         "Enter the API key for the new address, or select Remove key, and save again.", 400)

    warning = connection_warning(connection)
    if ai.urlsplit(connection["url"]).scheme == "http":
        try:
            warning = resolve(connection["preset"], connection["url"], label=connection["name"])["warning"]
        except ai.AIError as exc:
            # Allow saving while offline, but still reject blocked addresses.
            if exc.status == 400:
                raise

    updated = [connection if c["id"] == connection["id"] else c for c in connections]
    if existing is None:
        updated.append(connection)
    values = dict(settings)
    values.setdefault("provider", "ollama")
    values["connections"] = updated
    if active(values) and values.get("active_connection") == connection["id"] and values.get("enabled"):
        validate_ready(values, require_credentials=False)
        if not has_key and PRESETS[connection["preset"]]["key_required"] and (remove or not previous):
            raise ai.AIError(f"Could not save {connection['name']}: it is the active AI source and needs an API key. "
                             "Enter a key, or switch the AI helper to Ollama or turn it off first.", 400)

    changed_key = False
    if has_key:
        update_key(connection, "set", key)
        changed_key = True
    elif remove and previous:
        update_key(connection, "remove")
        changed_key = True
    try:
        ai.save_settings(state_dir, values)
    except OSError as exc:
        rollback = ""
        if changed_key:
            try:
                if previous:
                    update_key(dict(connection, url=previous["url"]), "set", previous["key"])
                else:
                    update_key(connection, "remove")
            except ai.AIError:
                rollback = " The previous API key could not be restored. Edit the connection and enter its key again."
        raise ai.AIError(errors.describe(f"Could not save the AI connection in {ai.settings_path(state_dir)}", exc,
                                         errors.LOG_HINT) + rollback, 500) from None
    return connection["id"], warning


def delete_connection(state_dir: Path, connection_id) -> dict:
    settings = ai.load_settings(state_dir)
    connection = find(settings, connection_id)
    values = dict(settings)
    values["connections"] = [c for c in clean_connections(settings.get("connections")) if c["id"] != connection_id]
    was_active = active(settings) and settings.get("active_connection") == connection_id
    if settings.get("active_connection") == connection_id:
        values["active_connection"] = ""
    if was_active:
        # Do not silently send future questions to another provider.
        values["provider"] = "ollama"
        values["enabled"] = False
    keys = read_keys()
    if connection_id in keys:
        update_key(connection, "remove")
    try:
        ai.save_settings(state_dir, values)
    except OSError as exc:
        previous = keys.get(connection_id)
        extra = ""
        if previous:
            try:
                update_key(dict(connection, url=previous["url"]), "set", previous["key"])
            except ai.AIError:
                extra = " Its API key was removed and could not be restored."
        raise ai.AIError(errors.describe(f"Could not remove the AI connection from {ai.settings_path(state_dir)}", exc,
                                         errors.LOG_HINT) + extra, 500) from None
    return dict(connection, was_active=was_active)


# ---------------------------------------------------------------- requests

class ProviderError(ai.AIError):
    def __init__(self, message: str, status: int = 502, detail: str = "", param: str = "", http_status: int = 0):
        super().__init__(message, status)
        self.detail = detail
        self.param = param
        self.http_status = http_status


def _details(parsed, raw: bytes = b"") -> tuple[str, str, str, object]:
    if isinstance(parsed, list) and parsed:
        parsed = parsed[0]
    if not isinstance(parsed, dict):
        return raw.decode("utf-8", "replace"), "", "", None
    error = parsed.get("error", parsed)
    if isinstance(error, dict):
        message = error.get("message") or error.get("error") or error.get("detail") or ""
        code = str(error.get("code") or "")
        kind = str(error.get("type") or "")
        param = error.get("param")
        return str(message), code + " " + kind, param if isinstance(param, str) else "", error.get("code")
    return str(error or ""), str(parsed.get("code") or ""), "", parsed.get("code")


def provider_error(target: dict, status: int, parsed, raw: bytes, key: str, model: str = "",
                   action: str = "get an AI answer from", retry_after: str = "") -> ProviderError:
    message, codes, param, _ = _details(parsed, raw)
    full = scrub(message, [key])
    # Providers sometimes echo part of a rejected key.
    full = re.sub(r"\bsk-[A-Za-z0-9_*.,-]{3,}", errors.HIDDEN, full)
    full = ai_redact_error(full, key)
    low = (full + " " + codes).lower()
    label = target["label"]
    where = f"{label} at {target['url']}"
    prefix = f"Could not {action} {where}"
    if model:
        prefix += f" using model {model}"
    if status == 401:
        explanation = ("the provider did not accept the API key (HTTP 401). The key may be wrong, expired or revoked, "
                       "or belong to another provider. Create or copy a valid key from this provider and save the connection.")
        full = ""
    elif status == 402 or any(word in low for word in (
            "insufficient_quota", "insufficient credit", "insufficient_credits", "insufficient balance",
            "exceeded your current quota", "credit balance", "billing_hard_limit", "out of credits",
            "billing_not_active", "quota exceeded")):
        explanation = (f"the account has insufficient credits or has reached its spending or usage limit (HTTP {status}). "
                       "Add credits or raise the limit in your provider's billing page, choose a lower-cost model, or switch back to Ollama.")
    elif status == 403:
        explanation = ("the provider refused access (HTTP 403). The key may not have permission for this model, "
                       "or the provider may block the request because of region or content restrictions. "
                       "Check the key's permissions, choose another model, or rephrase the question.")
    elif status == 404:
        explanation = ("the model or API endpoint was not found (HTTP 404). The model may have been retired or your account may not have access to it. "
                       "Select Load models and choose another model. For a custom provider, check that the base URL ends with the API prefix, usually /v1.")
    elif status in (400, 422) and _context_error(low):
        explanation = (f"the question and station information are too long for this model (HTTP {status}). "
                       "Clear the chat, ask a shorter question, or choose a model with a larger context.")
    elif status == 429:
        wait = ""
        if retry_after and retry_after.strip().isdigit():
            wait = f" Wait {int(retry_after.strip())} seconds, then try again."
        explanation = ("the provider is limiting requests (HTTP 429) because too many requests or tokens were sent in a short time."
                       + (wait or " Wait a minute and try again.")
                       + " If it keeps happening, check your account's rate limits or choose another model.")
    elif status in (408, 504):
        explanation = (f"the provider did not finish in time (HTTP {status}). Try again later, choose a faster model, or switch to Ollama.")
    elif status >= 500:
        explanation = (f"the provider or its server had a problem (HTTP {status}). This is usually temporary. "
                       "Wait a few minutes and try again, choose another model, or switch to Ollama.")
    elif 300 <= status < 400:
        explanation = (f"the provider redirected the request (HTTP {status}). PacketBeam does not follow redirects, to protect your API key. "
                       "Enter the final API address directly.")
    else:
        explanation = (f"the provider rejected the request (HTTP {status}). "
                       "Check the selected model and the API address, or choose another model.")
    text = f"{prefix}: {explanation}"
    if full:
        text += " Provider message: " + errors.end(full[:350])
    safe_param = scrub(param, [key])[:100]
    return ProviderError(scrub(text, [key]), 502, detail=low, param=safe_param, http_status=status)


def ai_redact_error(text: str, key: str) -> str:
    return errors.redact(text, [key] if key else [])


def _context_error(low: str) -> bool:
    return any(word in low for word in (
        "context_length_exceeded", "context length", "context window", "maximum context",
        "too many tokens", "prompt is too long", "input is too long", "reduce the length",
        "context size", "exceeds the context"))


def _network_error(target: dict, exc: BaseException, timeout: float, key: str) -> ai.AIError:
    where = f"{target['label']} at {target['url']}"
    reason = errors.redact(errors.reason(exc), [key] if key else [])
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return ai.AIError(f"{where} did not answer within {timeout:g} seconds: the request timed out. "
                          "Check the internet connection, choose a faster model, or increase the timeout in AI helper settings.")
    if isinstance(exc, socket.gaierror):
        return ai.AIError(f"Could not connect to {where}: DNS could not look up {target['host']} ({reason}). "
                          "Check the address and this computer's internet connection and DNS settings.")
    if isinstance(exc, ssl.SSLCertVerificationError):
        detail = getattr(exc, "verify_message", None) or reason
        return ai.AIError(f"Could not make a secure connection to {where}: TLS certificate verification failed "
                          f"({errors.redact(detail, [key] if key else [])}). Check this computer's date and time, "
                          "install or update the ca-certificates package, or fix the server's certificate.")
    if isinstance(exc, ssl.SSLError):
        return ai.AIError(f"Could not make a secure connection to {where}: the TLS connection failed ({reason}). "
                          "Check that the address uses the correct http:// or https:// scheme and port.")
    if isinstance(exc, http.client.HTTPException):
        return ai.AIError(f"{where} returned an invalid or incomplete HTTP response ({type(exc).__name__}). "
                          "Check that the address points to an OpenAI-compatible API and try again.")
    return ai.AIError(f"{where} is not reachable: {reason}. "
                      "Check the internet or network connection, the address and port, and any firewall or proxy blocking outgoing connections.")


class Response:
    def __init__(self, conn, resp, target, deadline, timeout, key):
        self.conn = conn
        self.resp = resp
        self.target = target
        self.deadline = deadline
        self.timeout = timeout
        self.key = key
        self.sock = conn.sock

    def remaining(self) -> float:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise ai.AIError(f"{self.target['label']} at {self.target['url']} did not finish answering within {self.timeout:g} seconds. "
                             "Choose a faster model, ask for a shorter answer, or increase the timeout in AI helper settings.")
        try:
            if self.sock is not None and self.sock.fileno() >= 0:
                self.sock.settimeout(left)
        except OSError:
            pass
        return left

    def _call(self, fn):
        left = None
        try:
            # The server may have closed the connection after sending the last byte.
            if self.resp.fp is not None:
                left = self.remaining()
            return fn()
        except (OSError, http.client.HTTPException) as exc:
            raise _network_error(self.target, exc, self.timeout, self.key) from None

    def readline(self) -> bytes:
        return self._call(lambda: self.resp.readline(65537))

    def read(self, limit: int) -> bytes:
        chunks = []
        size = 0
        while True:
            chunk = self._call(lambda: self.resp.read1(65536))
            if not chunk:
                break
            size += len(chunk)
            if size > limit:
                raise ai.AIError(f"{self.target['label']} at {self.target['url']} sent a reply larger than {limit // (1024 * 1024)} MB, "
                                 "so PacketBeam stopped reading it. Check the API address or choose another model.")
            chunks.append(chunk)
        return b"".join(chunks)

    def close(self):
        try:
            self.resp.close()
        finally:
            self.conn.close()


def open_request(target: dict, method: str, path: str, body: dict | None, key: str,
                 deadline: float, timeout: float) -> Response:
    model = str(body.get("model", "")) if body else ""
    headers = {"Accept": "application/json", "User-Agent": "PacketBeam"}
    if target["preset"] == "openrouter":
        headers["HTTP-Referer"] = "https://github.com/bbeamer41/packetbeam"
        headers["X-Title"] = "PacketBeam"
    if key:
        headers["Authorization"] = "Bearer " + key
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
        if body.get("stream"):
            headers["Accept"] = "text/event-stream, application/json"

    conn = None
    last: BaseException | None = None
    addresses = target.get("ips") or [target["ip"]]
    for index, addr in enumerate(addresses):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _network_error(target, TimeoutError(), timeout, key)
        cls = ai._PinnedHTTPS if target["scheme"] == "https" else ai._PinnedHTTP
        # Give each address a limited connection time so an unusable IPv6 route
        # can fall back to IPv4. Nothing has been sent at this point.
        connect_timeout = remaining if index == len(addresses) - 1 else min(remaining, 8.0)
        candidate = cls(target["host"], target["port"], addr, connect_timeout)
        try:
            candidate.connect()
            candidate.sock.settimeout(max(0.1, deadline - time.monotonic()))
            conn = candidate
            break
        except ssl.SSLCertVerificationError as exc:
            candidate.close()
            raise _network_error(target, exc, timeout, key) from None
        except (OSError, http.client.HTTPException) as exc:
            candidate.close()
            last = exc
    if conn is None:
        raise _network_error(target, last or OSError("no connection was made"), timeout, key) from None

    try:
        sock = conn.sock
        conn.request(method, target["path"] + path, body=data, headers=headers)
        resp = conn.getresponse()
    except (OSError, http.client.HTTPException) as exc:
        conn.close()
        raise _network_error(target, exc, timeout, key) from None
    result = Response(conn, resp, target, deadline, timeout, key)
    result.sock = sock
    if not 200 <= resp.status < 300:
        try:
            raw = b""
            try:
                raw = result.read(65536)
            except ai.AIError:
                pass
            try:
                parsed = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                parsed = None
            action = "load models from" if method == "GET" else "get an AI answer from"
            raise provider_error(target, resp.status, parsed, raw, key, model, action,
                                 resp.getheader("Retry-After") or "")
        finally:
            result.close()
    return result


def list_models(preset: str, url: str, key: str, timeout: float = 15, label: str = "") -> list[dict]:
    target = resolve(preset, url, key, label=label)
    timeout = max(1.0, min(float(timeout), 20.0))
    response = open_request(target, "GET", "/models", None, key, time.monotonic() + timeout, timeout)
    try:
        raw = response.read(MAX_MODELS_BYTES)
    finally:
        response.close()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        data = None
    items = data.get("data") if isinstance(data, dict) else None
    if items is None and isinstance(data, dict) and isinstance(data.get("models"), list):
        items = data["models"]
    if not isinstance(items, list):
        if isinstance(data, dict) and data.get("error"):
            raise _embedded_error(target, data, key)
        raise ai.AIError(f"Could not load models from {target['label']} at {target['url']}: {target['path']}/models did not return an OpenAI-compatible model list. "
                         "Check the base URL, which usually ends in /v1, or type the model name yourself.")
    models = []
    seen = set()
    known = set(errors.api_keys())
    if key:
        known.add(key)
    for item in items:
        if isinstance(item, dict):
            name = item.get("id") or item.get("name")
            label = item.get("name") if isinstance(item.get("name"), str) else ""
        else:
            continue
        if not valid_model(name) or name in seen:
            continue
        if any(secret and (secret in name or secret in label) for secret in known):
            continue
        low = name.lower()
        if "embed" in low:
            continue
        seen.add(name)
        models.append({"name": name, "label": label[:160]})
        if len(models) >= 5000:
            break
    models.sort(key=lambda m: m["name"].lower())
    return models


def _embedded_error(target: dict, data: dict, key: str, model: str = "") -> ProviderError:
    error = data.get("error")
    code = error.get("code") if isinstance(error, dict) else data.get("code")
    try:
        status = int(code)
    except (TypeError, ValueError):
        status = 502
    if not 400 <= status <= 599:
        status = 502
    return provider_error(target, status, data, b"", key, model)


def _openai_reasoning_model(model: str) -> bool:
    name = model.lower().split("/")[-1]
    return bool(re.match(r"^(o1|o3|o4)(?:$|[-.])", name)) or (
        bool(re.match(r"^gpt-(?:[5-9]|[1-9][0-9])(?:$|[-.])", name)) and "chat" not in name)


def _fallback(body: dict, exc: ProviderError, rejected_limits: set) -> bool:
    """Adjust a rejected request once per unsupported parameter."""
    if exc.http_status not in (400, 422):
        return False
    low = exc.detail
    if _context_error(low):
        return False
    unsupported = any(word in low for word in (
        "unsupported", "not supported", "does not support", "doesn't support", "unknown",
        "unrecognized", "unrecognised", "not allowed", "not permitted", "extra inputs",
        "deprecated", "only the default", "invalid parameter", "invalid_parameter",
        "cannot be", "can't be", "must be", "use max_", "is not available", "mandatory",
        "cannot disable", "not compatible"))
    if not unsupported:
        return False
    param = (exc.param or "").lower()

    def mentions(name: str) -> bool:
        return param == name or param.startswith(name + ".") or bool(re.search(r"\b" + re.escape(name) + r"\b", low))

    token_names = [name for name in ("max_tokens", "max_completion_tokens") if name in body]
    for name in token_names:
        other = "max_completion_tokens" if name == "max_tokens" else "max_tokens"
        if param in ("max_tokens", "max_completion_tokens"):
            rejected = param == name
        elif name == "max_tokens":
            # "max_tokens" appears inside some messages; match the exact parameter.
            rejected = bool(re.search(r"(?<![\w])max_tokens\b", low))
            if rejected and re.search(r"(?:use|instead)[^.]*max_tokens\b", low) and "max_completion_tokens" not in low:
                rejected = True
        else:
            rejected = "max_completion_tokens" in low
        if rejected:
            value = body.pop(name)
            if other not in rejected_limits and other in low:
                body[other] = value
            rejected_limits.add(name)
            return True
    if "temperature" in body and mentions("temperature"):
        body.pop("temperature")
        return True
    if "reasoning" in body and mentions("reasoning"):
        body.pop("reasoning")
        return True
    if body.get("stream") and mentions("stream"):
        body["stream"] = False
        return True
    return False


def _shorten(messages: list[dict]) -> list[dict] | None:
    """Reduce a prompt after the provider reports a context limit."""
    result = [dict(m) for m in messages]
    changed = False
    # Drop older conversation turns first, keeping the system prompt and the latest question.
    start = 1 if result and result[0].get("role") == "system" else 0
    if len(result) - start > 1:
        result = result[:start] + result[-1:]
        changed = True
    for message in result:
        text = str(message.get("content", ""))
        if len(text) > 1500:
            head = len(text) // 4
            tail = len(text) // 6
            message["content"] = text[:head] + "\n\n[Station information shortened to fit the model.]\n\n" + text[-tail:]
            changed = True
        elif len(text) > 400:
            message["content"] = text[:len(text) // 2]
            changed = True
    return result if changed else None


def _reasoning_text(delta: dict) -> str:
    pieces = []
    for name in ("reasoning", "reasoning_content"):
        value = delta.get(name)
        if isinstance(value, str) and value:
            pieces.append(value)
            break
    if not pieces:
        details = delta.get("reasoning_details")
        if isinstance(details, list):
            for item in details:
                if isinstance(item, dict):
                    value = item.get("text") or item.get("summary")
                    if isinstance(value, str) and value:
                        pieces.append(value)
    return "".join(pieces)


def _content_parts(content) -> tuple[str, str]:
    if isinstance(content, str):
        return content, ""
    text, thinking = [], []
    if isinstance(content, list):
        for part in content:
            if not isinstance(part, dict):
                continue
            kind = part.get("type")
            if kind in ("text", "output_text") and isinstance(part.get("text"), str):
                text.append(part["text"])
            elif kind in ("thinking", "reasoning"):
                value = part.get("thinking") or part.get("text") or ""
                if isinstance(value, list):
                    value = "".join(str(v.get("text", "")) for v in value if isinstance(v, dict))
                if isinstance(value, str):
                    thinking.append(value)
    return "".join(text), "".join(thinking)


class _SecretFilter:
    """Remove saved API keys from streamed text, including keys split across chunks."""

    def __init__(self, secrets):
        self.secrets = sorted({s for s in secrets if isinstance(s, str) and len(s) >= 3}, key=len, reverse=True)
        self.buffer = ""

    def feed(self, text: str = "", final: bool = False) -> str:
        if not self.secrets:
            return text
        self.buffer += text
        out = []
        i = 0
        buf = self.buffer
        while i < len(buf):
            tail_start = buf[i]
            candidates = [s for s in self.secrets if s[0] == tail_start]
            if not final and any(s.startswith(buf[i:]) and len(s) > len(buf) - i for s in candidates):
                break
            match = next((s for s in candidates if buf.startswith(s, i)), None)
            if match:
                out.append(errors.HIDDEN)
                i += len(match)
            else:
                out.append(buf[i])
                i += 1
        self.buffer = buf[i:]
        return "".join(out)


def chat_stream(target: dict, model: str, messages: list[dict], key: str, timeout: float,
                think: bool = False, on_thinking=None, require_no_thinking: bool = False,
                test: bool = False):
    deadline = time.monotonic() + timeout
    secrets = list(errors.api_keys()) + ([key] if key else [])
    clean = []
    for message in messages:
        content = str(message.get("content", ""))
        for secret in secrets:
            if secret:
                content = content.replace(secret, errors.HIDDEN)
        clean.append({"role": message.get("role", "user"), "content": content})
    body: dict = {"model": model, "messages": clean, "stream": not test, "temperature": 0.3}
    limit = 1024
    if test:
        limit = 64
    elif think and not require_no_thinking:
        limit = 4096
    limit_name = "max_completion_tokens" if target["preset"] == "openai" else "max_tokens"
    if target["preset"] == "openai" and _openai_reasoning_model(model):
        body.pop("temperature", None)
        limit = max(limit, 1024 if test else 4096)
    body[limit_name] = limit
    if target["preset"] == "openrouter" and think and not require_no_thinking and not test:
        body["reasoning"] = {"effort": "medium"}

    used = set()
    rejected_limits: set[str] = set()
    shortened = False
    response = None
    for attempt in range(8):
        signature = json.dumps({k: v for k, v in body.items() if k != "messages"}, sort_keys=True) + str(shortened)
        used.add(signature)
        try:
            response = open_request(target, "POST", "/chat/completions", body, key, deadline, timeout)
            break
        except ProviderError as exc:
            if not test and not shortened and exc.http_status in (400, 413, 422) and _context_error(exc.detail):
                reduced = _shorten(body["messages"])
                if reduced is not None:
                    body["messages"] = reduced
                    shortened = True
                    continue
            if not _fallback(body, exc, rejected_limits):
                raise
            current = json.dumps({k: v for k, v in body.items() if k != "messages"}, sort_keys=True) + str(shortened)
            if current in used:
                raise exc
    if response is None:
        raise ai.AIError(f"Could not get an answer from {target['label']} at {target['url']}: model {model} rejected several request settings. Choose another model.")

    parser = ai.ThinkFilter()
    answer_filter = _SecretFilter(secrets)
    think_filter = _SecretFilter(secrets)
    saw_thinking = False
    saw_answer = False
    finish = ""
    refusal = ""

    def reasoning(text: str) -> None:
        nonlocal saw_thinking
        if text:
            if text.strip():
                saw_thinking = True
            clean_text = think_filter.feed(text)
            if clean_text and on_thinking is not None:
                on_thinking(clean_text)

    def route(parts):
        nonlocal saw_answer
        out = []
        for kind, value in parts:
            if kind == "thinking":
                reasoning(value)
            else:
                safe = answer_filter.feed(value)
                if safe:
                    if safe.strip():
                        saw_answer = True
                    out.append(safe)
        return out

    def handle(item):
        nonlocal finish, refusal
        if not isinstance(item, dict):
            raise ai.AIError(f"{target['label']} at {target['url']} returned data that is not an OpenAI-compatible answer. "
                             "Check the API base URL, which usually ends in /v1.")
        if item.get("error"):
            raise _embedded_error(target, item, key, model)
        choices = item.get("choices")
        if choices is None or choices == []:
            return []
        if not isinstance(choices, list) or not isinstance(choices[0], dict):
            raise ai.AIError(f"{target['label']} at {target['url']} returned an answer in an unexpected format. "
                             "Check the API address or choose another model.")
        choice = choices[0]
        if choice.get("error"):
            raise _embedded_error(target, choice, key, model)
        out = []
        delta = choice.get("delta")
        if not isinstance(delta, dict):
            delta = choice.get("message")
        if isinstance(delta, dict):
            reasoning(_reasoning_text(delta))
            content, inline = _content_parts(delta.get("content"))
            reasoning(inline)
            if content:
                out.extend(route(parser.feed(content)))
            if isinstance(delta.get("refusal"), str):
                refusal += delta["refusal"]
        if choice.get("finish_reason"):
            finish = str(choice["finish_reason"])
            if finish == "error":
                raise ai.AIError(f"{target['label']} at {target['url']} stopped the answer from model {model} because the provider reported an error. "
                                 "Try again later or choose another model.")
        return out

    try:
        content_type = (response.resp.getheader("Content-Type") or "").lower()
        total = 0
        first = response.readline()
        while first and not first.strip():
            total += len(first)
            if total > ai.MAX_STREAM_BYTES:
                break
            first = response.readline()
        is_sse = "text/event-stream" in content_type or first.lstrip().startswith((b"data:", b":", b"event:"))
        if not is_sse:
            if first:
                chunks = [first]
                rest = response.read(ai.MAX_STREAM_BYTES)
                chunks.append(rest)
                raw = b"".join(chunks)
            else:
                raw = b""
            if len(raw) > ai.MAX_STREAM_BYTES:
                raise ai.AIError(f"The AI answer from {target['label']} at {target['url']} was too large and was stopped. Ask for a shorter answer.")
            try:
                item = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise ai.AIError(f"{target['label']} at {target['url']} returned a reply that is not valid JSON or an event stream. "
                                 "Check that the base URL points to an OpenAI-compatible API and usually ends in /v1.") from None
            yield from handle(item)
        else:
            line = first
            done = False
            pending: list[str] = []

            def decode(parts):
                payload = "\n".join(parts).strip()
                if payload == "[DONE]":
                    return True, None
                try:
                    return False, json.loads(payload)
                except ValueError:
                    raise ai.AIError(f"{target['label']} at {target['url']} sent an unreadable part of the answer. "
                                     "Try again, or check that the address points to an OpenAI-compatible API.") from None

            while line:
                total += len(line)
                if total > ai.MAX_STREAM_BYTES:
                    raise ai.AIError(f"The AI answer from model {model} on {target['label']} at {target['url']} exceeded "
                                     f"{ai.MAX_STREAM_BYTES // 1024} KB and was stopped. Ask for a shorter answer or choose another model.")
                text = line.decode("utf-8", "replace").rstrip("\r\n")
                if text.startswith("data:"):
                    value = text[5:].strip()
                    pending.append(value)
                    payload = "\n".join(pending)
                    parsed_ok = payload.strip() == "[DONE]"
                    if not parsed_ok:
                        try:
                            json.loads(payload)
                            parsed_ok = True
                        except ValueError:
                            pass
                    if parsed_ok:
                        stop, item = decode(pending)
                        pending = []
                        if stop:
                            done = True
                            break
                        yield from handle(item)
                elif not text.strip() and pending:
                    stop, item = decode(pending)
                    pending = []
                    if stop:
                        done = True
                        break
                    yield from handle(item)
                line = response.readline()
            if pending:
                stop, item = decode(pending)
                if stop:
                    done = True
                else:
                    yield from handle(item)
            if not done and not finish:
                raise ai.AIError(f"The connection to {target['label']} at {target['url']} ended before the answer from model {model} was complete. "
                                 "Check the network connection and try again.")
        yield from route(parser.feed(final=True))
        tail = answer_filter.feed(final=True)
        if tail:
            if tail.strip():
                saw_answer = True
            yield tail
        if think_filter.buffer:
            rest_thinking = think_filter.feed(final=True)
            if rest_thinking and on_thinking is not None:
                on_thinking(rest_thinking)
        if not saw_answer:
            if test and (saw_thinking or finish == "length"):
                return
            if finish == "content_filter":
                raise ai.AIError(f"{target['label']} at {target['url']} did not return an answer from model {model} because the provider's content filter blocked it. "
                                 "Rephrase the question or choose another model.")
            if refusal:
                raise ai.AIError(f"Model {model} on {target['label']} declined to answer: "
                                 f"{errors.end(errors.redact(refusal, secrets)[:300])} Rephrase the question or choose another model.")
            if saw_thinking or finish == "length":
                raise ai.AIError(f"Model {model} on {target['label']} used its whole answer budget before writing an answer"
                                 + (" while thinking" if saw_thinking else "") +
                                 ". Turn Thinking off, ask a shorter question, or choose a model that answers directly.")
            raise ai.AIError(f"{target['label']} at {target['url']} returned an empty answer from model {model}. "
                             "Try again or choose another chat model with Load models.")
    finally:
        response.close()



def test_connection(preset: str, url: str, key: str, model: str, timeout: float = 60, label: str = "") -> dict:
    started = time.monotonic()
    try:
        if not valid_model(model):
            raise ai.AIError("No model is selected for the connection test. Select Load models and choose one, or type a model name.", 400)
        target = resolve(preset, url, key, label=label)
        if any(secret and secret in model for secret in errors.api_keys() + ([key] if key else [])):
            raise ai.AIError("The model field contains an API key. Remove it and enter the key in the API key field instead.", 400)
        timeout = min(float(timeout), 60.0)
        answer = "".join(chat_stream(target, model, [{"role": "user", "content": "Reply with OK."}],
                                     key, timeout, test=True))
        elapsed = time.monotonic() - started
        reply = " ".join(ai.strip_thinking(answer).split())[:80]
        detail = f' The model replied: "{reply}".' if reply else " The provider accepted the request; the model reached the small test limit before writing text."
        return {"ok": True, "reachable": True,
                "message": f"Connected to {target['label']} using model {model} in {elapsed:.1f} seconds.{detail}"
                           + (" " + target["warning"] if target.get("warning") else "")}
    except ai.AIError as exc:
        return {"ok": False, "reachable": False, "message": errors.redact(exc.message, [key] if key else [])}

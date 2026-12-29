"""PacketBeam HTTP server. Python standard library only.

Handler serves the browser interface and JSON API. It rejects clients outside
the allowed private networks, requires a login for API access, and checks a
CSRF token before changing anything. Host operations are delegated to system.py.
"""

from __future__ import annotations

import getpass
import html
import pwd
import subprocess
import hmac
import ipaddress
import json
import os
import re
import select
import socket
import sys
import threading
from urllib.parse import urlsplit
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import ai, ax25, bbs, cloud_ai, conf, devices, engine, errors, hamlib, responder, system
from .auth import (DEFAULT_PASSWORD, RateLimit, Sessions, callsign_names,
                   hash_password, load_env, password_problem, verify_password, write_env)

STATIC = Path(__file__).resolve().parent / "static"
ENV_PATH = os.environ.get("PACKETBEAM_ENV", "/etc/packetbeam/control.env")
STATE_DIR = Path(os.environ.get("PACKETBEAM_STATE", "/var/lib/packetbeam"))
MAX_BODY = 300 * 1024

ALLOWED_NETS = [
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("100.64.0.0/10"),
]

LEVEL_RE = re.compile(r"audio level\s*=\s*(\d+)(?:\((\d+)/(\d+)\))?", re.I)
PACKET_RE = re.compile(r"\[[^\]]+\]\s+\S+>")

sessions = Sessions()
limiter = RateLimit()
password_limiter = RateLimit()
auth_lock = threading.RLock()
settings: dict[str, str] = {}
SSE_LIMIT = 4
sse_slots = threading.BoundedSemaphore(SSE_LIMIT)
AI_STREAM_LIMIT = 2
ai_slots = threading.BoundedSemaphore(AI_STREAM_LIMIT)
ai_limiter = ai.RequestLimiter(limit=20, window=300)
ai_settings_lock = threading.RLock()


def client_allowed(addr: str) -> bool:
    """Allow only loopback, private LAN, and Tailscale addresses.

    The direct connection address is used; forwarded headers are not trusted.
    """
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in net for net in ALLOWED_NETS)


def reload_settings() -> None:
    """Load dashboard settings, preserving in-memory values when the root-only file cannot be read."""
    global settings
    loaded = load_env(ENV_PATH)
    merged = dict(settings)
    # The env file is root-only. The service user cannot read it, so systemd's
    # EnvironmentFile supplies the startup values. Keep those if the file is unreadable.
    for key in ("DIREWOLF_CONF", "BIND", "PORT", "PASSWORD_HASH", "MUST_CHANGE_PASSWORD"):
        if key in loaded:
            merged[key] = loaded[key]
        elif key not in merged and key in os.environ:
            merged[key] = os.environ[key]
    if loaded:
        # A missing flag belongs to an older installation whose password stays valid.
        merged["MUST_CHANGE_PASSWORD"] = loaded.get("MUST_CHANGE_PASSWORD", loaded.get("must_change_password", "0"))
    elif "MUST_CHANGE_PASSWORD" not in merged and "must_change_password" in os.environ:
        merged["MUST_CHANGE_PASSWORD"] = os.environ["must_change_password"]
    settings = merged


def must_change_password() -> bool:
    """Return whether the signed-in user must replace the default password."""
    value = settings.get("MUST_CHANGE_PASSWORD", settings.get("must_change_password", "0"))
    return value.strip().lower() not in {"", "0", "false", "no"}


def password_identities(text: str) -> list[str]:
    """Collect names that must not be reused as the dashboard password."""
    names = ["direwolfctl", "admin", "root", socket.gethostname(), socket.gethostname().split(".", 1)[0]]
    names.extend(callsign_names(text))
    for key in ("SUDO_USER", "USER", "LOGNAME"):
        if os.environ.get(key):
            names.append(os.environ[key])
    try:
        names.append(pwd.getpwuid(os.geteuid()).pw_name)
    except KeyError:
        pass
    return names


def conf_path() -> str:
    """Return the configuration path displayed to the user."""
    return settings.get("DIREWOLF_CONF", "/etc/direwolf.conf")


def json_bytes(payload: dict, status: int = 200) -> tuple[int, bytes, str]:
    """Encode a response payload as JSON and return status, bytes, and content type."""
    return status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8"


class Handler(BaseHTTPRequestHandler):
    """Handle browser and API requests for one connection."""
    server_version = "PacketBeam/0.5.0"
    sys_version = ""
    timeout = 30

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _peer(self) -> str:
        return self.client_address[0]

    def _deny_if_remote(self) -> bool:
        """Reject requests from addresses outside the allowed networks."""
        if client_allowed(self._peer()):
            return False
        self._send(403, b"PacketBeam refused this connection because the client address is not on the local network or Tailscale. Open the dashboard from your home network or connect to Tailscale.\n", "text/plain; charset=utf-8")
        return True

    def send_response(self, code: int, message: str | None = None) -> None:
        self._response_started = True
        super().send_response(code, message)

    def _send(self, status: int, body: bytes, content_type: str, headers: dict | None = None) -> None:
        """Send a response with security and cache-control headers."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'",
        )
        if headers:
            for key, value in headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, payload: dict, status: int = 200, headers: dict | None = None) -> None:
        failed = status >= 400 or payload.get("ok") is False
        if failed or payload.get("error"):
            payload = dict(payload)
            path = urlparse(getattr(self, "path", "") or "").path
            method = getattr(self, "command", "") or "request"
            extra = getattr(self, "_request_secrets", ())
            if "error" in payload and payload.get("error") is not None:
                payload["error"] = errors.api_message(payload["error"], status, method, path, extra)
            if failed and isinstance(payload.get("message"), str) and (payload.get("ok") is False or "error" not in payload):
                payload["message"] = errors.api_message(payload["message"], status, method, path, extra)
            if failed and "error" not in payload and "message" not in payload:
                payload["error"] = errors.api_message("", status, method, path, extra)
        status, body, ctype = json_bytes(payload, status)
        self._send(status, body, ctype, headers)

    def _cookie_token(self) -> str | None:
        """Extract the session token from the request cookie."""
        raw = self.headers.get("Cookie", "")
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except Exception:
            return None
        morsel = cookie.get("dwctl_session")
        return morsel.value if morsel else None

    def _session(self) -> dict | None:
        return sessions.get(self._cookie_token())

    def _require_auth(self) -> dict | None:
        """Return the current session, or send a 401 response and return None."""
        session = self._session()
        if not session:
            self._json({"error": "You are not signed in, or your session has expired. Sign in to PacketBeam again.", "login_required": True}, 401)
            return None
        return session

    def _require_csrf(self, session: dict) -> bool:
        """Verify that a state-changing request carries the session's CSRF token."""
        sent = self.headers.get("X-CSRF-Token", "")
        if not sent or not hmac.compare_digest(sent, session["csrf"]):
            self._json({"error": "The request was missing a valid security token. Reload the page and try again."}, 403)
            return False
        return True

    def _read_json(self) -> dict | None:
        """Read a size-limited JSON object from the request body."""
        raw_length = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(raw_length)
        except ValueError:
            self._json({"error": "PacketBeam rejected the request because its Content-Length header is not a number. Reload the page and try again."}, 400)
            return None
        if length < 0 or length > MAX_BODY:
            self._json({"error": f"PacketBeam rejected the request because its size is invalid or larger than the {MAX_BODY // 1024} KB limit. Send a smaller configuration or message."}, 413)
            return None
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._json({"error": errors.describe("PacketBeam could not read the request as JSON", exc,
                                                  "Reload the page and try again.")}, 400)
            return None
        if not isinstance(data, dict):
            self._json({"error": "The request was not a JSON object. Reload the page and try again."}, 400)
            return None
        self._request_secrets = errors.request_secrets(data)
        return data

    def _password_gate(self, method: str, path: str) -> bool:
        """Allow a session using the default password to do only what is needed to change it."""
        if not must_change_password() or not self._session():
            return False
        if method in {"GET", "HEAD"}:
            if path in {"/set-password", "/static/app.css", "/static/set-password.js"}:
                return False
            if path in {"/", "/static/index.html"}:
                self._send(303, b"", "text/plain; charset=utf-8", headers={"Location": "/set-password"})
                return True
        if method == "POST" and path in {"/api/change-password", "/api/password", "/api/logout"}:
            return False
        self.close_connection = True
        self._json({"error": "password_change_required"}, 403)
        return True

    def _password_page(self) -> None:
        """Serve the password page with the current session's CSRF token embedded."""
        session = self._session()
        if not session:
            self._send(303, b"", "text/plain; charset=utf-8", headers={"Location": "/"})
            return
        required = must_change_password()
        page = (STATIC / "set-password.html").read_text(encoding="utf-8")
        page = page.replace("__CSRF__", html.escape(session["csrf"], quote=True))
        page = page.replace("__REQUIRED__", "true" if required else "false")
        self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")

    def _other_method(self) -> None:
        if self._deny_if_remote():
            return
        if self._password_gate(self.command, urlparse(self.path).path):
            return
        self.close_connection = True
        self._json({"error": f"PacketBeam does not support {self.command} requests. Use the dashboard page, which sends GET and POST requests."}, 405)

    do_PUT = _other_method
    do_PATCH = _other_method
    do_DELETE = _other_method
    do_OPTIONS = _other_method

    def do_HEAD(self) -> None:
        """Serve headers for a GET route; _send omits the body for HEAD requests."""
        self.do_GET()

    def do_GET(self) -> None:
        """Serve public static files and authenticated read-only API requests."""
        if self._deny_if_remote():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        if self._password_gate("GET", path):
            return
        if path == "/set-password":
            self._password_page()
            return
        if path == "/":
            self._static("index.html", "text/html; charset=utf-8")
            return
        if path == "/favicon.ico":
            # Browsers ask for a site icon on every visit. PacketBeam has none, so answer with no content instead of an error.
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("/static/"):
            name = path[len("/static/"):]
            types = {
                "app.js": "text/javascript; charset=utf-8",
                "set-password.js": "text/javascript; charset=utf-8",
                "app.css": "text/css; charset=utf-8",
                "index.html": "text/html; charset=utf-8",
            }
            if name not in types:
                self._send(404, b"PacketBeam could not find the requested page or file. Go to the dashboard home page and reload it.\n", "text/plain; charset=utf-8")
                return
            self._static(name, types[name])
            return
        if path == "/api/session":
            session = self._session()
            if not session:
                self._json({"authenticated": False})
                return
            self._json({"authenticated": True, "csrf": session["csrf"], "setup_complete": setup_complete()})
            return
        if not path.startswith("/api/"):
            self._send(404, b"PacketBeam could not find the requested page or file. Go to the dashboard home page and reload it.\n", "text/plain; charset=utf-8")
            return
        session = self._require_auth()
        if not session:
            return
        if path == "/api/status":
            self._json(status_payload())
            return
        if path == "/api/engine":
            self._json(engine_payload())
            return
        if path == "/api/hamlib":
            self._json(hamlib_payload())
            return
        if path == "/api/hamlib/radio":
            self._json(hamlib.read_radio())
            return
        if path == "/api/linbpq":
            self._json(linbpq_payload())
            return
        if path == "/api/linbpq/config":
            self._json(bpq_config_payload())
            return
        if path == "/api/bbs/status":
            self._json(bbs_status_payload())
            return
        if path == "/api/onair-test":
            self._json(onair_test_payload())
            return
        if path == "/api/config":
            self._json(config_payload(reveal=False))
            return
        if path == "/api/audio":
            self._json(audio_payload())
            return
        if path == "/api/health":
            self._json(health_payload())
            return
        if path == "/api/forms":
            self._json(forms_payload())
            return
        if path == "/api/help":
            self._json({"help": HELP, "guide": GUIDE})
            return
        if path == "/api/backups":
            self._json({"backups": [b for b in system.list_backups() if b.startswith("direwolf.conf.")]})
            return
        if path == "/api/events":
            self._events()
            return
        if path == "/api/ai/settings":
            self._json(ai_settings_payload())
            return
        if path == "/api/responder":
            self._json(responder_status())
            return
        if path == "/api/ai/context":
            self._json({"context": station_context(), "enabled": ai.load_settings(STATE_DIR)["enabled"]})
            return
        self._json({"error": f"PacketBeam has no API endpoint {self.command} {path}. Reload the page; the browser may be showing an older version of the dashboard."}, 404)

    def do_POST(self) -> None:
        """Authenticate and authorize a request before dispatching a state-changing or sensitive operation."""
        if self._deny_if_remote():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        if self._password_gate("POST", path):
            return
        if path == "/api/login":
            self._login()
            return
        session = self._require_auth()
        if not session:
            return
        if not self._require_csrf(session):
            return
        data = self._read_json()
        if data is None:
            return
        if path == "/api/logout":
            sessions.drop(self._cookie_token())
            self._json({"ok": True}, headers={"Set-Cookie": "dwctl_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"})
            return
        if path == "/api/engine":
            self._engine_save(data)
            return
        if path == "/api/engine/enter-kiss":
            self._engine_enter_kiss(data)
            return
        if path == "/api/hamlib/settings":
            self._hamlib_settings(data)
            return
        if path == "/api/hamlib/service":
            self._hamlib_service(data)
            return
        if path == "/api/hamlib/frequency":
            self._hamlib_frequency(data)
            return
        if path == "/api/service":
            self._service(data)
            return
        if path == "/api/linbpq/service":
            self._linbpq_service(data)
            return
        if path == "/api/bbs/preview":
            self._bbs_preview(data)
            return
        if path == "/api/linbpq/preview":
            self._bpq_preview(data)
            return
        if path == "/api/linbpq/forms/preview":
            self._bpq_forms_preview(data)
            return
        if path == "/api/linbpq/save":
            self._bpq_save(data)
            return
        if path == "/api/linbpq/backup/preview":
            self._bpq_backup_preview(data)
            return
        if path == "/api/config/preview":
            self._preview(data)
            return
        if path == "/api/config/save":
            self._save(data)
            return
        if path == "/api/config/reveal":
            self._json(config_payload(reveal=True))
            return
        if path == "/api/forms/preview":
            self._forms_preview(data)
            return
        if path == "/api/config/starter":
            self._starter(data)
            return
        if path == "/api/send":
            self._send_packet(data)
            return
        if path in {"/api/password", "/api/change-password"}:
            with auth_lock:
                # Another request may have changed the password while this one waited.
                if sessions.get(self._cookie_token()) is not session:
                    self._json({"error": "You are not signed in, or your session has expired. Sign in to PacketBeam again.", "login_required": True}, 401)
                    return
                self._change_password(data)
            return
        if path == "/api/wizard/complete":
            eng = engine.load_settings(STATE_DIR)
            if eng["mode"] != "direwolf":
                mark_setup_complete()
                self._json({
                    "ok": True,
                    "setup_complete": True,
                    "engine": engine_payload(),
                    "message": "Setup saved for " + engine.MODE_INFO[eng["mode"]]["label"] + ".",
                })
                return
            self._json({
                "error": "Setup is marked complete only after the configuration is saved.",
                "setup_complete": setup_complete(),
            }, 409)
            return
        if path == "/api/ai/settings":
            self._ai_save_settings(data)
            return
        if path == "/api/ai/test":
            self._ai_test(data)
            return
        if path == "/api/ai/connection":
            self._ai_connection(data)
            return
        if path == "/api/ai/models":
            self._ai_models(data)
            return
        if path == "/api/ai/chat":
            self._ai_chat(data, suggest=False)
            return
        if path == "/api/ai/suggest":
            self._ai_chat(data, suggest=True)
            return
        if path == "/api/responder/settings":
            self._responder_settings(data)
            return
        if path == "/api/responder/mode":
            self._responder_mode(data)
            return
        if path == "/api/responder/off":
            self._responder_off()
            return
        if path == "/api/responder/simulate":
            self._responder_simulate(data)
            return
        if path == "/api/backup/preview":
            name = str(data.get("name", ""))
            if not name.startswith("direwolf.conf."):
                self._json({"error": "Could not preview backup: the selected name is not a direwolf.conf backup. Choose one of the timestamped direwolf.conf backups listed on the Configuration page."}, 400)
                return
            ok, text = system.read_backup(name)
            if not ok:
                self._json({"error": text}, 400)
                return
            exists, current, err = system.read_conf()
            if err:
                self._json({"error": err}, 500)
                return
            self._json({
                "content": conf.mask_iglogin(text),
                "masked": True,
                "diff": conf.unified_diff(conf.mask_iglogin(current), conf.mask_iglogin(text), conf_path()),
                "issues": [i.as_dict() for i in conf.validate(text)],
            })
            return
        self._json({"error": f"PacketBeam has no API endpoint {self.command} {path}. Reload the page; the browser may be showing an older version of the dashboard."}, 404)

    def _static(self, name: str, content_type: str) -> None:
        """Serve a file from the static directory, refusing paths outside it."""
        target = (STATIC / name).resolve()
        if STATIC.resolve() not in target.parents and target != STATIC.resolve():
            self._send(404, b"PacketBeam could not find the requested page or file. Go to the dashboard home page and reload it.\n", "text/plain; charset=utf-8")
            return
        if not target.is_file():
            self._send(404, b"PacketBeam could not find the requested page or file. Go to the dashboard home page and reload it.\n", "text/plain; charset=utf-8")
            return
        self._send(200, target.read_bytes(), content_type)

    def _cross_site_login(self) -> bool:
        """Reject a sign-in sent by a page on another site (login CSRF)."""
        site = self.headers.get("Sec-Fetch-Site", "").strip().lower()
        if site and site not in {"same-origin", "none"}:
            return True
        origin = self.headers.get("Origin", "").strip()
        if origin and origin.lower() != "null":
            host = self.headers.get("Host", "").strip().lower()
            try:
                origin_host = urlsplit(origin).netloc.lower()
            except ValueError:
                return True
            return not host or origin_host != host
        return origin.lower() == "null"

    def _login(self) -> None:
        """Verify the dashboard password and issue a new session cookie."""
        if self._cross_site_login():
            self._json({"error": "Sign in from the dashboard page itself."}, 403)
            return
        ip = self._peer()
        if limiter.blocked(ip):
            self._json({"error": "Too many failed sign-in attempts. Wait five minutes and try again."}, 429)
            return
        data = self._read_json()
        if data is None:
            return
        self._login_checked(data, ip)

    def _login_checked(self, data: dict, ip: str) -> None:
        with auth_lock:
            if limiter.blocked(ip):
                self._json({"error": "Too many failed sign-in attempts. Wait five minutes and try again."}, 429)
                return
            self._login_locked(data, ip)

    def _login_locked(self, data: dict, ip: str) -> None:
        password = str(data.get("password", ""))
        if len(password) > 256:
            limiter.fail(ip)
            self._json({"error": "That password is not correct."}, 401)
            return
        stored = settings.get("PASSWORD_HASH", "")
        if not stored or not verify_password(password, stored):
            limiter.fail(ip)
            time.sleep(0.4)
            self._json({"error": "That password is not correct."}, 401)
            return
        limiter.clear(ip)
        sessions.drop(self._cookie_token())
        token, csrf = sessions.create()
        cookie = f"dwctl_session={token}; HttpOnly; SameSite=Strict; Path=/"
        required = must_change_password()
        payload = {"ok": True, "csrf": csrf, "must_change_password": required}
        if not required:
            payload["setup_complete"] = setup_complete()
        self._json(payload, headers={"Set-Cookie": cookie})

    def _engine_save(self, data: dict) -> None:
        """Save the per-machine packet engine setting without touching any serial port."""
        try:
            saved = engine.save_settings(STATE_DIR, data)
        except engine.EngineError as exc:
            self._json({"error": str(exc)}, 400)
            return
        except OSError as exc:
            self._json({"error": errors.describe(f"Could not save the packet engine settings in {STATE_DIR}", exc, errors.LOG_HINT)}, 500)
            return
        payload = engine_payload()
        mode_label = engine.MODE_INFO[saved["mode"]]["label"]
        note = f"Packet engine saved: {mode_label}."
        if saved["mode"] != "direwolf":
            state = system.unit_state()
            if state["running"]:
                note += " Dire Wolf is still running and was not stopped automatically. Stop it from the Status page when you are ready."
        payload["ok"] = True
        payload["message"] = note
        self._json(payload)

    def _engine_enter_kiss(self, data: dict) -> None:
        """Explicit, opt-in helper to send KISS ON / RESTART to a serial TNC."""
        if data.get("confirm") is not True:
            self._json({"error": "Confirm this action first before sending KISS ON / RESTART to the serial TNC."}, 400)
            return
        eng = engine.load_settings(STATE_DIR)
        if eng["mode"] != "serial_tnc":
            self._json({"error": "Switch the packet engine to Radio's built-in TNC before using the Enter KISS mode helper."}, 409)
            return
        if not eng.get("kiss_helper_enabled"):
            self._json({"error": "The manual Enter KISS mode helper is turned off by default. Enable it in the Packet engine settings first."}, 409)
            return
        try:
            ok, msg = engine.enter_kiss_mode(eng["serial_device"], eng["baud"], eng["radio_model"])
        except engine.EngineError as exc:
            self._json({"error": str(exc)}, 400)
            return
        self._json({"ok": ok, "message": msg} if ok else {"ok": False, "error": msg, "message": msg}, 200 if ok else 409)

    def _service(self, data: dict) -> None:
        """Run a confirmed start, stop, or restart action for Dire Wolf."""
        action = str(data.get("action", ""))
        if action not in {"start", "stop", "restart"}:
            self._json({"error": "Choose start, stop, or restart."}, 400)
            return
        if data.get("confirm") is not True:
            self._json({"error": "Confirm the action first. Starting or restarting Dire Wolf can key the radio."}, 400)
            return
        eng = engine.load_settings(STATE_DIR)
        if action in {"start", "restart"} and eng["mode"] != "direwolf":
            mode_label = engine.MODE_INFO[eng["mode"]]["label"]
            self._json({
                "error": f"Dire Wolf is not used in {mode_label} mode, so it was not {action}ed. "
                         "Switch the Packet engine to Dire Wolf on the Status page if you want to run Dire Wolf.",
            }, 409)
            return
        state = system.unit_state()
        if not state["installed"]:
            self._json({"error": "Dire Wolf is not installed on this machine, so the dashboard cannot control it. Install it with: sudo apt install direwolf"}, 409)
            return
        if action in {"start", "restart"}:
            problem = start_problem()
            if problem:
                verb = "started" if action == "start" else "restarted"
                self._json({"error": f"Dire Wolf was not {verb}. " + problem}, 409)
                return
            warning = serial_warning()
            if warning and data.get("confirm_serial") is not True:
                self._json({"error": warning, "needs_serial_confirm": True}, 409)
                return
        ok, message = system.service_action(action)
        if ok and action in {"start", "restart"}:
            failure = wait_for_start_failure()
            if failure:
                ok, message = False, failure
        payload = status_payload()
        payload["ok"] = ok
        if ok:
            payload["message"] = {"start": "Dire Wolf started.", "restart": "Dire Wolf restarted.", "stop": "Dire Wolf stopped."}[action]
        elif "then stopped with an error" in message:
            payload["message"] = message
        else:
            payload["message"] = friendly_service_error(message)
        self._json(payload, 200 if ok else 500)

    def _proposed_content(self, data: dict, current: str) -> tuple[str | None, str | None]:
        """Extract proposed configuration text, restoring the saved passcode if the user left its mask unchanged."""
        if "content" in data:
            content = data.get("content")
            if not isinstance(content, str):
                return None, "Configuration content must be text."
            if "********" in conf.mask_iglogin(content) and re.search(r"(?im)^\s*IGLOGIN\s+\S+\s+\*{8}\s*$", content):
                # Masked passcode was left in place. Restore the saved passcode.
                content = restore_masked_passcode(content, current)
            return content, None
        return None, "No configuration content was provided."

    def _preview(self, data: dict) -> None:
        """Validate proposed configuration and return a diff with passcodes hidden. Nothing is saved."""
        exists, current, err = system.read_conf()
        if err:
            self._json({"error": friendly_conf_error(err)}, 500)
            return
        content, problem = self._proposed_content(data, current)
        if problem:
            self._json({"error": problem}, 400)
            return
        assert content is not None
        issues = conf.validate(content)
        self._json({
            "exists": exists,
            "diff": conf.unified_diff(conf.mask_iglogin(current), conf.mask_iglogin(content), conf_path()),
            "issues": [i.as_dict() for i in issues],
            "errors": sum(1 for i in issues if i.level == "error"),
            "unchanged": current == content,
        })

    def _save(self, data: dict) -> None:
        """Save a confirmed, valid configuration through the backup-creating helper.

        Saving records that setup is complete but never restarts Dire Wolf.
        """
        if data.get("confirm") is not True:
            self._json({"error": "Review the diff and confirm the save."}, 400)
            return
        exists, current, err = system.read_conf()
        if err:
            self._json({"error": friendly_conf_error(err)}, 500)
            return
        content, problem = self._proposed_content(data, current)
        if problem:
            self._json({"error": problem}, 400)
            return
        assert content is not None
        issues = conf.validate(content)
        if any(i.level == "error" for i in issues):
            self._json({
                "error": f"The proposed configuration for {conf_path()} has errors, so it was not saved. Correct the lines listed below and preview it again.",
                "issues": [i.as_dict() for i in issues],
            }, 400)
            return
        ok, message = system.write_conf(content)
        if not ok:
            self._json({"error": friendly_conf_error(message)}, 500)
            return
        mark_setup_complete()
        state = system.unit_state()
        if state["running"]:
            saved_message = "Saved. Dire Wolf is running, so restart it when you are ready for the change to take effect. Saving did not restart it."
        elif not state["installed"]:
            saved_message = "Saved. Dire Wolf isn't installed on this machine, so nothing was started. Install it by running the PacketBeam installer again, or with: sudo apt install direwolf"
        else:
            saved_message = "Saved. Dire Wolf is not running, so the change will be used the next time it starts."
        self._json({
            "ok": True,
            "backup": message,
            "setup_complete": True,
            "restart_needed": bool(state["running"]),
            "message": saved_message,
            "issues": [i.as_dict() for i in issues],
        })

    def _forms_preview(self, data: dict) -> None:
        """Turn form or wizard values into a proposed configuration without saving it.

        Each replacement must be a single line so a form value cannot add extra directives.
        """
        exists, current, err = system.read_conf()
        if err:
            self._json({"error": friendly_conf_error(err)}, 500)
            return
        lines = data.get("lines")
        if not isinstance(lines, dict):
            self._json({"error": "No form lines were provided."}, 400)
            return
        replacements: dict[str, list[str] | None] = {}
        for key, value in lines.items():
            directive = str(key).upper()
            if directive not in conf.KNOWN_DIRECTIVES:
                self._json({"error": f"{directive} is not a directive this form can change."}, 400)
                return
            if value is None:
                replacements[directive] = None
            elif isinstance(value, list) and all(isinstance(v, str) for v in value):
                if any(has_line_break(v) for v in value):
                    self._json({"error": "A form line cannot contain a line break."}, 400)
                    return
                replacements[directive] = value
            elif isinstance(value, str):
                if has_line_break(value):
                    self._json({"error": "A form line cannot contain a line break."}, 400)
                    return
                replacements[directive] = [value] if value.strip() else None
            else:
                self._json({"error": f"Invalid value for {directive}."}, 400)
                return
        starter = not exists
        if starter:
            # No file yet: build a complete starter configuration instead of a few loose lines.
            if not replacements.get("ADEVICE"):
                # The wizard sent no sound device, for example because Next was pressed before the list loaded.
                audio = suggested_audio()
                if audio:
                    replacements["ADEVICE"] = ["ADEVICE " + audio]
            base, problem = starter_from_lines(replacements)
            if problem:
                self._json({"error": problem}, 400)
                return
            replacements = {k: v for k, v in replacements.items() if k not in {"MYCALL", "MODEM", "ADEVICE", "PTT"}}
            proposed = conf.replace_directives(base, replacements) if replacements else base
        else:
            proposed = conf.replace_directives(current, replacements)
        if "IGLOGIN" in replacements and replacements["IGLOGIN"]:
            proposed = restore_masked_passcode(proposed, current)
        issues = conf.validate(proposed)
        self._json({
            "exists": exists,
            "starter": starter,
            "content": conf.mask_iglogin(proposed),
            "diff": conf.unified_diff(conf.mask_iglogin(current), conf.mask_iglogin(proposed), conf_path()),
            "issues": [i.as_dict() for i in issues],
            "errors": sum(1 for i in issues if i.level == "error"),
            "unchanged": current == proposed,
        })

    def _starter(self, data: dict) -> None:
        """Return a starter configuration for the Generate starter config button. Nothing is saved."""
        exists, current, err = system.read_conf()
        if err:
            self._json({"error": friendly_conf_error(err)}, 500)
            return
        values = {}
        for key in ("mycall", "modem", "audio", "ptt"):
            value = data.get(key, "")
            if value is None:
                value = ""
            if not isinstance(value, str) or has_line_break(value) or "\x00" in value:
                self._json({"error": "Starter settings must be single lines of text."}, 400)
                return
            values[key] = value.strip()
        if not values["audio"]:
            values["audio"] = suggested_audio()
        problem = starter_problem(values["mycall"], values["modem"])
        if problem:
            self._json({"error": problem}, 400)
            return
        content = conf.starter_config(values["mycall"], values["modem"], values["audio"], values["ptt"])
        issues = conf.validate(content)
        self._json({
            "exists": exists,
            "content": content,
            "diff": conf.unified_diff(conf.mask_iglogin(current), content, conf_path()),
            "issues": [i.as_dict() for i in issues],
            "errors": sum(1 for i in issues if i.level == "error"),
        })

    def _send_packet(self, data: dict) -> None:
        """Encode an explicitly authorized packet and deliver it to the local Dire Wolf KISS port.

        A successful response means only that Dire Wolf received the frame, not that
        another radio station received it.
        """
        if data.get("authorize_transmission") is not True:
            self._json({"error": "Sending was not authorized. Check the box that says you are authorizing an on-air transmission."}, 400)
            return
        eng = engine.load_settings(STATE_DIR)
        if eng["mode"] == "none":
            self._json({"error": "Packet engine is set to None / monitor only, so sending is disabled. Nothing was sent."}, 409)
            return
        if eng["mode"] == "serial_tnc":
            self._json({
                "error": "This machine is set to Radio's built-in TNC (KISS over serial), where LinBPQ owns the serial port. "
                         "PacketBeam does not open the serial port directly so it will not fight LinBPQ for the radio. "
                         "Send packets through LinBPQ's web interface or terminal instead. Nothing was sent.",
            }, 409)
            return
        state = system.unit_state()
        if not state["running"]:
            self._json({"error": "Dire Wolf is not running, so nothing was sent. Start Dire Wolf on the Status page after confirming that it is safe to transmit."}, 409)
            return
        exists, current, err = system.read_conf()
        if err:
            self._json({"error": friendly_conf_error(err)}, 500)
            return
        port = conf.kiss_port(current)
        if port == 0:
            self._json({"error": "KISS TCP is disabled in direwolf.conf (KISSPORT 0), so the dashboard cannot send packets. Set KISSPORT to an available port such as 8001, save, and restart Dire Wolf when you are ready."}, 409)
            return
        kind = str(data.get("kind", "packet"))
        if kind == "test":
            # Build the test frame here so its source always comes from the saved MYCALL.
            problem = conf.transmit_call_problem(current if exists else "")
            if problem:
                self._json({"error": problem + " Nothing was sent."}, 409)
                return
        try:
            if kind == "test":
                source = conf.active_directives(current)["MYCALL"][0]["args"][0].strip().upper()
                dest = str(data.get("dest", "TEST")).strip().upper() or "TEST"
                body = str(data.get("text", "")).strip() or f"TEST de {source}"
                if len(body) > 67 or any(ord(ch) < 32 or ord(ch) > 126 for ch in body):
                    raise ax25.PacketError("The test text must be 1 to 67 printable ASCII characters on one line.")
                path = []
                info = body
                frame = ax25.ui_frame(source, dest, path, info)
            elif kind == "message":
                source = str(data.get("source", "")).strip()
                dest = str(data.get("dest", "APDW18")).strip() or "APDW18"
                path = [p.strip() for p in str(data.get("path", "WIDE1-1")).split(",") if p.strip()]
                addressee = str(data.get("addressee", ""))
                text = str(data.get("text", ""))
                msgid = str(data.get("msgid", "")).strip() or None
                info = ax25.aprs_message_info(addressee, text, msgid)
                frame = ax25.ui_frame(source, dest, path, info)
            else:
                source, dest, path, info = ax25.parse_tnc2(str(data.get("packet", "")))
                frame = ax25.ui_frame(source, dest, path, info)
            channel = 0 if kind == "test" else int(data.get("channel", 0) or 0)
            payload = ax25.kiss_wrap(frame, channel)
        except (ax25.PacketError, ValueError) as exc:
            self._json({"error": errors.describe("Could not build the packet, so nothing was sent", exc,
                                                  "Check the callsigns, path, channel and message text.")}, 400)
            return
        problem = conf.transmit_call_problem(current if exists else "")
        if not problem and conf.is_placeholder_call(source):
            problem = "The packet's source callsign is empty or the placeholder N0CALL. Use your own callsign."
        if problem:
            self._json({"error": problem + " Nothing was sent."}, 409)
            return
        if not any(item["args"] for item in conf.active_directives(current if exists else "").get("PTT", [])):
            self._json({"error": "No active PTT line is set in direwolf.conf, so nothing was sent. Add a PTT line for your radio interface on the Configuration page and save it."}, 409)
            return
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                sock.sendall(payload)
        except OSError as exc:
            self._json({"error": errors.describe(
                f"Could not deliver the packet to Dire Wolf's KISS port 127.0.0.1:{port}", exc,
                "Check Dire Wolf with: journalctl -u direwolf") +
                " Check the Dire Wolf log before sending again, to avoid transmitting the same packet twice."}, 502)
            return
        self._json({"ok": True, "message": f"The frame was handed to Dire Wolf on KISS port {port}."})

    def _change_password(self, data: dict) -> None:
        """Verify and replace the dashboard password, then replace every session with one new session."""
        ip = self._peer()
        if self._cross_site_login():
            self._json({"error": "Change the password from the dashboard page itself."}, 403)
            return
        if password_limiter.blocked(ip) or limiter.blocked(ip):
            self._json({"error": "Too many failed password attempts. Wait five minutes and try again."}, 429)
            return
        current = data.get("current", "")
        new = data.get("new", "")
        confirm = data.get("confirm")
        if not isinstance(current, str) or not verify_password(current, settings.get("PASSWORD_HASH", "")):
            password_limiter.fail(ip)
            self._json({"error": "The current password is not correct."}, 403)
            return
        exists, text, err = system.read_conf()
        problem = password_problem(new, password_identities(text if exists and not err else ""))
        if not problem and not isinstance(confirm, str):
            problem = "Confirm the new password."
        if not problem and confirm != new:
            problem = "The new passwords do not match."
        if not problem and new == current:
            problem = "Choose a password different from the current password."
        if problem:
            password_limiter.fail(ip)
            self._json({"error": problem}, 400)
            return
        hashed = hash_password(new)
        proc = system.run(["sudo", "-n", system.HELPER, "update-hash"], input_text=hashed + "\n")
        if proc.returncode != 0:
            self._json({"error": errors.end(
                f"Could not save the dashboard password to {ENV_PATH}: " +
                (proc.stderr or f"the PacketBeam helper {system.HELPER} exited with code {proc.returncode} without an error message").strip()
            ) + " Ask an administrator to run: sudo packetbeam set-password"}, 500)
            return
        settings["PASSWORD_HASH"] = hashed
        settings.pop("must_change_password", None)
        settings["MUST_CHANGE_PASSWORD"] = "0"
        password_limiter.clear(ip)
        limiter.clear(ip)
        sessions.drop_all()
        token, csrf = sessions.create()
        self._json(
            {"ok": True, "csrf": csrf, "must_change_password": False, "message": "Password updated."},
            headers={"Set-Cookie": f"dwctl_session={token}; HttpOnly; SameSite=Strict; Path=/"},
        )

    def _events(self) -> None:
        """Limit concurrent live log streams and release the slot when the stream ends."""
        if not sse_slots.acquire(blocking=False):
            self._json({"error": "Too many live log connections are open. Close another tab and try again."}, 429)
            return
        try:
            self._events_open()
        finally:
            sse_slots.release()

    def _events_open(self) -> None:
        """Send Server-Sent Events headers and begin streaming Dire Wolf logs."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        stop = threading.Event()
        try:
            self._stream_logs(stop)
        except (BrokenPipeError, ConnectionResetError):
            stop.set()

    def _stream_logs(self, stop: threading.Event) -> None:
        """Forward recent and new Dire Wolf journal lines to the browser.

        The journalctl child process is stopped when the browser disconnects.
        """
        import subprocess
        eng = engine.load_settings(STATE_DIR)
        journal_unit = "linbpq" if eng["mode"] == "serial_tnc" else "direwolf"
        proc = subprocess.Popen(
            ["journalctl", "-u", journal_unit, "-f", "-n", "80", "-o", "short-iso", "--no-pager"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        try:
            assert proc.stdout is not None
            self.wfile.write(b"event: hello\ndata: {\"ok\":true}\n\n")
            self.wfile.flush()
            last_beat = time.time()
            while not stop.is_set():
                # Wake up regularly even when Dire Wolf is quiet, so a closed browser
                # tab is noticed by the keepalive and its connection slot is released.
                ready, _, _ = select.select([proc.stdout], [], [], 15)
                if not ready:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    last_beat = time.time()
                    continue
                line = proc.stdout.readline()
                if line == "":
                    if proc.poll() is not None:
                        break
                    continue
                payload = classify_log(line.rstrip("\n"))
                blob = json.dumps(payload)
                self.wfile.write(f"data: {blob}\n\n".encode("utf-8"))
                self.wfile.flush()
                if time.time() - last_beat > 15:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    last_beat = time.time()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except Exception:
                proc.kill()
                proc.wait()
            if proc.stdout is not None:
                proc.stdout.close()


    # ------------------------------------------------------------ AI helper

    def _ai_save_settings(self, data: dict) -> None:
        """Save AI helper settings. The optional token is stored separately and never returned."""
        with ai_settings_lock:
            self._ai_save_settings_locked(data)

    def _ai_save_settings_locked(self, data: dict) -> None:
        current = ai.load_settings(STATE_DIR)
        try:
            values = ai.validate_settings(data, current)
            if "openai" in data or "api_key" in data:
                raise ai.AIError("The AI settings were not saved: API keys belong to a connection. "
                                 "Use Add connection or Edit in the AI helper settings.", 400)
            cloud_ai.check_no_api_key(values)
            if cloud_ai.active(values) and values["enabled"]:
                cloud_ai.validate_ready(values)
            token_change = None
            if data.get("clear_token") is True:
                token_change = ""
            elif isinstance(data.get("token"), str) and data["token"].strip():
                token_change = data["token"].strip()
            if token_change is not None:
                ai.save_token(STATE_DIR, token_change)
            ai.save_settings(STATE_DIR, values)
        except ai.AIError as exc:
            self._json({"error": exc.message}, exc.status)
            return
        except OSError as exc:
            self._json({"error": errors.describe(f"Could not save the AI settings in {STATE_DIR}", exc, errors.LOG_HINT)}, 500)
            return
        payload = ai_settings_payload()
        payload["ok"] = True
        payload["message"] = "AI helper settings saved."
        self._json(payload)

    def _ai_connection(self, data: dict) -> None:
        """Add, edit or remove an OpenAI-compatible connection and its key."""
        with ai_settings_lock:
            try:
                action = data.get("action")
                result: dict = {"ok": True}
                if action == "save":
                    cid, warning = cloud_ai.save_connection(STATE_DIR, data)
                    result.update(connection_id=cid, message="AI connection saved." + (" " + warning if warning else ""),
                                  warning=warning)
                elif action == "delete":
                    removed = cloud_ai.delete_connection(STATE_DIR, data.get("id"))
                    result["message"] = f"Removed the AI connection {removed['name']} and its saved API key."
                    if removed["was_active"]:
                        result["message"] += " It was the active AI source, so the AI helper is now turned off."
                elif action == "remove-key":
                    settings = ai.load_settings(STATE_DIR)
                    connection = cloud_ai.find(settings, data.get("id"))
                    if connection["id"] in cloud_ai.read_keys():
                        cloud_ai.update_key(connection, "remove")
                    result["message"] = f"API key for {connection['name']} removed."
                else:
                    raise ai.AIError("Could not change the AI connection: unknown action. Reload the page and try again.", 400)
            except ai.AIError as exc:
                self._json({"error": exc.message}, exc.status)
                return
        result.update(ai_settings_payload())
        self._json(result)

    def _ai_provider_request(self, data: dict) -> tuple[dict, str, dict]:
        settings = ai.load_settings(STATE_DIR)
        incoming = data.get("connection")
        if incoming is None:
            connection = cloud_ai.selected(settings)
        else:
            if not isinstance(incoming, dict):
                raise ai.AIError("The AI connection is not valid. Reload the page and try again.", 400)
            incoming = dict(incoming)
            if not incoming.get("name"):
                incoming["name"] = "this connection"
            if incoming.get("id"):
                cloud_ai.find(settings, incoming["id"])
            connection = cloud_ai.clean_connection(incoming)
        typed = data.get("api_key")
        if isinstance(typed, str):
            typed = typed.strip()
        if typed not in (None, ""):
            typed = cloud_ai.validate_key(typed)
        cloud_ai.check_no_api_key(connection, [typed] if typed else [])
        key = cloud_ai.require_key(connection, typed or None, remove=data.get("remove_key") is True)
        return connection, key, settings

    def _ai_models(self, data: dict) -> None:
        try:
            connection, key, settings = self._ai_provider_request(data)
            models = cloud_ai.list_models(connection["preset"], connection["url"], key,
                                          timeout=settings["timeout"], label=connection["name"])
        except ai.AIError as exc:
            self._json({"ok": False, "message": exc.message})
            return
        label = connection["name"]
        if models:
            message = f"Loaded {len(models)} model(s) from {label}. Search the list or type a model name."
        else:
            message = f"{label} at {connection['url']} answered, but returned no chat models. Type a model name or check the provider."
        self._json({"ok": True, "models": models, "message": message})


    def _ai_test(self, data: dict) -> None:
        """Test an Ollama address. Uses the typed address, or the saved one."""
        if data.get("provider") == "openai-compatible":
            try:
                connection, key, current = self._ai_provider_request(data)
                if not ai_limiter.allow():
                    raise ai.AIError("The AI helper has handled many requests recently. Wait a few minutes and test the connection again.", 429)
                result = cloud_ai.test_connection(connection["preset"], connection["url"], key,
                                                  connection["model"], current["timeout"], label=connection["name"])
            except ai.AIError as exc:
                result = {"ok": False, "reachable": False, "message": exc.message}
            self._json(result)
            return
        url = data.get("url") if isinstance(data.get("url"), str) and data.get("url").strip() else ai.load_settings(STATE_DIR)["url"]
        if isinstance(data.get("token"), str) and data["token"].strip():
            token = data["token"].strip()
        elif data.get("clear_token") is True:
            token = ""
        else:
            token = ai.load_token(STATE_DIR)
        result = ai.probe(url, token, details=True)
        model = data.get("model") if isinstance(data.get("model"), str) else ai.load_settings(STATE_DIR)["model"]
        if result.get("ok") and model and model not in {m["name"] for m in result["models"]}:
            result["model_missing"] = True
            result["message"] += f" The selected model {model} is not installed there."
        self._json(result)

    def _ai_chat(self, data: dict, suggest: bool) -> None:
        """Stream an AI answer as Server-Sent Events. This never changes anything."""
        settings = ai.load_settings(STATE_DIR)
        if not settings["enabled"]:
            self._json({"error": "The AI helper is turned off. Turn it on in the AI helper settings."}, 409)
            return
        use_cloud = cloud_ai.active(settings)
        try:
            if use_cloud:
                cloud_ai.validate_ready(settings)
                connection = cloud_ai.selected(settings)
                settings = dict(settings, model=connection["model"],
                                _cloud_key=cloud_ai.require_key(connection))
                target = cloud_ai.resolve(connection["preset"], connection["url"], settings["_cloud_key"],
                                          label=connection["name"])
            else:
                if not settings["model"]:
                    raise ai.AIError("Choose a model in the AI helper settings first.", 409)
                target = ai.check_url(settings["url"])
        except ai.AIError as exc:
            self._json({"error": exc.message}, exc.status)
            return
        messages = build_ai_messages(data, suggest)
        if isinstance(messages, str):
            self._json({"error": messages}, 400)
            return
        if not ai_limiter.allow():
            self._json({"error": "The AI helper has answered many questions recently. Wait a few minutes and try again."}, 429)
            return
        if not ai_slots.acquire(blocking=False):
            self._json({"error": "The AI helper is already answering. Wait for it to finish."}, 429)
            return
        try:
            show_thinking = not suggest and str(data.get("kind", "chat")) == "chat"
            self._ai_stream(target, settings, messages, suggest, show_thinking=show_thinking)
        finally:
            ai_slots.release()

    def _ai_stream(self, target: dict, settings: dict, messages: list[dict], suggest: bool,
                   show_thinking: bool = False) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()

        def event(name: str, payload: dict) -> None:
            self.wfile.write(f"event: {name}\ndata: {json.dumps(payload)}\n\n".encode("utf-8"))
            self.wfile.flush()

        answer = []
        try:
            event("start", {"model": settings["model"]})
            think = settings.get("thinking") is True

            def reasoning(piece: str) -> None:
                event("thinking", {"text": piece})

            provider = cloud_ai if cloud_ai.active(settings) else ai
            token = settings.get("_cloud_key", "") if cloud_ai.active(settings) else ai.load_token(STATE_DIR)
            stream = provider.chat_stream(target, settings["model"], messages, token,
                                          float(settings["timeout"]), think=think,
                                          on_thinking=reasoning if think and show_thinking else None)
            try:
                for piece in stream:
                    answer.append(piece)
                    event("token", {"text": piece})
            finally:
                close = getattr(stream, "close", None)
                if close is not None:
                    close()
            done: dict = {"ok": True}
            if suggest:
                done.update(suggestion_preview("".join(answer)))
            event("done", done)
        except ai.AIError as exc:
            try:
                event("error", {"error": errors.api_message(exc.message, 500, "POST", urlparse(self.path).path,
                                                            getattr(self, "_request_secrets", ()))})
            except OSError:
                pass
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            message = errors.unexpected(f"The AI helper failed while reading an answer from {target['url']}", exc,
                                        getattr(self, "_request_secrets", ()))
            errors.log_unexpected(message, exc)
            try:
                event("error", {"error": message})
            except OSError:
                pass

    # ------------------------------------------------------------ on-air responder

    def _responder_settings(self, data: dict) -> None:
        """Save responder settings. The mode is changed only through the mode endpoint."""
        try:
            get_responder().update_settings(data)
        except responder.ResponderError as exc:
            self._json({"error": str(exc)}, 400)
            return
        except OSError as exc:
            self._json({"error": errors.describe(f"Could not save the responder settings in {STATE_DIR}", exc, errors.LOG_HINT)}, 500)
            return
        payload = responder_status()
        payload["message"] = "Responder settings saved."
        self._json(payload)

    def _responder_mode(self, data: dict) -> None:
        """Change the responder mode. Live requires the typed confirmation."""
        wanted = str(data.get("mode", "")).strip().lower()
        if wanted == "live":
            eng = engine.load_settings(STATE_DIR)
            if eng["mode"] == "none":
                self._json({"error": "Packet engine is set to None / monitor only, so the on-air responder cannot go Live."}, 409)
                return
            if eng["mode"] == "serial_tnc":
                self._json({
                    "error": "The built-in on-air responder sends through Dire Wolf's KISS TCP port and cannot share the serial port with LinBPQ in Radio's built-in TNC mode. "
                             "Keep the responder Off or in Dry-run mode.",
                }, 409)
                return
        try:
            get_responder().set_mode(str(data.get("mode", "")), str(data.get("confirmation", "")))
        except responder.ResponderError as exc:
            self._json({"error": str(exc)}, 400)
            return
        payload = responder_status()
        payload["message"] = "Responder mode: " + payload["settings"]["mode"] + "."
        self._json(payload)

    def _responder_off(self) -> None:
        """Kill switch: turn the responder off."""
        get_responder().set_mode("off")
        payload = responder_status()
        payload["message"] = "The responder is off."
        self._json(payload)

    def _responder_simulate(self, data: dict) -> None:
        """Run a typed message through the responder. Never transmits."""
        try:
            entry = get_responder().simulate(str(data.get("source", "")), str(data.get("text", "")), str(data.get("msgid", "")))
        except responder.ResponderError as exc:
            self._json({"error": str(exc)}, 400)
            return
        payload = responder_status()
        payload["entry"] = entry
        self._json(payload)

    # ------------------------------------------------------------ LinBPQ and BBS station

    def _linbpq_service(self, data: dict) -> None:
        """Run a confirmed start, stop, or restart action for LinBPQ."""
        action = str(data.get("action", ""))
        if action not in {"start", "stop", "restart"}:
            self._json({"error": "Choose start, stop, or restart."}, 400)
            return
        if data.get("confirm") is not True:
            self._json({"error": "Confirm the action first. LinBPQ can make Dire Wolf transmit if Dire Wolf is running."}, 400)
            return
        state = system.linbpq_unit_state()
        if not state["unit_present"]:
            self._json({"error": "The LinBPQ service (linbpq.service) is not installed on this machine. Run PacketBeam's installer with sudo ./install.sh to install LinBPQ, or install LinBPQ yourself."}, 409)
            return
        ok, message = system.linbpq_service_action(action)
        payload = linbpq_payload()
        payload["ok"] = ok
        payload["message"] = message if ok else friendly_service_error(message, "LinBPQ")
        self._json(payload, 200 if ok else 500)

    def _bbs_preview(self, data: dict) -> None:
        """Build proposed Dire Wolf and LinBPQ configurations for a BBS station. Nothing is saved."""
        merged = dict(data) if isinstance(data, dict) else {}
        eng = engine.load_settings(STATE_DIR)
        merged.setdefault("engine", eng["mode"])
        if merged.get("engine") == "serial_tnc":
            merged.setdefault("serial_device", eng["serial_device"])
            merged.setdefault("serial_baud", str(eng["baud"]))
            merged.setdefault("radio_model", eng["radio_model"])
        try:
            station = bbs.validate_station(merged)
        except bbs.BBSError as exc:
            self._json({"error": str(exc)}, 400)
            return
        source, bpq_current, bpq_err = system.read_bpq()
        port_note = choose_free_http_port(station, merged, source)
        bpq = bbs.linbpq_proposal(station)
        if station["engine"] == "serial_tnc":
            dw_payload = {
                "skipped": True,
                "note": "Dire Wolf is not used in Radio's built-in TNC mode. LinBPQ talks directly to the serial KISS TNC.",
                "content": "",
                "diff": "",
                "issues": [],
            }
        else:
            exists, current, err = system.read_conf()
            if err:
                self._json({"error": friendly_conf_error(err)}, 500)
                return
            dw = bbs.direwolf_proposal(station, current)
            dw_payload = {
                "skipped": False,
                "content": dw,
                "diff": conf.unified_diff(conf.mask_iglogin(current), dw, conf_path()),
                "issues": [i.as_dict() for i in conf.validate(dw)],
            }
        self._json({
            "station": station,
            "direwolf": dw_payload,
            "linbpq": {
                "content": bpq,
                "source": source,
                "diff": conf.unified_diff(bbs.mask_secrets(bpq_current), bpq, "/opt/linbpq/bpq32.cfg"),
                "issues": bbs.validate_bpq(bpq),
                "error": bpq_err,
                "note": "The sysop password is filled in only on this machine when the configuration is applied."
                + (" " + port_note if port_note else ""),
                "http_port_note": port_note,
            },
        })

    def _bpq_content(self, data: dict, current: str) -> tuple[str | None, str | None]:
        content = data.get("content")
        if not isinstance(content, str):
            return None, "No configuration content was provided."
        restored, problem = bbs.restore_secrets(content, current)
        return restored, problem

    def _bpq_preview(self, data: dict) -> None:
        """Validate proposed LinBPQ configuration and return a diff with passwords hidden."""
        source, current, err = system.read_bpq()
        if err:
            self._json({"error": err}, 500)
            return
        content, problem = self._bpq_content(data, current)
        if problem:
            self._json({"error": problem}, 400)
            return
        issues = bbs.validate_bpq(content)
        self._json({
            "source": source,
            "diff": conf.unified_diff(bbs.mask_secrets(current), bbs.mask_secrets(content), "/opt/linbpq/bpq32.cfg"),
            "issues": issues,
            "errors": sum(1 for i in issues if i["level"] == "error"),
            "unchanged": current == content,
        })

    def _bpq_save(self, data: dict) -> None:
        """Save confirmed, valid LinBPQ configuration as the live bpq32.cfg, with a backup. Never starts LinBPQ."""
        if data.get("confirm") is not True:
            self._json({"error": "Review the diff and confirm the save."}, 400)
            return
        source, current, err = system.read_bpq()
        if err:
            self._json({"error": err}, 500)
            return
        content, problem = self._bpq_content(data, current)
        if problem:
            self._json({"error": problem}, 400)
            return
        issues = bbs.validate_bpq(content)
        if any(i["level"] == "error" for i in issues):
            self._json({"error": "The proposed LinBPQ configuration for /opt/linbpq/bpq32.cfg has errors, so it was not saved. Correct the problems listed below and preview it again.", "issues": issues}, 400)
            return
        ok, message = system.write_bpq(content)
        if not ok:
            self._json({"error": message}, 500)
            return
        state = system.linbpq_unit_state()
        self._json({
            "ok": True,
            "backup": message,
            "restart_needed": bool(state["running"]),
            "message": (
                "Saved as /opt/linbpq/bpq32.cfg. LinBPQ is running, so restart it when you are ready for the change to take effect. Saving did not restart it."
                if state["running"] else
                "Saved as /opt/linbpq/bpq32.cfg. LinBPQ is not running, so the change will be used the next time it starts."
            ),
        })

    def _bpq_forms_preview(self, data: dict) -> None:
        """Apply guided fields to bpq32.cfg and return a masked diff and validation issues. Nothing is saved."""
        source, current, err = system.read_bpq()
        if err:
            self._json({"error": err}, 500)
            return
        fields = data.get("fields")
        try:
            proposed = bbs.apply_bpq_fields(current, fields)
        except bbs.BBSError as exc:
            self._json({"error": str(exc)}, 400)
            return
        issues = bbs.validate_bpq(proposed)
        self._json({
            "source": source,
            "content": bbs.mask_secrets(proposed),
            "diff": conf.unified_diff(bbs.mask_secrets(current), bbs.mask_secrets(proposed), "/opt/linbpq/bpq32.cfg"),
            "issues": issues,
            "errors": sum(1 for i in issues if i["level"] == "error"),
            "unchanged": current == proposed,
        })

    def _bpq_backup_preview(self, data: dict) -> None:
        """Preview restoring one bpq32.cfg backup with passwords masked."""
        name = str(data.get("name", ""))
        if not name.startswith("bpq32.cfg."):
            self._json({"error": "Could not preview backup: the selected name is not a bpq32.cfg backup. Choose one of the timestamped bpq32.cfg backups listed on the BBS & Links page."}, 400)
            return
        ok, text = system.read_backup(name)
        if not ok:
            self._json({"error": text}, 400)
            return
        _, current, err = system.read_bpq()
        if err:
            self._json({"error": err}, 500)
            return
        self._json({
            "content": bbs.mask_secrets(text),
            "masked": True,
            "diff": conf.unified_diff(bbs.mask_secrets(current), bbs.mask_secrets(text), "/opt/linbpq/bpq32.cfg"),
            "issues": bbs.validate_bpq(text),
        })





LINE_BREAKS = "\n\r\x00\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"


def has_line_break(value: str) -> bool:
    """True if a single form line contains any character that starts a new line."""
    return any(ch in LINE_BREAKS for ch in value)


def recent_log_lines(count: int = 40) -> list[str]:
    """Return recent active packet service journal lines (Dire Wolf or LinBPQ) for the AI context. Read only."""
    eng = engine.load_settings(STATE_DIR)
    unit = "linbpq" if eng["mode"] == "serial_tnc" else "direwolf"
    proc = system.run(["journalctl", "-u", unit, "--no-pager", "-n", str(count), "-o", "short-iso"], timeout=8)
    if proc.returncode != 0:
        return []
    return [line for line in proc.stdout.splitlines() if line.strip()][-count:]


def station_context() -> str:
    """Collect the masked configuration, health results, and recent logs for the AI."""
    exists, text, err = system.read_conf()
    health = health_payload().get("checks", [])
    health = [c for c in health if c.get("name") != "AI helper"]
    return ai.build_context(text if exists and not err else "", health, recent_log_lines())


def ai_settings_payload() -> dict:
    values = ai.load_settings(STATE_DIR)
    values["token_set"] = ai.token_set(STATE_DIR)
    values["default_url"] = ai.DEFAULT_URL
    values.setdefault("provider", "ollama")
    values.setdefault("active_connection", "")
    values.update(cloud_ai.public_connections(values))
    values["connection_presets"] = {name: {k: preset[k] for k in ("label", "url", "key_required")}
                                    for name, preset in cloud_ai.PRESETS.items()}
    return values


def ai_health_check() -> tuple:
    """Return (name, ok, detail, fix) describing the AI helper for the health check."""
    settings = ai.load_settings(STATE_DIR)
    if not settings["enabled"]:
        return ("AI helper", True, "Disabled. The AI helper is optional and turned off.", "")
    if cloud_ai.active(settings):
        # Health checks never send requests to an external AI provider.
        try:
            cloud_ai.validate_ready(settings)
            connection = cloud_ai.selected(settings)
        except ai.AIError as exc:
            return ("AI helper", False, exc.message, "Open AI helper and check the saved AI connections.")
        warning = cloud_ai.connection_warning(connection)
        detail = (f"Configured to use {connection['name']} at {connection['url']}, model {connection['model']}. "
                  "The health check does not contact this provider. Use Test connection on the AI helper page.")
        if warning:
            return ("AI helper", False, detail + " " + warning, "Edit the AI connection and use an https:// address.")
        return ("AI helper", True, detail, "")
    result = ai.probe(settings["url"], ai.load_token(STATE_DIR), timeout=5)
    if not result.get("reachable"):
        return ("AI helper", False, "Enabled, but Ollama is not reachable. " + result["message"],
                "Open AI helper, check the Ollama address, and use Test connection.")
    names = {m["name"] for m in result.get("models", [])}
    if not settings["model"] or settings["model"] not in names:
        chosen = settings["model"] or "(none)"
        return ("AI helper", False, f"Ollama is reachable, but the selected model {chosen} is missing.",
                "Open AI helper and choose one of the installed models.")
    return ("AI helper", True, f"Reachable. Ollama {result.get('version', '')}, model {settings['model']}.", "")


EXPLAIN_KINDS = {
    "health": "Explain this health check result. Say what it means, whether it matters, and how to fix it step by step.",
    "issue": "Explain this configuration check message from the editor. Say what is wrong and how to fix it.",
    "directive": "Explain this Dire Wolf configuration directive: what it does, common values, and anything a newcomer should be careful about.",
    "log": "Explain this Dire Wolf log or decoded packet line. Say what each part means.",
}

MAX_QUESTION = 2000
MAX_FOCUS = 1500


def build_ai_messages(data: dict, suggest: bool):
    """Build the chat messages, or return an error string."""
    context = station_context()
    system_text = ai.SYSTEM_PROMPT + "\n\n" + context
    if suggest:
        request = str(data.get("request", "")).strip()
        if not request:
            return "Describe the change you want first."
        if len(request) > MAX_QUESTION:
            return "That request is too long."
        return [
            {"role": "system", "content": system_text + "\n\n" + ai.SUGGEST_PROMPT},
            {"role": "user", "content": request},
        ]
    kind = str(data.get("kind", "chat"))
    messages = [{"role": "system", "content": system_text}]
    if kind in EXPLAIN_KINDS:
        focus = str(data.get("text", "")).strip()
        if not focus:
            return "There is nothing to explain."
        focus = ai.remove_passcodes(focus[:MAX_FOCUS])
        messages.append({"role": "user", "content": EXPLAIN_KINDS[kind] + "\n\n" + focus})
        return messages
    if kind != "chat":
        return "Unknown question type."
    history = data.get("history")
    if isinstance(history, list):
        for item in history[-8:]:
            if isinstance(item, dict) and item.get("role") in {"user", "assistant"} and isinstance(item.get("content"), str):
                messages.append({"role": item["role"], "content": ai.remove_passcodes(item["content"][:MAX_QUESTION])})
    question = str(data.get("message", "")).strip()
    if not question:
        return "Type a question first."
    if len(question) > MAX_QUESTION:
        return "That question is too long."
    messages.append({"role": "user", "content": question})
    return messages


def suggestion_preview(answer: str) -> dict:
    """Turn proposed lines in an AI answer into the normal validated diff preview.

    Nothing is saved. The user reviews the diff and saves it through the editor.
    """
    proposals = ai.parse_suggestion(answer, conf.KNOWN_DIRECTIVES)
    if not proposals:
        return {"proposed": False, "note": "The answer did not contain configuration lines, so there is nothing to preview."}
    exists, current, err = system.read_conf()
    if err:
        return {"proposed": False, "note": friendly_conf_error(err)}
    proposed = conf.replace_directives(current, proposals)
    issues = conf.validate(proposed)
    return {
        "proposed": True,
        "lines": [line for lines in proposals.values() for line in lines],
        "content": conf.mask_iglogin(proposed),
        "diff": conf.unified_diff(conf.mask_iglogin(current), conf.mask_iglogin(proposed), conf_path()),
        "issues": [i.as_dict() for i in issues],
        "errors": sum(1 for i in issues if i.level == "error"),
        "unchanged": current == proposed,
    }


_responder = None
_responder_lock = threading.Lock()


def station_identity() -> tuple[str, int]:
    """Return (MYCALL, KISS port) from the Dire Wolf configuration."""
    exists, text, err = system.read_conf()
    if not exists or err:
        return "", 8001
    mycall = ""
    for item in conf.active_directives(text).get("MYCALL", []):
        if item["args"]:
            mycall = item["args"][0]
            break
    return mycall, conf.kiss_port(text)


def get_responder():
    """Return the responder, creating it and starting its worker on first use."""
    global _responder
    with _responder_lock:
        if _responder is None:
            _responder = responder.Responder(
                STATE_DIR,
                station_identity,
                lambda: bool(system.unit_state().get("running")),
            )
            def station_problem() -> str:
                exists, text, err = system.read_conf()
                saved = text if exists and not err else ""
                problem = conf.transmit_call_problem(saved)
                if problem:
                    return problem
                if not devices.has_active_ptt(saved):
                    return ("No active PTT line is set in direwolf.conf, so the responder cannot transmit. "
                            "Add a PTT line for your radio interface on the Configuration page and save it.")
                return ""
            _responder.station_problem = station_problem
            if not os.environ.get("PACKETBEAM_NO_WORKER"):
                _responder.start()
        return _responder


def responder_status() -> dict:
    return get_responder().status()



def bpq_config_payload() -> dict:
    """Return masked bpq32.cfg, parsed guided fields, validation issues, and bpq32.cfg backups."""
    source, text, err = system.read_bpq()
    if err:
        return {"error": err, "source": "none", "content": "", "fields": bbs.parse_bpq(""), "issues": [], "backups": []}
    backups = [b for b in system.list_backups() if b.startswith("bpq32.cfg.")]
    return {
        "source": source,
        "path": "/opt/linbpq/bpq32.cfg",
        "content": bbs.mask_secrets(text),
        "fields": bbs.parse_bpq(text),
        "issues": bbs.validate_bpq(text),
        "backups": backups,
    }


def bbs_status_payload() -> dict:
    """Return read-only BBS, node, KISS link, heard stations, recent connects, and message counts."""
    bpq_state = linbpq_payload()
    dw_state = system.unit_state()
    _, bpq_text, bpq_err = system.read_bpq()
    parsed = bbs.parse_bpq(bpq_text if not bpq_err else "")
    _, dw_text, dw_err = system.read_conf()
    dw_kiss_port = conf.kiss_port(dw_text) if not dw_err and dw_text else 8001
    kiss_target = bbs.bpq_kiss_target(bpq_text) if not bpq_err and bpq_text else None
    stats = system.bbs_stats()
    activity = bbs.parse_direwolf_activity(recent_log_lines(250))
    freq = ""
    if parsed.get("ports"):
        for pt in parsed["ports"]:
            if pt.get("is_kiss") and pt.get("id"):
                m = re.search(r"\b(\d{2,4}\.\d{1,4})\b", pt["id"])
                if m:
                    freq = m.group(1)
                    break
    serial_kiss = next((pt for pt in (parsed.get("ports") or []) if pt.get("is_kiss") and pt.get("comport")), None)
    return {
        "linbpq": bpq_state,
        "direwolf_running": bool(dw_state.get("running")),
        "kiss_link": {
            "transport": "serial" if serial_kiss else "tcp",
            "serial_device": serial_kiss.get("comport", "") if serial_kiss else "",
            "serial_baud": serial_kiss.get("speed", "") if serial_kiss else "",
            "direwolf_port": dw_kiss_port,
            "bpq_target": f"{kiss_target[0]}:{kiss_target[1]}" if kiss_target else "",
            "ports_match": bool(serial_kiss or (kiss_target and kiss_target[1] == dw_kiss_port)),
            "tcp_established": bool(stats.get("kiss_tcp_established")),
        },
        "parsed": parsed,
        "mheard": bbs.parse_mheard(stats.get("mheard_raw", "")),
        "mail_count": int(stats.get("mail_count", 0)),
        "dirmes_present": bool(stats.get("dirmes_present", False)),
        "bbs_log": stats.get("bbs_log", []),
        "direwolf_activity": activity,
        "connect_help": bbs.connect_instructions(parsed, freq),
    }


def onair_test_payload() -> dict:
    """Return read-only pre-flight checks for the guided supervised on-air test checklist."""
    eng = engine.load_settings(STATE_DIR)
    dw_state = system.unit_state()
    bpq_state = system.linbpq_unit_state()
    exists, dw_text, dw_err = system.read_conf()
    directives = conf.active_directives(dw_text) if exists and not dw_err else {}
    mycall = directives.get("MYCALL", [{}])[0].get("args", [""])[0] if directives.get("MYCALL") else ""
    mycall_ready = not conf.transmit_call_problem(dw_text if exists and not dw_err else "")
    ptt_lines = [item["raw"] for item in directives.get("PTT", [])]
    adevice_lines = [item["raw"] for item in directives.get("ADEVICE", [])]
    kiss_port = conf.kiss_port(dw_text) if exists and not dw_err else 0
    _, bpq_text, bpq_err = system.read_bpq()
    parsed_bpq = bbs.parse_bpq(bpq_text if not bpq_err else "")
    txtail = parsed_bpq.get("kiss", {}).get("txtail", "")
    txtail_ok = txtail.isdigit() and int(txtail) >= 50
    dw_running = bool(dw_state.get("running"))
    return {
        "engine_mode": eng["mode"],
        "engine_label": engine.MODE_INFO[eng["mode"]]["label"],
        "direwolf_running": dw_running,
        "linbpq_running": bool(bpq_state.get("running")),
        "mycall": mycall,
        "mycall_ready": mycall_ready,
        "ptt_configured": bool(ptt_lines),
        "ptt_lines": ptt_lines,
        "adevice_configured": bool(adevice_lines),
        "kiss_port": kiss_port,
        "bpq_txtail": txtail,
        "bpq_txtail_ok": txtail_ok,
        "ready_to_transmit": bool(eng["mode"] == "direwolf" and dw_running and ptt_lines and mycall_ready and kiss_port > 0),
    }


def linbpq_payload() -> dict:
    """Collect LinBPQ status and its masked configuration for the Status page."""
    state = system.linbpq_unit_state()
    source, text, err = system.read_bpq()
    state["config_source"] = source
    state["config_error"] = err
    state["config"] = bbs.mask_secrets(text)
    state["config_path"] = "/opt/linbpq/bpq32.cfg"
    state["issues"] = bbs.validate_bpq(text) if text else []
    if not state["installed"]:
        state["summary"] = "LinBPQ is not installed on this machine."
    elif state["running"]:
        state["summary"] = "LinBPQ is running."
    else:
        state["summary"] = "LinBPQ is installed but not running."
    if source == "proposed":
        state["summary"] += " The prepared bpq32.cfg proposal is not active yet."
    return state


def linbpq_health_checks() -> list[tuple]:
    """Return health check rows for LinBPQ and its link to Dire Wolf or a serial KISS TNC."""
    rows = []
    eng = engine.load_settings(STATE_DIR)
    state = system.linbpq_unit_state()
    rows.append((
        "LinBPQ installed",
        state["installed"] and state["unit_present"],
        (f"Version {state['version']}. " if state["version"] else "") + (
            f"Service is {state['active_state']}, {state['enabled'] or 'unknown enable state'}." if state["unit_present"] else "No linbpq systemd unit was found."
        ) if state["installed"] else "LinBPQ was not found in /opt/linbpq.",
        "" if state["installed"] else "Install LinBPQ and leave it stopped until the station setup is approved.",
    ))
    source, bpq_text, bpq_err = system.read_bpq()
    target = bbs.bpq_kiss_target(bpq_text) if bpq_text else None
    if eng["mode"] == "serial_tnc":
        parsed = bbs.parse_bpq(bpq_text) if bpq_text else {}
        serial_ports = [pt for pt in parsed.get("ports", []) if pt.get("is_kiss") and pt.get("comport")]
        if serial_ports:
            pt = serial_ports[0]
            dev_ok, dev_msg = engine.device_status(pt["comport"])
            detail = f"LinBPQ is configured for serial KISS on {pt['comport']} at {pt.get('speed') or '?'} baud. {dev_msg}"
            fix = "" if dev_ok else "Connect the USB-serial adapter or update COMPORT on the BBS & Links page."
            rows.append(("LinBPQ serial KISS port", dev_ok, detail, fix))
        else:
            rows.append((
                "LinBPQ serial KISS port",
                True if not bpq_text else False,
                "No bpq32.cfg has been saved yet." if not bpq_text else "bpq32.cfg does not have a serial KISS port (COMPORT/SPEED) yet.",
                "Open BBS & Links (or the Setup wizard) to generate a serial KISS bpq32.cfg for this radio.",
            ))
    elif eng["mode"] == "direwolf":
        exists, dw_text, err = system.read_conf()
        kiss = conf.kiss_port(dw_text) if exists and not err else 8001
        rows.append((
            "Dire Wolf KISS port configured",
            kiss != 0,
            f"Dire Wolf KISS TCP port is {kiss}." if kiss else "KISSPORT is 0, so KISS TCP is disabled and LinBPQ cannot connect.",
            "" if kiss else "Set KISSPORT 8001 in direwolf.conf.",
        ))
        if state["running"]:
            if target:
                ok = system.tcp_reachable(target[0], target[1])
                detail = f"LinBPQ is running and Dire Wolf's KISS port {target[1]} is " + ("reachable." if ok else "not reachable. Is Dire Wolf running?")
            else:
                ok, detail = False, "LinBPQ is running, but its configuration has no KISS TCP port."
        else:
            ok = True
            detail = "LinBPQ is not running, so the KISS connection is not checked."
            if target:
                detail += f" It would connect to {target[0]} port {target[1]}" + ("." if target[1] == kiss else f", but Dire Wolf uses port {kiss}.")
                if target[1] != kiss:
                    ok = False
        rows.append(("LinBPQ KISS connection", ok, detail, "" if ok else "Start Dire Wolf first, and make sure both use the same KISS port."))
    listeners = {p["port"] for p in system.listening_ports()}
    wanted = []
    if bpq_text:
        kiss_port = target[1] if target else None
        wanted = [p for p in bbs.bpq_listen_ports(bpq_text) if p != kiss_port]
    conflicts = []
    if not state["running"]:
        conflicts = sorted({p for p in wanted if p in listeners})
    rows.append((
        "LinBPQ port conflicts",
        not conflicts,
        ("Ports LinBPQ will use: " + (", ".join(str(p) for p in sorted(set(wanted))) or "none found") + ".")
        + (" Already in use: " + ", ".join(str(p) for p in conflicts) + "." if conflicts else " None are in use by another program." if not state["running"] else " LinBPQ is running."),
        "Change the LinBPQ telnet or HTTP port, or stop the other program." if conflicts else "",
    ))
    return rows


def responder_health_check() -> tuple:
    """Return (name, ok, detail, fix) for the on-air responder."""
    status = get_responder().status()
    mode = status["settings"]["mode"]
    call = status["responder_call"] or "(no callsign)"
    if mode == "off":
        return ("On-air responder", True, "Off. The responder does not listen or reply.", "")
    if mode == "live":
        detail = f"LIVE: automatic replies to messages for {call} are transmitted."
        if not status["direwolf_running"]:
            return ("On-air responder", False, detail + " Dire Wolf is not running, so nothing can be sent.", "Start Dire Wolf, or turn the responder off.")
        return ("On-air responder", True, detail, "")
    detail = f"Dry-run for messages to {call}. Replies are logged but never sent."
    if status["connected"]:
        detail += " Listening to Dire Wolf."
    elif not status["direwolf_running"]:
        detail += " Dire Wolf is not running, so no messages are received."
    return ("On-air responder", True, detail, "")


def restore_masked_passcode(proposed: str, current: str) -> str:
    """Replace an unchanged passcode placeholder with the passcode from the current active IGLOGIN line."""
    current_login = None
    for item in conf.parse_lines(current):
        if item.directive == "IGLOGIN" and len(item.args) >= 2:
            current_login = item.args[1]
            break
    if current_login is None:
        return proposed
    out = []
    for raw in proposed.splitlines(keepends=True):
        if re.match(r"^\s*IGLOGIN\s+\S+\s+\*{8}\s*(?:#.*)?$", raw.rstrip("\r\n"), re.I):
            raw = re.sub(r"(^\s*IGLOGIN\s+\S+\s+)\*{8}", lambda m: m.group(1) + current_login, raw, count=1, flags=re.I)
        out.append(raw)
    return "".join(out)


def setup_complete() -> bool:
    """Return whether a configuration has previously been saved through the dashboard."""
    return (STATE_DIR / "setup-complete").exists()


def mark_setup_complete() -> None:
    """Record that the user saved a configuration, so the setup wizard no longer opens automatically."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "setup-complete").write_text("done\n", encoding="utf-8")


DIREWOLF_INSTALL_HINT = (
    "The PacketBeam installer normally installs it, stopped and disabled. You can also run: sudo apt install direwolf. "
    "PacketBeam will not start Dire Wolf automatically. "
    "You can still create and save the configuration before installing it."
)


def starter_problem(mycall: str, modem: str) -> str:
    """Return a problem with starter settings, or an empty string."""
    if mycall and not conf.CALL_RE.match(mycall):
        return f"{mycall} is not a valid callsign. Use 1 to 6 letters or digits, optionally followed by -0 through -15."
    if modem and modem not in conf.STARTER_MODEMS:
        return "Choose a modem speed of 1200, 9600, or 300."
    return ""


def starter_from_lines(replacements: dict) -> tuple[str, str]:
    """Build a starter configuration from wizard form lines."""
    def first(name: str) -> str:
        value = replacements.get(name)
        if not value:
            return ""
        parts = value[0].strip().split(None, 1)
        return parts[1].strip() if len(parts) > 1 else ""

    mycall, modem = first("MYCALL"), first("MODEM")
    problem = starter_problem(mycall, modem)
    if problem:
        return "", problem
    return conf.starter_config(mycall, modem, first("ADEVICE"), first("PTT")), ""



def choose_free_http_port(station: dict, data: dict, source: str) -> str:
    """Use a free LinBPQ web port when the default 8080 is already taken.

    Only a newly generated configuration is changed, and only when the caller
    did not choose an HTTP port. Returns a note for the user, or an empty string.
    """
    if source == "live":
        return ""
    if "http_port" in data and str(data.get("http_port") or "").strip():
        return ""
    if station.get("http_port") != "8080":
        return ""
    used = {item["port"] for item in system.listening_ports()}
    if 8080 not in used:
        return ""
    reserved = used | {int(station["telnet_port"]), int(station["kiss_port"]), 8000, 8001}
    for port in range(8081, 8100):
        if port not in reserved:
            station["http_port"] = str(port)
            return (
                f"Port 8080 is already used by another program on this machine, "
                f"so the LinBPQ web page will use port {port} instead."
            )
    return "Port 8080 is already used by another program on this machine, and no free nearby web port was found."



def suggested_audio() -> str:
    """Pick a sound device for a starter configuration: the Digirig if present, otherwise the first capture device that is not HDMI."""
    audio = system.alsa_devices()
    digirig = system.detect_digirig(audio, system.usb_devices(), system.serial_candidates())
    if digirig.get("suggested_adevice"):
        return digirig["suggested_adevice"]
    for dev in audio.get("capture", []) or []:
        label = f"{dev.get('device_name', '')} {dev.get('card_name', '')}".lower()
        if "hdmi" in label:
            continue
        return dev["alsa_by_id"]
    return ""


def start_problem() -> str:
    """Explain why Dire Wolf would fail to start with the saved configuration, or return an empty string.

    Only lists devices and reads file information. Nothing is opened.
    """
    exists, text, err = system.read_conf()
    if err:
        return ""
    if not exists:
        return (f"{conf_path()} does not exist, so Dire Wolf has no configuration to read. "
                "Create it with the setup wizard or Generate starter config on the Configuration page, then save it.")
    problem = devices.audio_problem(text, system.alsa_devices())
    if problem:
        return problem
    problem = devices.ptt_problem(text)
    if problem:
        return problem
    supported, support_message = hamlib.direwolf_hamlib_support()
    return devices.ptt_rig_problem(text, supported, support_message)


def serial_warning() -> str:
    """Warn when the saved PTT line uses the DTech serial adapter, unless confirmed."""
    exists, text, err = system.read_conf()
    if err or not exists:
        return ""
    return devices.ptt_serial_warning(text)


def wait_for_start_failure(seconds: float = 6.0) -> str:
    """After a start or restart, wait briefly and explain it if Dire Wolf exited.

    systemctl reports success as soon as Dire Wolf is launched, even if it exits a few seconds later.
    """
    deadline = time.monotonic() + seconds
    while True:
        state = system.unit_state()
        if state.get("active_state") == "failed":
            lines = [line for line in recent_log_lines(60) if "direwolf[" in line]
            reason = ""
            for line in reversed(lines):
                msg = line.split("]: ", 1)[-1].strip()
                if any(word in msg.lower() for word in ("could not", "error", "pointless", "cannot", "failed", "busy")):
                    reason = msg
                    break
            detail = f" Dire Wolf said: {reason}." if reason else ""
            hint = ""
            if "audio device" in reason.lower():
                hint = " Check the sound device (ADEVICE) on the Audio page."
            return ("Dire Wolf started and then stopped with an error, so it is not running." + detail + hint +
                    " See the Logs page or run: journalctl -u direwolf")
        if time.monotonic() >= deadline:
            return ""
        time.sleep(0.5)

    def _hamlib_settings(self, data: dict) -> None:
        """Save radio control settings. Does not create, start, or contact rigctld."""
        models, _problem = hamlib.list_models()
        try:
            hamlib.save_settings(STATE_DIR, data, models or None)
        except hamlib.HamlibError as exc:
            self._json({"error": str(exc)}, 400)
            return
        except OSError as exc:
            self._json({"error": errors.describe(f"Could not save the radio control settings in {STATE_DIR}", exc, errors.LOG_HINT)}, 500)
            return
        payload = hamlib_payload()
        payload["ok"] = True
        payload["message"] = "Radio control settings saved. Nothing was started, and no serial port was opened."
        if payload["service"]["created"]:
            payload["message"] += " The radio control service still uses its previous settings until you update it with Create or update service."
        self._json(payload)

    def _hamlib_service(self, data: dict) -> None:
        """Create, start, stop, enable, disable, or remove the rigctld service on explicit request."""
        action = str(data.get("action", ""))
        if action not in {"create", "start", "stop", "enable", "disable", "remove"}:
            self._json({"error": "Unknown radio control action. Use create, start, stop, enable, disable, or remove."}, 400)
            return
        if data.get("confirm") is not True:
            self._json({"error": f"Confirm the {action} action for the radio control service first."}, 400)
            return
        if action == "create":
            saved = hamlib.load_settings(STATE_DIR)
            if not saved["model"]:
                self._json({"error": "Choose a radio model and save the radio control settings before creating the service."}, 400)
                return
            if not saved["device"]:
                self._json({"error": "Choose the CAT serial device and save the radio control settings before creating the service."}, 400)
                return
            if not hamlib.rigctld_path():
                self._json({"error": "Cannot create the radio control service: rigctld is not installed. " + hamlib.INSTALL_HINT + "."}, 409)
                return
            ok, msg = engine.device_status(saved["device"]) if saved["device"].startswith("/dev/") else (True, "")
            if not ok:
                self._json({"error": "Cannot create the radio control service: " + msg}, 409)
                return
            proc = system.helper("rigctld-create", input_text=json.dumps(saved), timeout=30)
        else:
            proc = system.helper("rigctld-" + action, timeout=40)
        if proc.returncode != 0:
            self._json({"error": system._failure(proc, f"Could not {action} the radio control service")}, 500)
            return
        payload = hamlib_payload()
        payload["ok"] = True
        messages = {
            "create": "Radio control service created. It is stopped and disabled, and will not start until you press Start.",
            "start": "Radio control service started. rigctld now holds the CAT serial port.",
            "stop": "Radio control service stopped. The CAT serial port is free again.",
            "enable": "Radio control service will start at boot.",
            "disable": "Radio control service will not start at boot.",
            "remove": "Radio control service removed.",
        }
        payload["message"] = messages[action]
        self._json(payload)

    def _hamlib_frequency(self, data: dict) -> None:
        """Set the radio frequency through rigctld after confirmation. Never keys the radio."""
        if data.get("confirm") is not True:
            self._json({"error": "Confirm the new frequency first. Nothing was changed."}, 400)
            return
        try:
            hz = hamlib.parse_frequency(data.get("frequency"))
        except hamlib.HamlibError as exc:
            self._json({"error": str(exc)}, 400)
            return
        ok, message = hamlib.set_frequency(hz)
        radio = hamlib.read_radio()
        self._json({"ok": ok, "message": message if ok else "", "error": "" if ok else message, "radio": radio}, 200 if ok else 502)


def hamlib_payload() -> dict:
    """Describe Hamlib availability, saved radio control settings, and the rigctld service."""
    saved = hamlib.load_settings(STATE_DIR)
    models, models_problem = hamlib.list_models()
    supported, support_message = hamlib.direwolf_hamlib_support()
    service = hamlib.unit_state()
    listeners = hamlib.port_listeners()
    dev_ok, dev_msg = hamlib.device_status(saved["device"]) if saved["device"] else (False, "No CAT serial device is selected.")
    model_label = ""
    for m in models:
        if m["id"] == saved["model"]:
            model_label = m["label"]
    radio = hamlib.read_radio() if (service["running"] or listeners) else {"reachable": False, "error": ""}
    port_note = ""
    if listeners and not service["running"]:
        port_note = (f"TCP port {hamlib.RIGCTLD_PORT} is already used by another program ({', '.join(listeners)}). "
                     "If that is a rigctld you started yourself, PacketBeam can read it, but it will not create its own service on this port.")
    return {
        "settings": saved,
        "model_label": model_label,
        "models": models,
        "models_problem": models_problem,
        "hamlib_tools_installed": bool(hamlib.rigctl_path() and hamlib.rigctld_path()),
        "hamlib_version": hamlib.hamlib_version(),
        "install_hint": hamlib.INSTALL_HINT,
        "direwolf_hamlib": supported,
        "direwolf_hamlib_message": support_message,
        "serial_devices": system.serial_candidates(),
        "baud_rates": list(hamlib.BAUD_RATES),
        "device_present": dev_ok,
        "device_note": dev_msg,
        "service": service,
        "port_listeners": listeners,
        "port_note": port_note,
        "radio": radio,
        "port_sharing_warning": hamlib.PORT_SHARING_WARNING,
        "security_note": hamlib.SECURITY_NOTE,
        "tm_d700_note": hamlib.TM_D700_NOTE,
    }


def engine_payload() -> dict:
    """Return the saved packet engine settings, presets, and serial device list (never opening any port)."""
    saved = engine.load_settings(STATE_DIR)
    serial = system.serial_candidates()
    dev_ok, dev_msg = engine.device_status(saved["serial_device"]) if saved["mode"] == "serial_tnc" else (True, "")
    return {
        **saved,
        "modes": engine.MODE_INFO,
        "presets": engine.RADIO_PRESETS,
        "baud_rates": list(engine.BAUD_RATES),
        "serial_devices": serial,
        "device_present": dev_ok,
        "device_note": dev_msg,
        "port_sharing_warning": engine.PORT_SHARING_WARNING,
        "kenwood_kiss_warning": engine.KENWOOD_KISS_WARNING,
    }


def status_payload() -> dict:
    """Collect service and configuration status for the Status page."""
    eng = engine_payload()
    state = system.unit_state()
    exists, text, err = system.read_conf()
    state["conf_path"] = conf_path()
    state["conf_exists"] = exists
    state["conf_error"] = err
    state["engine"] = eng
    if eng["mode"] == "serial_tnc":
        preset = engine.preset_info(eng["radio_model"])
        dev = eng["serial_device"] or "(no serial device selected)"
        state["summary"] = (
            f"Using {preset['name']} built-in KISS TNC on {dev} at {eng['baud']} baud. "
            "Dire Wolf is not needed in this mode."
        )
        if eng["serial_device"] and not eng["device_present"]:
            state["summary"] += " " + eng["device_note"]
    elif eng["mode"] == "none":
        state["summary"] = "Packet engine is set to None / monitor only. Dire Wolf is not used in this mode."
    elif not state["installed"]:
        state["summary"] = "Dire Wolf isn't installed on this machine."
    elif state.get("active_state") == "failed":
        state["summary"] = "Dire Wolf is installed but stopped with an error (failed)."
        problem = start_problem()
        if problem:
            state["summary"] += " " + problem
        else:
            state["summary"] += " See the Logs page or run: journalctl -u direwolf"
    elif not state["running"]:
        state["summary"] = "Dire Wolf is installed but not running."
    else:
        state["summary"] = "Dire Wolf is running."
    state["hostname"] = socket.gethostname()
    return state


def config_payload(reveal: bool) -> dict:
    """Return the configuration, validation results, and backup list, hiding the passcode unless revealed."""
    exists, text, err = system.read_conf()
    if err:
        return {"error": friendly_conf_error(err), "path": conf_path()}
    shown = text if reveal else conf.mask_iglogin(text)
    return {
        "path": conf_path(),
        "exists": exists,
        "content": shown,
        "masked": not reveal,
        "issues": [i.as_dict() for i in conf.validate(text)],
        "backups": [b for b in system.list_backups() if b.startswith("direwolf.conf.")],
    }


def audio_payload() -> dict:
    """Collect audio, USB, and serial device information and the corresponding configured settings."""
    audio = system.alsa_devices()
    usb = system.usb_devices()
    serial = system.serial_candidates()
    exists, text, err = system.read_conf()
    directives = conf.active_directives(text) if not err else {}
    return {
        "audio": audio,
        "usb": usb,
        "serial": serial,
        "digirig": system.detect_digirig(audio, usb, serial),
        "adevice": [d["raw"].strip() for d in directives.get("ADEVICE", [])],
        "ptt": [d["raw"].strip() for d in directives.get("PTT", [])],
        "holders": system.audio_holders(),
    }


def forms_payload() -> dict:
    """Return beacon, digipeater, and iGate settings for the form pages, with the passcode hidden."""
    exists, text, err = system.read_conf()
    if err:
        return {"error": friendly_conf_error(err)}
    directives = conf.active_directives(text)
    def lines(names):
        out = []
        for name in names:
            for item in directives.get(name, []):
                raw = item["raw"]
                if name == "IGLOGIN":
                    raw = conf.mask_iglogin(raw + "\n").rstrip("\n")
                out.append({"directive": name, "line": item["line"], "raw": raw.strip(), "args": item["args"] if name != "IGLOGIN" else item["args"][:1] + (["********"] if len(item["args"]) > 1 else [])})
        return out
    mycall = ""
    if directives.get("MYCALL"):
        args = directives["MYCALL"][0]["args"]
        mycall = args[0] if args else ""
    return {
        "mycall": mycall,
        "beacon": lines(sorted(conf.BEACON_DIRECTIVES)),
        "digipeater": lines(sorted(conf.DIGI_DIRECTIVES)),
        "igate": lines(sorted(conf.IGATE_DIRECTIVES)),
        "templates": TEMPLATES,
    }


def health_payload() -> dict:
    """Run read-only checks and return plain-language results and suggestions."""
    eng = engine_payload()
    state = system.unit_state()
    serial = eng["serial_devices"]
    checks = []

    def add(name, ok, detail, fix=""):
        checks.append({"name": name, "ok": ok, "detail": detail, "fix": fix})

    mode_info = engine.MODE_INFO[eng["mode"]]
    if eng["mode"] == "serial_tnc":
        preset = engine.preset_info(eng["radio_model"])
        add(
            "Packet engine",
            True,
            f"{mode_info['label']}: {preset['name']} at {eng['baud']} baud. Dire Wolf is not required in this mode.",
            "",
        )
        if eng["serial_device"]:
            add(
                "Serial TNC device",
                eng["device_present"],
                eng["device_note"] + " (Checked without opening the serial port.)",
                "" if eng["device_present"] else "Plug in the USB-serial adapter or pick a connected device on the Status page.",
            )
        else:
            add(
                "Serial TNC device",
                False,
                "No serial device has been selected for Radio's built-in TNC mode.",
                "Open the Status page (or Setup wizard) and pick your radio's serial device.",
            )
        holders = system.audio_holders().strip()
        add(
            "Serial port users",
            True,
            holders or "No process currently has a serial port open.",
            engine.PORT_SHARING_WARNING,
        )
        from . import selftest
        add(*selftest.health_check())
        add(*ai_health_check())
        add(*responder_health_check())
        for row in linbpq_health_checks():
            add(*row)
        return {"checks": checks, "digirig": {"present": False, "note": "Skipped in Radio's built-in TNC mode."}, "state": state, "engine": eng}

    if eng["mode"] == "none":
        add(
            "Packet engine",
            True,
            f"{mode_info['label']}. Dire Wolf and audio/TNC checks are skipped.",
            "",
        )
        from . import selftest
        add(*selftest.health_check())
        add(*ai_health_check())
        add(*responder_health_check())
        for row in linbpq_health_checks():
            add(*row)
        return {"checks": checks, "digirig": {"present": False, "note": "Skipped in None / monitor only mode."}, "state": state, "engine": eng}

    add("Packet engine", True, f"{mode_info['label']}.", "")
    exists, text, err = system.read_conf()
    audio = system.alsa_devices()
    usb = system.usb_devices()
    digirig = system.detect_digirig(audio, usb, serial)
    issues = conf.validate(text) if exists and not err else []
    ports = system.listening_ports()
    kiss = conf.kiss_port(text) if exists else 8001

    add(
        "Dire Wolf installed",
        state["installed"],
        f"Version {state['version']}." if state["installed"] and state["version"] else ("Installed." if state["installed"] else "Dire Wolf isn't installed on this machine."),
        "" if state["installed"] else DIREWOLF_INSTALL_HINT,
    )
    add(
        "Dire Wolf service",
        state["unit_present"],
        f"Unit is {state['active_state']}, {state['enabled'] or 'unknown enable state'}." if state["unit_present"] else "No direwolf systemd unit was found.",
        "The dashboard controls the direwolf service. It does not start it by itself.",
    )
    add(
        "Configuration file",
        exists and not err,
        conf_path() + (" is present." if exists else " has not been created yet."),
        "" if exists else "Open the setup wizard, or select Generate starter config on the Configuration page, then review and save the file.",
    )
    errors = [i for i in issues if i.level == "error"]
    add(
        "Configuration checks",
        exists and not errors,
        "No errors." if exists and not errors else (f"{len(errors)} error(s)." if exists else "Nothing to check yet."),
        "Open the configuration editor and review the highlighted lines." if errors else "",
    )
    add(
        "Digirig",
        digirig["present"],
        digirig["note"],
        "" if digirig["present"] else "Plug the Digirig into this computer. Detection only lists devices; it does not open the serial port.",
    )
    groups = system.user_groups("direwolf")
    in_audio = "audio" in groups
    in_dialout = "dialout" in groups
    # The packaged unit adds audio and dialout as supplementary groups even if the account lacks them.
    add(
        "Dire Wolf device access",
        state["installed"],
        "direwolf account groups: " + (", ".join(groups) if groups else "account not found") + ". The packaged service also adds audio and dialout while it runs.",
        "" if in_dialout or not state["installed"] else "If Dire Wolf cannot open the serial PTT device, add the direwolf user to dialout.",
    )
    busy = []
    for item in ports:
        if item["port"] in {kiss, 8000} and item["port"] != 0:
            busy.append(item)
    add(
        "KISS and AGW ports",
        True,
        "Listening TCP ports include: " + (", ".join(sorted({str(p['port']) for p in ports})) or "none") + f". Dire Wolf's KISS port is {kiss or 'disabled'}.",
        "If another program already uses 8000 or 8001, change AGWPORT or KISSPORT before starting Dire Wolf.",
    )
    holders = system.audio_holders().strip()
    add(
        "Audio device users",
        True,
        holders or "No process currently has a sound device or the Digirig serial port open.",
        "If Graywolf or another program is using the Digirig, only one program should own the radio at a time. Do not stop Graywolf from here unless you mean to.",
    )
    from . import selftest
    add(*selftest.health_check())
    add(*ai_health_check())
    add(*responder_health_check())
    for row in linbpq_health_checks():
        add(*row)
    return {"checks": checks, "digirig": digirig, "state": state, "engine": eng}


def classify_log(line: str) -> dict:
    """Identify decoded packets and extract receive levels from a Dire Wolf log line."""
    level = None
    match = LEVEL_RE.search(line)
    if match:
        level = {
            "rec": int(match.group(1)),
            "mark": int(match.group(2)) if match.group(2) else None,
            "space": int(match.group(3)) if match.group(3) else None,
        }
    kind = "packet" if PACKET_RE.search(line) or ">" in line and "[" in line else "log"
    return {"line": line, "kind": kind, "level": level}


def friendly_service_error(message: str, service: str = "Dire Wolf") -> str:
    """Keep the original service-control error and suggest a fix."""
    unit = "linbpq" if service == "LinBPQ" else "direwolf"
    low = message.lower()
    detail = message.strip().rstrip(".") or "systemd gave no reason"
    if "not found" in low or "could not be found" in low:
        fix = f"The {unit}.service unit is missing. Run PacketBeam's installer again to install the missing software."
    elif "password" in low or "sudo" in low:
        fix = f"The dashboard may not be allowed to control {unit}.service. Check /etc/sudoers.d/direwolfctl."
    elif "assert" in low and service == "Dire Wolf":
        fix = f"Dire Wolf's service requires {conf_path()} to exist. Create and save that file on the Configuration page."
    else:
        fix = f"Check the service log with: journalctl -u {unit}"
    return f"{detail}. {fix}"


def friendly_conf_error(message: str) -> str:
    """Keep the original configuration error and explain missing sudo permissions."""
    if "sudo" in message.lower():
        if "sudo packetbeam self-test" in message:
            return message
        return (errors.end(message) +
                " The dashboard uses its configuration helper through sudo. Check /etc/sudoers.d/direwolfctl.")
    return message or f"The dashboard could not read {conf_path()}, and the helper gave no reason. {errors.LOG_HINT}"


GUIDE = "https://github.com/wb2osz/direwolf/blob/master/doc/User-Guide.pdf"

HELP = {
    "MYCALL": "Your station callsign, optionally with an SSID such as -7. Leave the placeholder N0CALL until you set your own.",
    "ADEVICE": "The sound device Dire Wolf uses. For a Digirig, prefer the stable name plughw:CARD=Device,DEV=0 rather than a card number that can change.",
    "ACHANNELS": "How many audio channels the sound device provides. A Digirig is mono, so 1 is the usual choice.",
    "CHANNEL": "Selects which radio channel the following settings apply to. Channel 0 is the first channel.",
    "MODEM": "The modem speed. 1200 baud is the normal choice for VHF/UHF APRS.",
    "PTT": "How Dire Wolf keys the radio. A Digirig normally uses RTS on its CP210x serial port, for example PTT /dev/serial/by-id/... RTS.",
    "TXDELAY": "How long, in 10 ms units, Dire Wolf waits after keying the radio before sending data. 30 is a common starting point.",
    "TXTAIL": "How long, in 10 ms units, Dire Wolf keeps the radio keyed after the data ends.",
    "KISSPORT": "TCP port for KISS clients. The default is 8001. The dashboard uses this port to send a packet you authorize.",
    "AGWPORT": "TCP port for AGWPE clients. The default is 8000.",
    "PBEACON": "A position beacon. It transmits your location on a schedule. Leave it commented out until you intend to beacon.",
    "OBEACON": "An object beacon, used to announce an object or item.",
    "TBEACON": "A tracker beacon, usually driven by a GPS.",
    "CBEACON": "A custom beacon with your own text.",
    "IBEACON": "An IGate beacon sent to APRS-IS.",
    "DIGIPEAT": "A digipeater rule: from channel, to channel, alias, and pattern. Enabling it can cause this station to retransmit packets.",
    "FILTER": "Limits which packets are passed, for example from a digipeater or IGate.",
    "IGSERVER": "The APRS-IS server name, often noam.aprs2.net.",
    "IGLOGIN": "Your APRS-IS login: callsign and passcode. The passcode is tied to the callsign. It is hidden in this page unless you reveal it.",
    "IGTXVIA": "Allows the IGate to transmit internet messages onto the radio. Leave this unset unless you intend to transmit.",
    "IGFILTER": "Filters packets between the radio and APRS-IS.",
    "IGTXLIMIT": "Limits how often the IGate may transmit to the radio.",
    "LOGDIR": "Directory where Dire Wolf writes daily log files.",
    "GPSD": "Use gpsd for position information.",
}

TEMPLATES = {
    "beacon": {
        "title": "Position beacon, every 10 minutes",
        "explain": "This is only a template. It is not saved until you review the diff. A beacon transmits on the air.",
        "lines": {"PBEACON": ["# PBEACON delay=1 every=10 lat=33^12.00N long=97^06.00W symbol=\"/-\""]},
    },
    "digipeater": {
        "title": "Digipeat WIDE1-1",
        "explain": "A digipeater retransmits packets it hears. Review this before saving, and do not enable it unless you intend to.",
        "lines": {"DIGIPEAT": ["# DIGIPEAT 0 0 ^WIDE1-1$ ^WIDE1-1$"]},
    },
    "igate": {
        "title": "Receive-only IGate",
        "explain": "This logs in to APRS-IS and sends heard packets to the internet. It does not transmit to the radio unless IGTXVIA is set. Replace the passcode yourself. The passcode is not stored in this project.",
        "lines": {
            "IGSERVER": ["IGSERVER noam.aprs2.net"],
            "IGLOGIN": ["IGLOGIN N0CALL 00000"],
        },
    },
}


MAX_REQUEST_THREADS = 64


def _guard_request(handler):
    """Return and log a useful error if a request fails unexpectedly."""
    import functools

    @functools.wraps(handler)
    def guarded(self):
        self._response_started = False
        self._request_secrets = []
        try:
            return handler(self)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
            return None
        except Exception as exc:
            method = getattr(self, "command", "") or "request"
            try:
                path = urlparse(self.path).path
            except Exception:
                path = "the dashboard"
            try:
                message = errors.unexpected(f"PacketBeam could not complete {method} {path}", exc,
                                            self._request_secrets)
                errors.log_unexpected(message, exc)
            except Exception:
                message = (f"PacketBeam could not complete {method}: {type(exc).__name__}: "
                           f"the error details could not be displayed safely. {errors.LOG_HINT}")
                sys.stderr.write(message + chr(10))
            self.close_connection = True
            try:
                if not self._response_started:
                    self._send(500, errors_json(message), "application/json; charset=utf-8",
                               headers={"Connection": "close"})
                else:
                    event = "stream-error"
                    self.wfile.write(("event: stream-error" + chr(10) + "data: " + json.dumps({"error": message}) + chr(10) * 2).encode("utf-8"))
            except OSError:
                pass
            return None
    return guarded


def errors_json(message: str) -> bytes:
    return json.dumps({"error": message}).encode("utf-8")


Handler.do_GET = _guard_request(Handler.do_GET)
Handler.do_POST = _guard_request(Handler.do_POST)


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that caps concurrent request worker threads."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, RequestHandlerClass, max_threads: int = MAX_REQUEST_THREADS):
        self._thread_slots = threading.BoundedSemaphore(max_threads)
        super().__init__(server_address, RequestHandlerClass)

    def process_request(self, request, client_address) -> None:
        if not self._thread_slots.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Content-Type: text/plain; charset=utf-8\r\n"
                    b"Connection: close\r\n\r\n"
                    b"PacketBeam is busy because too many requests are open. Wait a few seconds, or close other dashboard tabs, and try again.\n"
                )
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._thread_slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._thread_slots.release()


def serve() -> None:
    """Load settings and run the multithreaded dashboard server."""
    reload_settings()
    ai.remove_obsolete_secrets(STATE_DIR)
    bind = settings.get("BIND", "0.0.0.0")
    port = int(settings.get("PORT", "8765"))
    try:
        httpd = BoundedThreadingHTTPServer((bind, port), Handler)
    except OSError as exc:
        raise OSError(f"Cannot start the PacketBeam dashboard on {bind}:{port}: {errors.reason(exc)}. "
                      f"{errors.hint(exc)}".strip()) from exc
    get_responder()
    print(f"PacketBeam listening on {bind}:{port}", flush=True)
    httpd.serve_forever()


def cli_identities(values: dict[str, str]) -> list[str]:
    """Read callsigns for password checks made by the administrator command line."""
    path = Path(values.get("DIREWOLF_CONF", "/etc/direwolf.conf"))
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    return password_identities(text)


def restart_dashboard() -> bool:
    """Restart only the dashboard so it reloads the password and drops its in-memory sessions."""
    if ENV_PATH != "/etc/packetbeam/control.env":
        return True
    try:
        proc = subprocess.run(
            ["/usr/bin/systemctl", "try-restart", "packetbeam.service"],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(errors.describe("Could not restart packetbeam.service", exc, errors.LOG_HINT), file=sys.stderr)
        return False
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"systemctl exited with code {proc.returncode}").strip()
        print(errors.end("Could not restart packetbeam.service: " + errors.redact(detail)) + " " + errors.LOG_HINT,
              file=sys.stderr)
    return proc.returncode == 0


def remove_initial_password(path: str) -> None:
    """Remove the obsolete plain-text initial password from older installations."""
    initial = Path(path).with_name("initial-password")
    try:
        initial.unlink(missing_ok=True)
    except OSError as exc:
        print(errors.describe(f"Could not remove the old initial password file {initial}", exc,
                              "Delete that file manually because it contains the old password."), file=sys.stderr)


def set_password() -> int:
    """Prompt an administrator for a new dashboard password and store its hash."""
    if os.geteuid() != 0:
        print("Run set-password as root, for example: sudo packetbeam set-password", file=sys.stderr)
        return 1
    path = ENV_PATH
    values = load_env(path)
    first = getpass.getpass("New dashboard password: ")
    second = getpass.getpass("Repeat password: ")
    if first != second:
        print("The two passwords did not match, so the password was not changed. Run sudo packetbeam set-password and enter the same password twice.", file=sys.stderr)
        return 1
    problem = password_problem(first, cli_identities(values))
    if problem:
        print(problem, file=sys.stderr)
        return 1
    values["PASSWORD_HASH"] = hash_password(first)
    values.pop("must_change_password", None)
    values["MUST_CHANGE_PASSWORD"] = "0"
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    write_env(path, values)
    remove_initial_password(path)
    print("Password updated.")
    return finish_password_update()


def finish_password_update() -> int:
    if restart_dashboard():
        print("The dashboard will use the new password. Existing dashboard sessions have ended.")
        return 0
    print("The new password was saved, but the dashboard could not be restarted. Run: sudo systemctl restart packetbeam.service", file=sys.stderr)
    return 1


def reset_password(argv: list[str]) -> int:
    """Restore the default password and require the user to change it at the next sign-in."""
    if argv != ["--default"]:
        print("Usage: sudo packetbeam reset-password --default", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("Run reset-password as root, for example: sudo packetbeam reset-password --default", file=sys.stderr)
        return 1
    path = ENV_PATH
    if not Path(path).is_file() or Path(path).is_symlink():
        print(f"Cannot reset the password: {path} is missing or is a symbolic link.", file=sys.stderr)
        return 1
    values = load_env(path)
    if not values:
        try:
            content = Path(path).read_text(encoding="utf-8")
            detail = "the file is empty or contains no settings"
        except (OSError, UnicodeError) as exc:
            detail = errors.reason(exc)
        print(f"Cannot reset the password because PacketBeam cannot read {path}: {detail}. Fix the file's permissions or restore it, then try again.", file=sys.stderr)
        return 1
    values["PASSWORD_HASH"] = hash_password(DEFAULT_PASSWORD)
    values.pop("must_change_password", None)
    values["MUST_CHANGE_PASSWORD"] = "1"
    write_env(path, values)
    remove_initial_password(path)
    print(f"Password reset. Log in with the default password: {DEFAULT_PASSWORD}. You must change it before using the dashboard.")
    return finish_password_update()


def main(argv: list[str] | None = None) -> int:
    """Handle command-line arguments. With no command, start the dashboard server."""
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        return _main(argv)
    except KeyboardInterrupt:
        print("PacketBeam was interrupted.", file=sys.stderr)
        return 130
    except EOFError:
        print("PacketBeam stopped because no input was received. Run the command in a terminal and enter the password when prompted.", file=sys.stderr)
        return 1
    except Exception as exc:
        command = argv[0] if argv else "serve"
        message = errors.unexpected(f"PacketBeam command {command} failed", exc)
        print(message, file=sys.stderr)
        return 1


def _main(argv: list[str]) -> int:
    if argv and argv[0] == "set-password":
        if len(argv) != 1:
            print("Usage: sudo packetbeam set-password", file=sys.stderr)
            return 2
        return set_password()
    if argv and argv[0] == "self-test":
        from . import selftest
        return selftest.cli(argv[1:])
    if argv and argv[0] == "reset-password":
        return reset_password(argv[1:])
    if argv and argv[0] in {"-h", "--help", "help"}:
        print("Usage: packetbeam [serve|self-test|set-password|reset-password --default]")
        return 0
    if argv and argv != ["serve"]:
        print(f"Unknown command for PacketBeam: {argv[0]}. Usage: packetbeam [serve|self-test|set-password|reset-password --default]", file=sys.stderr)
        return 2
    serve()
    return 0

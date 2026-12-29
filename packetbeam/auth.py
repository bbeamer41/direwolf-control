"""Password hashing, browser sessions, and login rate limiting.

Only PBKDF2 password hashes are stored on disk. Sessions and failed-login
records live in memory, so restarting the dashboard signs everyone out.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time
from pathlib import Path

ITERATIONS = 310_000
SESSION_TTL = 12 * 60 * 60
SESSION_IDLE = 60 * 60
MAX_FAILURES = 5
WINDOW = 5 * 60
MAX_TRACKED_IPS = 1024
MAX_PASSWORD_LEN = 256


def hash_password(password: str, salt: bytes | None = None, iterations: int = ITERATIONS) -> str:
    """Return a salted PBKDF2-SHA256 hash with its algorithm, iteration count, and salt."""
    if salt is None:
        salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Check a password against a stored hash. Malformed hashes and oversized passwords fail.

    The allowed iteration range prevents a damaged settings file from making
    verification trivially weak or extremely slow. Comparison takes constant time.
    """
    if len(password) > MAX_PASSWORD_LEN:
        return False
    try:
        scheme, iter_s, salt_hex, digest_hex = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
        if iterations < 100_000 or iterations > 5_000_000:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


DEFAULT_PASSWORD = "packetbeam"
MIN_PASSWORD_LEN = 8


def password_problem(password: str, identities=()) -> str | None:
    """Return why a new password is not acceptable, or None if it meets the rules."""
    if not isinstance(password, str):
        return "Enter a new password."
    if len(password) < MIN_PASSWORD_LEN:
        return "Choose a new password of at least 8 characters."
    if len(password) > MAX_PASSWORD_LEN:
        return "Choose a new password of at most 256 characters."
    if not password.strip():
        return "The new password cannot be only spaces."
    candidate = password.strip().casefold()
    if candidate == DEFAULT_PASSWORD:
        return "The new password cannot be the default password."
    for identity in identities:
        if identity and candidate == str(identity).strip().casefold():
            return "The new password cannot be your username or callsign."
    return None


def callsign_names(text: str) -> list[str]:
    """Collect configured callsigns, with and without their SSID."""
    names = []
    for line in (text or "").splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) >= 2 and parts[0].upper() == "MYCALL":
            call = parts[1].strip()
            names.extend([call, call.split("-", 1)[0]])
    return names


def load_env(path: str) -> dict[str, str]:
    """Read the dashboard settings file, returning an empty mapping if it cannot be read.

    The installed settings file is readable only by root; the service receives
    its values from systemd instead.
    """
    values: dict[str, str] = {}
    file = Path(path)
    try:
        text = file.read_text(encoding="utf-8")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def write_env(path: str, values: dict[str, str]) -> None:
    """Atomically replace the dashboard settings file and restrict it to its owner."""
    lines = [f"{key}={value}" for key, value in values.items()]
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    os.chmod(path, 0o600)


class Sessions:
    """In-memory login sessions, safe to use from multiple request threads."""
    def __init__(self) -> None:
        self._sessions: dict[str, dict] = {}
        self._lock = threading.Lock()

    def create(self) -> tuple[str, str]:
        """Create a session and return its cookie token and separate CSRF token."""
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            self._sessions[token] = {"csrf": csrf, "expires": now + SESSION_TTL, "seen": now}
        return token, csrf

    def get(self, token: str | None) -> dict | None:
        """Return a valid session and refresh its activity time, or remove and reject an expired one."""
        if not token:
            return None
        now = time.time()
        with self._lock:
            session = self._sessions.get(token)
            if not session:
                return None
            if session["expires"] < now or now - session["seen"] > SESSION_IDLE:
                self._sessions.pop(token, None)
                return None
            session["seen"] = now
            return session

    def drop(self, token: str | None) -> None:
        """End one session, for example when the user signs out."""
        if token:
            with self._lock:
                self._sessions.pop(token, None)

    def drop_all(self) -> None:
        """End every session. Used after the password changes."""
        with self._lock:
            self._sessions.clear()


class RateLimit:
    """Limit failed sign-in attempts per client address."""
    def __init__(self) -> None:
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def blocked(self, ip: str) -> bool:
        """Return True if this address has reached the failure limit within the current window."""
        now = time.time()
        with self._lock:
            recent = [t for t in self._failures.get(ip, []) if now - t < WINDOW]
            if recent:
                self._failures[ip] = recent
            else:
                self._failures.pop(ip, None)
            return len(recent) >= MAX_FAILURES

    def fail(self, ip: str) -> None:
        """Record a failed attempt, evicting the least recently failed address if the table is full."""
        with self._lock:
            if len(self._failures) >= MAX_TRACKED_IPS and ip not in self._failures:
                oldest = min(self._failures, key=lambda key: self._failures[key][-1])
                self._failures.pop(oldest, None)
            self._failures.setdefault(ip, []).append(time.time())

    def clear(self, ip: str) -> None:
        """Forget previous failures after a successful sign-in."""
        with self._lock:
            self._failures.pop(ip, None)

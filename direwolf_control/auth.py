"""Password hashing, sessions, and login rate limiting."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path

ITERATIONS = 310_000
SESSION_TTL = 12 * 60 * 60
MAX_FAILURES = 5
WINDOW = 5 * 60


def hash_password(password: str, salt: bytes | None = None, iterations: int = ITERATIONS) -> str:
    if salt is None:
        salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iter_s, salt_hex, digest_hex = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def load_env(path: str) -> dict[str, str]:
    values: dict[str, str] = {}
    file = Path(path)
    if not file.exists():
        return values
    for line in file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def write_env(path: str, values: dict[str, str]) -> None:
    lines = [f"{key}={value}" for key, value in values.items()]
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)


class Sessions:
    def __init__(self) -> None:
        self._sessions: dict[str, dict] = {}

    def create(self) -> tuple[str, str]:
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        self._sessions[token] = {"csrf": csrf, "expires": time.time() + SESSION_TTL}
        return token, csrf

    def get(self, token: str | None) -> dict | None:
        if not token:
            return None
        session = self._sessions.get(token)
        if not session:
            return None
        if session["expires"] < time.time():
            self._sessions.pop(token, None)
            return None
        return session

    def drop(self, token: str | None) -> None:
        if token:
            self._sessions.pop(token, None)


class RateLimit:
    def __init__(self) -> None:
        self._failures: dict[str, list[float]] = {}

    def blocked(self, ip: str) -> bool:
        now = time.time()
        recent = [t for t in self._failures.get(ip, []) if now - t < WINDOW]
        self._failures[ip] = recent
        return len(recent) >= MAX_FAILURES

    def fail(self, ip: str) -> None:
        self._failures.setdefault(ip, []).append(time.time())

    def clear(self, ip: str) -> None:
        self._failures.pop(ip, None)

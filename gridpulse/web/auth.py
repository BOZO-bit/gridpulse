"""Dashboard login: one local account, stored only as a salted PBKDF2-SHA256 hash.

The account file lives in the data folder (ignored by git), never in the code.
Sessions are random tokens kept in memory, so restarting the server logs everyone out.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

ITERATIONS = 200_000
SESSION_SECONDS = 8 * 3600
MIN_PASSWORD = 8


def _hash(password: str, salt: bytes) -> str:
    return base64.b64encode(hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)).decode()


def save_account(path: Path, user: str, password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"password must be at least {MIN_PASSWORD} characters")
    salt = os.urandom(16)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"user": user, "salt": base64.b64encode(salt).decode(),
                                "hash": _hash(password, salt), "iterations": ITERATIONS}))


class Auth:
    def __init__(self, account_file: Path):
        self.account_file = Path(account_file)
        self.sessions: dict[str, tuple[str, float]] = {}

    def has_account(self) -> bool:
        return self.account_file.is_file()

    def login(self, user: str, password: str) -> str | None:
        """Return a new session token if user and password match, else None."""
        if not self.has_account():
            return None
        acct = json.loads(self.account_file.read_text())
        ok_pw = hmac.compare_digest(_hash(password, base64.b64decode(acct["salt"])), acct["hash"])
        ok_user = hmac.compare_digest(user.encode(), acct["user"].encode())
        if not (ok_pw and ok_user):
            return None
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (acct["user"], time.time() + SESSION_SECONDS)
        return token

    def user_for(self, token: str | None) -> str | None:
        entry = self.sessions.get(token or "")
        if not entry:
            return None
        user, expires = entry
        if time.time() > expires:
            del self.sessions[token]
            return None
        return user

    def logout(self, token: str | None) -> None:
        self.sessions.pop(token or "", None)

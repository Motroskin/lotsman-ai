"""Пароли, сессии, шифрование секретов, ограничение попыток входа."""
import base64
import hashlib
import os
import secrets
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
from cryptography.fernet import Fernet, InvalidToken

from . import db

SECRET_KEY = os.environ.get("SECRET_KEY", "")
if len(SECRET_KEY) < 32:
    raise RuntimeError("SECRET_KEY не задан или слишком короткий")

SESSION_DAYS = 30
COOKIE = "lotsman_session"
_ph = PasswordHasher()
_fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(("fernet:" + SECRET_KEY).encode()).digest()))


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw_hash: str, pw: str) -> bool:
    try:
        return _ph.verify(pw_hash, pw)
    except (VerifyMismatchError, InvalidHashError):
        return False


def _h(token: str) -> str:
    return hashlib.sha256((SECRET_KEY + token).encode()).hexdigest()


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    db.run("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)",
           (_h(token), user_id, time.time() + SESSION_DAYS * 86400))
    db.run("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
    return token


def session_user(token: str | None):
    if not token:
        return None
    return db.one(
        "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
        "WHERE s.token_hash=? AND s.expires_at>? AND u.disabled=0",
        (_h(token), time.time()))


def drop_session(token: str | None):
    if token:
        db.run("DELETE FROM sessions WHERE token_hash=?", (_h(token),))


def encrypt(s: str) -> str:
    return _fernet.encrypt(s.encode()).decode()


def decrypt(s: str) -> str | None:
    try:
        return _fernet.decrypt(s.encode()).decode()
    except (InvalidToken, AttributeError):
        return None


class RateLimiter:
    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.hits = defaultdict(deque)

    def allow(self, key: str) -> bool:
        t = time.time()
        dq = self.hits[key]
        while dq and dq[0] < t - self.window:
            dq.popleft()
        if len(dq) >= self.limit:
            return False
        dq.append(t)
        return True


login_limiter = RateLimiter(10, 600)
register_limiter = RateLimiter(5, 3600)

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from cryptography.fernet import Fernet
from .db import INSTANCE

KEY_FILE = Path(os.environ.get("IDA_EDC_KEY_FILE", INSTANCE / "data.key")).expanduser()
KEY_FILE.parent.mkdir(parents=True, exist_ok=True)


def get_fernet():
    # Production deployments should set a stable secret in the hosting environment.
    # Deriving a Fernet key keeps the raw secret out of source control and logs.
    secret = os.environ.get("IDA_EDC_ENCRYPTION_SECRET", "").strip()
    if secret:
        key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
        return Fernet(key)
    if not KEY_FILE.exists():
        key = Fernet.generate_key()
        fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key)
    return Fernet(KEY_FILE.read_bytes())


def encrypt_text(value: str | None):
    if not value:
        return None
    return get_fernet().encrypt(value.encode()).decode()


def encrypt_bytes(value: bytes) -> bytes:
    return get_fernet().encrypt(value)


def decrypt_bytes(value: bytes) -> bytes:
    return get_fernet().decrypt(value)


def decrypt_text(value: str | None):
    if not value:
        return ""
    try:
        return get_fernet().decrypt(value.encode()).decode()
    except Exception:
        return "[unavailable: encryption key missing]"


def password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return "pbkdf2_sha256$310000$" + base64.urlsafe_b64encode(salt).decode() + "$" + base64.urlsafe_b64encode(derived).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt, expected = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        raw_salt = base64.urlsafe_b64decode(salt)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), raw_salt, int(rounds))
        return hmac.compare_digest(base64.urlsafe_b64encode(actual).decode(), expected)
    except Exception:
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def expiry_iso(hours=12):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")

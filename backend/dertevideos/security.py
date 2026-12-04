"""Password hashing, session tokens and secret encryption."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time

import jwt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

# scrypt parameters (OWASP 2024+ recommendation: N=2^17, r=8, p=1)
_N, _R, _P, _DKLEN = 2**17, 8, 1, 64
_MAXMEM = 256 * 1024 * 1024


def hash_password(password: str) -> str:
    if len(password) < 10:
        raise ValueError("La contraseña debe tener al menos 10 caracteres")
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=_DKLEN, maxmem=_MAXMEM)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_b64, dk_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(dk_b64)
        dk = hashlib.scrypt(password.encode(), salt=salt, n=int(n), r=int(r), p=int(p),
                            dklen=len(expected), maxmem=_MAXMEM)
        return hmac.compare_digest(dk, expected)
    except (ValueError, TypeError):
        return False


def issue_token(secret: str, user_id: str, ttl: int) -> str:
    now = int(time.time())
    return jwt.encode({"sub": user_id, "iat": now, "exp": now + ttl, "typ": "session"}, secret, algorithm="HS256")


def decode_token(secret: str, token: str) -> str | None:
    try:
        data = jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["sub", "exp"]})
    except jwt.PyJWTError:
        return None
    return data.get("sub") if data.get("typ") == "session" else None


class SecretBox:
    """Encrypts third-party tokens at rest (Fernet = AES-128-CBC + HMAC-SHA256).
    Encrypts with the primary key; decrypts with the primary or any fallback key."""

    def __init__(self, encryption_key: str, fallback_secret: str = "", fallbacks: tuple = ()):
        from cryptography.fernet import MultiFernet
        if not encryption_key:   # test/dev contexts that pass only a secret
            encryption_key = base64.urlsafe_b64encode(
                HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"dertevideos-dev").derive(fallback_secret.encode())).decode()
        self._primary = Fernet(encryption_key.encode())
        self._all = MultiFernet([self._primary] + [Fernet(k.encode()) for k in fallbacks])
        self.fingerprint = hashlib.sha256(encryption_key.encode()).hexdigest()[:12]

    def encrypt(self, plaintext: str) -> str:
        return self._primary.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        return self._all.decrypt(ciphertext.encode()).decode()

    def is_primary(self, ciphertext: str) -> bool:
        try:
            self._primary.decrypt(ciphertext.encode())
            return True
        except Exception:  # noqa: BLE001
            return False

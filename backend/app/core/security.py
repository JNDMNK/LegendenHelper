"""Passwort-Hashing (argon2id), Zufallstoken und symmetrische Verschlüsselung für Geheimnisse."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from ..config import get_settings

_ph = PasswordHasher()  # argon2id mit sicheren Standardparametern

MIN_PASSWORD_LENGTH = 10


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _ph.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


# Dummy-Hash für konstante Laufzeit bei unbekannten E-Mail-Adressen
_DUMMY_HASH = _ph.hash("dummy-password-for-timing")


def dummy_verify() -> None:
    verify_password(_DUMMY_HASH, "not-the-password")


def validate_password_strength(password: str) -> str | None:
    """Gibt eine deutsche Fehlermeldung zurück oder None, wenn das Passwort ok ist."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Das Passwort muss mindestens {MIN_PASSWORD_LENGTH} Zeichen lang sein."
    if password.lower() == password or password.upper() == password or not any(c.isdigit() for c in password):
        return "Das Passwort muss Groß- und Kleinbuchstaben sowie mindestens eine Ziffer enthalten."
    return None


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    """Tokens werden nur als HMAC gespeichert – ein DB-Leak liefert keine gültigen Sessions."""
    key = get_settings().secret_key.encode()
    return hmac.new(key, token.encode(), hashlib.sha256).hexdigest()


def _fernet() -> Fernet:
    key = hashlib.sha256(("enc:" + get_settings().secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str | None:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        return None

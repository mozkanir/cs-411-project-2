"""Data privacy helpers: encryption at rest and masking (NFR-PRV-01, NFR-PRV-03).

``EncryptedString`` is a column type: values are encrypted with Fernet (AES) before
they are written to the database and decrypted when they are read, so the
database file never contains the plain value.
"""

import base64
import hashlib
from decimal import Decimal

from cryptography.fernet import Fernet
from sqlalchemy import String
from sqlalchemy.types import TypeDecorator

_fernet: Fernet | None = None


def derive_key(secret_key: str) -> str:
    """Derive a valid Fernet key from the application secret (development fallback)."""
    return base64.urlsafe_b64encode(hashlib.sha256(secret_key.encode("utf-8")).digest()).decode("ascii")


def configure_encryption(encryption_key: str) -> None:
    global _fernet
    _fernet = Fernet(encryption_key.encode("ascii"))


def _cipher() -> Fernet:
    if _fernet is None:
        raise RuntimeError("Encryption is not configured")
    return _fernet


class EncryptedString(TypeDecorator):
    """A string column whose value is stored encrypted."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return _cipher().encrypt(str(value).encode("utf-8")).decode("ascii")

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return _cipher().decrypt(value.encode("ascii")).decode("utf-8")


def mask(value: str | None, visible: int = 4) -> str | None:
    """Hide all but the last ``visible`` characters, e.g. ``TR12 3456 7890`` → ``••••••••7890``."""
    if value is None:
        return None
    compact = value.replace(" ", "")
    if len(compact) <= visible:
        return "•" * len(compact)
    return "•" * (len(compact) - visible) + compact[-visible:]


class EncryptedDecimal(TypeDecorator):
    """A money column stored encrypted and returned as ``Decimal`` (NFR-PRV-01)."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return _cipher().encrypt(str(Decimal(value)).encode("utf-8")).decode("ascii")

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return Decimal(_cipher().decrypt(value.encode("ascii")).decode("utf-8"))

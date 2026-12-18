from __future__ import annotations

import hashlib
import hmac

from . import secrets

PREVIEW_LEN = 200

_TELEMETRY_PATTERNS = (
    *secrets.PROVIDER_SECRET_PATTERNS,
    secrets.BEARER_TOKEN,
    secrets.TELEMETRY_SECRET_ASSIGN,
    secrets.US_SSN,
)


def redact(text: str) -> str:
    for pat in _TELEMETRY_PATTERNS:
        text = pat.sub("[REDACTED]", text)
    return secrets.CREDIT_CARD.sub(
        lambda m: "[REDACTED]" if secrets.luhn_valid(m.group(0)) else m.group(0),
        text,
    )


def preview(text: str | None, mode: str = "preview") -> str | None:
    """Redacted preview, truncated after redaction so a cut can't expose a secret."""
    if mode != "preview" or not text:
        return None
    return redact(text)[:PREVIEW_LEN]


def sha256(text: str | None) -> str | None:
    """Keyed hash (HMAC-SHA256) so a short or guessable prompt can't be confirmed from the DB alone.

    The key is a per-install random salt; without one (unwritable data dir) it is a plain SHA-256."""
    if text is None:
        return None
    data = text.encode("utf-8", "replace")
    from . import db
    salt = db.hash_salt()
    if salt:
        return hmac.new(salt, data, hashlib.sha256).hexdigest()
    return hashlib.sha256(data).hexdigest()

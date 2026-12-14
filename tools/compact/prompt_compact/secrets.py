# Vendored from tools/_shared/secrets.py. Edit that file, then run `python tools/_shared/sync.py`.
"""Shared compiled secret and strict PII patterns plus Luhn validation."""

from __future__ import annotations

import re

PEM_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]{0,32}PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]{0,32}PRIVATE KEY-----|$)"
)
ANTHROPIC_KEY = re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{12,}(?![A-Za-z0-9_\-])")
OPENAI_KEY = re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{16,}(?![A-Za-z0-9_\-])")
GITHUB_TOKEN = re.compile(
    r"\b(?:(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})(?![A-Za-z0-9_])"
)
AWS_ACCESS_KEY = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
GOOGLE_API_KEY = re.compile(r"\bAIza[0-9A-Za-z_\-]{35}(?![A-Za-z0-9_\-])")
GOOGLE_OAUTH_TOKEN = re.compile(r"\bya29\.[0-9A-Za-z_\-]{20,}(?![A-Za-z0-9_\-])")
SLACK_TOKEN = re.compile(r"\b(?:xox[abprs]|xapp)-[A-Za-z0-9\-]{10,}(?![A-Za-z0-9\-])")
SLACK_WEBHOOK = re.compile(r"https://hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9/_\-]{12,}")
STRIPE_KEY = re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}\b")
GITLAB_TOKEN = re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}(?![A-Za-z0-9_\-])")
NPM_TOKEN = re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")
HF_TOKEN = re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")
JWT_TOKEN = re.compile(r"\beyJ[A-Za-z0-9_\-]{5,}\.eyJ[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{8,}(?![A-Za-z0-9_\-])")
AUTH_HEADER = re.compile(r"(?i)\bAuthorization\s*:\s*(?:Basic|Bearer|Token)\s+[A-Za-z0-9._~+/=\-]{8,}")
BEARER_TOKEN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/\-]+=*")
URL_CREDENTIALS = re.compile(r"(?i)\b[a-z][a-z0-9+.\-]{0,31}://[^\s/:@]{1,128}:[^\s/@]{1,128}@")

_ASSIGN_KEY = (
    r"(?i)(?<![A-Za-z0-9_])[A-Za-z0-9_-]{0,40}"
    r"(?:password|passwd|pwd|token|secret|api[_-]?key|access[_-]?key|client[_-]?secret)"
    r"""["']?\s*[=:]\s*"""
)
GENERIC_SECRET_ASSIGN = re.compile(
    _ASSIGN_KEY + r"""(?:"([^"\n]{6,256})"|'([^'\n]{6,256})'|([^\s"'`,;]{8,256}))"""
)
TELEMETRY_SECRET_ASSIGN = re.compile(_ASSIGN_KEY + r"""(?:"[^"\n]*"?|'[^'\n]*'?|\S+)""")

CREDIT_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,18}\d(?!\d)")
US_SSN = re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")

PROVIDER_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    PEM_PRIVATE_KEY,
    ANTHROPIC_KEY,
    OPENAI_KEY,
    GITHUB_TOKEN,
    AWS_ACCESS_KEY,
    GOOGLE_API_KEY,
    GOOGLE_OAUTH_TOKEN,
    SLACK_TOKEN,
    SLACK_WEBHOOK,
    STRIPE_KEY,
    GITLAB_TOKEN,
    NPM_TOKEN,
    HF_TOKEN,
    JWT_TOKEN,
    AUTH_HEADER,
    URL_CREDENTIALS,
)


def luhn_valid(raw: str) -> bool:
    """Return True if digits in `raw` satisfy the Luhn check (13-19 non-uniform digits)."""
    digits = [int(ch) for ch in raw if ch.isdigit()]
    if not (13 <= len(digits) <= 19) or len(set(digits)) == 1:
        return False
    total = 0
    for idx, d in enumerate(reversed(digits)):
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def has_secret_or_pii(text: str) -> bool:
    """Return True if `text` contains a recognizable secret, SSN, or Luhn-valid payment card."""
    if any(pat.search(text) for pat in (*PROVIDER_SECRET_PATTERNS, US_SSN)):
        return True
    if any("[REDACTED:" not in m.group(0) for m in GENERIC_SECRET_ASSIGN.finditer(text)):
        return True
    return any(luhn_valid(m.group(0)) for m in CREDIT_CARD.finditer(text))

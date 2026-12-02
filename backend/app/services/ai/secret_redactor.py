"""
Security and Privacy Secret Redaction Utility for AI Payloads.
Redacts credentials, API keys, private tokens, passwords, and secrets
from code snippets before they are transmitted to external AI providers.
"""
import re
from typing import Optional

# Regular expression patterns for common secret formats
SECRET_PATTERNS = [
    # API keys, passwords, secrets assigned in code or mentioned in findings (e.g. api_key = "...", password: '...')
    (
        re.compile(r"""(?i)(api[_-]?key|secret[_-]?key|auth[_-]?token|password|passwd|access[_-]?token|private[_-]?key)[ \t]*([=:][ \t]*)(['"])(?:(?!\3).){6,}\3"""),
        r'\1\2\3[REDACTED_SECRET]\3'
    ),
    # OpenAI, Stripe, and provider key patterns (e.g., sk-..., sk_live_..., pk_live_...)
    (
        re.compile(r"""\b(?:sk|pk)[-_](?:live|test|proj)?[-_]?[A-Za-z0-9_-]{16,}\b"""),
        "[REDACTED_SECRET]"
    ),
    # Google API Keys (AIza...)
    (
        re.compile(r"""\bAIza[0-9A-Za-z-_]{35}\b"""),
        "[REDACTED_SECRET]"
    ),
    # GitHub personal / app tokens (ghp_, gho_, ghu_, ghs_, ghr_)
    (
        re.compile(r"""\bgh[pousr]_[A-Za-z0-9_]{36,}\b"""),
        "[REDACTED_SECRET]"
    ),
    # JWT tokens (header.payload.signature)
    (
        re.compile(r"""\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9._-]{10,}\b"""),
        "[REDACTED_JWT_TOKEN]"
    ),
    # AWS Access Key IDs
    (
        re.compile(r"""\bAKIA[0-9A-Z]{16}\b"""),
        "[REDACTED_AWS_KEY]"
    ),
    # Generic Bearer tokens
    (
        re.compile(r"""(?i)bearer[ \t]+[A-Za-z0-9\-_.~+/]+=*"""),
        "Bearer [REDACTED_TOKEN]"
    ),
    # Private Key blocks
    (
        re.compile(r"""-----BEGIN (?:[A-Z ]+)PRIVATE KEY-----[^-]+-----END (?:[A-Z ]+)PRIVATE KEY-----""", re.DOTALL),
        "[REDACTED_PRIVATE_KEY_BLOCK]"
    ),
]


def redact_secrets(text: Optional[str], max_length: int = 2000) -> Optional[str]:
    """
    Sanitize source code snippet by masking sensitive credentials, passwords, and tokens.
    Also truncates excessively large snippets to prevent prompt flooding.
    """
    if text is None:
        return None

    sanitized = text
    for pattern, replacement in SECRET_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)

    # Enforce maximum snippet length
    if len(sanitized) > max_length:
        sanitized = sanitized[:max_length] + "\n... [truncated for context limit]"

    return sanitized

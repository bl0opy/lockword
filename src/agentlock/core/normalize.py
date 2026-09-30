"""STEP 2/3 — fingerprint a locked symbol.

Store a hash, not the code. Re-hash later: same hash = unchanged, different = edited.

Normalization rule (SCHEME_VERSION 1): trailing whitespace on each line is ignored, so an
editor stripping spaces doesn't count as an edit. Everything else — comments, docstrings,
blank lines, decorators — is part of the fingerprint.

If these rules change, every existing hash breaks: bump SCHEME_VERSION in agentlock/config.py.
"""

import hashlib

from agentlock.core.types import Symbol


def normalized_text(source: str, symbol: Symbol) -> str:
    """The symbol's text with trailing whitespace removed from every line."""
    raw = source.encode()[symbol.span.start_byte : symbol.span.end_byte].decode()

    lines = []
    for line in raw.splitlines():
        lines.append(line.rstrip())

    return "\n".join(lines)


def symbol_hash(source: str, symbol: Symbol) -> str:
    """sha256 hex of normalized_text(source, symbol)."""
    text = normalized_text(source, symbol)
    return hashlib.sha256(text.encode()).hexdigest()

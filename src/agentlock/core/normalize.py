"""STEP 2/3 — fingerprint a locked symbol.

Store a hash, not the code. Re-hash later: same hash = unchanged, different = edited.

    source = 'def greet(name):   \\n    return name\\n'
    normalized_text(source, greet)  -> 'def greet(name):\\n    return name'
    symbol_hash(source, greet)      -> '9f2c4e1a...'  (sha256 hex)

How:
1. Cut out the text: source.encode()[span.start_byte:span.end_byte].decode()
2. Normalize: strip trailing whitespace from each line. Start with only that.
3. Hash: hashlib.sha256(text.encode()).hexdigest()

Works the same for regions — they're just a span.

Decide: anything you normalize away, an AI may change freely.
    trailing whitespace -> safe to ignore
    comments            -> AI may edit comments in locked code
    docstrings          -> AI may rewrite docstrings
    blank lines         -> AI may add/remove blank lines

If you change these rules later, every existing hash breaks: bump SCHEME_VERSION in
agentlock/config.py.
"""

from agentlock.core.types import Symbol


def normalized_text(source: str, symbol: Symbol) -> str:
    """The symbol's text after normalization."""
    raise NotImplementedError


def symbol_hash(source: str, symbol: Symbol) -> str:
    """sha256 hex of normalized_text(source, symbol)."""
    raise NotImplementedError

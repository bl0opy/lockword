"""STEP 3 of 5 — turn a symbol into a fingerprint (hash).

The idea: don't store the locked function itself — store a short fingerprint of it.
Later, fingerprint it again. Same fingerprint = unchanged. Different = someone edited it.

Example:

    source = '''def greet(name):
        return f"hello {name}"   '''          <- note the trailing spaces

    normalized_text(source, greet_symbol)
    -> 'def greet(name):\\n    return f"hello {name}"'   <- trailing spaces gone

    symbol_hash(source, greet_symbol)
    -> "9f2c4e1a..."   (64 hex chars; any change to the normalized text changes this)

------------------------------------------------------------------------------------------
GUIDANCE
------------------------------------------------------------------------------------------
normalized_text:
1. Cut the symbol's text out of the file using its span:
       source.encode()[symbol.span.start_byte : symbol.span.end_byte].decode()
   (bytes, not str indexes — see the gotcha in symbols.py)
2. Clean it. Start with just: strip trailing whitespace on each line. That's it.
3. Add more cleaning later only when you've decided you want it.

symbol_hash:
    import hashlib
    hashlib.sha256(some_text.encode()).hexdigest()
   Hash the NORMALIZED text, not the raw text.

THE BIG DECISION — every bit of cleaning is something an AI may change freely:
    ignore trailing whitespace?   -> agent may reformat spacing        (safe, recommended)
    ignore comments?              -> agent may add/edit comments inside a locked function
    ignore the docstring?         -> agent may rewrite the docstring
    ignore blank lines?           -> agent may add/remove blank lines
    ignore indentation level?     -> the function can move into/out of a class unnoticed
Stricter = safer but more annoying. Write each choice down in the README.

Important: once people have lockfiles, changing these rules changes every hash, and every
lock looks "modified". That's what SCHEME_VERSION in agentlock/config.py is for — bump it
when the rules change.
"""

from agentlock.core.types import Symbol


def normalized_text(source: str, symbol: Symbol) -> str:
    """Canonical text of `symbol`. Edits that don't change this are allowed on locked symbols.

    See the module docstring above for the example and guidance.
    """
    raise NotImplementedError


def symbol_hash(source: str, symbol: Symbol) -> str:
    """sha256 hex digest of normalized_text(source, symbol)."""
    raise NotImplementedError

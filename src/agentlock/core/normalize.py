"""STEP 2/3 — fingerprint a locked symbol.

Store a hash, not the code. Re-hash later: same hash = unchanged, different = edited.

Normalization rule (SCHEME_VERSION 2): the fingerprint is the symbol's *token stream* as
CPython's tokenizer sees it. So:

- whitespace inside a line doesn't matter (`a = 1` and `a=1` are the same code);
- line endings don't matter (`\\r\\n` and `\\n` are the same code);
- blank lines don't matter (they produce no tokens);
- comments, docstrings, string contents, decorators and block structure (which lines are
  indented under which) all DO matter.

Only real line breaks (`\\n`, `\\r`) end a line — never `\\x0c`, `\\x1c`, `\\x85`, `\\u2028`, which
`str.splitlines()` would split on but Python would not (that was ISSUES #12).

f-strings are merged back into one STRING token from the source text, so the fingerprint is the
same on Python 3.11 (one STRING token) and 3.12+ (FSTRING_START/MIDDLE/END). Same for 3.14's
t-strings.

A region's fingerprint also includes its anchor (where it sits inside its parent), so a region
moved verbatim to another place counts as modified.

If these rules change, every existing hash breaks: bump SCHEME_VERSION in agentlock/config.py.
"""

import bisect
import hashlib
import io
import re
import tokenize

from agentlock.core.types import Symbol

_DROPPED = {tokenize.NL, tokenize.ENDMARKER, tokenize.ENCODING, tokenize.INDENT, tokenize.DEDENT}
_STRING_START = {
    getattr(tokenize, n) for n in ("FSTRING_START", "TSTRING_START") if hasattr(tokenize, n)
}
_STRING_END = {getattr(tokenize, n) for n in ("FSTRING_END", "TSTRING_END") if hasattr(tokenize, n)}
_CODING = re.compile(rb"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)")


def unify_newlines(source: str) -> str:
    """`\\r\\n` and `\\r` -> `\\n`, exactly as CPython does before tokenizing."""
    return source.replace("\r\n", "\n").replace("\r", "\n")


def normalized_text(source: str, symbol: Symbol) -> str:
    """One line per token, `TYPE:text`, for the tokens inside the symbol's span.

    Block structure is recorded as `COL:n` at the start of every logical line — the line's
    indentation relative to the span's first line — instead of tokenize's INDENT/DEDENT
    tokens, which belong to the enclosing block and would depend on where the span sits.
    """
    source = unify_newlines(source)
    tokens = _tokens(source)
    lines = source.split("\n")
    start = _position(source, symbol.span.start_byte)
    end = _position(source, symbol.span.end_byte)

    out = []
    line_start = True
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.type in _DROPPED or tok.start < start or tok.end > end:
            i += 1
            continue
        if tok.type == tokenize.NEWLINE:
            out.append("NEWLINE")
            line_start = True
            i += 1
            continue
        if line_start and tok.type != tokenize.COMMENT:
            out.append(f"COL:{tok.start[1] - start[1]}")
            line_start = False
        if tok.type in _STRING_START:
            i, tok_end = _string_end(tokens, i)
            out.append("STRING:" + _slice(lines, tok.start, tok_end))
            continue
        out.append(f"{tokenize.tok_name[tok.type]}:{tok.string}")
        i += 1
    if symbol.anchor:
        out.append(f"@anchor:{symbol.anchor}")
    return "\n".join(out)


def symbol_hash(source: str, symbol: Symbol) -> str:
    """sha256 hex of normalized_text(source, symbol)."""
    return hashlib.sha256(normalized_text(source, symbol).encode()).hexdigest()


def compile_problem(source: str, path: str) -> str | None:
    """Why CPython would not execute `source` as the checker sees it, or None if it would.

    tree-sitter finds structure; CPython is what runs. A file the two disagree on is a place
    where the checked text and the executed code could differ (ISSUES #17), so a locked file
    must compile on the Python running agentlock, and must not declare a non-UTF-8 encoding
    (the file is read as UTF-8 either way).
    """
    for line in source.encode(errors="replace").split(b"\n", 2)[:2]:
        match = _CODING.match(line)
        if match:
            name = match.group(1).decode().lower().replace("_", "-")
            if name not in ("utf-8", "utf8"):
                return f"{path} declares source encoding {name!r}; only UTF-8 is supported"
    try:
        compile(unify_newlines(source), path, "exec")
    except (SyntaxError, ValueError) as e:
        return (
            f"{path} does not compile on Python {_python_version()}: {e}. "
            "If the project targets a newer Python, run agentlock on that Python."
        )
    return None


def _python_version() -> str:
    import sys

    return f"{sys.version_info[0]}.{sys.version_info[1]}"


def _tokens(source: str) -> list[tokenize.TokenInfo]:
    try:
        return list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, SyntaxError) as e:
        raise ValueError(f"cannot tokenize: {e}") from e


def _string_end(tokens: list[tokenize.TokenInfo], i: int) -> tuple[int, tuple[int, int]]:
    """Index after, and end position of, the (possibly nested) f/t-string starting at i."""
    depth = 0
    while i < len(tokens):
        if tokens[i].type in _STRING_START:
            depth += 1
        elif tokens[i].type in _STRING_END:
            depth -= 1
            if depth == 0:
                return i + 1, tokens[i].end
        i += 1
    raise ValueError("unterminated f-string tokens")


def _position(source: str, byte_offset: int) -> tuple[int, int]:
    """Byte offset -> (1-based row, character column), the coordinates tokenize uses."""
    data = source.encode()
    starts = _line_starts(data)
    row = bisect.bisect_right(starts, byte_offset)  # 1-based
    col = len(data[starts[row - 1] : byte_offset].decode())
    return row, col


def _line_starts(data: bytes) -> list[int]:
    starts = [0]
    for i, byte in enumerate(data):
        if byte == 0x0A:
            starts.append(i + 1)
    return starts


def _slice(lines: list[str], start: tuple[int, int], end: tuple[int, int]) -> str:
    (r1, c1), (r2, c2) = start, end
    if r1 == r2:
        return lines[r1 - 1][c1:c2]
    parts = [lines[r1 - 1][c1:]]
    parts += lines[r1 : r2 - 1]
    parts.append(lines[r2 - 1][:c2])
    return "\n".join(parts)

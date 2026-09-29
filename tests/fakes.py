"""Stand-in core used to test everything outside src/agentlock/core before the real core exists."""

import ast
import hashlib
from collections.abc import Callable

from agentlock.core.types import Lockfile, ParseError, Span, Symbol, SymbolId, Verdict, Violation

CheckFn = Callable[[str | None, str, str, Lockfile], Verdict]


def _line_offsets(source: str) -> list[int]:
    offsets, total = [0], 0
    for line in source.encode().splitlines(keepends=True):
        total += len(line)
        offsets.append(total)
    return offsets


def fake_extract_symbols(source: str, path: str) -> dict[SymbolId, Symbol]:
    """Locked defs/classes/methods (`# @lock` directly above) and `# @lock-start` regions."""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        raise ParseError(str(e)) from e
    lines, offsets = source.splitlines(), _line_offsets(source)
    found: dict[SymbolId, Symbol] = {}

    def add(name: str, kind: str, start: int, end: int) -> None:
        found[f"{path}::{name}"] = Symbol(
            f"{path}::{name}", kind, Span(offsets[start - 1], offsets[end], start, end)
        )

    def visit(nodes, prefix: str, in_class: bool) -> None:
        for node in nodes:
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                continue
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            name = f"{prefix}{node.name}"
            if start >= 2 and lines[start - 2].strip() == "# @lock":
                if isinstance(node, ast.ClassDef):
                    kind = "class"
                else:
                    kind = "method" if in_class else "function"
                add(name, kind, start, node.end_lineno or node.lineno)
            if isinstance(node, ast.ClassDef):
                visit(node.body, f"{name}.", True)

    visit(tree.body, "", False)

    open_region: tuple[str, int] | None = None
    for number, line in enumerate(lines, start=1):
        text = line.strip()
        if text.startswith("# @lock-start"):
            if open_region:
                raise ParseError(f"nested region at line {number}")
            open_region = (text.removeprefix("# @lock-start").strip(), number)
        elif text == "# @lock-end":
            if not open_region:
                raise ParseError(f"unmatched # @lock-end at line {number}")
            add(f"@{open_region[0]}", "region", open_region[1], number)
            open_region = None
    if open_region:
        raise ParseError(f"unclosed region {open_region[0]!r}")
    return found


def fake_symbol_hash(source: str, symbol: Symbol) -> str:
    text = source.encode()[symbol.span.start_byte : symbol.span.end_byte]
    return hashlib.sha256(b"\n".join(line.rstrip() for line in text.splitlines())).hexdigest()


def simple_policy(before: str | None, after: str, path: str, lockfile: Lockfile) -> Verdict:
    """Naive policy good enough for end-to-end adapter tests. Not the real rules."""
    try:
        after_syms = fake_extract_symbols(after, path)
    except ParseError as e:
        return Verdict(False, [Violation(path, "parse_error", str(e))])
    violations = []
    for symbol_id, digest in lockfile.locks.items():
        if not symbol_id.startswith(f"{path}::"):
            continue
        if symbol_id not in after_syms:
            violations.append(Violation(symbol_id, "locked_removed", "locked symbol removed"))
        elif fake_symbol_hash(after, after_syms[symbol_id]) != digest:
            violations.append(Violation(symbol_id, "locked_modified", "locked symbol changed"))
    return Verdict(not violations, violations)


class FakeChecker:
    """Callable replacement for agentlock.core.policy.check that records every call."""

    def __init__(self, verdict: Verdict | None = None, fn: CheckFn | None = None):
        self.verdict = verdict or Verdict(ok=True)
        self.fn = fn
        self.calls: list[dict] = []

    def __call__(self, before, after, path, lockfile) -> Verdict:
        self.calls.append({"before": before, "after": after, "path": path, "lockfile": lockfile})
        if self.fn:
            return self.fn(before, after, path, lockfile)
        return self.verdict

    def reject(self, symbol: str, reason: str = "locked_modified", message: str = "nope") -> None:
        self.verdict = Verdict(False, [Violation(symbol, reason, message)])

    def raise_(self, exc: Exception) -> None:
        def boom(*_):
            raise exc

        self.fn = boom

    def use_simple_policy(self) -> None:
        self.fn = simple_policy

"""Stand-in core used to test everything outside src/agentlock/core before the real core exists."""

import ast
import hashlib
from collections.abc import Callable

from agentlock.core.types import (
    Lockfile,
    ParseError,
    Scope,
    Span,
    Symbol,
    SymbolId,
    Verdict,
    Violation,
)

CheckFn = Callable[[str | None, str, str, Lockfile, Scope], Verdict]


def _line_offsets(source: str) -> list[int]:
    offsets, total = [0], 0
    for line in source.encode().splitlines(keepends=True):
        total += len(line)
        offsets.append(total)
    return offsets


def fake_extract_symbols(source: str, path: str) -> dict[SymbolId, Symbol]:
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        raise ParseError(str(e)) from e
    lines, offsets = source.splitlines(), _line_offsets(source)
    found: dict[SymbolId, Symbol] = {}

    def visit(nodes, prefix: str, in_class: bool) -> None:
        for node in nodes:
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                continue
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            end = node.end_lineno or node.lineno
            name = f"{prefix}{node.name}"
            if isinstance(node, ast.ClassDef):
                kind = "class"
            else:
                kind = "method" if in_class else "function"
            marked = start >= 2 and lines[start - 2].strip() == "# @lock"
            span = Span(offsets[start - 1], offsets[end], start, end)
            found[f"{path}::{name}"] = Symbol(f"{path}::{name}", kind, span, marked)
            if isinstance(node, ast.ClassDef):
                visit(node.body, f"{name}.", True)

    visit(tree.body, "", False)
    return found


def fake_find_marked_symbols(source: str, path: str) -> set[SymbolId]:
    return {i for i, s in fake_extract_symbols(source, path).items() if s.locked_by_marker}


def fake_symbol_hash(source: str, symbol: Symbol) -> str:
    text = source.encode()[symbol.span.start_byte : symbol.span.end_byte]
    return hashlib.sha256(b"\n".join(line.rstrip() for line in text.splitlines())).hexdigest()


def simple_policy(
    before: str | None, after: str, path: str, lockfile: Lockfile, scope: Scope
) -> Verdict:
    """Naive policy good enough for end-to-end adapter tests. Not the real rules."""
    try:
        after_syms = fake_extract_symbols(after, path)
        before_syms = fake_extract_symbols(before, path) if before is not None else {}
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
    if scope.allowed:
        for symbol_id in set(before_syms) | set(after_syms):
            b, a = before_syms.get(symbol_id), after_syms.get(symbol_id)
            b_hash = b and fake_symbol_hash(before, b)
            a_hash = a and fake_symbol_hash(after, a)
            if b_hash != a_hash and symbol_id not in scope.allowed:
                violations.append(Violation(symbol_id, "out_of_scope", "not in task scope"))
    return Verdict(not violations, violations)


class FakeChecker:
    """Callable replacement for agentlock.core.policy.check that records every call."""

    def __init__(self, verdict: Verdict | None = None, fn: CheckFn | None = None):
        self.verdict = verdict or Verdict(ok=True)
        self.fn = fn
        self.calls: list[dict] = []

    def __call__(self, before, after, path, lockfile, scope) -> Verdict:
        self.calls.append(
            {"before": before, "after": after, "path": path, "lockfile": lockfile, "scope": scope}
        )
        if self.fn:
            return self.fn(before, after, path, lockfile, scope)
        return self.verdict

    def reject(self, symbol: str, reason: str = "locked_modified", message: str = "nope") -> None:
        self.verdict = Verdict(False, [Violation(symbol, reason, message)])

    def raise_(self, exc: Exception) -> None:
        def boom(*_):
            raise exc

        self.fn = boom

    def use_simple_policy(self) -> None:
        self.fn = simple_policy

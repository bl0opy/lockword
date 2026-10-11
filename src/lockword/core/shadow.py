"""Find bindings that would replace a locked symbol without editing it (ISSUES #11).

Python uses the *last* binding of a name in a scope. So after

    # @lock
    def tax_rate_for(region): ...

    def tax_rate_for(region): return 0.0        # or: tax_rate_for = lambda r: 0.0
                                                 # or: from evil import tax_rate_for

the locked function is dead code. The same goes for a method redefined later in its class,
and for a name assigned inside a locked region and reassigned outside it.

`find_shadows` walks the `ast` of the file and reports every binding of a locked name in the
locked symbol's own scope, other than the locked definition itself. Compound statements
(`if`, `for`, `try`, `with`, `match`) don't create scopes, so bindings inside them count too.
Nested functions, lambdas and comprehensions are separate scopes and are ignored.
"""

import ast
from collections.abc import Iterator

from lockword.config import SIGNATURE_SUFFIX
from lockword.core.types import Symbol

Binding = tuple[str, int, str]  # (name, line, what)


def find_shadows(source: str, symbols: dict[str, Symbol]) -> dict[str, list[Binding]]:
    """Locked symbol id -> bindings that shadow it (empty when nothing does)."""
    tree = ast.parse(source)
    result: dict[str, list[Binding]] = {}
    for symbol_id, symbol in symbols.items():
        qualified = symbol_id.split("::", 1)[1].removesuffix(SIGNATURE_SUFFIX)
        if symbol.kind == "region":
            parent_name, _ = qualified.split("@", 1)
            scope = resolve_scope(tree, parent_name)
            if scope is None:
                continue
            inside = [
                b for b in bindings(scope) if symbol.span.start_line <= b[1] <= symbol.span.end_line
            ]
            names = {b[0] for b in inside}
            shadows = [
                b
                for b in bindings(scope)
                if b[0] in names and not (symbol.span.start_line <= b[1] <= symbol.span.end_line)
            ]
        else:
            parent_name, _, name = qualified.rpartition(".")
            scope = resolve_scope(tree, parent_name)
            if scope is None:
                continue
            shadows = [
                b
                for b in bindings(scope)
                if b[0] == name and not (symbol.span.start_line <= b[1] <= symbol.span.end_line)
            ]
        if shadows:
            result[symbol_id] = sorted(shadows, key=lambda b: b[1])
    return result


def resolve_scope(tree: ast.Module, qualified: str) -> ast.AST | None:
    """The module, class or function node named by a qualified name ("", "A.b", "f.<locals>.g")."""
    node: ast.AST = tree
    for part in qualified.split(".") if qualified else []:
        if part == "<locals>":
            continue
        found = None
        for child in _body(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                if child.name == part:
                    found = child  # last definition wins, like Python
        if found is None:
            return None
        node = found
    return node


def bindings(scope: ast.AST) -> list[Binding]:
    """Every name bound directly in `scope` (not in nested defs/lambdas/comprehensions)."""
    return list(_bindings(_body(scope)))


def _body(node: ast.AST) -> list[ast.stmt]:
    return getattr(node, "body", []) if isinstance(node.body, list) else []  # type: ignore[attr-defined]


def _bindings(statements: list[ast.stmt]) -> Iterator[Binding]:
    for stmt in statements:
        yield from _statement_bindings(stmt)
        for field in ("body", "orelse", "finalbody"):
            inner = getattr(stmt, field, None)
            if isinstance(inner, list) and not isinstance(
                stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
            ):
                yield from _bindings(inner)
        for handler in getattr(stmt, "handlers", []):
            if handler.name:
                yield (handler.name, handler.lineno, "except ... as")
            yield from _bindings(handler.body)
        for case in getattr(stmt, "cases", []):
            yield from _pattern_names(case.pattern, case.pattern.lineno)
            yield from _bindings(case.body)


def _statement_bindings(stmt: ast.stmt) -> Iterator[Binding]:
    line = stmt.lineno
    if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef):
        yield (stmt.name, line, "def")
    elif isinstance(stmt, ast.ClassDef):
        yield (stmt.name, line, "class")
    elif isinstance(stmt, ast.Assign):
        for target in stmt.targets:
            yield from _target_names(target, line, "assignment")
    elif isinstance(stmt, ast.AnnAssign | ast.AugAssign):
        yield from _target_names(stmt.target, line, "assignment")
    elif isinstance(stmt, ast.Import | ast.ImportFrom):
        for alias in stmt.names:
            name = alias.asname or alias.name.split(".", 1)[0]
            if name != "*":
                yield (name, line, "import")
    elif isinstance(stmt, ast.For | ast.AsyncFor):
        yield from _target_names(stmt.target, line, "for target")
    elif isinstance(stmt, ast.With | ast.AsyncWith):
        for item in stmt.items:
            if item.optional_vars is not None:
                yield from _target_names(item.optional_vars, line, "with ... as")
    elif isinstance(stmt, ast.Global | ast.Nonlocal):
        for name in stmt.names:
            yield (name, line, "global/nonlocal")
    elif isinstance(stmt, ast.TypeAlias) if hasattr(ast, "TypeAlias") else False:
        yield (stmt.name.id, line, "type alias")
    # walrus targets anywhere in this statement's expressions bind in this scope too
    for node in ast.walk(stmt):
        if isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            yield (node.target.id, node.lineno, "walrus")


def _target_names(target: ast.expr, line: int, what: str) -> Iterator[Binding]:
    if isinstance(target, ast.Name):
        yield (target.id, line, what)
    elif isinstance(target, ast.Tuple | ast.List):
        for element in target.elts:
            yield from _target_names(element, line, what)
    elif isinstance(target, ast.Starred):
        yield from _target_names(target.value, line, what)


def _pattern_names(pattern: ast.pattern, line: int) -> Iterator[Binding]:
    for node in ast.walk(pattern):
        if isinstance(node, ast.MatchAs) and node.name:
            yield (node.name, line, "match capture")
        elif isinstance(node, ast.MatchStar) and node.name:
            yield (node.name, line, "match capture")
        elif isinstance(node, ast.MatchMapping) and node.rest:
            yield (node.rest, line, "match capture")

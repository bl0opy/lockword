"""STEP 4/5 — which symbols changed between two versions of a file?

    before                        after
    def a(): return 1             def a(): return 2     <- edited
    def b(): return 1             def b(): return 1     <- same
    def old(): pass               def new(): pass       <- removed + added

    changed_symbols(before, after, "app.py") -> {"app.py::a", "app.py::old", "app.py::new"}

How:
1. extract_symbols on both versions.
2. Id only in before -> changed. Only in after -> changed.
3. In both -> compare symbol_hash(before, ...) with symbol_hash(after, ...).

Notes:
- A rename looks like remove + add. Fine for v1.
- Editing a method also changes its class's hash (the class span contains it).
- before == "" means a new file: everything is added.
"""

from agentlock.core.types import SymbolId


def changed_symbols(before: str, after: str, path: str) -> set[SymbolId]:
    """Ids added, removed, or whose hash changed."""
    raise NotImplementedError

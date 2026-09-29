from agentlock.core.types import SymbolId


def changed_symbols(before: str, after: str, path: str) -> set[SymbolId]:
    """Symbols added, removed, or whose normalized text changed."""
    raise NotImplementedError

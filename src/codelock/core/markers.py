from codelock.core.types import SymbolId


def find_marked_symbols(source: str, path: str) -> set[SymbolId]:
    """Return ids of symbols that carry a `# @lock` marker directly above them (above decorators too)."""
    raise NotImplementedError

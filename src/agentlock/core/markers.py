from agentlock.core.types import SymbolId


def find_marked_symbols(source: str, path: str) -> set[SymbolId]:
    """Ids of symbols with a `# @lock` marker directly above them (above decorators too)."""
    raise NotImplementedError

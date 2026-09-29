from agentlock.core.types import Symbol, SymbolId


def extract_symbols(source: str, path: str) -> dict[SymbolId, Symbol]:
    """Parse `source` and return every function, class and method keyed by id.

    Raise agentlock.core.types.ParseError on unparseable input.
    """
    raise NotImplementedError

from agentlock.core.types import Symbol


def normalized_text(source: str, symbol: Symbol) -> str:
    """Canonical text of `symbol`; edits that don't change it are allowed on locked symbols."""
    raise NotImplementedError


def symbol_hash(source: str, symbol: Symbol) -> str:
    """Stable hash (e.g. sha256 hex) of normalized_text(source, symbol)."""
    raise NotImplementedError

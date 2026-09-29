from pathlib import Path

from agentlock import gitutil
from agentlock.core import normalize, symbols
from agentlock.core.types import SymbolId


def scan_locked(root: Path) -> dict[SymbolId, str]:
    """Current hash of every locked symbol (`# @lock` or region) in the repo."""
    result: dict[SymbolId, str] = {}
    for path in gitutil.source_files(root):
        source = (root / path).read_text()
        for symbol_id, symbol in symbols.extract_symbols(source, path).items():
            result[symbol_id] = normalize.symbol_hash(source, symbol)
    return result

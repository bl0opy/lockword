from pathlib import Path

from agentlock import gitutil
from agentlock.core import markers, normalize, symbols
from agentlock.core.types import ParseError, SymbolId


class OpsError(Exception):
    pass


def split_id(symbol_id: str) -> tuple[str, str]:
    path, sep, name = symbol_id.partition("::")
    if not sep or not path or not name:
        raise OpsError(f"expected path::Symbol, got {symbol_id!r}")
    return path, name


def normalize_id(root: Path, raw: str, cwd: Path | None = None) -> SymbolId:
    path, name = split_id(raw)
    absolute = ((cwd or Path.cwd()) / path).resolve()
    try:
        rel = absolute.relative_to(root.resolve()).as_posix()
    except ValueError as e:
        raise OpsError(f"{path} is outside the repository") from e
    return f"{rel}::{name}"


def current_hash(root: Path, symbol_id: SymbolId) -> str | None:
    """Hash of the symbol as it is on disk now; None if the file or symbol is missing."""
    path, _ = split_id(symbol_id)
    file = root / path
    if not file.exists():
        return None
    source = file.read_text()
    found = symbols.extract_symbols(source, path).get(symbol_id)
    return normalize.symbol_hash(source, found) if found else None


def scan_marked(root: Path) -> dict[SymbolId, str]:
    """Hashes for every `# @lock`-marked symbol in the repo."""
    result: dict[SymbolId, str] = {}
    for path in gitutil.source_files(root):
        source = (root / path).read_text()
        marked = markers.find_marked_symbols(source, path)
        if not marked:
            continue
        extracted = symbols.extract_symbols(source, path)
        for symbol_id in marked:
            if symbol_id in extracted:
                result[symbol_id] = normalize.symbol_hash(source, extracted[symbol_id])
    return result


def resolve_names(root: Path, names: list[str], cwd: Path | None = None) -> list[SymbolId]:
    """Turn `path::Symbol` or bare `Symbol` / `Class.method` into full symbol ids."""
    resolved, bare = [], []
    for name in names:
        (resolved if "::" in name else bare).append(name)
    resolved = [normalize_id(root, name, cwd) for name in resolved]
    if not bare:
        return resolved

    index: list[SymbolId] = []
    for path in gitutil.source_files(root):
        try:
            index += symbols.extract_symbols((root / path).read_text(), path)
        except ParseError:
            continue
    for name in bare:
        matches = [i for i in index if i.split("::", 1)[1] in (name,) or i.endswith(f".{name}")]
        exact = [i for i in matches if i.split("::", 1)[1] == name]
        matches = exact or matches
        if not matches:
            raise OpsError(f"no symbol named {name!r} found")
        if len(matches) > 1:
            raise OpsError(f"{name!r} is ambiguous: " + ", ".join(sorted(matches)))
        resolved.append(matches[0])
    return resolved

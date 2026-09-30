"""STEP 3/3 — allow or block a change. The only core function the rest of agentlock calls.

Inputs:
    before    file before the edit (None = new file)
    after     file after the edit
    path      "app.py"
    lockfile  lockfile.locks = {"app.py::parse_config": "a3f9c1..."}  (id -> saved hash)

Rules:
    after doesn't parse                  -> "parse_error"
    locked symbol gone from after        -> "locked_removed"
      (deleting its `# @lock` counts: the symbol is no longer locked)
    locked symbol's hash changed         -> "locked_modified"

What counts as locked for this file:
    1. every lockfile entry for this path (written by `agentlock sync`), and
    2. every symbol already marked in `before` but not in the lockfile yet — someone added
       `# @lock` and hasn't synced. Its saved hash is its hash in `before`.
"""

from agentlock.core import normalize, symbols
from agentlock.core.types import Lockfile, ParseError, Verdict, Violation


def check(before: str | None, after: str, path: str, lockfile: Lockfile) -> Verdict:
    """Return a Verdict for changing `path` from `before` to `after`."""
    try:
        after_symbols = symbols.extract_symbols(after, path)
    except ParseError as e:
        message = f"{e}. Fix the syntax or region markers; agentlock can't verify broken code."
        return Verdict(ok=False, violations=[Violation(path, "parse_error", message)])

    violations = []
    for symbol_id, saved_hash in locked_hashes(before, path, lockfile).items():
        name = symbol_id.split("::", 1)[1]

        if symbol_id not in after_symbols:
            message = (
                f"{name} is locked but is missing after this change "
                "(deleted, renamed, or its `# @lock` marker was removed). Restore it exactly."
            )
            violations.append(Violation(symbol_id, "locked_removed", message))
            continue

        new_hash = normalize.symbol_hash(after, after_symbols[symbol_id])
        if new_hash != saved_hash:
            message = f"{name} is locked and this change modifies it. Revert your edits to it."
            violations.append(Violation(symbol_id, "locked_modified", message))

    return Verdict(ok=not violations, violations=violations)


def locked_hashes(before: str | None, path: str, lockfile: Lockfile) -> dict[str, str]:
    """Saved hash of every locked symbol in `path`: lockfile entries plus unsynced markers."""
    prefix = f"{path}::"

    locked = {}
    for symbol_id, saved_hash in lockfile.locks.items():
        if symbol_id.startswith(prefix):
            locked[symbol_id] = saved_hash

    if before is None:
        return locked

    try:
        before_symbols = symbols.extract_symbols(before, path)
    except ParseError:
        return locked  # before was already broken; the lockfile is all we can trust

    for symbol_id, symbol in before_symbols.items():
        if symbol_id not in locked:
            locked[symbol_id] = normalize.symbol_hash(before, symbol)

    return locked

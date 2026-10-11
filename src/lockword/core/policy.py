"""STEP 3/3 — allow or block a change. The only core function the rest of lockword calls.

Inputs:
    before    file before the edit (None = new file)
    after     file after the edit
    path      "app.py"
    lockfile  lockfile.locks = {"app.py::parse_config": "a3f9c1..."}  (id -> saved hash)

Rules:
    after doesn't parse or compile          -> "parse_error"
    locked symbol gone from after           -> "locked_removed"
      (deleting its `# @lock` counts: the symbol is no longer locked;
       a region moved to another symbol gets a new id, so it counts too)
    locked symbol's hash changed            -> "locked_modified"
      (for a region, that includes moving it within its parent)
    locked name bound again in its scope    -> "locked_shadowed"
      (def/class/assignment/import/lambda after the locked one, or a method redefined
       later in the class, or a region's variables reassigned outside the region)

What counts as locked for this file:
    1. every lockfile entry for this path (written by `lockword sync`), and
    2. every symbol already marked in `before` but not in the lockfile yet — someone added
       `# @lock` and hasn't synced. Its saved hash is its hash in `before`.
"""

from lockword.config import SIGNATURE_SUFFIX
from lockword.core import normalize, shadow, symbols
from lockword.core.types import Lockfile, ParseError, Verdict, Violation


def check(before: str | None, after: str, path: str, lockfile: Lockfile) -> Verdict:
    """Return a Verdict for changing `path` from `before` to `after`."""
    locked = locked_hashes(before, path, lockfile)
    if not locked:
        return Verdict(ok=True)  # nothing locked here: the file may be anything

    problem = normalize.compile_problem(after, path)
    if problem:
        message = f"{problem}. Fix the syntax; lockword can't verify code Python won't run."
        return Verdict(ok=False, violations=[Violation(path, "parse_error", message)])
    try:
        after_symbols = symbols.extract_symbols(after, path)
    except ParseError as e:
        message = f"{e}. Fix the syntax or region markers; lockword can't verify broken code."
        return Verdict(ok=False, violations=[Violation(path, "parse_error", message)])

    violations = []
    present = {}
    for symbol_id, saved_hash in locked.items():
        name = symbol_id.split("::", 1)[1]

        if symbol_id not in after_symbols:
            message = (
                f"{display(name)} is locked but is missing after this change "
                "(deleted, renamed, moved, or its lock marker was removed or changed). "
                "Restore it exactly."
            )
            violations.append(Violation(symbol_id, "locked_removed", message))
            continue

        present[symbol_id] = after_symbols[symbol_id]
        new_hash = normalize.symbol_hash(after, after_symbols[symbol_id])
        if new_hash != saved_hash:
            symbol = after_symbols[symbol_id]
            if symbol.kind == "region":
                message = (
                    f"region {name} is locked and this change modifies or moves it. "
                    "Revert your edits to it and put it back where it was."
                )
            elif symbol.mode == "signature":
                message = (
                    f"the signature of {name.removesuffix(SIGNATURE_SUFFIX)} is locked (its "
                    "name, parameters, defaults, annotations, decorators and, for a class, its "
                    "bases) and this change modifies it. The body may change; revert your edits "
                    "to the signature."
                )
            elif symbol.mode == "test":
                message = (
                    f"test {name} is locked (this file has `# @lock tests`) and this change "
                    "modifies it. Fix the code under test, not the test; new tests may be added."
                )
            else:
                message = f"{name} is locked and this change modifies it. Revert your edits to it."
            violations.append(Violation(symbol_id, "locked_modified", message))

    for symbol_id, bindings in shadow.find_shadows(after, present).items():
        name = display(symbol_id.split("::", 1)[1])
        where = ", ".join(f"line {line} ({what} of {bound})" for bound, line, what in bindings)
        message = (
            f"{name} is locked, but this file binds its name again at {where}. "
            "That would replace the locked code. Remove the extra binding."
        )
        violations.append(Violation(symbol_id, "locked_shadowed", message))

    return Verdict(ok=not violations, violations=violations)


def display(name: str) -> str:
    """`charge#signature` -> `charge (signature)` for messages."""
    if name.endswith(SIGNATURE_SUFFIX):
        return f"{name.removesuffix(SIGNATURE_SUFFIX)} (signature)"
    return name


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

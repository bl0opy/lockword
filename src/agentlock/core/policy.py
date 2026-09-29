"""STEP 5/5 — allow or block a change. The only core function the rest of agentlock calls.

Inputs:
    before    file before the edit (None = new file)
    after     file after the edit
    path      "app.py"
    lockfile  lockfile.locks = {"app.py::parse_config": "a3f9c1..."}  (id -> saved hash)
    scope     scope.allowed = {"app.py::greet"}  (empty = no scope)

Examples:
    locked parse_config edited      -> Verdict(False, [Violation(id, "locked_modified", msg)])
    locked parse_config deleted     -> Verdict(False, [Violation(id, "locked_removed", msg)])
    unlocked greet edited, no scope -> Verdict(True)
    scope={greet}, parse_config edited -> Verdict(False, [Violation(id, "out_of_scope", msg)])

`msg` is shown to the AI agent. Make it say what to do.

Build order:
1. extract_symbols(after). ParseError -> "parse_error" violation.
2. For each lock whose id starts with f"{path}::":
       missing in after             -> "locked_removed"
       symbol_hash(after) != saved  -> "locked_modified"
3. Marker removed (`# @lock` gone, or a region's start/end marker gone) -> "marker_removed".
   A deleted `# @lock-end` usually surfaces as a ParseError in step 1 — that also blocks.
4. If scope.allowed: anything in changed_symbols(before or "", after, path) that isn't
   in scope.allowed -> "out_of_scope".
5. return Verdict(ok=not violations, violations=violations)

Decide: during a scope, may the AI add new functions? Module-level code outside any
symbol or region (imports, constants) isn't tracked — OK for v1?

Done when `agentlock demo` shows parse_config BLOCKED and greet allowed.
"""

from agentlock.core.types import Lockfile, Scope, Verdict


def check(before: str | None, after: str, path: str, lockfile: Lockfile, scope: Scope) -> Verdict:
    """Return a Verdict for changing `path` from `before` to `after`."""
    raise NotImplementedError

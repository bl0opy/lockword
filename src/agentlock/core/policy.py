"""STEP 5 of 5 — the verdict. The ONLY core function the rest of agentlock calls.

The Claude hook, `agentlock check`, and the pre-commit hook all hand you:
    before   - the file before the edit (None if the file is new)
    after    - the file as it would be after the edit
    path     - repo-relative path, e.g. "app.py"
    lockfile - lockfile.locks = {"app.py::parse_config": "a3f9c1..."}   (id -> saved hash)
    scope    - scope.allowed = {"app.py::greet"}   (empty set = no task scope active)
and act on the Verdict you return: ok=True lets the edit through, ok=False blocks it.

Example 1 — locked function edited -> BLOCK
    lockfile.locks = {"app.py::parse_config": "a3f9c1..."}
    after changes parse_config's body, so its hash is now "e81d4a..."
    -> Verdict(ok=False, violations=[
           Violation("app.py::parse_config", "locked_modified",
                     "parse_config is locked and its code changed")])

Example 2 — only an unlocked function edited, no scope -> ALLOW
    -> Verdict(ok=True)

Example 3 — scope active, agent edits something outside it -> BLOCK
    scope.allowed = {"app.py::greet"},  agent changed parse_config (not locked)
    -> Verdict(ok=False, violations=[Violation("app.py::parse_config", "out_of_scope", ...)])

The `message` you write is shown directly to the AI agent, so make it clear.

------------------------------------------------------------------------------------------
GUIDANCE
------------------------------------------------------------------------------------------
Build it in layers, testing each one before moving on:

1. Parse `after` with extract_symbols. If it raises ParseError -> return a
   "parse_error" violation. (Also: never let other exceptions escape silently — the
   caller already treats any crash as "blocked", but a clear message is nicer.)

2. Locks. Only look at locks for THIS file (ids starting with f"{path}::").
   For each one:
     missing from `after`             -> "locked_removed"
     symbol_hash(after, sym) != saved -> "locked_modified"

3. Markers. A symbol with `# @lock` in `before` but not in `after`, while the code is
   otherwise the same -> "marker_removed"? (Otherwise an agent can delete the marker
   today and edit the function tomorrow.) Your call.

4. Scope. If scope.allowed is not empty:
     changed = changed_symbols(before or "", after, path)
     anything in changed that isn't in scope.allowed -> "out_of_scope"
   Decide: are brand-new functions allowed during a scoped task?
   Decide: module-level code (imports, constants) — those aren't symbols at all, so
   changed_symbols won't see them. Is that OK for v1?

5. Return Verdict(ok=not violations, violations=violations).

Reasons you can use (from types.py):
    "locked_modified", "locked_removed", "out_of_scope", "parse_error", "marker_removed"

When it works: run `agentlock demo`. You should see parse_config BLOCKED and greet allowed.
"""

from agentlock.core.types import Lockfile, Scope, Verdict


def check(before: str | None, after: str, path: str, lockfile: Lockfile, scope: Scope) -> Verdict:
    """Single entry point used by every adapter. before=None means new file.

    See the module docstring above for examples and the build order.
    """
    raise NotImplementedError

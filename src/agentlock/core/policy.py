"""STEP 3/3 — allow or block a change. The only core function the rest of agentlock calls.

Inputs:
    before    file before the edit (None = new file)
    after     file after the edit
    path      "app.py"
    lockfile  lockfile.locks = {"app.py::parse_config": "a3f9c1..."}  (id -> saved hash)

The lockfile is written by `agentlock sync` from the markers in your code.

Examples:
    locked parse_config edited       -> Verdict(False, [Violation(id, "locked_modified", msg)])
    parse_config deleted, or its
      `# @lock` comment removed      -> Verdict(False, [Violation(id, "locked_removed", msg)])
    unlocked greet edited            -> Verdict(True)
    after doesn't parse              -> Verdict(False, [Violation(path, "parse_error", msg)])

`msg` is shown to the AI agent. Make it say what to do.

Build order:
1. extract_symbols(after, path). ParseError -> "parse_error" violation, return.
2. For each lock whose id starts with f"{path}::":
       not in after's symbols       -> "locked_removed"
       (a deleted `# @lock` also lands here — the symbol is no longer "locked")
       symbol_hash(after, sym) != saved hash -> "locked_modified"
3. return Verdict(ok=not violations, violations=violations)

Decide: a symbol marked in `before` but not yet in the lockfile (someone added
`# @lock` but hasn't run `agentlock sync`) — treat it as locked using
symbol_hash(before, ...) as the saved hash? Safer, and that's what `before` is for.

Done when `agentlock demo` shows parse_config BLOCKED and greet allowed.
"""

from agentlock.core.types import Lockfile, Verdict


def check(before: str | None, after: str, path: str, lockfile: Lockfile) -> Verdict:
    """Return a Verdict for changing `path` from `before` to `after`."""
    raise NotImplementedError

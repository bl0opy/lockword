"""STEP 2/5 — which symbols are marked for locking?

Input (path="app.py"):

    # @lock
    def parse_config(text): ...

    def greet(name): ...

    # @lock
    @staticmethod
    def helper(): ...

    # @lock-start db-settings
    DB_HOST = "prod"
    # @lock-end

Output:

    {"app.py::parse_config", "app.py::helper", "app.py::@db-settings"}

Rules:
- `# @lock` must be the comment directly above the def/class — or above its decorators.
- Every region is marked by definition (its markers are the lock).

How:
- In the tree, `# @lock` is a "comment" node just before the definition. Check the
  definition's .prev_named_sibling (use the decorated_definition wrapper if there is one).
- Easiest: set Symbol.locked_by_marker inside extract_symbols (regions always True),
  then this function is just:
      {id for id, s in extract_symbols(source, path).items() if s.locked_by_marker}

Decide: blank line between marker and def still counts? Accept `#@lock` without a space?
Constants: agentlock.config.MARKER, REGION_START, REGION_END.
"""

from agentlock.core.types import SymbolId


def find_marked_symbols(source: str, path: str) -> set[SymbolId]:
    """Ids of symbols with a `# @lock` above them (above decorators too), plus all regions."""
    raise NotImplementedError

"""STEP 2 of 5 — find which symbols have a `# @lock` comment above them.

Example input (path="app.py"):

    # @lock
    def parse_config(text):
        ...

    def greet(name):
        ...

    # @lock
    @staticmethod
    def helper():
        ...

Expected output:

    {"app.py::parse_config", "app.py::helper"}

    greet is not included — no marker above it.
    helper IS included — the marker sits above its decorator, which counts.

------------------------------------------------------------------------------------------
GUIDANCE
------------------------------------------------------------------------------------------
In tree-sitter, `# @lock` is its own node with type "comment", sitting right before the
function in the tree:

    module
      comment               <- "# @lock"
      function_definition   <- parse_config

So for each function/class node (or its decorated_definition wrapper), look at
`node.prev_named_sibling`. If it's a comment whose text is "# @lock", it's marked.

Two ways to build this — pick one:
  a) Reuse symbols.py: call extract_symbols(), and have IT set locked_by_marker on each
     Symbol. Then this function is one line: return the ids where locked_by_marker is True.
  b) Walk the tree again here on your own.
  (a) keeps the tree-walking in one place. Recommended.

Watch out for:
- A blank line between the comment and the def — still marked? (tree-sitter will still
  call the comment the previous sibling. Compare line numbers if you want to be strict.)
- `#@lock`, `# @lock  ` (extra spaces), `# @lock: reason` — which do you accept?
  The constant agentlock.config.MARKER is "# @lock".
- A marker above a method inside a class — same logic, just one level deeper.
- The comment belongs to the decorator stack: marker -> @decorator -> def.
"""

from agentlock.core.types import SymbolId


def find_marked_symbols(source: str, path: str) -> set[SymbolId]:
    """Ids of symbols with a `# @lock` marker directly above them (above decorators too).

    See the module docstring above for the example and guidance.
    """
    raise NotImplementedError

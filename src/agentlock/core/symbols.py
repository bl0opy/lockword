"""STEP 1/3 — find everything that's locked in a file.

Locked = a def/class with `# @lock` on the line directly above it (or above its decorators),
or a `# @lock-start <name>` ... `# @lock-end` region. Everything else is ignored.

Input (path="app.py"):

    # @lock
    def parse_config(text):
        return text.split("=")

    def greet(name):                 <- no marker: NOT returned
        return name

    class Client:
        # @lock
        def send(self):
            return 1

    # @lock-start db-settings
    DB_HOST = "prod"
    # @lock-end

Output:

    {
      "app.py::parse_config": Symbol(kind="function", span=Span(8, 58, 2, 3)),
      "app.py::Client.send":  Symbol(kind="method",   span=...),
      "app.py::@db-settings": Symbol(kind="region",   span=...),
    }

WHY LINE NUMBERS, NOT SIBLINGS: tree-sitter attaches comments inconsistently. A `# @lock`
before the first method of a class becomes a child of the class_definition, not of its
body block. So never ask "what node is before this def?". Ask "is there a `# @lock` on
the line above this def?".

Node API: .type  .named_children  .child_by_field_name("name"|"body"|"definition")
          .text (bytes)  .start_point.row / .end_point.row (0-based)
          .start_byte / .end_byte  root.has_error

Gotchas:
- Offsets are UTF-8 bytes. Slice source.encode()[a:b], never source[a:b].
- Comment text is the whole comment: b"# @lock". Decode and .strip() before comparing.
- For a decorated def, the marker sits above the decorator: check the decorated_definition's
  start line, but read the name from the inner definition.

Decide (write it in the README): nested defs (def inside def) — lockable, or skip?
Same locked name twice — error or last wins? Span starts at decorator or at `def`?
"""

from collections import deque

import tree_sitter_python as tspython
from tree_sitter import Language, Node, Parser

from agentlock.config import MARKER
from agentlock.core.types import ParseError, Span, Symbol, SymbolId

PARSER = Parser(Language(tspython.language()))


def extract_symbols(source: str, path: str) -> dict[SymbolId, Symbol]:
    """Return every locked def/class/method and region, keyed by id. Raise ParseError if broken."""
    root = PARSER.parse(source.encode()).root_node
    if root.has_error:
        raise ParseError(f"{path} does not parse")
    comments = find_comments(root)
    marker_rows = {c.start_point.row for c in comments if comment_text(c) == MARKER}
    symbols = find_definitions(root, path, marker_rows)
    symbols.update(find_regions(comments, path))
    return symbols


def find_comments(root: Node) -> list[Node]:
    """Every "comment" node in the tree, sorted by position (start_byte).

    Walk the WHOLE tree iteratively (a stack, like show()). Comments can be anywhere.
    """
    comments = []
    stack = deque([root])

    while stack:
        node = stack.pop()

        if node.type == "comment":
            comments.append(node)

        stack.extend(node.named_children)

    # the stack doesn't visit nodes in file order, so sort by where each comment starts
    return sorted(comments, key=lambda comment: comment.start_byte)


def comment_text(node: Node) -> str:
    """b"# @lock  " -> "# @lock". Decode the node's text and strip whitespace."""
    raise NotImplementedError


def find_definitions(root: Node, path: str, marker_rows: set[int]) -> dict[SymbolId, Symbol]:
    """Every def/class whose first line (decorators included) sits right below a marker.

    Walk iteratively with a stack of (node, prefix), starting at (root, ""):
        prefix is "" at module level and "Client." inside class Client.
    For each named child of the node you popped:
        - decorated_definition -> the real def/class is unwrap(child)
        - function_definition / class_definition:
            marked if (child.start_point.row - 1) in marker_rows   <- use the OUTER node's row
            name = prefix + name of the inner definition
            kind = "class" | "method" (prefix != "") | "function"
        - class_definition (marked or not!) -> push (its body block, prefix + "Name.")
          so methods get found. Don't descend into function bodies unless you decided
          nested defs are lockable.
    """
    raise NotImplementedError


def find_regions(comments: list[Node], path: str) -> dict[SymbolId, Symbol]:
    """Pair each "# @lock-start <name>" with the next "# @lock-end". Id = "<path>::@<name>".

    Loop the comments in order, remembering the currently open start node (or None).
    Span = start comment's start through end comment's end (build it by hand, not to_span).
    Raise ParseError for: end without start, start without end, start inside an open region,
    missing name, duplicate name.
    """
    raise NotImplementedError


def unwrap(node: Node) -> Node:
    """decorated_definition -> the function/class inside it. Anything else -> itself."""
    raise NotImplementedError


def to_span(node: Node) -> Span:
    """Span from a node. Remember: tree-sitter rows are 0-based, Span lines are 1-based."""
    raise NotImplementedError

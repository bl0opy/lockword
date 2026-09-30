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

from agentlock.config import MARKER, REGION_END, REGION_START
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
    return node.text.decode().strip()


def find_definitions(root: Node, path: str, marker_rows: set[int]) -> dict[SymbolId, Symbol]:
    """Every def/class whose first line (decorators included) sits right below a `# @lock`."""
    result = {}
    stack = deque([(root, "")])

    while stack:
        node, prefix = stack.pop()

        for child in node.named_children:
            outer = child
            inner = unwrap(child)

            if inner.type not in ("function_definition", "class_definition"):
                continue  # not a definition (an import, an assignment, ...)

            name = prefix + inner.child_by_field_name("name").text.decode()
            line_above = outer.start_point.row - 1

            if line_above in marker_rows:
                if inner.type == "class_definition":
                    kind = "class"
                elif prefix != "":
                    kind = "method"
                else:
                    kind = "function"

                symbol_id = f"{path}::{name}"
                result[symbol_id] = Symbol(id=symbol_id, kind=kind, span=to_span(outer))

            if inner.type == "class_definition":
                # look inside every class, marked or not, for marked methods
                body = inner.child_by_field_name("body")
                stack.append((body, name + "."))

    return result


def find_regions(comments: list[Node], path: str) -> dict[SymbolId, Symbol]:
    """Pair each "# @lock-start <name>" with the next "# @lock-end". Id = "<path>::@<name>"."""
    result = {}
    open_start = None  # the "# @lock-start" comment we're inside, or None
    open_name = None

    for comment in comments:
        text = comment_text(comment)
        line = comment.start_point.row + 1

        if text.startswith(REGION_START):
            if open_start is not None:
                raise ParseError(f"{path}:{line}: region inside region {open_name!r}")

            name = text.removeprefix(REGION_START).strip()
            if name == "":
                raise ParseError(f"{path}:{line}: {REGION_START} needs a name")

            open_start = comment
            open_name = name

        elif text == REGION_END:
            if open_start is None:
                raise ParseError(f"{path}:{line}: {REGION_END} without a {REGION_START}")

            symbol_id = f"{path}::@{open_name}"
            if symbol_id in result:
                raise ParseError(f"{path}:{line}: duplicate region name {open_name!r}")

            span = Span(
                start_byte=open_start.start_byte,
                end_byte=comment.end_byte,
                start_line=open_start.start_point.row + 1,
                end_line=comment.end_point.row + 1,
            )
            result[symbol_id] = Symbol(id=symbol_id, kind="region", span=span)

            open_start = None
            open_name = None

    if open_start is not None:
        line = open_start.start_point.row + 1
        raise ParseError(f"{path}:{line}: region {open_name!r} is never closed")

    return result


def unwrap(node: Node) -> Node:
    """decorated_definition -> the function/class inside it. Anything else -> itself."""
    if node.type == "decorated_definition":
        return node.child_by_field_name("definition")
    return node


def to_span(node: Node) -> Span:
    """Span from a node. tree-sitter rows are 0-based, Span lines are 1-based."""
    return Span(
        start_byte=node.start_byte,
        end_byte=node.end_byte,
        start_line=node.start_point.row + 1,
        end_line=node.end_point.row + 1,
    )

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

    def apply(p):
        # @lock-start cap
        p = min(p, 50)
        # @lock-end
        return p

Output:

    {
      "app.py::parse_config":  Symbol(kind="function", span=Span(8, 58, 2, 3)),
      "app.py::Client.send":   Symbol(kind="method",   span=...),
      "app.py::@db-settings":  Symbol(kind="region",   span=..., anchor=""),
      "app.py::apply@cap":     Symbol(kind="region",   span=..., anchor="0"),
    }

Region ids carry the enclosing def/class (`apply@cap`, `Client.send@cap`, `f.<locals>.g@cap`
for a def nested in a def) and an *anchor*: the region's position among its parent's
statements, plus any compound statements it sits in ("2/if_statement/0" = inside the `if`
that is the 3rd statement, as its first statement). Both go into the hash, so a region moved
verbatim — below a `return`, under `if False:`, into another function — counts as changed
(ISSUES #10).

WHY LINE NUMBERS, NOT SIBLINGS: tree-sitter attaches comments inconsistently. A `# @lock`
before the first method of a class becomes a child of the class_definition, not of its
body block. So never ask "what node is before this def?". Ask "is there a `# @lock` on
the line above this def?".

Gotchas:
- Offsets are UTF-8 bytes. Slice source.encode()[a:b], never source[a:b].
- Line endings are unified to `\\n` before parsing, so spans refer to the unified text.
  normalize.py does the same, so the two always agree.
"""

from collections import deque

import tree_sitter_python as tspython
from tree_sitter import Language, Node, Parser

from agentlock.config import MARKER, REGION_END, REGION_START
from agentlock.core.normalize import unify_newlines
from agentlock.core.types import ParseError, Span, Symbol, SymbolId

PARSER = Parser(Language(tspython.language()))
DEFINITIONS = ("function_definition", "class_definition")


def extract_symbols(source: str, path: str) -> dict[SymbolId, Symbol]:
    """Return every locked def/class/method and region, keyed by id. Raise ParseError if broken."""
    root = PARSER.parse(unify_newlines(source).encode()).root_node
    if root.has_error:
        raise ParseError(f"{path} does not parse")
    comments = find_comments(root)
    marker_rows = {c.start_point.row for c in comments if comment_text(c) == MARKER}
    symbols = find_definitions(root, path, marker_rows)
    symbols.update(find_regions(root, comments, path))
    return symbols


def find_comments(root: Node) -> list[Node]:
    """Every "comment" node in the tree, sorted by position (start_byte)."""
    comments = []
    stack = deque([root])
    while stack:
        node = stack.pop()
        if node.type == "comment":
            comments.append(node)
        stack.extend(node.named_children)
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

            if inner.type not in DEFINITIONS:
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


def find_regions(root: Node, comments: list[Node], path: str) -> dict[SymbolId, Symbol]:
    """Pair each "# @lock-start <name>" with the next "# @lock-end".

    Id = "<path>::<enclosing symbol>@<name>" (or "<path>::@<name>" at module level).
    Region names are unique per file. Regions don't nest.
    """
    result = {}
    open_start = None  # the "# @lock-start" comment we're inside, or None
    open_name = None
    seen_names: set[str] = set()

    for comment in comments:
        text = comment_text(comment)
        line = comment.start_point.row + 1

        if text.startswith(REGION_START):
            if open_start is not None:
                raise ParseError(f"{path}:{line}: region inside region {open_name!r}")

            name = text.removeprefix(REGION_START).strip()
            if name == "":
                raise ParseError(f"{path}:{line}: {REGION_START} needs a name")
            if name in seen_names:
                raise ParseError(f"{path}:{line}: duplicate region name {name!r}")

            open_start = comment
            open_name = name

        elif text == REGION_END:
            if open_start is None:
                raise ParseError(f"{path}:{line}: {REGION_END} without a {REGION_START}")

            span = Span(
                start_byte=open_start.start_byte,
                end_byte=comment.end_byte,
                start_line=open_start.start_point.row + 1,
                end_line=comment.end_point.row + 1,
            )
            first = first_statement(root, span) or open_start
            parent = enclosing_symbol(first)
            symbol_id = f"{path}::{parent}@{open_name}"
            result[symbol_id] = Symbol(
                id=symbol_id, kind="region", span=span, anchor=anchor_of(first)
            )
            seen_names.add(open_name)
            open_start = None
            open_name = None

    if open_start is not None:
        line = open_start.start_point.row + 1
        raise ParseError(f"{path}:{line}: region {open_name!r} is never closed")

    return result


def first_statement(root: Node, span: Span) -> Node | None:
    """The outermost non-comment named node that lies fully inside the span, or None."""
    stack = deque([root])
    best = None
    while stack:
        node = stack.pop()
        for child in node.named_children:
            if child.end_byte <= span.start_byte or child.start_byte >= span.end_byte:
                continue
            inside = child.start_byte >= span.start_byte and child.end_byte <= span.end_byte
            if inside and child.type != "comment":
                if best is None or child.start_byte < best.start_byte:
                    best = child
            elif not inside:
                stack.append(child)  # straddles the region: look inside it
    return best


def enclosing_symbol(node: Node) -> str:
    """Qualified name of the def/class the node sits in: "Client.send", "f.<locals>.g", "".

    Follows Python's __qualname__ rules so a region in a nested def can't collide with a
    method of a class of the same name.
    """
    chain = []
    parent = node.parent
    while parent is not None:
        if parent.type in DEFINITIONS:
            chain.append(parent)
        parent = parent.parent
    chain.reverse()
    parts = []
    for i, definition in enumerate(chain):
        if i > 0 and chain[i - 1].type == "function_definition":
            parts.append("<locals>")
        parts.append(definition.child_by_field_name("name").text.decode())
    return ".".join(parts)


def anchor_of(node: Node) -> str:
    """Position path from the enclosing def/class (or module) body down to `node`.

    Inside a function body every level carries a statement index: "0" = first statement of
    the body; "2/if_statement/0" = first statement inside the `if` that is the body's third
    statement. Moving a region past another statement (below a `return`, after the code that
    reads it) changes the anchor.

    At module and class level only the compound-statement chain is recorded ("" for a plain
    top-level region, "if_statement" for one under an `if`): statements there run once, top
    to bottom, so moving a region below its first use fails loudly at import and rebinding
    its names is caught as shadowing. Not counting indices there means adding an import or
    deleting a function above a settings region doesn't count as moving it.

    Comments and a leading docstring never count as statements.
    """
    parts = []
    child = node
    parent = node.parent
    in_function = enclosing_definition(node) == "function_definition"
    while parent is not None:
        if parent.type in ("block", "module"):
            if in_function:
                parts.append(str(statement_index(parent, child)))
            grand = parent.parent
            if grand is None or grand.type in DEFINITIONS:
                break
            parts.append(grand.type)
            child, parent = grand, grand.parent
            continue
        parts.append(parent.type)
        child, parent = parent, parent.parent
    parts.reverse()
    return "/".join(p for p in parts if p)


def enclosing_definition(node: Node) -> str | None:
    parent = node.parent
    while parent is not None:
        if parent.type in DEFINITIONS:
            return parent.type
        parent = parent.parent
    return None


def statement_index(block: Node, child: Node) -> int:
    """How many real statements precede `child` in `block`. Comments/docstring don't count."""
    statements = [n for n in block.named_children if n.type != "comment"]
    if statements and is_docstring(statements[0]):
        statements = statements[1:]
    return sum(1 for n in statements if n.start_byte < child.start_byte)


def is_docstring(node: Node) -> bool:
    return (
        node.type == "expression_statement"
        and len(node.named_children) == 1
        and node.named_children[0].type == "string"
    )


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

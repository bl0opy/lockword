"""STEP 1/3 — find everything that's locked in a file.

Locked = a def/class with `# @lock` directly above it, or a `# @lock-start`/`# @lock-end` region.
Everything else is ignored.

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
    Span(start_byte, end_byte, start_line, end_line), lines 1-based.

Tree-sitter setup:

    from tree_sitter import Language, Parser
    import tree_sitter_python as tspython

    PY = Language(tspython.language())
    root = Parser(PY).parse(source.encode()).root_node

The tree for a marked, decorated function:

    module
      comment                      "# @lock"          <- the marker
      decorated_definition         wraps decorator(s) + the real function
        decorator
        definition: function_definition
          name: identifier         "greet"

Node API: .type  .children  .child_by_field_name("name"|"body"|"definition")
          .text (bytes)  .start_point.row / .end_point.row (0-based)
          .start_byte / .end_byte  .prev_named_sibling  root.has_error

Build order:
1. Top-level functions with `# @lock` above them: loop root.children, keep
   "function_definition" whose .prev_named_sibling is a "# @lock" comment.
2. Classes the same way. Then methods: repeat inside each class's body block
   (all classes, marked or not). Method id = "Class.method".
3. Unwrap "decorated_definition": the marker sits above the wrapper, the name is inside
   .child_by_field_name("definition"). Decide: span starts at decorator or at `def`?
4. Regions: find every "comment" node in the tree (walk all of it — regions can sit
   inside functions). Pair "# @lock-start <name>" with the next "# @lock-end".
   Id = "<path>::@<name>". Span = start marker through end marker.
   Unmatched marker, missing name, duplicate name, or overlap -> raise ParseError.
5. root.has_error -> raise ParseError.

Gotchas:
- Offsets are UTF-8 bytes. Slice source.encode()[a:b], never source[a:b].
- Constants: agentlock.config.MARKER, REGION_START, REGION_END.

Decide (write it in the README): marker with a blank line before the def — counts?
Same locked name defined twice — error or last wins?
"""

from agentlock.core.types import Symbol, SymbolId


def extract_symbols(source: str, path: str) -> dict[SymbolId, Symbol]:
    """Return every locked def/class/method and region, keyed by id. Raise ParseError if broken."""
    raise NotImplementedError

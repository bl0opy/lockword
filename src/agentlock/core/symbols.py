"""STEP 1/5 — list every function, class, method and region in a file.

Input (path="app.py"):

    # @lock
    def parse_config(text):
        return text.split("=")

    class Client:
        def send(self):
            return 1

    # @lock-start db-settings
    DB_HOST = "prod"
    # @lock-end

Output:

    {
      "app.py::parse_config": Symbol(kind="function", span=Span(8, 58, 2, 3), marker=True),
      "app.py::Client":       Symbol(kind="class",    ...),
      "app.py::Client.send":  Symbol(kind="method",   ...),
      "app.py::@db-settings": Symbol(kind="region",   ..., marker=True),
    }
    (marker = locked_by_marker)  Span(start_byte, end_byte, start_line, end_line), lines 1-based.

Tree-sitter setup:

    from tree_sitter import Language, Parser
    import tree_sitter_python as tspython

    PY = Language(tspython.language())
    root = Parser(PY).parse(source.encode()).root_node

The tree for a function inside a class, with a decorator:

    module
      comment                      "# @lock"
      function_definition          name via .child_by_field_name("name")
      class_definition
        block                      the class body — methods live in here
          decorated_definition     wraps decorator(s) + the real function
            decorator
            function_definition

Node API: .type  .children  .child_by_field_name("name"|"body")  .text (bytes)
          .start_point.row / .end_point.row (0-based)  .start_byte / .end_byte
          .prev_named_sibling  root.has_error

Explore:  def show(n, d=0): print("  "*d + n.type); [show(c, d+1) for c in n.named_children]

Build order:
1. Top-level functions: loop root.children, keep "function_definition", read name + lines.
2. Classes, then methods inside their body block. Method id = "Class.method".
3. Unwrap "decorated_definition". Decide: span starts at decorator or at `def`?
4. Regions: loop over "comment" nodes. Pair each "# @lock-start <name>" with the next
   "# @lock-end". Id = "<path>::@<name>". Span = start marker line through end marker line.
   Unmatched start/end, missing name, duplicate name, or overlap -> raise ParseError.
5. root.has_error -> raise ParseError.

Gotchas:
- Offsets are UTF-8 bytes. Slice source.encode()[a:b], never source[a:b].
- Regions are comments, so they can sit at module level or inside a function body.
  Search every comment in the tree, not just root.children.

Decide (write it in the README): nested defs — own symbol or part of the parent?
Same name defined twice — error or last wins?
"""

from agentlock.core.types import Symbol, SymbolId


def extract_symbols(source: str, path: str) -> dict[SymbolId, Symbol]:
    """Return every function, class, method and region, keyed by id. Raise ParseError if broken."""
    raise NotImplementedError

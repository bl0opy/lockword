"""STEP 1 of 5 — find every function, class and method in a file.

This is the foundation: every other core step works on the Symbols this returns.

Example input (path="app.py"):

    # @lock
    def parse_config(text):
        return dict(line.split("=") for line in text.splitlines())


    class Client:
        @staticmethod
        def send():
            return 1

Expected output:

    {
        "app.py::parse_config": Symbol(id="app.py::parse_config", kind="function",
                                       span=Span(8, 94, 2, 3), locked_by_marker=True),
        "app.py::Client":       Symbol(id="app.py::Client", kind="class", ...),
        "app.py::Client.send":  Symbol(id="app.py::Client.send", kind="method", ...),
    }

    Span(start_byte, end_byte, start_line, end_line) — lines are 1-based.
    Id format: "<path>::<Name>" and "<path>::<Class>.<method>" for methods.

------------------------------------------------------------------------------------------
TREE-SITTER CRASH COURSE
------------------------------------------------------------------------------------------
tree-sitter turns source code into a tree of "nodes". Setup (safe to copy):

    from tree_sitter import Language, Parser
    import tree_sitter_python as tspython

    PY = Language(tspython.language())
    tree = Parser(PY).parse(source.encode())   # it wants bytes, not str
    root = tree.root_node                      # type "module" — the whole file

For the example above, the tree looks like this (named nodes only):

    module                          lines 1-10
      comment                       lines 1-1    bytes 0-7      <- "# @lock"
      function_definition           lines 2-3    bytes 8-94     name='parse_config'
        identifier                                              <- the name
        parameters
        block                                                   <- the body
      class_definition              lines 6-9    bytes 97-161   name='Client'
        identifier
        block                                                   <- class body
          decorated_definition      lines 7-9    bytes 115-161  <- decorator + function
            decorator               lines 7-7                   <- "@staticmethod"
            function_definition     lines 8-9    bytes 133-161  name='send'

Things you can do with any node:

    node.type                          # "function_definition", "class_definition", ...
    node.children                      # direct children (list of nodes)
    node.named_children                # same, minus punctuation like "(" and ":"
    node.child_by_field_name("name")   # the identifier node; .text gives b'parse_config'
    node.child_by_field_name("body")   # the block node
    node.start_point.row               # 0-based line!  (+1 for Span.start_line)
    node.end_point.row
    node.start_byte, node.end_byte     # byte offsets into source.encode()
    node.prev_named_sibling            # the node just before this one (handy for markers)
    root.has_error                     # True if the code didn't parse cleanly

Explore it yourself — paste this into a python shell and try different snippets:

    def show(node, depth=0):
        print("  " * depth + node.type, node.start_point, node.end_point)
        for child in node.named_children:
            show(child, depth + 1)

    show(Parser(PY).parse(b"def f():\\n    pass\\n").root_node)

------------------------------------------------------------------------------------------
GUIDANCE (build it in this order)
------------------------------------------------------------------------------------------
1. Parse, then walk root.children. Pick out "function_definition" nodes. Get each name
   and line numbers. Return Symbols for plain top-level functions only. Test that.
2. Add "class_definition". Then look inside the class's body block for methods —
   same idea, but the id becomes "Class.method" and kind becomes "method".
3. Handle "decorated_definition": it WRAPS the real function/class. Unwrap it to get the
   name. Decide: does the Span start at the decorator line or the `def` line?
   (Hint: if decorators are part of the span, adding @cache to a locked function counts
   as a change. Is that what you want?)
4. If root.has_error: raise ParseError. Never guess on broken code — fail closed.
5. locked_by_marker: you can return False everywhere at first, and fill it in from
   markers.py (step 2) later.

Gotchas:
- Byte offsets are into UTF-8 bytes, not str indexes. "é" is 1 char but 2 bytes.
  Slice source.encode()[start:end], never source[start:end].
- Ids use the `path` argument exactly as given (repo-relative, forward slashes).

Decide and write down in the README:
- Nested functions (a def inside a def) — their own symbol, or just part of the parent?
- Same name defined twice in one file — raise, or last one wins?
"""

from agentlock.core.types import Symbol, SymbolId


def extract_symbols(source: str, path: str) -> dict[SymbolId, Symbol]:
    """Parse `source` and return every function, class and method, keyed by id.

    Raise agentlock.core.types.ParseError on unparseable input.
    See the module docstring above for the example, tree-sitter guide, and build order.
    """
    raise NotImplementedError

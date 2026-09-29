"""STEP 4 of 5 — given a file before and after an edit, which symbols changed?

Example (path="app.py"):

    before:                              after:
    def parse_config(text):              def parse_config(text):
        return text.split("=")               return text.split(":")     <- edited
    def greet(name):                     def greet(name):
        return f"hello {name}"               return f"hello {name}"     <- same
    def old():                           def brand_new():               <- old removed,
        pass                                 pass                          brand_new added

    changed_symbols(before, after, "app.py")
    -> {"app.py::parse_config", "app.py::old", "app.py::brand_new"}

------------------------------------------------------------------------------------------
GUIDANCE
------------------------------------------------------------------------------------------
You already have every tool you need from steps 1 and 3:

1. extract_symbols(before, path) -> symbols in the old file
   extract_symbols(after, path)  -> symbols in the new file
2. For each id:
     only in before  -> removed  -> changed
     only in after   -> added    -> changed
     in both         -> compare symbol_hash(before, old_sym) vs symbol_hash(after, new_sym)
                        different -> changed
3. Return the set of changed ids.

Think about:
- Classes contain methods. If a method changes, did the class change too?
  (Its span covers the method, so its hash changes. Is that what you want to report?)
- A rename (old -> brand_new above) looks exactly like "one removed + one added".
  That's fine for v1 — just be aware of it.
- `before` is "" for a brand-new file — that should just mean "everything was added".
"""

from agentlock.core.types import SymbolId


def changed_symbols(before: str, after: str, path: str) -> set[SymbolId]:
    """Symbols added, removed, or whose normalized text changed.

    See the module docstring above for the example and guidance.
    """
    raise NotImplementedError

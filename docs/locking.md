# Locking code

Locks live in your code as comments. `.lockword.json` records a fingerprint of each one; you never
edit it by hand.

## The four ways to lock

| Marker | Locks | Still editable |
|---|---|---|
| `# @lock` above a function, method or class | the whole definition, decorators included | nothing in it |
| `# @lock signature` above a function or method | its name, parameters, defaults, type hints and decorators | the body, docstring included |
| `# @lock signature` above a class | the class line (name, bases, decorators) and every method's signature | method bodies; new methods can be added |
| `# @lock-start <name>` … `# @lock-end` | the lines between the markers | everything outside them |
| `# @lock tests`, once, at the top level of a file | every existing test and fixture in the file | everything else; new tests can be added |

### Whole definitions

```python
# @lock
@cache
def tax_rate_for(region: str) -> float:
    rates = {"MI": 0.06, "CA": 0.0725}
    return rates.get(region, 0.0)
```

- The marker must be on the line directly above the `def` or `class`, or above its first
  decorator. A blank line in between means it isn't locked.
- A locked class covers everything in it: changing, adding or removing a method changes the class.
- To lock one method, put the marker above that method instead.
- Functions nested inside other functions can't be locked on their own; lock the outer one.

### Signatures only

Use this for a public API whose shape other code depends on, when the implementation may change.

```python
# @lock signature
def price_with_tax(subtotal: float, region: str = "MI") -> float:
    return round(subtotal * (1 + tax_rate_for(region)), 2)   # free to change
```

Adding a parameter, changing a default or type hint, renaming the function, or removing a
decorator is blocked. Rewriting the body is fine.

### Regions

Lock a few lines inside a larger function, or a block of settings:

```python
def apply_discount(subtotal: float, percent: float) -> float:
    # @lock-start discount-cap
    percent = min(percent, 50.0)
    # @lock-end
    return round(subtotal * (1 - percent / 100), 2)
```

- Region names must be unique in a file. Regions can't be nested.
- Inside a function, a region is tied to its position: moving it below a `return`, under an `if`,
  or after the code that uses it counts as a change. Adding statements after it doesn't.
- At module or class level, only the surrounding statement matters, so adding an import above a
  settings region is fine.

### Every test in a file

One line protects a test suite from being weakened:

```python
import pytest

# @lock tests


@pytest.fixture
def prices(): ...


def test_michigan_tax(): ...
```

It locks:
- functions whose names start with `test`;
- methods whose names start with `test`, in classes named `Test…` or subclassing `…TestCase`;
- functions decorated as fixtures (`@pytest.fixture`, `@fixture`).

Helpers that aren't tests or fixtures stay editable. New tests can be added. An agent can't change
an assertion, delete a test, or define a second `test_…` with the same name to replace it.

## What counts as a change

lockword compares the code's tokens, not its raw text:

| Doesn't count | Counts |
|---|---|
| Spaces inside a line | Any change to code: names, values, operators |
| Blank lines | Comments and docstrings |
| Line endings (`\n` vs `\r\n`) | String contents |
| Re-wrapping a long call over several lines (but a formatter that also adds a trailing comma does count; see [Troubleshooting](troubleshooting.md)) | Decorators |
| | Indentation that changes which block a line is in |

It also catches changes that don't touch the locked code itself:

- **Removal:** deleting the function, renaming it, moving it to another file or class, or deleting
  or changing its marker.
- **Redefinition:** anything later in the same scope that would replace the locked code: a second
  `def` with the same name, an assignment, an `import`, a `lambda`, a `for` or `with` target. For a
  region, reassigning a variable the region sets.
- **Broken code:** a file with locks must still parse and compile. If it doesn't, changes to it are
  blocked until it does.

## Lock ids

`lockword status` lists every lock by id:

| Id | Meaning |
|---|---|
| `billing.py::tax_rate_for` | a function |
| `billing.py::Invoice.total` | a method |
| `pricing.py::price_with_tax#signature` | a signature lock |
| `app.py::@settings` | a region at module level |
| `billing.py::apply_discount@discount-cap` | a region inside a function |

## Changing locks

There's no separate lock or unlock command: your code is the source of truth.

- **Add a lock:** add the marker, then `lockword sync`.
- **Remove a lock:** delete the marker, then `lockword sync`.
- **Change locked code yourself:** edit it, then `lockword sync`.

Commit `.lockword.json` with the change.

A marker you've added but not synced is already enforced against agents (they're judged against
the code as it was before their edit). The git hooks only enforce it after you sync and commit.
`lockword status` shows these as `unsynced`.

An unknown mode such as `# @lock frozen` is an error rather than an unlocked function. `sync`
refuses to run until it's fixed.

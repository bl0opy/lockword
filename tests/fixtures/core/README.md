# Core fixture cases

Each subfolder is one case, discovered by `tests/test_core_fixtures.py` and run against the
**real** core (marked `core`; skipped while the stubs raise `NotImplementedError`).

```
fixtures/core/
  edit_locked_body/
    before.py        # omit for a brand-new file (before=None)
    after.py
    expected.json
    config.json      # optional
```

`expected.json`:

```json
{
  "changed": ["mod.py::parse_config"],
  "violations": [{"symbol": "mod.py::parse_config", "reason": "locked_modified"}]
}
```

- `changed` (optional) — exact set returned by `diff.changed_symbols(before, after, path)`.
- `violations` — exact set of `(symbol, reason)` pairs from `policy.check`. Empty/missing = must pass.
  Messages are not compared.

`config.json` (all keys optional):

```json
{
  "path": "mod.py",
  "locks": ["mod.py::parse_config"],
  "scope": ["mod.py::greet"]
}
```

- `path` — repo-relative path used for symbol ids. Default `mod.py`.
- `locks` — symbols to lock; their hashes are computed from `before.py` with the real core.
- `scope` — active task scope. Empty = no scope.

Tip: one decision per case, named after the decision (`decorator_change_is_locked`,
`comment_only_edit_allowed`, `marker_removed_blocks`, …).

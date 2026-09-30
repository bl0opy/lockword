# Core fixture cases

Each subfolder is one case, run against the **real** core by `tests/test_core_fixtures.py`
(marked `core`). Together they are the spec for what the core allows and blocks.

```
fixtures/core/
  edit_locked_body/
    before.py        # omit for a brand-new file
    after.py
    expected.json
    config.json      # optional
```

The lockfile is built from `before.py`, as if `agentlock sync` ran on it.

`expected.json`:

```json
{
  "symbols": ["mod.py::parse_config"],
  "violations": [{"symbol": "mod.py::parse_config", "reason": "locked_modified"}]
}
```

- `symbols` (optional) — exact ids `extract_symbols(after.py)` should return.
- `violations` — exact `(symbol, reason)` pairs from `policy.check`. Empty/missing = must pass.

`config.json` (optional):

```json
{"path": "mod.py", "sync": true}
```

- `path` — path used in ids. Default `mod.py`.
- `sync` — `false` = start with an empty lockfile (marker added but never synced).

Name each case after the one rule it tests, usually ending in `_allowed` or `_blocks`:
`whitespace_inside_line_allowed`, `locked_function_shadowed_by_def_blocks`,
`region_moved_under_if_blocks`, …

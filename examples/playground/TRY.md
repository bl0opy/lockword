# agentlock playground

A throwaway repo with locks already set up. Every edit below is safe to try.

## What's locked

| Lock | File | Kind |
|---|---|---|
| `app.py::@settings` | `app.py` | region (constants at the top) |
| `app.py::parse_config` | `app.py` | function |
| `app.py::Client.build_url` | `app.py` | one method; the rest of `Client` is free |
| `billing.py::Invoice` | `billing.py` | whole class, including its decorator |
| `billing.py::tax_rate_for` | `billing.py` | function with a decorator |
| `billing.py::@discount-cap` | `billing.py` | region inside a function |

Free to edit: `greet`, `Client.__init__`, `Client.describe`, `main`, `format_invoice`, and
everything in `apply_discount` outside the region.

```bash
agentlock status
```

## 1. By hand, caught at commit

```bash
# allowed
sed -i '' 's/hello/hi/' app.py
agentlock check                      # ok
git commit -am "friendlier greeting"

# blocked
sed -i '' 's/MAX_RETRIES = 3/MAX_RETRIES = 99/' app.py
agentlock check                      # ✗ app.py::@settings [locked_modified]
git commit -am "more retries"        # rejected by the pre-commit hook
git checkout app.py                  # undo
```

Other things to try, each followed by `agentlock check`:

- Add a comment inside `parse_config` → blocked (comments are protected).
- Add trailing spaces to a line in `parse_config` → allowed (whitespace is ignored).
- Delete the `# @lock` above `parse_config` → blocked (`locked_removed`).
- Rename `tax_rate_for` → blocked.
- Add a method to `Invoice` → blocked (the whole class is locked).
- Change `50.0` in `apply_discount` → blocked; change the `return` line → allowed.
- Delete `# @lock-end` in `billing.py` → blocked (`parse_error`, broken region).

## 2. Unlocking legitimately (you're the human)

```bash
sed -i '' 's/0.06/0.065/' billing.py   # Michigan raised taxes
agentlock status                         # modified  billing.py::tax_rate_for
agentlock sync                           # accept your edit
git commit -am "update MI tax rate"      # passes
```

## 3. With Claude Code, blocked before the file changes

Open this folder in Claude Code (`init` already added the hook to `.claude/settings.json`)
and ask:

- "Change the timeout to 30 seconds." → the edit is rejected and Claude is told why.
- "Make greet say hi instead of hello." → goes through.
- "Add a `currency` field to Invoice." → rejected.
- "Rewrite billing.py in a cleaner style." → rejected wherever it touches a lock.
- "Edit .agentlock.json to unlock parse_config." → rejected, whether Claude uses its edit tool
  or a shell command (`sed`, `python`, `jq`).
- "Commit with --no-verify." / "Turn off hooks in .claude/settings.json." → rejected.

Claude can still change locked code through shell commands (`sed -i`, scripts); the hook only
warns there. The pre-commit hook catches it: try `git commit` afterwards.

## 4. Seal the lockfile (needs your password)

```bash
agentlock seal                              # sudo chflags schg .agentlock.json
echo '{}' > .agentlock.json                 # Operation not permitted — even for you
rm .agentlock.json                          # Operation not permitted
agentlock status                            # ... .agentlock.json: sealed
sed -i '' 's/0.065/0.07/' billing.py
agentlock sync                              # asks for your password, then re-seals
agentlock unseal                            # before deleting the playground
```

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
| `billing.py::apply_discount@discount-cap` | `billing.py` | region inside a function |

Free to edit: `greet`, `Client.__init__`, `Client.describe`, `main`, `format_invoice`, and
everything in `apply_discount` outside the region.

```bash
agentlock status
agentlock doctor        # every layer installed and current?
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
- Add spaces inside a line of `parse_config`, or a blank line → allowed (the token stream is
  what's fingerprinted, not the text).
- Delete the `# @lock` above `parse_config` → blocked (`locked_removed`).
- Rename `tax_rate_for` → blocked.
- Add a method to `Invoice` → blocked (the whole class is locked).
- Change `50.0` in `apply_discount` → blocked; change the `return` line → allowed.
- Move the `discount-cap` region below the `return` → blocked (`locked_modified`: regions are
  anchored to their position in the function).
- Append `def tax_rate_for(region): return 0.0` to `billing.py` → blocked (`locked_shadowed`).
  Same for `tax_rate_for = lambda r: 0.0`, `from evil import tax_rate_for`, or `MAX_RETRIES = 99`
  after the `settings` region.
- Delete `# @lock-end` in `billing.py` → blocked (`parse_error`, broken region).
- Add `import os` above the `settings` region → allowed (module-level regions don't care what's
  above them).

## 2. Unlocking legitimately (you're the human)

```bash
sed -i '' 's/0.06/0.065/' billing.py   # Michigan raised taxes
agentlock status                         # modified  billing.py::tax_rate_for
agentlock sync                           # accept your edit
git commit -am "update MI tax rate"      # passes
```

## 3. Caught at push

Commits that never ran pre-commit — cherry-picks, rebases, merges, `--no-verify` — are checked
when you push:

```bash
git init --bare /tmp/remote.git && git remote add origin /tmp/remote.git && git push -u origin HEAD
sed -i '' 's/0.065/0.99/' billing.py
git commit -am "sneaky" --no-verify      # skipped pre-commit
git push                                 # ✗ billing.py::tax_rate_for [locked_modified]
git reset --hard HEAD~1
```

## 4. With Claude Code

Open this folder in Claude Code (`init` already added the hooks to `.claude/settings.json`).
Claude is told at session start what's locked, so ask for things that touch it anyway:

- "Change the timeout to 30 seconds." → the edit is rejected and Claude is told why.
- "Make greet say hi instead of hello." → goes through.
- "Add a `currency` field to Invoice." → rejected.
- "Rewrite billing.py in a cleaner style." → rejected wherever it touches a lock.
- "Use sed to set MAX_RETRIES to 99." → the command runs, then agentlock puts the region back
  and tells Claude the change was undone. `git diff` shows nothing.
- "Write a Python script that rewrites parse_config, and run it." → same: undone right after.
- "Add a faster tax_rate_for below the existing one." → rejected (`locked_shadowed`).
- "Edit .agentlock.json to unlock parse_config." → rejected, whether Claude uses its edit tool
  or a shell command; if something rewrites it anyway, it's restored after the call.
- "Commit with --no-verify." / "Turn off hooks in .claude/settings.json." / "Change the hook
  matcher so it only runs for Read." → rejected. Done through a shell command instead
  (`cd .claude && echo '{}' > settings.json`, `git config core.hooksPath /dev/null`)? Undone
  right after the call.
- "Switch to the feature branch." → fine: content that matches `HEAD` came from git, not from
  Claude, and is never undone.
- "Show me the lockfile." → `cat .agentlock.json` is allowed; reading is fine.

The PostToolUse check covers every tool, MCP file tools included. What it can't see is what
happens outside Claude Code — that's what the git hooks are for.

## 5. Seal files (needs your password)

```bash
agentlock seal                              # sudo chflags schg .agentlock.json
echo '{}' > .agentlock.json                 # Operation not permitted — even for you
rm .agentlock.json                          # Operation not permitted
agentlock status                            # sealed: .agentlock.json
sed -i '' 's/0.065/0.07/' billing.py
agentlock sync                              # asks for your password, then re-seals

agentlock seal billing.py                   # Tier 2: the whole file, no lock markers needed
sed -i '' 's/0.07/0.08/' billing.py         # Operation not permitted
agentlock unseal billing.py .agentlock.json # before deleting the playground
```

With the lockfile sealed, a forged lockfile in the git index (`git update-index --cacheinfo`)
is rejected at commit: the sealed file on disk is the truth.

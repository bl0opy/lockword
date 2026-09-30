# agentlock

Lock Python functions and classes so AI coding agents can **read** them but not **change** them.
Enforcement is deterministic code, not prompting. The only thing in your code is a `# @lock` comment.

<!-- demo GIF goes here: docs/demo.gif -->

Runs fully local: no network, no accounts, no CI required.

## Install

```bash
pipx install -e ~/Documents/GitHub/Personal/agentlock   # editable: core changes apply instantly
cd your-repo
agentlock init
```

## Try it

```bash
scripts/playground.sh            # builds ./playground: its own git repo with six locks set up
scripts/playground.sh --reset    # start over (unseals first if you sealed it)
```

`cd playground` and follow `TRY.md`. `playground/` is git-ignored here; its source lives in
`examples/playground/`. To try the Claude Code hook, open `playground/` itself as the project;
Claude Code only reads hooks from the folder it was opened in.

## 30-second quickstart

Mark what's locked, right in your code:

```python
# @lock
def parse_config(text: str) -> dict: ...

# @lock-start db-settings
DB_HOST = "prod.internal"
DB_PORT = 5432
# @lock-end
```

```bash
agentlock init      # lock every marker, install pre-commit + Claude hooks
agentlock status    # ok / modified / missing / unsynced per lock
agentlock sync      # after adding/removing markers, or editing locked code yourself
```

Your code is the only source of truth. There's no separate lock/unlock command: add or
delete `# @lock`, then `agentlock sync`.

## Commands

| Command | What it does |
|---|---|
| `agentlock init [--no-claude]` | Lock every marker, install the git pre-commit hook and the Claude Code hook (`.claude/settings.json`). Safe to re-run |
| `agentlock sync` | Rewrite `.agentlock.json` from the markers in your code |
| `agentlock check [--staged \| --base <ref> \| files...]` | Run the policy; exits 1 on violations. No args = working tree vs `HEAD`. `--base main` checks a whole branch |
| `agentlock status` | Compare the lockfile with your markers, and show whether it's sealed |
| `agentlock seal` / `unseal` | Make `.agentlock.json` system-immutable, or undo it (asks for your password) |
| `agentlock demo` | Temp repo showing a blocked and an allowed agent edit |

Lock ids look like `path/to/file.py::Class.method` or `path/to/file.py::@region-name`.

## How enforcement works

Two local layers, both calling the same policy check:

1. **Claude Code hook** (`python -m agentlock hook claude`, a `PreToolUse` hook on
   `Edit|MultiEdit|Write|Bash`). Rebuilds the file as it *would* look after the edit, checks it, and
   exits `2` with a reason the agent can read if the edit touches locked code or removes a marker.
   It also blocks tampering with enforcement itself:
   - any edit to `.agentlock.json` or anything inside `.git/`;
   - edits to `.claude/settings*.json` that remove the agentlock hook or set `disableAllHooks`;
   - shell commands that mention the lockfile, run `agentlock sync`/`init`, touch `.git/hooks` or
     `core.hooksPath`, skip hooks (`--no-verify`, `commit -n`), edit Claude settings, or `chflags`.

   Other shell commands that mention a locked file only get a warning.
2. **git pre-commit** (`agentlock check --staged`) — staged content vs `HEAD`. Catches what the hook
   can't see: shell writes, other AI tools, hand edits. Lock state is read from the index, so a
   lockfile change committed alongside code is flagged with a warning.

Both hooks are pinned to the Python that ran `agentlock init`, so they work without `agentlock` on
`PATH`. If you reinstall or move that environment, re-run `agentlock init`.

Every layer **fails closed**: if the checker errors or can't parse the result, the change is rejected.

### Sealing the lockfile (macOS)

The hook stops ordinary attempts to change `.agentlock.json`, but an agent runs as your user and
could hide what a shell command does. `agentlock seal` closes that gap: it sets the
system-immutable flag (`sudo chflags schg`), so nobody can edit, rename, or delete the lockfile
without your password.

```bash
agentlock seal      # once, after init
agentlock sync      # still works: asks for your password, unseals, writes, re-seals
```

Because the lockfile can't be forged, `agentlock check` and `status` always detect changes to
locked code, even ones made in ways the hook couldn't see.

Git can't overwrite a sealed file either. If switching branches or pulling would change
`.agentlock.json`, run `agentlock unseal` first and `agentlock seal` after.

A GitHub Action for pull requests exists but is frozen for now — see `frozen/github/`.

## Limitations

- Python source only.
- The agent hook can't see shell writes (`sed -i`, `cat >`, scripts). The pre-commit hook catches those.
- Locks protect **text**, not **behavior**: an agent can still change what a locked function does by
  editing what it calls.
- The shell-command block is pattern matching, not a sandbox. An agent determined to hide what it
  runs (building the filename from pieces, running a script it wrote) can get past it. The agent
  runs as your user, so only a sealed lockfile (`agentlock seal`) is truly tamper-proof.

## Design decisions (core)

- **What's lockable:** top-level functions, classes, methods (any depth of class nesting), and
  named regions. Functions nested inside functions are not lockable — lock the outer one.
- **Marker placement:** `# @lock` must be on the line directly above the `def`/`class`, or above
  its first decorator. A blank line in between means not locked. Matching is by line number,
  because tree-sitter attaches comments to inconsistent parents.
- **Markers in strings don't count.** Only real comment nodes are read.
- **Span includes decorators.** Adding, removing, or changing a decorator on a locked symbol is a
  modification.
- **A locked class covers everything in it:** editing, adding, or removing any method changes it.
- **Normalization:** only trailing whitespace per line is ignored. Comments, docstrings, and blank
  lines inside a locked symbol are all protected.
- **Removing a marker is removing the lock:** it shows up as `locked_removed`, same as deleting or
  renaming the symbol.
- **Unsynced markers are enforced:** a symbol marked in the file before the edit is locked even if
  `agentlock sync` hasn't run yet, using its pre-edit hash.
- **Regions:** `# @lock-start <name>` … `# @lock-end`, named, unique per file, not nested. They can
  sit at module level or inside a function. Any malformed region makes the file unparseable.
- **Broken code fails closed:** a syntax error or malformed region blocks the change as
  `parse_error`.

## Development

```bash
pyenv local 3.11.6 && python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest && ruff check . && ruff format --check .
```

Tests outside `tests/core/` use a fake core (`tests/fakes.py`), so they pass before the real core exists.
Tests marked `core` skip automatically while the core stubs raise `NotImplementedError`.

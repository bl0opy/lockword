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

## 30-second quickstart

```python
# @lock
def parse_config(text: str) -> dict: ...
```

```bash
agentlock init                          # hash `# @lock` symbols, install pre-commit + Claude hooks
agentlock lock src/app.py::Client.send  # lock without a marker
agentlock scope parse_config            # task mode: only parse_config may change
agentlock status                        # locks, scope, and any lock whose code drifted
agentlock scope --clear                 # end the task
```

Changed a locked function on purpose? Edit it, then `agentlock relock`.

## Commands

| Command | What it does |
|---|---|
| `agentlock init [--no-claude]` | Create `.agentlock.json`, lock `# @lock` symbols, install the git pre-commit hook and the Claude Code hook (`.claude/settings.json`). Safe to re-run |
| `agentlock lock <path::Symbol>` | Add a lock |
| `agentlock unlock <path::Symbol>` | Remove a lock |
| `agentlock relock` | Re-hash all locks after an intentional human edit |
| `agentlock scope <Symbol...>` | Only these symbols may change (`--clear`, `--show`) |
| `agentlock check [--staged \| --base <ref> \| files...]` | Run the policy; exits 1 on violations. No args = working tree vs `HEAD`. `--base main` checks a whole branch before merging |
| `agentlock status` | Locks (`ok` / `modified` / `missing`), current scope |
| `agentlock demo` | Temp repo showing a blocked and an allowed agent edit |

Symbol ids look like `path/to/file.py::Class.method`, relative to the repo root.

## How enforcement works

Two local layers, both calling the same policy check:

1. **Claude Code hook** (`python -m agentlock hook claude`, a `PreToolUse` hook on
   `Edit|MultiEdit|Write|Bash`). Rebuilds the file as it *would* look after the edit, checks it, and
   exits `2` with a reason the agent can read if the edit touches locked or out-of-scope code. Edits
   to `.agentlock.json` and `.agentlock/scope` are always blocked. `Bash` commands mentioning locked
   files only get a warning.
2. **git pre-commit** (`agentlock check --staged`) — staged content vs `HEAD`. Catches what the hook
   can't see: shell writes, other AI tools, hand edits. Lock state is read from the index, so a
   lockfile change committed alongside code is flagged with a warning.

Both hooks are pinned to the Python that ran `agentlock init`, so they work without `agentlock` on
`PATH`. If you reinstall or move that environment, re-run `agentlock init`.

Every layer **fails closed**: if the checker errors or can't parse the result, the change is rejected.

A GitHub Action for pull requests exists but is frozen for now — see `frozen/github/`.

## Limitations

- Python source only.
- The agent hook can't see shell writes (`sed -i`, `cat >`, scripts). The pre-commit hook catches those.
- Locks protect **text**, not **behavior**: an agent can still change what a locked function does by
  editing what it calls.
- Anyone with shell access can edit `.agentlock.json` or skip the pre-commit hook with `--no-verify`.

## Design decisions (core)

<!-- Fill in as the core is built: symbol ids for nested defs, decorators/signature in span,
normalization rules, duplicate names, renames, marker removal, scope + new symbols. -->

## Development

```bash
pyenv local 3.11.6 && python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest && ruff check . && ruff format --check .
```

Tests outside `tests/core/` use a fake core (`tests/fakes.py`), so they pass before the real core exists.
Tests marked `core` skip automatically while the core stubs raise `NotImplementedError`.

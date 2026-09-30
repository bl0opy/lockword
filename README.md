# agentlock

**TL;DR: it's a mutex for agents.**

Lock Python functions, classes, methods and regions so AI coding agents can **read** them but not
**change** them. Enforcement is deterministic code, not prompting. The only thing in your code is
a `# @lock` comment.

<!-- demo GIF goes here: docs/demo.gif -->

Runs fully local: no network, no accounts, no server. Your code never leaves your machine.

## Install

```bash
pipx install git+https://github.com/bl0opy/agentlock      # or: pipx install -e /path/to/agentlock
cd your-repo
agentlock init
```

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
agentlock init      # lock every marker, install the git hooks and the Claude Code hooks
agentlock status    # ok / modified / missing / unsynced per lock, plus sealed files
agentlock sync      # after adding/removing markers, or editing locked code yourself
agentlock seal      # optional: make the lockfile immutable (asks for your password)
```

Your code is the only source of truth. There's no separate lock/unlock command: add or delete
`# @lock`, then `agentlock sync`.

## Try it

```bash
scripts/playground.sh            # builds ./playground: its own git repo with six locks set up
scripts/playground.sh --reset    # start over (unseals first if you sealed something)
```

`cd playground` and follow `TRY.md`. To try the Claude Code hooks, open `playground/` itself as
the project; Claude Code only reads hooks from the folder it was opened in.

## The contract

| | Tier 1 — locks | Tier 2 — sealed files |
|---|---|---|
| Protects | functions, classes, methods, regions | whole files |
| How | deterministic checks around every agent action, and at commit, merge and push | OS immutable flag (`chflags schg` / `chattr +i`); changing it needs your password |
| Holds against | drift and routing-around from Claude Code; normal commits and pushes from any tool | everything, as long as the agent isn't root |
| Known gaps | an agent deliberately hiding what it does; agents other than Claude Code are only caught at commit/push | none short of root |

> **Must never change?** Put it in its own file and seal it: `agentlock seal path/to/file.py`.
> **Want function-level locks?** Every normal path is checked, deterministically; the gaps are listed below.

## How enforcement works

All layers call the same policy check, and every one **fails closed**: if the checker errors or
can't verify a change, the change is rejected.

### 1. Claude Code hooks (`python -m agentlock.hook`)

`agentlock init` registers three hooks in `.claude/settings.json`:

- **SessionStart** tells the agent up front which symbols are locked and which files are sealed,
  so most drift never becomes an edit attempt.
- **PreToolUse** (every tool) simulates `Edit`/`Write`/`MultiEdit` and blocks the call if the result
  would break a lock — or if the edit can't be simulated exactly. It snapshots every file that
  holds a lock, plus the lockfile.
- **PostToolUse** (every tool) re-checks those files on disk. If a lock changed — through `sed -i`,
  a script, `python -c`, an MCP file tool, a hardlink, whatever — it splices the locked spans back
  from the snapshot, keeps the rest of the edit, and tells the agent exactly what was undone. If a
  locked symbol is gone, moved, or shadowed, or the file no longer parses, the whole file goes back.

The hook also keeps enforcement switched on: it blocks edits to `.agentlock.json`, `.git/`, sealed
files and agentlock's own code; edits to Claude settings that remove or weaken its hooks (matcher,
event, command, `disableAllHooks`, the deny rule below); and the few shell commands that switch
checks off (`--no-verify` and `-n`, `hooksPath`, `.git/hooks`, `sudo`, `chflags`/`chattr`,
`agentlock sync|init|seal`, writes to the lockfile or settings — reading them with `cat` or
`git diff` is fine). The PostToolUse check covers the settings files, the git hook scripts and
`core.hooksPath` too, so a shell command that weakens them is undone. It refuses to run as root.

`init` also adds Claude Code's own permission rule `Edit(.agentlock.json)` to `permissions.deny`.
Claude Code evaluates deny rules before hooks and in every permission mode, and applies them to
`sed`, `tee` and shell redirects as well.

Content that matches `HEAD` after a tool call came from git (`checkout`, `pull`, `merge`, `stash`),
not from the agent's editor, and is left alone; commits that arrive that way are checked at push.

### 2. git hooks

- **pre-commit** and **pre-merge-commit**: staged content vs `HEAD`. Catches what the Claude hook
  can't see: other AI tools, hand edits. A file swapped for a symlink or submodule counts as removed.
- **pre-push**: every commit being pushed vs what the remote has. The net for `cherry-pick`,
  `rebase`, `merge`, `am` and commits made in a clone — none of which run pre-commit.
- **post-checkout**: git silently skips immutable files when switching branches; this hook warns
  when a sealed file no longer matches `HEAD`.

Lock state at commit time comes from the **sealed lockfile on disk** when it's sealed (a staged
lockfile that differs from it and from `HEAD` fails the commit); otherwise from the index, with a
warning. `agentlock check --base main` reads lock state from the merge base, so a branch can't
unlock code by editing `.agentlock.json`.

All hooks are pinned to the Python that ran `agentlock init`, so they work without `agentlock` on
`PATH`. If you reinstall or move that environment, re-run `agentlock init`; `agentlock doctor`
tells you when that's needed.

### 3. Sealing (Tier 2)

```bash
agentlock seal                           # the lockfile
agentlock seal src/pricing/rates.py      # any file whose whole content must never change
agentlock unseal src/pricing/rates.py
```

`seal` sets the system-immutable flag (`sudo chflags schg` on macOS, `sudo chattr +i` on Linux):
nobody can edit, rename or delete the file without your password. `agentlock sync` still works
on a sealed lockfile (it asks for your password, unseals, writes, re-seals). Because a sealed
lockfile can't be forged, `agentlock check` and the git hooks always detect changes to locked
code, however they were made.

Git can't overwrite a sealed file either. If switching branches or pulling would change one, run
`agentlock unseal <file>` first and `agentlock seal <file>` after; the post-checkout hook reminds you.

## agentlock and sandboxing

They answer different questions and compose well.

| | agentlock | Sandboxing (containers, devcontainers, separate OS user, agent sandboxes) |
|---|---|---|
| Question | *Which code* may this agent change? | *What can* this agent touch at all? |
| Granularity | functions, classes, methods, regions, files | whole filesystem areas, network, processes |
| Stops | unwanted edits to marked code | everything outside the box, including adversarial agents |
| Doesn't stop | a determined agent hiding what it does | anything the agent may write *inside* the box, including your locked code |

> Run the agent in a sandbox on its own branch or clone, then gate what comes back with
> `agentlock check --base main` before merging. The sandbox is the wall; agentlock is the rule.

## Commands

| Command | What it does |
|---|---|
| `agentlock init [--no-claude]` | Lock every marker, install the git hooks and the Claude Code hooks. Safe to re-run |
| `agentlock sync` | Rewrite `.agentlock.json` from the markers in your code |
| `agentlock check [--staged \| --base <ref> \| files...]` | Run the policy; exits 1 on violations. No args = working tree vs `HEAD`. `--base main` checks a whole branch |
| `agentlock status` | Compare the lockfile with your markers; list sealed files |
| `agentlock doctor` | Check every layer is installed, current and able to run; exits 1 with fixes otherwise |
| `agentlock seal [files...]` / `unseal [files...]` | Make files system-immutable, or undo it (asks for your password). Default: the lockfile |
| `agentlock demo` | Temp repo showing a blocked edit, an allowed edit, and a shell edit being undone |

Lock ids look like `path/to/file.py::Class.method`, `path/to/file.py::@region` (module level) or
`path/to/file.py::function@region` (region inside a function).

## Limitations

- Python source only.
- **Locks protect text, not behavior.** An agent can still change what a locked function does by
  editing what it calls, the constants it reads, or by monkeypatching from another module
  (`conftest.py`, `sitecustomize.py`). Redefining, reassigning, importing over or wrapping a locked
  name *in the same file* is caught (`locked_shadowed`); cross-module tricks are not.
- Agents other than Claude Code (Cursor, Codex, Aider, ...) are only caught at commit and push.
- The shell-command block is pattern matching, not a sandbox. An agent determined to hide what it
  runs can get past it — but whatever it writes is still undone by the PostToolUse check, and still
  rejected at commit and push.
- The enforcer runs as your user. An agent that edits agentlock's own installation, git internals,
  or the index through a shell command it hides is out of scope; a sealed lockfile and a sandbox
  (above) cover that.
- A `# @lock` you added but haven't synced is enforced by the Claude hook (from the pre-edit file),
  but not by the git hooks until you `agentlock sync` and commit. `status` shows it as `unsynced`.
- Sealing needs macOS or Linux with `chattr`, and `sudo` that asks for a password. Never run agents
  as root: root clears the immutable flag.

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
- **Fingerprint = the token stream** (hash scheme 2), what CPython's tokenizer sees. Whitespace
  inside a line, blank lines and line endings don't matter. Comments, docstrings, string contents,
  decorators and block structure do. Only `\n`/`\r` end a line, so `\x0c`, `\x1c` or ` `
  can't hide code inside a comment. f-strings hash the same on every Python version.
- **Locked files must compile** on the Python running agentlock, and must be UTF-8 (a
  `# coding:` cookie for anything else is rejected). Broken code fails closed as `parse_error`.
- **Removing a marker is removing the lock:** it shows up as `locked_removed`, same as deleting,
  renaming or moving the symbol to another file or class.
- **Shadowing is a violation** (`locked_shadowed`): a second `def`, a `class`, an assignment,
  `lambda`, `import`, `global`, a `for`/`with`/`except` target or walrus that binds a locked name
  in the locked symbol's own scope, or rebinds a name assigned inside a locked region.
- **Regions:** `# @lock-start <name>` … `# @lock-end`, named, unique per file, not nested. The id
  carries the enclosing symbol (`file.py::apply_discount@cap`). Inside a function the region is
  anchored to its position among the function's statements: moving it below a `return`, under an
  `if`, or after the code that reads it counts as a modification; appending statements after it
  doesn't. At module and class level only the surrounding compound statement matters, so adding an
  import or deleting a function above a settings region is fine.
- **Unsynced markers are enforced:** a symbol marked in the file before the edit is locked even if
  `agentlock sync` hasn't run yet, using its pre-edit hash.

## Development

```bash
pyenv local 3.11.6 && python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest && ruff check . && ruff format --check .
```

Tests outside `tests/core/` and `tests/fixtures/core/` use a fake core (`tests/fakes.py`). Core
behavior is specified by the fixtures in `tests/fixtures/core/` (one folder per rule, with
`before.py`, `after.py` and `expected.json`).

A GitHub Action for pull requests exists but is frozen for now — see `frozen/github/`.

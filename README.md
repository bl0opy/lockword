# lockword

**TL;DR: Stop your agents from editing things they aren't supposed to.**

Lock Python functions, classes, methods and regions so AI coding agents can **read** them but not
**change** them. Works with **Claude Code** and **OpenAI Codex**; every other agent and tool is
caught at commit, push and pull request. Enforcement is deterministic code, not prompting. The
only thing in your code is a `# @lock` comment.

![lockword demo: an agent edit to a locked function is blocked, an edit to an unlocked one is allowed, and a shell workaround is undone](docs/demo.gif)

Runs fully local: no network, no accounts, no server. Your code never leaves your machine.

Full user documentation: [docs/](docs/README.md).

## Install

Python 3.11+, macOS or Linux, inside a git repository:

```bash
pipx install lockword        # or: uv tool install lockword
cd your-repo
lockword init                # add --ci to also check every pull request on GitHub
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


# @lock signature
def charge(amount: float, currency: str = "usd") -> float:
    return amount * 1.08  # the signature is locked; the body may change
```

And in a test file, one line locks every existing test and fixture:

```python
# @lock tests
```

```bash
lockword init      # lock every marker; install the git hooks and the agent hooks
lockword status    # ok / modified / missing / unsynced per lock, plus sealed files
lockword sync      # after adding/removing markers, or editing locked code yourself
lockword log       # what agents tried to do to locked code, and what was blocked or undone
lockword seal      # optional: make the lockfile immutable (asks for your password)
```

Your code is the only source of truth. There's no separate lock/unlock command: add or delete
`# @lock`, then `lockword sync`.

## Try it

```bash
scripts/playground.sh            # builds ./playground: its own git repo with locks set up
scripts/playground.sh --reset    # start over (unseals first if you sealed something)
```

`cd playground` and follow `TRY.md`. To try the agent hooks, open `playground/` itself as the
project; Claude Code and Codex only read hooks from the folder they were opened in.

## Supported agents

| Agent | How it's enforced | Setup |
|---|---|---|
| Claude Code | blocks edits before they run; undoes locked changes after any tool call | `lockword init` writes `.claude/settings.json` |
| OpenAI Codex (CLI, IDE) | blocks `apply_patch` edits before they run when the patch applies exactly; undoes locked changes after any tool call | `lockword init` writes `.codex/hooks.json` when it finds Codex; then approve the hooks once with `/hooks` in Codex |
| Anything else (Cursor, Copilot, Gemini CLI, Aider, editors, scripts) | rejected at commit, merge and push, and by the pull request check | `lockword init`, plus `lockword init --ci` for GitHub |

## The contract

| | Tier 1 — locks | Tier 2 — sealed files |
|---|---|---|
| Protects | functions, classes, methods, regions | whole files |
| How | deterministic checks around every agent action, and at commit, merge and push | OS immutable flag (`chflags schg` / `chattr +i`); changing it needs your password |
| Holds against | drift and routing-around from Claude Code and Codex; normal commits and pushes from any tool; every pull request, with the required check | everything, as long as the agent isn't root |
| Known gaps | an agent deliberately hiding what it does locally; other agents are only caught at commit, push and pull request | none short of root |

> **Must never change?** Put it in its own file and seal it: `lockword seal path/to/file.py`.
> **Want function-level locks?** Every normal path is checked, deterministically; the gaps are listed below.

## How enforcement works

All layers call the same policy check, and every one **fails closed**: if the checker errors or
can't verify a change, the change is rejected.

### 1. Agent hooks (`python -m lockword.hook`)

`lockword init` registers three hooks for each supported agent, in `.claude/settings.json` and
`.codex/hooks.json`:

- **SessionStart** tells the agent up front which symbols are locked and which files are sealed,
  so most drift never becomes an edit attempt.
- **PreToolUse** (every tool) simulates the edit and blocks the call if the result would break a
  lock. Claude's `Edit`/`Write`/`MultiEdit` must simulate exactly or they're blocked. Codex's
  `apply_patch` is simulated file by file; a patch that doesn't apply exactly runs, and the next
  step undoes any locked change. It snapshots every file that holds a lock, plus the lockfile.
- **PostToolUse** (every tool) re-checks those files on disk. If a lock changed — through `sed -i`,
  a script, `python -c`, an MCP file tool, a hardlink, whatever — it splices the locked spans back
  from the snapshot, keeps the rest of the edit, and tells the agent exactly what was undone. If a
  locked symbol is gone, moved, or shadowed, or the file no longer parses, the whole file goes back.

The hook also keeps enforcement switched on: it blocks edits to `.lockword.json`, `.git/`, sealed
files and lockword's own code; edits to Claude or Codex hook settings that remove or weaken its
hooks (matcher, event, command, `disableAllHooks`, the deny rule below); and the few shell commands that switch
checks off (`--no-verify` and `-n`, `hooksPath`, `.git/hooks`, `sudo`, `chflags`/`chattr`,
`lockword sync|init|seal`, writes to the lockfile or settings — reading them with `cat` or
`git diff` is fine). The PostToolUse check covers the settings files, the git hook scripts and
`core.hooksPath` too, so a shell command that weakens them is undone. It refuses to run as root.

`init` also adds Claude Code's own permission rule `Edit(.lockword.json)` to `permissions.deny`.
Claude Code evaluates deny rules before hooks and in every permission mode, and applies them to
`sed`, `tee` and shell redirects as well.

Codex runs a repository's hooks only after you approve them with `/hooks`, and asks again if
their definition changes, so an agent can't quietly rewrite the hook into something else.

Every blocked or undone action is recorded in a local log (`lockword log`): which agent, which
file, what happened. It holds metadata only, never your code, and stays on your machine.

Content that matches `HEAD` after a tool call came from git (`checkout`, `pull`, `merge`, `stash`),
not from the agent's editor, and is left alone; commits that arrive that way are checked at push.

### 2. git hooks

- **pre-commit** and **pre-merge-commit**: staged content vs `HEAD`. Catches what the agent hooks
  can't see: other AI tools, hand edits. A file swapped for a symlink or submodule counts as removed.
- **pre-push**: every commit being pushed vs what the remote has. The net for `cherry-pick`,
  `rebase`, `merge`, `am` and commits made in a clone — none of which run pre-commit.
- **post-checkout**: git silently skips immutable files when switching branches; this hook warns
  when a sealed file no longer matches `HEAD`.

Lock state at commit time comes from the **sealed lockfile on disk** when it's sealed (a staged
lockfile that differs from it and from `HEAD` fails the commit); otherwise from the index, with a
warning. `lockword check --base main` reads lock state from the merge base, so a branch can't
unlock code by editing `.lockword.json`.

All hooks are pinned to the Python that ran `lockword init`, so they work without `lockword` on
`PATH`. If you reinstall or move that environment, re-run `lockword init`; `lockword doctor`
tells you when that's needed.

### 3. Sealing (Tier 2)

```bash
lockword seal                           # the lockfile
lockword seal src/pricing/rates.py      # any file whose whole content must never change
lockword unseal src/pricing/rates.py
```

`seal` sets the system-immutable flag (`sudo chflags schg` on macOS, `sudo chattr +i` on Linux):
nobody can edit, rename or delete the file without your password. `lockword sync` still works
on a sealed lockfile (it asks for your password, unseals, writes, re-seals). Because a sealed
lockfile can't be forged, `lockword check` and the git hooks always detect changes to locked
code, however they were made.

Git can't overwrite a sealed file either. If switching branches or pulling would change one, run
`lockword unseal <file>` first and `lockword seal <file>` after; the post-checkout hook reminds you.

### 4. Pull request check (the guarantee)

Local hooks only exist on machines where someone ran `lockword init`. A required check on GitHub
sees every pull request, whoever or whatever wrote it, including cloud agents. Set it up once:

```bash
lockword init --ci     # writes .github/workflows/lockword.yml; commit it
```

Then, in the repository's branch protection rules, make **lockword / check** a required status
check for the default branch. The workflow runs on `pull_request_target`, so GitHub always uses
the copy on the base branch: a pull request can't edit the check away. It installs lockword from
PyPI rather than from the pull request, reads lock state from the merge base, and only parses the
pull request's code; it never runs it.

## lockword and sandboxing

They answer different questions and compose well.

| | lockword | Sandboxing (containers, devcontainers, separate OS user, agent sandboxes) |
|---|---|---|
| Question | *Which code* may this agent change? | *What can* this agent touch at all? |
| Granularity | functions, classes, methods, regions, files | whole filesystem areas, network, processes |
| Stops | unwanted edits to marked code | everything outside the box, including adversarial agents |
| Doesn't stop | a determined agent hiding what it does | anything the agent may write *inside* the box, including your locked code |

> Run the agent in a sandbox on its own branch or clone, then gate what comes back with
> `lockword check --base main` before merging. The sandbox is the wall; lockword is the rule.

## Commands

| Command | What it does |
|---|---|
| `lockword init [--no-claude] [--codex/--no-codex] [--ci]` | Lock every marker; install the git hooks, the Claude Code hooks and (when Codex is around, or with `--codex`) the Codex hooks. `--ci` adds the pull request check. Safe to re-run |
| `lockword sync` | Rewrite `.lockword.json` from the markers in your code |
| `lockword check [--staged \| --base <ref> \| files...]` | Run the policy; exits 1 on violations. No args = working tree vs `HEAD`. `--base main` checks a whole branch |
| `lockword status` | Compare the lockfile with your markers; list sealed files |
| `lockword log [-n 20] [--json]` | What agents tried to do to locked code in this repo: blocked before the call, or undone after it |
| `lockword doctor` | Check every layer is installed, current and able to run; exits 1 with fixes otherwise |
| `lockword seal [files...]` / `unseal [files...]` | Make files system-immutable, or undo it (asks for your password). Default: the lockfile |
| `lockword demo` | Temp repo showing a blocked edit, an allowed edit, and a shell edit being undone |

Lock ids look like `path/to/file.py::Class.method`, `path/to/file.py::@region` (module level) or
`path/to/file.py::function@region` (region inside a function).

## Limitations

- Python source only.
- **Locks protect text, not behavior.** An agent can still change what a locked function does by
  editing what it calls, the constants it reads, or by monkeypatching from another module
  (`conftest.py`, `sitecustomize.py`). Redefining, reassigning, importing over or wrapping a locked
  name *in the same file* is caught (`locked_shadowed`); cross-module tricks are not.
- Agents other than Claude Code and Codex (Cursor, Copilot, Gemini CLI, Aider, ...) are only caught
  at commit, push and pull request.
- Codex's hooks run only after you approve them with `/hooks` in Codex. Until then, Codex is only
  caught at commit, push and pull request; `lockword doctor` can't see whether you've approved them.
- The shell-command block is pattern matching, not a sandbox. An agent determined to hide what it
  runs can get past it — but whatever it writes is still undone by the PostToolUse check, and still
  rejected at commit and push.
- The enforcer runs as your user. An agent that edits lockword's own installation, git internals,
  or the index through a shell command it hides is out of scope; a sealed lockfile and a sandbox
  (above) cover that.
- A `# @lock` you added but haven't synced is enforced by the agent hooks (from the pre-edit file),
  but not by the git hooks until you `lockword sync` and commit. `status` shows it as `unsynced`.
- Sealing needs macOS or Linux with `chattr`, and `sudo` that asks for a password. Never run agents
  as root: root clears the immutable flag.

## Design decisions (core)

- **What's lockable:** top-level functions, classes, methods (any depth of class nesting), and
  named regions. Functions nested inside functions are not lockable — lock the outer one.
- **Lock modes:** `# @lock` locks the whole definition. `# @lock signature` locks a function's
  name, parameters, defaults, annotations and decorators, and leaves the body editable; above a
  class it locks the class header (name, bases, decorators) and every method's signature, so
  methods can be added but existing ones can't change shape. Signature locks have ids ending in
  `#signature`. A top-level `# @lock tests` locks every test in the file: `test*` functions,
  `test*` methods of `Test*` or `*TestCase` classes, and functions decorated as fixtures. New tests
  may be added; existing ones can't be changed, deleted or redefined. An unknown mode
  (`# @lock frozen`) is an error, never a silently unlocked function.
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
- **Locked files must compile** on the Python running lockword, and must be UTF-8 (a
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
  `lockword sync` hasn't run yet, using its pre-edit hash.

## Development

```bash
pyenv local 3.11.6 && python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest && ruff check . && ruff format --check .
```

Tests outside `tests/core/` and `tests/fixtures/core/` use a fake core (`tests/fakes.py`). Core
behavior is specified by the fixtures in `tests/fixtures/core/` (one folder per rule, with
`before.py`, `after.py` and `expected.json`).

This repository also works as a GitHub Action (`action.yml`), equivalent to the workflow that
`lockword init --ci` writes.

See [CONTRIBUTING.md](CONTRIBUTING.md) to contribute, and [SECURITY.md](SECURITY.md) to report a
way around a lock.

## License

lockword is [fair source](https://fair.io): the code is public and contributions are welcome,
but it isn't OSI open source.

[Functional Source License 1.1, Apache 2.0 future license](LICENSE.md) (FSL-1.1-ALv2). You can
use, modify and redistribute lockword for any purpose, including commercially inside your
company, except offering a product that competes with it. Each release becomes Apache 2.0 two
years after it's published.

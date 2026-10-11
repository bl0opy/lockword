# Command reference

Run any command with `--help` for its options. Every command works on the git repository you're in.

| Command | What it does |
|---|---|
| [`lockword init`](#init) | Lock every marker and install the hooks |
| [`lockword sync`](#sync) | Update `.lockword.json` from the markers in your code |
| [`lockword status`](#status) | Show each lock's state, and sealed files |
| [`lockword check`](#check) | Check changes against the locks |
| [`lockword log`](#log) | Show what agents tried to do to locked code |
| [`lockword doctor`](#doctor) | Check every layer is installed and working |
| [`lockword seal` / `unseal`](#seal-and-unseal) | Make files immutable, or undo it |
| [`lockword demo`](#demo) | Show lockword working in a throwaway repo |

## init

```bash
lockword init [--no-claude] [--codex | --no-codex] [--ci]
```

Records every lock in `.lockword.json`, installs the git hooks, and installs the agent hooks. Safe to
run again: it updates what's there and replaces hooks installed by an older version.

| Option | Effect |
|---|---|
| `--no-claude` | Don't install the Claude Code hooks |
| `--codex` / `--no-codex` | Install, or skip, the Codex hooks. By default they're installed when the repository has a `.codex/` folder or `codex` is installed |
| `--ci` | Also write `.github/workflows/lockword.yml`, the pull request check |

## sync

```bash
lockword sync
```

Rewrites `.lockword.json` from the markers in your code. Run it after adding or removing markers,
or after changing locked code yourself. If the lockfile is sealed, it asks for your password,
unseals, writes and re-seals.

## status

```bash
lockword status
```

Lists every lock with its state:

| State | Meaning |
|---|---|
| `ok` | matches the lockfile |
| `modified` | the code changed since the last sync |
| `missing` | in the lockfile, but the marker or the code is gone |
| `unsynced` | marked in the code, not yet in the lockfile |

Also lists sealed files.

## check

```bash
lockword check                 # working tree vs your last commit
lockword check --staged        # what's staged vs your last commit
lockword check --base main     # this branch vs where it split from main
lockword check app.py          # specific files vs your last commit
```

Exits with status 1 if any lock is broken, listing each one. With `--base`, lock state is read from
where the branch split off, so changes to `.lockword.json` on the branch can't unlock anything.

## log

```bash
lockword log [-n 20] [--json]
```

Shows the most recent agent actions that lockword blocked or undone in this repository: when, which
agent, which file or command, and why. The log stays on your machine and records no code.

## doctor

```bash
lockword doctor
```

Checks the lockfile, the git hooks, the Claude Code and Codex hooks, the permission rule, and
sealing, and tells you how to fix anything wrong. Exits with status 1 if there's a problem.

## seal and unseal

```bash
lockword seal [files...]       # default: .lockword.json
lockword unseal [files...]
```

Sets or clears the operating system's immutable flag. Both ask for your password. See
[Sealing](enforcement.md#sealing).

## demo

```bash
lockword demo [--keep]
```

Creates a temporary repository and shows an agent edit being blocked, an allowed edit going
through, and a shell edit being undone. `--keep` leaves the repository on disk.

## The lockfile

`.lockword.json` maps each lock id to a fingerprint of its code. Commit it. Don't edit it by hand:
agents are blocked from editing it, and `lockword sync` rewrites it.

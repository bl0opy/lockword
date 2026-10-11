# How enforcement works

Every layer runs the same check: compare the locked code with the fingerprints in
`.lockword.json`. Every layer fails closed: if lockword can't verify a change, it rejects it.

| Layer | When it runs | Catches |
|---|---|---|
| Agent hooks | every tool call in Claude Code and Codex | edits while the agent works |
| git hooks | commit, merge, push | every tool, every person |
| Pull request check | every pull request on GitHub | everything that reaches your main branch, including cloud agents |
| Seal | always | any change to a sealed file, by anyone without your password |

## Guarantees

| | Locks | Sealed files |
|---|---|---|
| Protects | functions, classes, methods, signatures, regions, tests | whole files |
| How | the layers above | the operating system's immutable flag; changing it needs your password |
| Holds against | an agent drifting into locked code or working around a block in Claude Code and Codex; normal commits and pushes from any tool; every pull request, with the required check | everything, as long as the agent isn't root |
| Known gaps | an agent deliberately hiding what it does locally; other agents are only caught at commit, push and pull request | none short of root |

> **Must never change?** Put it in its own file and seal it: `lockword seal path/to/file.py`.

## Agent hooks

Around every tool call:

1. **Before.** If the tool is an edit, lockword works out the file as it would be after the edit
   and rejects the edit if it would change a lock. It snapshots every file that contains a lock.
2. **After.** It compares those files with the snapshot. If a lock changed, by any route, it puts
   back only the locked code, keeps everything else the tool call changed, and tells the agent.
   If a locked function was deleted, moved or redefined, or the file no longer parses, the whole
   file goes back to the snapshot.

Changes that match your last commit came from git (`checkout`, `pull`, `merge`, `stash`), not from
the agent, and are left alone. Commits that arrive that way are checked when you push.

## git hooks

| Hook | Checks |
|---|---|
| pre-commit, pre-merge-commit | what's staged, against `HEAD` |
| pre-push | every commit being pushed, against what the remote already has. This covers rebases, cherry-picks and merges, which don't run pre-commit |
| post-checkout | warns when a sealed file no longer matches the branch you switched to |

The hooks run the lockword installation that ran `lockword init`, so they work without `lockword`
on your PATH. If you reinstall or move lockword, run `lockword init` again; `lockword doctor` tells
you when.

## Pull request check

Local hooks only exist on machines where someone ran `lockword init`. A required check on GitHub
sees every pull request, whoever wrote it.

```bash
lockword init --ci       # writes .github/workflows/lockword.yml
```

Commit the workflow, then in your repository's branch protection rules make **lockword / check** a
required status check for the default branch.

- It runs on `pull_request_target`, so GitHub always uses the copy of the workflow on your main
  branch. A pull request can't edit the check away.
- It reads lock state from where the branch started, so a branch can't unlock code by editing
  `.lockword.json`.
- It only reads the pull request's code; it never runs it.

## Sealing

```bash
lockword seal                       # the lockfile
lockword seal src/pricing/rates.py  # any file whose whole content must never change
lockword unseal src/pricing/rates.py
```

Sealing sets the operating system's immutable flag (`chflags schg` on macOS, `chattr +i` on
Linux). Nobody can edit, rename or delete the file without your password, including you. Both
commands ask for your password.

- `lockword sync` still works on a sealed lockfile: it asks for your password, unseals, writes, and
  re-seals.
- git can't change a sealed file either. Before switching to a branch where it differs, run
  `lockword unseal <file>`, and `lockword seal <file>` afterwards. The post-checkout hook reminds
  you.

## Limits

- **Locks protect text, not behaviour.** An agent can still change what a locked function does by
  editing what it calls, the constants it reads, or by monkeypatching it from another module.
  Redefinition in the same file is caught; tricks from other files are not.
- **The shell check matches patterns; it isn't a sandbox.** An agent set on hiding what it runs can
  get past the shell-command checks, but whatever it writes to locked code is still undone after
  the call, and rejected at commit, push and pull request.
- **lockword runs as you.** An agent that tampers with lockword's own installation or git's internals
  through a command it hides is out of scope. A sealed lockfile and a sandboxed agent cover that.
- **Python only**, for now.
- **Sealing** needs macOS or Linux with `chattr`, and `sudo` that asks for a password.

## lockword and sandboxes

They answer different questions and work well together.

| | lockword | A sandbox (container, separate user, agent sandbox) |
|---|---|---|
| Question | Which code may this agent change? | What can this agent touch at all? |
| Granularity | functions, classes, regions, files | whole folders, network, processes |
| Doesn't stop | an agent deliberately hiding what it does | anything the agent writes inside the box, including your locked code |

Run the agent in a sandbox on its own branch, then let the pull request check gate what comes back.

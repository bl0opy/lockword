# AI agents

## Support at a glance

| Agent | While the agent works | At commit, push and pull request |
|---|---|---|
| Claude Code | Edits to locked code are blocked before they happen; changes made any other way are undone right after the tool call | Yes |
| OpenAI Codex (CLI and IDE) | Patches that would change locked code are blocked; anything else that changes it is undone right after the tool call | Yes |
| Anything else (Cursor, Copilot, Gemini CLI, Aider, editors, scripts) | Not watched | Yes |

## What the agent experiences

**At the start of a session** the agent is told which code is locked and that it must not change,
rename, move, delete or redefine it.

**When it tries to edit locked code**, the edit is rejected before it happens, with a reason:

```
lockword blocked this change:
- billing.py::charge [locked_modified]: charge is locked and this change modifies it.
  Revert your edits to it.
Do not try to work around this. If the change is required, ask the human to make it themselves.
```

**When locked code changes some other way** (a shell command such as `sed`, a script, an MCP
tool), the command runs, then lockword puts back only the locked code, keeps every other change
the command made, and tells the agent what it undid.

**When you've edited locked code and haven't synced yet**, the agent can still work elsewhere in
the file. It's told the lock is out of date and to ask you to run `lockword sync`.

Every blocked or undone action is recorded: see `lockword log`.

## Claude Code

`lockword init` adds three hooks to `.claude/settings.json` (session start, before every tool call,
after every tool call) and a permission rule that stops Claude editing `.lockword.json`.

- Commit `.claude/settings.json` so everyone working in the repository gets the hooks.
- Open the repository folder itself in Claude Code. Claude Code reads hooks from the folder it was
  opened in.
- To skip the Claude Code hooks: `lockword init --no-claude`.

## OpenAI Codex

`lockword init` writes `.codex/hooks.json` when the repository has a `.codex/` folder or `codex` is
installed. To install them regardless: `lockword init --codex`.

Codex runs a repository's hooks only after you approve them. Open Codex in the repository and
approve the lockword hooks with `/hooks`. Codex asks again if the hook definition ever changes, so
an agent can't quietly rewrite it. Until you approve them, Codex is caught only at commit, push and
pull request, and `lockword doctor` can't tell whether you've approved them.

Codex edits files with patches. lockword applies each patch to each file exactly as written to see
whether it would touch locked code. If a patch can't be applied exactly, lockword lets it run and
then undoes any locked change, so it never blocks an edit by mistake.

## Other agents

Agents without hooks lockword supports are caught when their work is committed, pushed or opened
as a pull request. For agents that run in the cloud (Copilot's coding agent, Codex cloud, Devin),
the pull request check is the layer that applies: see
[How enforcement works](enforcement.md#pull-request-check).

## What the agent can't do to lockword itself

The hooks also stop the agent from switching enforcement off. Blocked, or undone if it happens
anyway:

- editing `.lockword.json`;
- removing or weakening lockword's hooks in `.claude/settings.json` or `.codex/hooks.json`, or
  turning on `disableAllHooks`;
- editing git hooks, changing `core.hooksPath`, or committing with `--no-verify` / `-n`;
- running `lockword sync`, `init`, `seal` or `unseal`, or `sudo`, `chflags`, `chattr`;
- editing lockword's own installation, or sealed files.

Reading is fine: `cat .lockword.json` and `git diff` work as normal.

lockword refuses to run as root, because root can clear any protection. Run agents as your normal
user.

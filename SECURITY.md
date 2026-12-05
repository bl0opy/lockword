# Security

lockword's job is to stop changes to locked code. A way to change locked code that goes
undetected by a layer that claims to cover it is a security bug.

## Reporting

Report it privately through GitHub:
**Security → Report a vulnerability** on this repository. Please don't open a public issue.

Include:
- the lockword version (`pip show lockword`) and your OS
- the agent (Claude Code, Codex, other) and how it was run
- the smallest repo or sequence of steps that reproduces it
- which layer missed it: agent hooks, git hooks, pull request check, or sealing

## In scope

Anything the README's contract says a layer holds against, for example:
- a locked change that a supported agent makes without being blocked or undone
- a locked change that passes `pre-commit`, `pre-push` or `lockword check --base`
- disabling or weakening lockword's hooks or lockfile from inside an agent session without it
  being blocked or undone
- a false negative in the fingerprint (two different token streams with the same lock hash)

## Out of scope

The known gaps listed under Limitations in the README, such as changing a locked function's
behavior from another module, agents running as root, or other agents before commit.

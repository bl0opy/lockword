# lockword documentation

lockword lets you lock functions, classes, methods and regions of your code so AI coding agents
can read them but can't change them. You mark code with a comment; lockword enforces it while the
agent works, at every commit and push, and on every pull request.

| Page | Read it when |
|---|---|
| [Getting started](getting-started.md) | You're installing lockword and locking your first function |
| [Locking code](locking.md) | You want to know every way to mark code, and what counts as a change |
| [AI agents](agents.md) | You're setting up Claude Code or Codex, or using another agent |
| [How enforcement works](enforcement.md) | You want to know what lockword guarantees, and its known gaps |
| [Command reference](commands.md) | You need the details of a command |
| [Troubleshooting](troubleshooting.md) | Something is blocked that shouldn't be, or a check fails |

## In one minute

```python
# @lock
def charge(amount: float) -> float:
    return amount * 1.08
```

```bash
lockword init      # lock every marker; install the git hooks and agent hooks
```

From then on, an agent that tries to change `charge` is stopped before the edit, or has its change
undone right after the tool call, and is told why. Everything else in the file stays editable.

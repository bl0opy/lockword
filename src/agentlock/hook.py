"""Lightweight entry point for hooks: `python -m agentlock.hook <event>`.

Runs on every Claude Code tool call, so it must start fast: no typer, and the tree-sitter core
is imported only when a file actually needs checking.

    claude            Claude Code PreToolUse / PostToolUse (JSON on stdin)
    session-start     Claude Code SessionStart: prints the lock list for the agent
    pre-commit        git pre-commit and pre-merge-commit: staged changes vs HEAD
    pre-push          git pre-push: commits being pushed vs what the remote has (refs on stdin)
    post-checkout     git post-checkout: warn when a sealed file doesn't match HEAD
"""

import sys


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        sys.stderr.write(__doc__)
        return 2
    event, args = argv[0], argv[1:]
    if event == "claude":
        from agentlock.adapters import claude_hook

        return claude_hook.run()
    if event == "session-start":
        from agentlock.adapters import claude_hook

        return claude_hook.session_start()
    if event in ("pre-commit", "pre-merge-commit"):
        from agentlock.adapters import githooks

        return githooks.pre_commit()
    if event == "pre-push":
        from agentlock.adapters import githooks

        return githooks.pre_push(args, sys.stdin)
    if event == "post-checkout":
        from agentlock.adapters import githooks

        return githooks.post_checkout(args)
    sys.stderr.write(f"agentlock.hook: unknown event {event!r}\n{__doc__}")
    return 2


if __name__ == "__main__":
    sys.exit(main())

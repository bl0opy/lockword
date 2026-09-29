import os
import stat
from pathlib import Path

from agentlock import gitutil, store
from agentlock.config import LOCKFILE_NAME, PRECOMMIT_ARGS, agentlock_command
from agentlock.core.types import Lockfile
from agentlock.runner import FileChange

MARKER_LINE = "# installed by agentlock"


def hook_script() -> str:
    return f"#!/bin/sh\n{MARKER_LINE}\n{agentlock_command(PRECOMMIT_ARGS)}\n"


def install(root: Path) -> str:
    """Install (or refresh) the git pre-commit hook. Returns a short status line."""
    hook = gitutil.hooks_dir(root) / "pre-commit"
    if hook.exists() and MARKER_LINE not in hook.read_text():
        return (
            f"pre-commit hook exists at {hook}; not modified. "
            f"Add this line to it: {agentlock_command(PRECOMMIT_ARGS)}"
        )
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(hook_script())
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return f"installed pre-commit hook ({os.path.relpath(hook, root)})"


def collect(root: Path) -> tuple[list[FileChange], list[str]]:
    """Staged changes vs HEAD, plus warnings. Deleted files are checked as empty."""
    changes = [
        FileChange(path, gitutil.show_head(root, path), gitutil.show_staged(root, path) or "")
        for path in gitutil.staged_files(root)
    ]
    if LOCKFILE_NAME not in gitutil.staged_paths(root):
        return changes, []
    return changes, [f"{LOCKFILE_NAME} is staged — its new hashes apply to this commit"]


def lock_state(root: Path) -> Lockfile:
    return store.parse_lockfile(gitutil.show_staged(root, LOCKFILE_NAME))

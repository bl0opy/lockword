import os
import stat
from pathlib import Path

from codelock import gitutil, store
from codelock.config import LOCKFILE_NAME, PRECOMMIT_COMMAND, SCOPE_PATH
from codelock.runner import FileChange

HOOK_SCRIPT = f"""#!/bin/sh
# installed by codelock
{PRECOMMIT_COMMAND}
"""


def install(root: Path) -> str:
    """Install the git pre-commit hook. Returns a short status line."""
    hook = gitutil.hooks_dir(root) / "pre-commit"
    if hook.exists():
        if "codelock" in hook.read_text():
            return f"pre-commit hook already installed ({hook})"
        return (
            f"pre-commit hook exists at {hook}; not modified. "
            f"Add this line to it: {PRECOMMIT_COMMAND}"
        )
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(HOOK_SCRIPT)
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return f"installed pre-commit hook ({os.path.relpath(hook, root)})"


def collect(root: Path) -> tuple[list[FileChange], list[str]]:
    """Staged changes vs HEAD, plus warnings. Deleted files are checked as empty."""
    changes = [
        FileChange(path, gitutil.show_head(root, path), gitutil.show_staged(root, path) or "")
        for path in gitutil.staged_files(root)
    ]
    staged = set(gitutil.staged_paths(root))
    warnings = [
        f"{p} is staged in this commit — lock state changes are enforced as of this commit"
        for p in (LOCKFILE_NAME, SCOPE_PATH)
        if p in staged
    ]
    return changes, warnings


def lock_state(root: Path):
    return (
        store.parse_lockfile(gitutil.show_staged(root, LOCKFILE_NAME)),
        store.parse_scope((root / SCOPE_PATH).read_text() if (root / SCOPE_PATH).exists() else None),
    )

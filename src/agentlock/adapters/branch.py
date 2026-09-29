from pathlib import Path

from agentlock import gitutil, store
from agentlock.config import LOCKFILE_NAME
from agentlock.core.types import Lockfile
from agentlock.runner import FileChange


def collect(root: Path, base_ref: str, head: str = "HEAD") -> tuple[list[FileChange], list[str]]:
    """Changes between the merge base of base_ref and head. Deleted files are checked as empty."""
    base = gitutil.merge_base(root, base_ref, head)
    changes = [
        FileChange(path, gitutil.show(root, base, path), gitutil.show(root, head, path) or "")
        for path in gitutil.changed_files(root, base, head)
    ]
    if LOCKFILE_NAME not in gitutil.changed_paths(root, base, head):
        return changes, []
    warning = (
        f"!!! {LOCKFILE_NAME} was modified on this branch. Lock state is read from the base "
        f"ref ({base[:10]}), so these edits are NOT applied to this check. Review them carefully."
    )
    return changes, [warning]


def lock_state(root: Path, base_ref: str, head: str = "HEAD") -> Lockfile:
    base = gitutil.merge_base(root, base_ref, head)
    return store.parse_lockfile(gitutil.show(root, base, LOCKFILE_NAME))

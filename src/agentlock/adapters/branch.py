"""Changes between two commits, for `check --base` (CI) and the pre-push hook."""

from pathlib import Path

from agentlock import gitutil, store
from agentlock.config import LOCKFILE_NAME
from agentlock.core.types import Lockfile
from agentlock.runner import FileChange


def collect_between(root: Path, base: str, head: str) -> tuple[list[FileChange], bool]:
    """Changed source files between two commits, and whether the lockfile changed too."""
    entries = gitutil.changed_entries(root, base, head)
    changes = [
        FileChange(
            e.path,
            gitutil.blob(root, e.old_sha, e.old_mode),
            gitutil.blob(root, e.new_sha, e.new_mode) or "",
        )
        for e in entries
        if gitutil.is_source(e.path)
    ]
    return changes, any(e.path == LOCKFILE_NAME for e in entries)


def collect(root: Path, base_ref: str, head: str = "HEAD") -> tuple[list[FileChange], list[str]]:
    """Changes between the merge base of base_ref and head. Deleted files are checked as empty."""
    base = gitutil.merge_base(root, base_ref, head)
    changes, lockfile_changed = collect_between(root, base, head)
    if not lockfile_changed:
        return changes, []
    warning = (
        f"!!! {LOCKFILE_NAME} was modified on this branch. Lock state is read from the base "
        f"ref ({base[:10]}), so these edits are NOT applied to this check. Review them carefully."
    )
    return changes, [warning]


def lock_state(root: Path, base_ref: str, head: str = "HEAD") -> Lockfile:
    base = gitutil.merge_base(root, base_ref, head)
    return store.parse_lockfile(gitutil.show(root, base, LOCKFILE_NAME))

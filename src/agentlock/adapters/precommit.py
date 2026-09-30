"""Staged changes vs HEAD, for the pre-commit and pre-merge-commit hooks."""

from pathlib import Path

from agentlock import gitutil, seal, store
from agentlock.config import LOCKFILE_NAME
from agentlock.core.types import Lockfile
from agentlock.runner import FileChange


class LockfileTampered(Exception):
    pass


def collect(root: Path) -> tuple[list[FileChange], list[str]]:
    """Staged changes vs HEAD, plus warnings. Deleted files are checked as empty.

    A file replaced by a symlink or submodule (type change) is checked as empty too: whatever
    was locked in it is gone (ISSUES #7).
    """
    entries = gitutil.staged_entries(root)
    changes = [
        FileChange(
            e.path,
            gitutil.blob(root, e.old_sha, e.old_mode),
            gitutil.blob(root, e.new_sha, e.new_mode) or "",
        )
        for e in entries
        if gitutil.is_source(e.path)
    ]
    warnings = []
    if any(e.path == LOCKFILE_NAME for e in entries):
        if seal.lockfile_sealed(root):
            warnings.append(f"{LOCKFILE_NAME} is staged; lock state comes from the sealed file")
        else:
            warnings.append(f"{LOCKFILE_NAME} is staged — its new hashes apply to this commit")
    return changes, warnings


def lock_state(root: Path) -> Lockfile:
    """Lock state for this commit.

    Sealed lockfile: the file on disk is the truth (only sudo could have written it). A staged
    version that differs from it — and from HEAD, so it was put in the index by this commit —
    is rejected: git plumbing can write the index without touching the sealed file (ISSUES #6).
    Unsealed: the staged lockfile, with a warning from `collect`.
    """
    staged = gitutil.show_staged(root, LOCKFILE_NAME)
    if not seal.lockfile_sealed(root):
        return store.parse_lockfile(staged)
    on_disk = (root / LOCKFILE_NAME).read_text()
    if (
        staged is not None
        and staged != on_disk
        and staged != gitutil.show_head(root, LOCKFILE_NAME)
    ):
        raise LockfileTampered(
            f"the staged {LOCKFILE_NAME} differs from the sealed lockfile on disk. If you just "
            f"ran `agentlock sync`, `git add {LOCKFILE_NAME}` again; otherwise something wrote "
            "the index behind your back."
        )
    return store.parse_lockfile(on_disk)

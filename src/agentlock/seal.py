"""Make the lockfile system-immutable (macOS `chflags schg`) so only sudo can change it.

A sealed file can't be edited, renamed, or deleted by anyone until root clears the flag.
Agents run as your user without your password, so they can't unseal it.
"""

import os
import stat
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from agentlock.config import LOCKFILE_NAME


class SealError(Exception):
    pass


def lockfile_path(root: Path) -> Path:
    return root / LOCKFILE_NAME


def is_sealed(root: Path) -> bool:
    path = lockfile_path(root)
    if not path.exists():
        return False
    flags = getattr(os.stat(path), "st_flags", 0)
    return bool(flags & stat.SF_IMMUTABLE)


def seal(root: Path) -> None:
    path = lockfile_path(root)
    if not path.exists():
        raise SealError(f"{LOCKFILE_NAME} doesn't exist yet; run `agentlock init` first")
    _set_flag(path, "schg")


def unseal(root: Path) -> None:
    _set_flag(lockfile_path(root), "noschg")


@contextmanager
def unsealed(root: Path) -> Iterator[None]:
    """Temporarily unseal the lockfile for writing, then seal it again if it was sealed."""
    was_sealed = is_sealed(root)
    if was_sealed:
        unseal(root)
    try:
        yield
    finally:
        if was_sealed:
            seal(root)


def _set_flag(path: Path, flag: str) -> None:
    if sys.platform != "darwin":
        raise SealError("sealing uses macOS chflags; it isn't supported on this platform yet")
    result = subprocess.run(["sudo", "chflags", flag, str(path)], check=False)
    if result.returncode != 0:
        raise SealError(f"`sudo chflags {flag}` failed (wrong password or cancelled?)")

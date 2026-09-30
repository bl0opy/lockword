"""Make a file system-immutable so only sudo can change it (Tier 2).

macOS: `chflags schg` (the *system* immutable flag; `uchg` can be cleared without sudo, so it
doesn't count). Linux: `chattr +i`. A sealed file can't be edited, renamed, or deleted by anyone
until root clears the flag. Agents run as your user without your password, so they can't
unseal it.
"""

import os
import shutil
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


def supported() -> bool:
    if sys.platform == "darwin":
        return True
    return sys.platform.startswith("linux") and shutil.which("chattr") is not None


def is_sealed(path: Path) -> bool:
    """True if `path` carries the system-immutable flag. Never raises."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if sys.platform == "darwin":
        return bool(getattr(st, "st_flags", 0) & stat.SF_IMMUTABLE)
    if sys.platform.startswith("linux"):
        return _linux_immutable(path)
    return False


def lockfile_sealed(root: Path) -> bool:
    return is_sealed(lockfile_path(root))


def sealed_files(root: Path, candidates: list[str]) -> list[str]:
    """Which of these repo-relative paths are sealed (the lockfile included if it exists)."""
    paths = list(candidates)
    if LOCKFILE_NAME not in paths and lockfile_path(root).exists():
        paths.append(LOCKFILE_NAME)
    return sorted(p for p in paths if is_sealed(root / p))


def seal(path: Path) -> None:
    if not path.exists():
        raise SealError(f"{path} doesn't exist")
    _set_flag(path, "schg")


def unseal(path: Path) -> None:
    _set_flag(path, "noschg")


@contextmanager
def unsealed(root: Path) -> Iterator[None]:
    """Temporarily unseal the lockfile for writing, then seal it again if it was sealed."""
    path = lockfile_path(root)
    was_sealed = is_sealed(path)
    if was_sealed:
        unseal(path)
    try:
        yield
    finally:
        if was_sealed:
            seal(path)


def _set_flag(path: Path, flag: str) -> None:
    """flag is "schg" or "noschg" (macOS names; translated to chattr on Linux)."""
    if sys.platform == "darwin":
        command = ["sudo", "chflags", flag, str(path)]
    elif sys.platform.startswith("linux") and shutil.which("chattr"):
        command = ["sudo", "chattr", "+i" if flag == "schg" else "-i", str(path)]
    else:
        raise SealError(
            "sealing needs macOS (chflags) or Linux with chattr; it isn't supported here"
        )
    result = subprocess.run(command, check=False)
    if result.returncode != 0:
        raise SealError(f"`{' '.join(command[:3])}` failed (wrong password or cancelled?)")


FS_IOC_GETFLAGS = 0x80086601  # _IOR('f', 1, long) on 64-bit Linux
FS_IMMUTABLE_FL = 0x00000010


def _linux_immutable(path: Path) -> bool:
    """Read the ext4/xfs/btrfs inode flags directly; no subprocess per file."""
    import array
    import fcntl

    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return False
    try:
        buf = array.array("l", [0])
        fcntl.ioctl(fd, FS_IOC_GETFLAGS, buf, True)
        return bool(buf[0] & FS_IMMUTABLE_FL)
    except OSError:
        return False  # tmpfs and friends have no attributes
    finally:
        os.close(fd)

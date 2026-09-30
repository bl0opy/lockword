"""Path canonicalization for the Claude hook.

APFS and NTFS are case-insensitive: `billing.PY` and `.AGENTLOCK.JSON` name the same files as
`billing.py` and `.agentlock.json`, but `Path.resolve()` keeps the spelling it was given
(ISSUES #1). `canonical()` resolves symlinks and then restores the on-disk spelling of every
existing component, so all later comparisons can be exact.
"""

import os
from pathlib import Path

from agentlock.config import LOCKFILE_NAME, SETTINGS_NAMES


def canonical(file_path: str, cwd: str | None) -> Path:
    path = Path(file_path).expanduser()
    if not path.is_absolute():
        path = Path(cwd or os.getcwd()) / path
    return true_case(path.resolve())


def true_case(path: Path) -> Path:
    """The on-disk spelling of `path`. Components that don't exist yet are kept as given."""
    result = Path(path.anchor)
    parts = list(path.parts[1:]) if path.anchor else list(path.parts)
    for i, part in enumerate(parts):
        candidate = result / part
        if candidate.exists() or candidate.is_symlink():
            try:
                names = os.listdir(result)
            except OSError:
                names = []
            if part not in names:
                match = next((n for n in names if n.lower() == part.lower()), None)
                if match is not None:
                    candidate = result / match
        else:
            return candidate.joinpath(*parts[i + 1 :])
        result = candidate
    return result


def relative_to(path: Path, root: Path) -> str | None:
    try:
        return path.relative_to(true_case(root.resolve())).as_posix()
    except ValueError:
        return None


def is_lockfile(rel: str) -> bool:
    return rel.lower() == LOCKFILE_NAME


def inside_git_dir(path: Path) -> bool:
    return any(part.lower() == ".git" for part in path.parts)


def is_claude_settings(path: Path) -> bool:
    if path.name.lower() not in SETTINGS_NAMES:
        return False
    if path.parent.name.lower() == ".claude":
        return True
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if config_dir:
        try:
            return path.parent.samefile(Path(config_dir).expanduser())
        except OSError:
            return False
    return False


def same_file(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:
        return False

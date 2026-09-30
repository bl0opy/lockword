"""Before/after snapshots of locked files, taken in PreToolUse and checked in PostToolUse.

Stored outside the repo (`~/.cache/agentlock/<repo id>/<tool_use_id>.json`) so a tool call
can't edit its own snapshot as part of the same change. Parallel tool calls have distinct
`tool_use_id`s, so they don't share snapshots.
"""

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from agentlock.config import LOCKFILE_NAME, SNAPSHOT_MAX_AGE_SECONDS

_SAFE = re.compile(r"[^A-Za-z0-9_.-]")


@dataclass(frozen=True)
class Snapshot:
    files: dict[str, str | None] = field(default_factory=dict)  # repo path -> content (None=absent)
    lockfile: str | None = None
    enforcement: dict[str, str | None] = field(default_factory=dict)  # settings, our git hooks
    hooks_path: str | None = None  # git core.hooksPath


def cache_dir(root: Path) -> Path:
    base = os.environ.get("AGENTLOCK_CACHE_DIR") or os.environ.get("XDG_CACHE_HOME")
    base_path = Path(base).expanduser() if base else Path.home() / ".cache"
    repo_id = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16]
    return base_path / "agentlock" / repo_id


def _file(root: Path, tool_use_id: str | None) -> Path:
    name = _SAFE.sub("_", tool_use_id or "latest")[:120]
    return cache_dir(root) / f"{name}.json"


def read_text(path: Path) -> str | None:
    """File content, or None if it is missing or not a regular file (a symlink is not the file)."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return path.read_text()
    except (OSError, UnicodeDecodeError):
        return None


def take(
    root: Path,
    tool_use_id: str | None,
    locked_paths: set[str],
    enforcement_paths: list[str] | None = None,
) -> Snapshot:
    snap = Snapshot(
        files={p: read_text(root / p) for p in sorted(locked_paths)},
        lockfile=read_text(root / LOCKFILE_NAME),
        enforcement={p: read_text(root / p) for p in enforcement_paths or []},
        hooks_path=_hooks_path(root),
    )
    target = _file(root, tool_use_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "time": time.time(),
        "files": snap.files,
        "lockfile": snap.lockfile,
        "enforcement": snap.enforcement,
        "hooks_path": snap.hooks_path,
    }
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload))
    os.replace(tmp, target)
    prune(target.parent)
    return snap


def load(root: Path, tool_use_id: str | None) -> Snapshot | None:
    target = _file(root, tool_use_id)
    try:
        data = json.loads(target.read_text())
    except (OSError, ValueError):
        return None
    return Snapshot(
        files=dict(data.get("files", {})),
        lockfile=data.get("lockfile"),
        enforcement=dict(data.get("enforcement", {})),
        hooks_path=data.get("hooks_path"),
    )


def _hooks_path(root: Path) -> str | None:
    from agentlock import gitutil

    try:
        return gitutil.config_get(root, "core.hooksPath")
    except gitutil.GitError:
        return None


def drop(root: Path, tool_use_id: str | None) -> None:
    try:
        _file(root, tool_use_id).unlink()
    except OSError:
        pass


def prune(directory: Path, max_age: float = SNAPSHOT_MAX_AGE_SECONDS) -> None:
    """Remove snapshots whose PostToolUse never ran (blocked calls, crashes)."""
    cutoff = time.time() - max_age
    try:
        for entry in directory.iterdir():
            if entry.suffix == ".json" and entry.stat().st_mtime < cutoff:
                entry.unlink(missing_ok=True)
    except OSError:
        pass

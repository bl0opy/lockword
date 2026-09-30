import subprocess
from dataclasses import dataclass
from pathlib import Path

from agentlock.config import SKIP_DIRS, SOURCE_SUFFIX

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's well-known empty tree
ZERO_SHA = "0" * 40
REGULAR_MODES = ("100644", "100755")


class GitError(Exception):
    pass


@dataclass(frozen=True)
class DiffEntry:
    """One path in a diff, with modes so a symlink or submodule replacing a file is visible."""

    path: str
    status: str  # A M D T ...
    old_mode: str
    new_mode: str
    old_sha: str
    new_sha: str


def _git(root: Path, *args: str, input: str | None = None) -> str:
    try:
        result = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, check=False, input=input
        )
    except FileNotFoundError as e:
        raise GitError("git is not installed") from e
    if result.returncode != 0:
        raise GitError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout


def repo_root(start: Path | None = None) -> Path:
    return Path(_git(start or Path.cwd(), "rev-parse", "--show-toplevel").strip())


def find_root(start: Path | None = None) -> Path:
    try:
        return repo_root(start)
    except GitError:
        return (start or Path.cwd()).resolve()


def hooks_dir(root: Path) -> Path:
    path = Path(_git(root, "rev-parse", "--git-path", "hooks").strip())
    return path if path.is_absolute() else root / path


def _lines(output: str) -> list[str]:
    return [line for line in output.splitlines() if line]


def is_source(path: str) -> bool:
    """`.py` in any case: APFS and NTFS are case-insensitive (ISSUES #1)."""
    return path.lower().endswith(SOURCE_SUFFIX)


def _parse_raw(output: str) -> list[DiffEntry]:
    entries = []
    for line in output.splitlines():
        if not line.startswith(":"):
            continue
        meta, _, path = line.partition("\t")
        old_mode, new_mode, old_sha, new_sha, status = meta[1:].split()
        entries.append(DiffEntry(path, status[0], old_mode, new_mode, old_sha, new_sha))
    return entries


def staged_entries(root: Path) -> list[DiffEntry]:
    """Every staged path vs HEAD, type changes included."""
    try:
        return _parse_raw(_git(root, "diff", "--cached", "--raw", "--no-renames", "HEAD"))
    except GitError:  # no commits yet: everything staged is new
        return _parse_raw(_git(root, "diff", "--cached", "--raw", "--no-renames", EMPTY_TREE))


def changed_entries(root: Path, base: str, head: str = "HEAD") -> list[DiffEntry]:
    return _parse_raw(_git(root, "diff", "--raw", "--no-renames", base, head))


def staged_files(root: Path) -> list[str]:
    return [e.path for e in staged_entries(root) if is_source(e.path)]


def staged_paths(root: Path) -> list[str]:
    return [e.path for e in staged_entries(root)]


def changed_files(root: Path, base: str, head: str = "HEAD") -> list[str]:
    return [e.path for e in changed_entries(root, base, head) if is_source(e.path)]


def changed_paths(root: Path, base: str, head: str = "HEAD") -> list[str]:
    return [e.path for e in changed_entries(root, base, head)]


def working_changes(root: Path) -> list[str]:
    try:
        tracked = _lines(_git(root, "diff", "--name-only", "--no-renames", "HEAD"))
    except GitError:
        tracked = _lines(_git(root, "ls-files"))
    untracked = _lines(_git(root, "ls-files", "--others", "--exclude-standard"))
    return sorted(p for p in set(tracked) | set(untracked) if is_source(p))


def merge_base(root: Path, ref: str, head: str = "HEAD") -> str:
    return _git(root, "merge-base", ref, head).strip()


def blob(root: Path, sha: str, mode: str) -> str | None:
    """Content of a regular-file blob; None for a symlink, submodule, or a missing object.

    `git show ref:path` returns a symlink's *target path* as if it were file content; a locked
    file swapped for a symlink would then look like a one-line file instead of a removal
    (ISSUES #7). Reading by mode avoids that.
    """
    if mode not in REGULAR_MODES or sha == ZERO_SHA:
        return None
    try:
        return _git(root, "cat-file", "-p", sha)
    except GitError:
        return None


def show(root: Path, ref: str, path: str) -> str | None:
    """File content at `ref` ("" = index). None if the file doesn't exist there."""
    try:
        return _git(root, "show", f"{ref}:{path}")
    except GitError:
        return None


def show_head(root: Path, path: str) -> str | None:
    return show(root, "HEAD", path)


def show_staged(root: Path, path: str) -> str | None:
    return show(root, "", path)


def rev_parse(root: Path, ref: str) -> str | None:
    try:
        return _git(root, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}").strip() or None
    except GitError:
        return None


def object_exists(root: Path, sha: str) -> bool:
    try:
        _git(root, "cat-file", "-e", f"{sha}^{{commit}}")
        return True
    except GitError:
        return False


def unpushed_commits(root: Path, local_sha: str) -> list[str]:
    """Commits reachable from local_sha that no remote-tracking branch has, oldest first."""
    return _lines(_git(root, "rev-list", "--reverse", local_sha, "--not", "--remotes"))


def first_parent(root: Path, sha: str) -> str:
    """Parent of a commit, or the empty tree for a root commit."""
    try:
        return _git(root, "rev-parse", "--verify", "-q", f"{sha}^").strip() or EMPTY_TREE
    except GitError:
        return EMPTY_TREE


def config_get(root: Path, key: str) -> str | None:
    try:
        return _git(root, "config", "--get", key).strip()
    except GitError as e:
        if "not installed" in str(e) or "not a git repository" in str(e):
            raise
        return None  # unset


def config_set(root: Path, key: str, value: str | None) -> None:
    if value is None:
        try:
            _git(root, "config", "--unset", key)
        except GitError:
            pass
    else:
        _git(root, "config", key, value)


def tracked_files(root: Path) -> list[str]:
    return _lines(_git(root, "ls-files", "--cached"))


def source_files(root: Path) -> list[str]:
    try:
        out = _git(root, "ls-files", "--cached", "--others", "--exclude-standard")
        return sorted(
            p
            for p in set(_lines(out))
            if is_source(p) and (root / p).is_file() and not (root / p).is_symlink()
        )
    except GitError:
        return sorted(
            p.relative_to(root).as_posix()
            for p in root.rglob("*")
            if is_source(p.name)
            and p.is_file()
            and not p.is_symlink()
            and not SKIP_DIRS.intersection(p.relative_to(root).parts)
        )

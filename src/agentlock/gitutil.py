import subprocess
from pathlib import Path

from agentlock.config import SKIP_DIRS, SOURCE_SUFFIX


class GitError(Exception):
    pass


def _git(root: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, check=False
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


def _is_source(path: str) -> bool:
    return path.endswith(SOURCE_SUFFIX)


def staged_files(root: Path) -> list[str]:
    out = _git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMRD", "--no-renames")
    return [p for p in _lines(out) if _is_source(p)]


def staged_paths(root: Path) -> list[str]:
    return _lines(_git(root, "diff", "--cached", "--name-only", "--no-renames"))


def changed_files(root: Path, base: str, head: str = "HEAD") -> list[str]:
    out = _git(root, "diff", "--name-only", "--diff-filter=ACMRD", "--no-renames", base, head)
    return [p for p in _lines(out) if _is_source(p)]


def working_changes(root: Path) -> list[str]:
    try:
        tracked = _lines(_git(root, "diff", "--name-only", "--no-renames", "HEAD"))
    except GitError:
        tracked = _lines(_git(root, "ls-files"))
    untracked = _lines(_git(root, "ls-files", "--others", "--exclude-standard"))
    return sorted(p for p in set(tracked) | set(untracked) if _is_source(p))


def changed_paths(root: Path, base: str, head: str = "HEAD") -> list[str]:
    return _lines(_git(root, "diff", "--name-only", "--no-renames", base, head))


def merge_base(root: Path, ref: str, head: str = "HEAD") -> str:
    return _git(root, "merge-base", ref, head).strip()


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


def source_files(root: Path) -> list[str]:
    try:
        out = _git(root, "ls-files", "--cached", "--others", "--exclude-standard")
        return sorted(p for p in set(_lines(out)) if _is_source(p) and (root / p).exists())
    except GitError:
        return sorted(
            p.relative_to(root).as_posix()
            for p in root.rglob(f"*{SOURCE_SUFFIX}")
            if not SKIP_DIRS.intersection(p.relative_to(root).parts)
        )

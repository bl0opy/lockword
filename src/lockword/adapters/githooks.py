"""git hooks: installation, and the pre-commit, pre-push and post-checkout entry points.

pre-commit / pre-merge-commit   staged vs HEAD (what a commit or merge would record)
pre-push                        every commit being pushed vs what the remote already has —
                                the net for cherry-pick, rebase and merges, which run no
                                pre-commit hook (ISSUES #8)
post-checkout                   git silently skips an immutable file when switching branches;
                                warn when a sealed file doesn't match HEAD (DESIGN §11.6)
"""

import os
import stat
import sys
from pathlib import Path
from typing import TextIO

from lockword import gitutil, seal, store
from lockword.adapters import branch, precommit
from lockword.config import GIT_HOOKS, LOCKFILE_NAME, hook_command
from lockword.runner import check_all, format_report

MARKER_LINE = "# installed by lockword"


def hook_script(name: str) -> str:
    return f'#!/bin/sh\n{MARKER_LINE}\n{hook_command(name)} "$@"\n'


def install(root: Path) -> list[str]:
    """Install (or refresh) every git hook. Returns one status line per hook."""
    hooks_dir = gitutil.hooks_dir(root)
    hooks_dir.mkdir(parents=True, exist_ok=True)
    messages = []
    for name in GIT_HOOKS:
        hook = hooks_dir / name
        if (
            hook.exists()
            and MARKER_LINE not in hook.read_text()
            and "lockword" not in hook.read_text()
            and "agentlock" not in hook.read_text()  # installed before the rename
        ):
            messages.append(
                f"{name} hook exists at {hook}; not modified. Add this line to it: "
                f'{hook_command(name)} "$@"'
            )
            continue
        hook.write_text(hook_script(name))
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        messages.append(f"installed {name} hook ({os.path.relpath(hook, root)})")
    return messages


def _print(text: str, stream: TextIO) -> None:
    stream.write(text.rstrip() + "\n")


def pre_commit(stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    try:
        root = gitutil.repo_root()
        changes, warnings = precommit.collect(root)
        lockfile = precommit.lock_state(root)
    except (gitutil.GitError, store.StoreError, precommit.LockfileTampered) as e:
        _print(f"lockword: {e}", stderr)
        return 1
    for warning in warnings:
        _print(f"warning: {warning}", stderr)
    verdict = check_all(changes, lockfile)
    _print(format_report(verdict, len(changes)), stdout)
    return 0 if verdict.ok else 1


def pre_push(
    args: list[str], stdin: TextIO, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> int:
    """Check every ref being pushed. stdin: `<local ref> <local sha> <remote ref> <remote sha>`."""
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    try:
        root = gitutil.repo_root()
    except gitutil.GitError as e:
        _print(f"lockword: {e}", stderr)
        return 1
    failed = False
    checked = 0
    for line in stdin.read().splitlines():
        parts = line.split()
        if len(parts) != 4:
            continue
        local_ref, local_sha, _remote_ref, remote_sha = parts
        if local_sha == gitutil.ZERO_SHA:
            continue  # deleting a remote branch
        try:
            base = push_base(root, local_sha, remote_sha)
            if base is None:
                continue
            changes, lockfile_changed = branch.collect_between(root, base, local_sha)
            lockfile = push_lock_state(root, base, local_sha, lockfile_changed, stderr)
        except (gitutil.GitError, store.StoreError) as e:
            _print(f"lockword: {e}", stderr)
            return 1
        verdict = check_all(changes, lockfile)
        checked += len(changes)
        if not verdict.ok:
            _print(f"{local_ref}:", stdout)
            _print(format_report(verdict, len(changes)), stdout)
            failed = True
    if not failed:
        _print(f"lockword: {checked} file(s) ok", stdout)
    return 1 if failed else 0


def push_base(root: Path, local_sha: str, remote_sha: str) -> str | None:
    """The commit to diff against: what the remote has, or, for a new branch, the parent of
    the oldest commit no remote has yet. None when there's nothing new to check."""
    if remote_sha != gitutil.ZERO_SHA and gitutil.object_exists(root, remote_sha):
        return remote_sha
    commits = gitutil.unpushed_commits(root, local_sha)
    if not commits:
        return None
    return gitutil.first_parent(root, commits[0])


def push_lock_state(root: Path, base: str, head: str, changed: bool, stderr: TextIO):
    """Sealed lockfile on disk = the truth. Otherwise the pushed lockfile, with a warning if
    it differs from what the remote has (only a human runs `lockword sync`, but nothing
    proves it without a seal)."""
    if seal.lockfile_sealed(root):
        return store.parse_lockfile((root / LOCKFILE_NAME).read_text())
    if changed:
        _print(
            f"warning: {LOCKFILE_NAME} changed in the commits being pushed ({base[:10]}.."
            f"{head[:10]}); the new hashes are used. Seal the lockfile to make this "
            "tamper-proof.",
            stderr,
        )
    return store.parse_lockfile(gitutil.show(root, head, LOCKFILE_NAME))


def post_checkout(args: list[str], stderr: TextIO | None = None) -> int:
    """Warn about sealed files whose content doesn't match HEAD; never fails the checkout."""
    stderr = stderr or sys.stderr
    try:
        root = gitutil.repo_root()
        tracked = gitutil.tracked_files(root)
    except gitutil.GitError:
        return 0
    stale = []
    for rel in seal.sealed_files(root, tracked):
        on_disk = (root / rel).read_text() if (root / rel).is_file() else None
        if on_disk is not None and gitutil.show_head(root, rel) not in (None, on_disk):
            stale.append(rel)
    if stale:
        _print(
            "!!! lockword: git could not update these sealed files, so they still have the "
            "previous branch's content:\n"
            + "\n".join(f"    {p}" for p in stale)
            + "\n    Run `lockword unseal <file>`, then `git checkout -- <file>`, then "
            "`lockword seal <file>`.",
            stderr,
        )
    return 0

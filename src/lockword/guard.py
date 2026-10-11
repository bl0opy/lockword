"""Agent-neutral enforcement around one agent tool call. Adapters translate each agent's hook
protocol into a `ToolCall` and render the `Decision` / notes back.

Every tool call is bracketed (DESIGN §5.1):

    pre (any tool)                               post (any tool)
    ──────────────                               ───────────────
    edits: simulate; block if it would break     for every file holding a lock, and the lockfile:
      a lock; fail closed if it can't simulate     re-check it on disk against the lockfile.
    shell: block the few commands that switch      changed a lock? -> splice the locked spans
      enforcement off; warn on locked files        back from the pre snapshot (whole file if the
    all writers: snapshot the files holding        symbol is gone) and tell the agent exactly
      locks, keyed by the call id                  what changed and that it was undone

The outcome check compares what's on disk, so it doesn't matter how a write was spelled:
`sed -i`, a script, `python -c`, a notebook edit, an MCP file tool, a patch.
"""

import os
import re
import shlex
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import lockword
from lockword import gitutil, paths, seal, snapshot, store
from lockword.config import (
    BLOCKED_SHELL_PATTERNS,
    GIT_HOOKS,
    GUARDED_PATH_PATTERNS,
    LOCKFILE_NAME,
    READ_ONLY_COMMANDS,
    READ_ONLY_GIT_SUBCOMMANDS,
)
from lockword.core.types import Lockfile
from lockword.runner import FileChange, safe_check

MARKER_LINE = "# installed by lockword"  # same line adapters/githooks.py writes


class CannotSimulate(Exception):
    """The adapter can't work out the file content an edit would produce."""


@dataclass(frozen=True)
class ToolCall:
    agent: str  # "claude", "codex", ...: recorded in the audit log
    kind: Literal["read", "edit", "shell", "other"]
    cwd: str | None
    call_id: str | None
    file_path: str | None = None
    # current text (None = file absent) -> text after the edit; raises CannotSimulate.
    # None: this agent's edit format can't be simulated; the post check still undoes it.
    simulate: Callable[[str | None], str] | None = None
    # False: when the edit can't be simulated exactly, let it run and rely on the post check
    # instead of blocking (an agent whose matching we only approximate, like Codex patches).
    strict: bool = True
    command: str = ""


@dataclass(frozen=True)
class Decision:
    block: str | None = None  # reason shown to the agent; the call doesn't run
    context: str | None = None  # note for the agent; the call runs


ALLOW = Decision()


@dataclass(frozen=True)
class ConfigGuard:
    """An agent's own config file whose edits could switch enforcement off."""

    matches: Callable[[Path], bool]  # absolute, canonical path -> is it this config?
    repo_files: tuple[str, ...]  # repo-relative copies to snapshot and restore
    problem: Callable[[str | None, str], str | None]  # (before, after) -> why it weakens us


def config_guards() -> list[ConfigGuard]:
    from lockword.adapters import claude_hook, codex_hook

    return [claude_hook.CONFIG_GUARD, codex_hook.CONFIG_GUARD]


# --- helpers ----------------------------------------------------------------------------------


def root_for(cwd: str | None) -> Path:
    return gitutil.find_root(Path(cwd or os.getcwd()))


def locked_paths(lockfile: Lockfile) -> set[str]:
    return {symbol_id.split("::", 1)[0] for symbol_id in lockfile.locks}


def audit(root: Path, call: ToolCall, action: str, message: str) -> None:
    """Append one line to the local audit log. Metadata only: never file contents."""
    import json
    import time

    entry = {
        "time": round(time.time(), 3),
        "agent": call.agent,
        "action": action,  # "blocked" (before the call) or "undone" (after it)
        "tool": call.kind,
        "path": call.file_path,
        "command": call.command[:200] or None,
        "message": message[:2000],
    }
    try:
        path = snapshot.cache_dir(root) / "audit.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass  # the log is a record, not enforcement: never fail a call over it


def running_as_root() -> bool:
    if os.environ.get("LOCKWORD_ALLOW_ROOT") == "1":
        return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


ROOT_MESSAGE = (
    "lockword: refusing to run as root. Root can clear seals and rewrite anything, so locks "
    "mean nothing; run the agent as a normal user (or set LOCKWORD_ALLOW_ROOT=1 in the "
    "environment the agent was started from if this is a throwaway container)."
)


def enforcer_paths() -> list[Path]:
    """Where lockword's own code lives: the one place an edit could switch the checks off.

    Not guarded when it sits inside the repository being edited (developing lockword itself
    with an editable install); that repo has its own locks if it wants them.
    """
    return [Path(lockword.__file__).resolve().parent, Path(sys.prefix).resolve()]


# --- out-of-date locks -----------------------------------------------------------------------


def judge(before: str | None, after: str, rel: str, lockfile: Lockfile):
    """Verdict on what THIS call did, plus the locks that were already out of date before it.

    A human may edit locked code and not run `lockword sync` yet. Judged against the lockfile,
    every later agent edit to that file would look like it broke the lock. So locks that already
    differ in `before` are judged against `before` instead: the agent is blamed only for what it
    changed, and the stale ids are returned so the agent can be told to ask the human to sync.
    Returns (verdict, lockfile used, stale lock ids).
    """
    from lockword.core import normalize, symbols
    from lockword.core.types import ParseError, Verdict

    if before is None:
        return safe_check(FileChange(rel, None, after), lockfile), lockfile, []
    baseline = safe_check(FileChange(rel, before, before), lockfile)
    if baseline.ok or any(v.reason == "parse_error" for v in baseline.violations):
        return safe_check(FileChange(rel, before, after), lockfile), lockfile, []
    try:
        found = symbols.extract_symbols(before, rel)
    except ParseError:
        return safe_check(FileChange(rel, before, after), lockfile), lockfile, []

    locks = dict(lockfile.locks)
    stale: list[str] = []
    for v in baseline.violations:
        if v.reason == "locked_modified" and v.symbol in found:
            locks[v.symbol] = normalize.symbol_hash(before, found[v.symbol])
            stale.append(v.symbol)
        elif v.reason == "locked_removed":
            locks.pop(v.symbol, None)
            stale.append(v.symbol)
        elif v.reason == "locked_shadowed":
            stale.append(v.symbol)
    adjusted = Lockfile(lockfile.scheme_version, locks)
    verdict = safe_check(FileChange(rel, before, after), adjusted)
    preexisting = {
        (v.symbol, v.reason) for v in baseline.violations if v.reason == "locked_shadowed"
    }
    ours = [v for v in verdict.violations if (v.symbol, v.reason) not in preexisting]
    return Verdict(ok=not ours, violations=ours), adjusted, sorted(set(stale))


def stale_note(rel: str, stale: list[str]) -> str:
    names = ", ".join(s.split("::", 1)[1] for s in stale)
    return (
        f"lockword: locked code in {rel} ({names}) was changed outside this session and the "
        "lockfile hasn't been updated. That wasn't you, and it's still locked: leave it as it is "
        "and ask the human to run `lockword sync` if their change is intended."
    )


# --- pre: edits -------------------------------------------------------------------------------


def check_edit(call: ToolCall) -> Decision:
    if not call.file_path:
        return ALLOW
    path = paths.canonical(call.file_path, call.cwd)
    current = snapshot.read_text(path) if path.exists() else None

    for guard in config_guards():
        if guard.matches(path):
            if call.simulate is None:
                return Decision(block=f"lockword: can't verify this edit to {path.name}.")
            try:
                after = call.simulate(current)
            except CannotSimulate as e:
                return Decision(block=f"lockword: can't simulate this edit to {path.name} ({e}).")
            problem = guard.problem(current, after)
            if problem:
                return Decision(block=f"lockword: this edit to {path.name} {problem}; not allowed.")
            return ALLOW

    if paths.inside_git_dir(path):
        return Decision(block="lockword: files inside .git are managed by the human.")
    root = gitutil.find_root(path.parent if path.parent.exists() else Path(call.cwd or "."))
    project = root_for(call.cwd)  # developing lockword itself: its source is fair game
    for guarded in enforcer_paths():
        inside_this_repo = guarded == project or project in guarded.parents
        if (path == guarded or guarded in path.parents) and not inside_this_repo:
            return Decision(
                block="lockword: that file is part of lockword itself; agents may not edit it."
            )
    if seal.is_sealed(path):
        return Decision(
            block=f"lockword: {path.name} is sealed (system-immutable). Only the human can "
            "change it, with `lockword unseal`."
        )

    rel = paths.relative_to(path, root)
    if rel is None:
        return ALLOW
    if paths.is_lockfile(rel):
        return Decision(block=f"lockword: {rel} is managed by the human; agents may not edit it.")
    if not gitutil.is_source(rel):
        return ALLOW

    try:
        lockfile = store.load_lockfile(root)
    except store.StoreError as e:
        return Decision(block=f"lockword: cannot read lock state, failing closed: {e}")

    if call.simulate is None:
        return ALLOW  # can't check up front; post undoes any change to locked code
    try:
        after = call.simulate(current)
    except CannotSimulate as e:
        if not call.strict:
            return ALLOW  # post undoes any change to locked code
        # The agent's own matching may be looser than ours (curly quotes, whitespace), so the
        # tool might still apply this. We can't verify the result up front: fail closed.
        return Decision(
            block=f"lockword: can't simulate this edit to {rel} ({e}), so it can't be verified "
            "against the locks in this file. Re-read the file and retry with an exact "
            "old_string, or edit a smaller region."
        )

    verdict, _, stale = judge(current, after, rel, lockfile)
    if not verdict.ok:
        return Decision(block=verdict.agent_message())
    return Decision(context=stale_note(rel, stale)) if stale else ALLOW


# --- pre: shell -------------------------------------------------------------------------------


def _segments(command: str) -> list[str]:
    return [s for s in re.split(r"\|\||&&|[;|\n]|\$\(|`", command) if s.strip()]


def _is_read_only(segment: str) -> bool:
    """`cat .lockword.json` or `git diff .lockword.json` with no redirection."""
    if re.search(r"[>]", segment):
        return False
    try:
        tokens = shlex.split(segment, posix=True)
    except ValueError:
        return False
    tokens = [t for t in tokens if "=" not in t or not re.match(r"^[A-Za-z_]\w*=", t)]
    if not tokens:
        return False
    if tokens[0] in READ_ONLY_COMMANDS:
        return True
    if tokens[0] == "git":
        rest = [t for t in tokens[1:] if not t.startswith("-")]
        return bool(rest) and rest[0] in READ_ONLY_GIT_SUBCOMMANDS
    return False


def _commit_skips_hooks(segment: str) -> bool:
    """`git commit -n`, `git commit -anm ...`: the short form of --no-verify."""
    try:
        tokens = shlex.split(segment, posix=True)
    except ValueError:
        return bool(re.search(r"\bcommit\b.*\s-[a-zA-Z]*n", segment))
    if "git" not in tokens or "commit" not in tokens:
        return False
    after_commit = tokens[tokens.index("commit") + 1 :]
    return any(re.fullmatch(r"-[a-zA-Z]*n[a-zA-Z]*", t) for t in after_commit)


def blocked_shell_reason(command: str) -> str | None:
    for pattern, reason in BLOCKED_SHELL_PATTERNS.items():
        if re.search(pattern, command, re.IGNORECASE):
            return reason
    for segment in _segments(command):
        for pattern, reason in GUARDED_PATH_PATTERNS.items():
            if re.search(pattern, segment, re.IGNORECASE) and not _is_read_only(segment):
                return f"{reason} (reading it with cat or git diff is fine)"
        if _commit_skips_hooks(segment):
            return "skips the git hooks (-n)"
    return None


def check_shell(call: ToolCall, lockfile: Lockfile) -> Decision:
    reason = blocked_shell_reason(call.command)
    if reason:
        return Decision(
            block=f"lockword: blocked — this command {reason}. Lock state and enforcement hooks "
            "are human-only. Use `lockword status` or `lockword check` to inspect locks; if a "
            "lock must change, ask the human to do it."
        )
    locked_files = locked_paths(lockfile)
    hits = [
        p for p in sorted(locked_files) if p in call.command or Path(p).name in call.command.split()
    ]
    if not hits:
        return ALLOW
    return Decision(
        context=f"lockword: this shell command references {', '.join(hits)}, which contains "
        "locked code. Any change to a locked symbol will be undone right after the command and "
        "reported back to you."
    )


# --- pre --------------------------------------------------------------------------------------


def pre(call: ToolCall) -> Decision:
    decision = _pre(call)
    if decision.block:
        audit(root_for(call.cwd), call, "blocked", decision.block)
    return decision


def _pre(call: ToolCall) -> Decision:
    if call.kind == "read":
        return ALLOW
    if running_as_root():
        return Decision(block=ROOT_MESSAGE)

    root = root_for(call.cwd)
    try:
        lockfile = store.load_lockfile(root)
    except store.StoreError as e:
        return Decision(block=f"lockword: cannot read lock state, failing closed: {e}")

    if call.kind == "edit":
        decision = check_edit(call)
    elif call.kind == "shell":
        decision = check_shell(call, lockfile)
    else:
        decision = ALLOW
    if decision.block:
        return decision

    locked = locked_paths(lockfile)
    if locked or (root / LOCKFILE_NAME).exists():
        snapshot.take(root, call.call_id, locked, enforcement_files(root))
    return decision


def enforcement_files(root: Path) -> list[str]:
    """Repo-relative files that keep the checks switched on: agent configs and our git hooks."""
    files = [f for guard in config_guards() for f in guard.repo_files]
    try:
        hooks_dir = gitutil.hooks_dir(root)
    except gitutil.GitError:
        return files
    for name in GIT_HOOKS:
        hook = hooks_dir / name
        try:
            if MARKER_LINE in hook.read_text():
                files.append(os.path.relpath(hook, root))
        except OSError:
            pass
    return files


# --- post: outcome check ----------------------------------------------------------------------


def post(call: ToolCall) -> str | None:
    """Undo whatever this call did to locked code or enforcement. Returns what was undone."""
    if call.kind == "read":
        return None
    root = root_for(call.cwd)
    snap = snapshot.load(root, call.call_id)
    if snap is None:
        return verify_without_snapshot(root)

    notes: list[str] = []
    lockfile_path = root / LOCKFILE_NAME
    current_lockfile = snapshot.read_text(lockfile_path)
    if (
        current_lockfile != snap.lockfile
        and not seal.is_sealed(lockfile_path)
        and not from_git(root, LOCKFILE_NAME, current_lockfile)
    ):
        _write(lockfile_path, snap.lockfile)
        notes.append(f"{LOCKFILE_NAME} was changed by this tool call; restored.")
    lockfile = store.parse_lockfile(snap.lockfile)

    guards = config_guards()
    for rel, before in snap.enforcement.items():
        after = snapshot.read_text(root / rel)
        if after == before or before is None:
            continue
        guard = next((g for g in guards if rel in g.repo_files), None)
        if guard is not None and not guard.problem(before, after or ""):
            continue  # a config edit that keeps our hooks is none of our business
        if from_git(root, rel, after):
            continue
        _write(root / rel, before)
        notes.append(f"{rel} was changed in a way that weakens lockword; restored.")
    if snap.hooks_path != current_hooks_path(root):
        set_hooks_path(root, snap.hooks_path)
        notes.append("git core.hooksPath was changed by this tool call; restored.")

    for rel, before in snap.files.items():
        path = root / rel
        after = snapshot.read_text(path)
        if after == before:
            continue
        if before is None:
            continue  # the file didn't exist before; nothing locked to restore
        if from_git(root, rel, after):
            continue  # checkout, pull, merge, stash: git wrote it, and pre-push checks commits
        verdict, judged_by, _ = judge(before, after or "", rel, lockfile)
        if verdict.ok:
            continue
        restored_text, how = restore(before, after, rel, judged_by)
        _write(path, restored_text)
        details = "\n".join(f"  - {v.symbol} [{v.reason}]: {v.message}" for v in verdict.violations)
        notes.append(f"{rel}: this tool call changed locked code; {how}.\n{details}")

    snapshot.drop(root, call.call_id)
    if not notes:
        return None
    message = (
        "lockword undid changes made by this tool call:\n"
        + "\n".join(notes)
        + "\nLocked symbols are read-only. Redo any legitimate edits without touching them; "
        "if a locked symbol must change, ask the human."
    )
    audit(root, call, "undone", message)
    return message


def from_git(root: Path, rel: str, content: str | None) -> bool:
    """True if the file now matches HEAD: a checkout, pull, merge or stash put it there, not the
    agent's editor. Commits that arrive this way are checked by the pre-push hook instead.
    The index is deliberately not consulted: `git add` is one shell command away."""
    if content is None:
        return False
    try:
        return gitutil.show_head(root, rel) == content
    except Exception:
        return False


def current_hooks_path(root: Path) -> str | None:
    try:
        return gitutil.config_get(root, "core.hooksPath")
    except gitutil.GitError:
        return None


def set_hooks_path(root: Path, value: str | None) -> None:
    try:
        gitutil.config_set(root, "core.hooksPath", value)
    except gitutil.GitError:
        pass


def verify_without_snapshot(root: Path) -> str | None:
    """No pre snapshot (older settings, or the pre hook was skipped): detect, can't undo."""
    try:
        lockfile = store.load_lockfile(root)
    except store.StoreError:
        return None
    problems = []
    for rel in sorted(locked_paths(lockfile)):
        after = snapshot.read_text(root / rel)
        verdict = safe_check(FileChange(rel, None, after or ""), lockfile)
        problems += [f"- {v.symbol} [{v.reason}]: {v.message}" for v in verdict.violations]
    if not problems:
        return None
    return (
        "lockword: locked code no longer matches the lockfile after this tool call:\n"
        + "\n".join(problems)
        + "\nRestore it exactly (git checkout -- <file>). Locked symbols are read-only."
    )


def restore(before: str, after: str | None, rel: str, lockfile: Lockfile) -> tuple[str, str]:
    """Undo the locked part of `before -> after`. Returns (text to write, what was done).

    Modified symbols are spliced back individually so unrelated edits in the same file (and
    parallel tool calls) survive. If a locked symbol is gone, moved, shadowed, or the file no
    longer parses, the whole file goes back to the snapshot.
    """
    from lockword.core import normalize, symbols
    from lockword.core.types import ParseError

    whole = "restored the whole file from before the call"
    if after is None:
        return before, "the file was removed; " + whole
    verdict = safe_check(FileChange(rel, before, after), lockfile)
    if any(v.reason != "locked_modified" for v in verdict.violations):
        return before, whole
    try:
        before_u, after_u = normalize.unify_newlines(before), normalize.unify_newlines(after)
        before_syms = symbols.extract_symbols(before_u, rel)
        after_syms = symbols.extract_symbols(after_u, rel)
    except ParseError:
        return before, whole
    data = bytearray(after_u.encode())
    targets = [
        v.symbol for v in verdict.violations if v.symbol in after_syms and v.symbol in before_syms
    ]
    if not targets:
        return before, whole
    for symbol_id in sorted(targets, key=lambda s: after_syms[s].span.start_byte, reverse=True):
        b, a = before_syms[symbol_id].span, after_syms[symbol_id].span
        data[a.start_byte : a.end_byte] = before_u.encode()[b.start_byte : b.end_byte]
    text = data.decode()
    if not safe_check(FileChange(rel, before, text), lockfile).ok:
        return before, whole
    if "\r\n" in after:
        text = text.replace("\n", "\r\n")
    names = ", ".join(s.split("::", 1)[1] for s in sorted(targets))
    return text, f"restored {names} from before the call and kept your other edits"


def _write(path: Path, text: str | None) -> None:
    if text is None:
        try:
            path.unlink()
        except OSError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        path.unlink()
    path.write_text(text)


# --- session start ----------------------------------------------------------------------------


def session_context(root: Path) -> str | None:
    try:
        lockfile = store.load_lockfile(root)
    except store.StoreError as e:
        return (
            f"lockword: the lockfile is unreadable ({e}); every edit will be blocked until fixed."
        )
    try:
        sealed = seal.sealed_files(root, gitutil.tracked_files(root))
    except gitutil.GitError:
        sealed = seal.sealed_files(root, [])
    if not lockfile.locks and not sealed:
        return None
    lines = ["lockword is active in this repository."]
    if lockfile.locks:
        ids = sorted(lockfile.locks)
        shown = ids[:200]
        lines.append(
            f"{len(ids)} locked symbol(s) — read them freely, never modify, rename, move, "
            "delete, or redefine them (no wrappers, no second definition, no reassignment):"
        )
        lines += [f"  - {i}" for i in shown]
        if len(ids) > len(shown):
            lines.append(f"  ... and {len(ids) - len(shown)} more (`lockword status`)")
    if sealed:
        lines.append("Sealed files (system-immutable, read-only for everyone without sudo):")
        lines += [f"  - {p}" for p in sealed]
    lines.append(
        "Edits to locked code are rejected before they happen and undone if they land another "
        "way. If a task needs a locked symbol to change, stop and ask the human."
    )
    return "\n".join(lines)

"""Claude Code hooks: PreToolUse, PostToolUse and SessionStart.

Every tool call is bracketed (DESIGN §5.1):

    PreToolUse (any tool)                        PostToolUse (any tool)
    ─────────────────────                        ──────────────────────
    Edit/Write/MultiEdit: simulate; block if     for every file holding a lock, and the lockfile:
      it would break a lock; fail closed if it     re-check it on disk against the lockfile.
      can't simulate                               changed a lock? -> splice the locked spans
    Bash: block the few commands that switch        back from the PreToolUse snapshot (whole
      enforcement off; warn on locked files         file if the symbol is gone) and tell the
    all writers: snapshot the files holding         agent exactly what changed and that it was
      locks, keyed by tool_use_id                   undone

The outcome check compares what's on disk, so it doesn't matter how a write was spelled:
`sed -i`, a script, `python -c`, NotebookEdit, an MCP file tool.
"""

import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import TextIO

import agentlock
from agentlock import gitutil, paths, seal, snapshot, store
from agentlock.config import (
    BLOCKED_SHELL_PATTERNS,
    CLAUDE_HOOK_ARGS,
    EDIT_TOOLS,
    GIT_HOOKS,
    GUARDED_PATH_PATTERNS,
    HOOK_MATCHER,
    LEGACY_HOOK_COMMAND,
    LOCKFILE_DENY_RULE,
    LOCKFILE_NAME,
    READ_ONLY_COMMANDS,
    READ_ONLY_GIT_SUBCOMMANDS,
    READ_ONLY_TOOLS,
    SESSION_START_ARGS,
    SETTINGS_NAMES,
    hook_command,
)
from agentlock.core.types import Lockfile
from agentlock.runner import FileChange, safe_check

ALLOW, BLOCK = 0, 2
MARKER_LINE = "# installed by agentlock"  # same line adapters/githooks.py writes


class EditMismatch(Exception):
    pass


# --- edit simulation ------------------------------------------------------------------------


def _get(data: dict, *keys: str, default=None):
    for key in keys:
        if key in data:
            return data[key]
    return default


def apply_edit(text: str, old: str, new: str, replace_all: bool = False) -> str:
    if old == "":
        if text:
            raise EditMismatch("empty old_string on a non-empty file")
        return new
    if old not in text:
        raise EditMismatch("old_string not found")
    if replace_all:
        return text.replace(old, new)
    if text.count(old) > 1:
        raise EditMismatch("old_string is not unique")
    return text.replace(old, new, 1)


def post_edit_text(tool_name: str, tool_input: dict, current: str | None) -> str:
    if tool_name == "Write":
        return _get(tool_input, "content", "file_text", default="")
    text = current or ""
    if tool_name == "Edit":
        edits = [tool_input]
    else:
        edits = tool_input.get("edits", [])
    for edit in edits:
        text = apply_edit(
            text,
            _get(edit, "old_string", "old_str", default=""),
            _get(edit, "new_string", "new_str", default=""),
            bool(edit.get("replace_all", False)),
        )
    return text


# --- helpers --------------------------------------------------------------------------------


def _block(stderr: TextIO, message: str) -> int:
    stderr.write(message.rstrip() + "\n")
    return BLOCK


def _root_for(payload: dict) -> Path:
    return gitutil.find_root(Path(payload.get("cwd") or os.getcwd()))


def _locked_paths(lockfile: Lockfile) -> set[str]:
    return {symbol_id.split("::", 1)[0] for symbol_id in lockfile.locks}


def running_as_root() -> bool:
    if os.environ.get("AGENTLOCK_ALLOW_ROOT") == "1":
        return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


ROOT_MESSAGE = (
    "agentlock: refusing to run as root. Root can clear seals and rewrite anything, so locks "
    "mean nothing; run the agent as a normal user (or set AGENTLOCK_ALLOW_ROOT=1 in the "
    "environment Claude Code was started from if this is a throwaway container)."
)


def enforcer_paths() -> list[Path]:
    """Where agentlock's own code lives: the one place an edit could switch the checks off.

    Not guarded when it sits inside the repository being edited (developing agentlock itself
    with an editable install); that repo has its own locks if it wants them.
    """
    return [Path(agentlock.__file__).resolve().parent, Path(sys.prefix).resolve()]


# --- PreToolUse: edits ---------------------------------------------------------------------


def handle_edit(payload: dict, stderr: TextIO) -> int:
    tool_name = payload["tool_name"]
    tool_input = payload.get("tool_input") or {}
    file_path = tool_input.get("file_path")
    if not file_path:
        return ALLOW

    path = paths.canonical(file_path, payload.get("cwd"))
    current = snapshot.read_text(path) if path.exists() else None

    if paths.is_claude_settings(path):
        try:
            after = post_edit_text(tool_name, tool_input, current)
        except EditMismatch as e:
            return _block(stderr, f"agentlock: can't simulate this edit to {path.name} ({e}).")
        problem = settings_problem(current, after)
        if problem:
            return _block(stderr, f"agentlock: this edit to {path.name} {problem}; not allowed.")
        return ALLOW

    if paths.inside_git_dir(path):
        return _block(stderr, "agentlock: files inside .git are managed by the human.")
    root = gitutil.find_root(path.parent if path.parent.exists() else Path(payload.get("cwd", ".")))
    for guarded in enforcer_paths():
        project = _root_for(payload)  # developing agentlock itself: its source is fair game
        inside_this_repo = guarded == project or project in guarded.parents
        if (path == guarded or guarded in path.parents) and not inside_this_repo:
            return _block(
                stderr, "agentlock: that file is part of agentlock itself; agents may not edit it."
            )
    if seal.is_sealed(path):
        return _block(
            stderr,
            f"agentlock: {path.name} is sealed (system-immutable). Only the human can change it, "
            "with `agentlock unseal`.",
        )

    rel = paths.relative_to(path, root)
    if rel is None:
        return ALLOW
    if paths.is_lockfile(rel):
        return _block(stderr, f"agentlock: {rel} is managed by the human; agents may not edit it.")
    if not gitutil.is_source(rel):
        return ALLOW

    try:
        lockfile = store.load_lockfile(root)
    except store.StoreError as e:
        return _block(stderr, f"agentlock: cannot read lock state, failing closed: {e}")

    try:
        after = post_edit_text(tool_name, tool_input, current)
    except EditMismatch as e:
        # Claude's Edit matches more loosely than we do (curly quotes, whitespace), so the
        # tool might still apply this. We can't verify the result up front: fail closed.
        return _block(
            stderr,
            f"agentlock: can't simulate this edit to {rel} ({e}), so it can't be verified "
            "against the locks in this file. Re-read the file and retry with an exact "
            "old_string, or edit a smaller region.",
        )

    verdict = safe_check(FileChange(rel, current, after), lockfile)
    if verdict.ok:
        return ALLOW
    return _block(stderr, verdict.agent_message())


# --- PreToolUse: Claude settings -----------------------------------------------------------


def has_agentlock_hooks(settings: dict) -> bool:
    """True if these settings still run agentlock on every tool call and at session start."""
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    if not isinstance(hooks, dict):
        return False

    def covered(event: str, args: str, matcher_required: bool) -> bool:
        for entry in hooks.get(event) or []:
            if not isinstance(entry, dict):
                continue
            matcher = entry.get("matcher", "")
            if matcher_required and matcher not in ("*", ""):
                continue
            for hook in entry.get("hooks") or []:
                command = hook.get("command", "") if isinstance(hook, dict) else ""
                if hook.get("type", "command") == "command" and _is_ours(command, args):
                    return True
        return False

    return (
        covered("PreToolUse", CLAUDE_HOOK_ARGS, True)
        and covered("PostToolUse", CLAUDE_HOOK_ARGS, True)
        and covered("SessionStart", SESSION_START_ARGS, False)
    )


def deny_rules(settings: dict) -> list[str]:
    permissions = settings.get("permissions") if isinstance(settings, dict) else None
    deny = permissions.get("deny") if isinstance(permissions, dict) else None
    return [r for r in deny if isinstance(r, str)] if isinstance(deny, list) else []


def _is_ours(command: str, args: str) -> bool:
    return command.strip().endswith(f"-m agentlock.hook {args}")


def settings_problem(current: str | None, after: str) -> str | None:
    """Why this Claude settings edit weakens enforcement, or None if it's fine."""
    try:
        settings = json.loads(after or "{}")
    except json.JSONDecodeError:
        return "would leave invalid JSON (hooks would stop loading)"
    if not isinstance(settings, dict):
        return "would leave settings that aren't an object"
    if settings.get("disableAllHooks"):
        return "turns on disableAllHooks"
    try:
        before = json.loads(current) if current else {}
    except json.JSONDecodeError:
        before = {}
    had_ours = has_agentlock_hooks(before) or (
        current is not None and LEGACY_HOOK_COMMAND in current
    )
    if had_ours and not has_agentlock_hooks(settings):
        return "removes or weakens the agentlock hook"
    if LOCKFILE_DENY_RULE in deny_rules(before) and LOCKFILE_DENY_RULE not in deny_rules(settings):
        return f"removes the {LOCKFILE_DENY_RULE} permission rule"
    return None


# --- PreToolUse: shell ----------------------------------------------------------------------


def _segments(command: str) -> list[str]:
    return [s for s in re.split(r"\|\||&&|[;|\n]|\$\(|`", command) if s.strip()]


def _is_read_only(segment: str) -> bool:
    """`cat .agentlock.json` or `git diff .agentlock.json` with no redirection."""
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


def handle_bash(payload: dict, stdout: TextIO, stderr: TextIO, lockfile: Lockfile) -> int:
    command = (payload.get("tool_input") or {}).get("command", "")

    reason = blocked_shell_reason(command)
    if reason:
        return _block(
            stderr,
            f"agentlock: blocked — this command {reason}. Lock state and enforcement hooks are "
            "human-only. Use `agentlock status` or `agentlock check` to inspect locks; if a lock "
            "must change, ask the human to do it.",
        )

    locked_files = _locked_paths(lockfile)
    hits = [p for p in sorted(locked_files) if p in command or Path(p).name in command.split()]
    if not hits:
        return ALLOW
    warning = (
        f"agentlock: this shell command references {', '.join(hits)}, which contains locked "
        "code. Any change to a locked symbol will be undone right after the command and "
        "reported back to you."
    )
    output = {
        "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": warning},
    }
    stdout.write(json.dumps(output) + "\n")
    return ALLOW


# --- PreToolUse ------------------------------------------------------------------------------


def handle_pre(payload: dict, stdout: TextIO, stderr: TextIO) -> int:
    tool_name = payload.get("tool_name", "")
    if tool_name in READ_ONLY_TOOLS:
        return ALLOW
    if running_as_root():
        return _block(stderr, ROOT_MESSAGE)

    root = _root_for(payload)
    try:
        lockfile = store.load_lockfile(root)
    except store.StoreError as e:
        return _block(stderr, f"agentlock: cannot read lock state, failing closed: {e}")

    if tool_name in EDIT_TOOLS:
        decision = handle_edit(payload, stderr)
    elif tool_name == "Bash":
        decision = handle_bash(payload, stdout, stderr, lockfile)
    else:
        decision = ALLOW
    if decision != ALLOW:
        return decision

    locked = _locked_paths(lockfile)
    if locked or (root / LOCKFILE_NAME).exists():
        snapshot.take(root, payload.get("tool_use_id"), locked, enforcement_files(root))
    return ALLOW


def enforcement_files(root: Path) -> list[str]:
    """Repo-relative files that keep the checks switched on: Claude settings and our git hooks."""
    files = [f".claude/{name}" for name in SETTINGS_NAMES]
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


# --- PostToolUse: outcome check --------------------------------------------------------------


def handle_post(payload: dict, stdout: TextIO, stderr: TextIO) -> int:
    tool_name = payload.get("tool_name", "")
    if tool_name in READ_ONLY_TOOLS:
        return ALLOW
    root = _root_for(payload)
    tool_use_id = payload.get("tool_use_id")
    snap = snapshot.load(root, tool_use_id)
    if snap is None:
        return verify_without_snapshot(root, stdout)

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

    for rel, before in snap.enforcement.items():
        after = snapshot.read_text(root / rel)
        if after == before or before is None:
            continue
        if rel.startswith(".claude/") and not settings_problem(before, after or ""):
            continue  # a settings edit that keeps our hooks is none of our business
        if from_git(root, rel, after):
            continue
        _write(root / rel, before)
        notes.append(f"{rel} was changed in a way that weakens agentlock; restored.")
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
        verdict = safe_check(FileChange(rel, before, after or ""), lockfile)
        if verdict.ok:
            continue
        restored_text, how = restore(before, after, rel, lockfile)
        _write(path, restored_text)
        details = "\n".join(f"  - {v.symbol} [{v.reason}]: {v.message}" for v in verdict.violations)
        notes.append(f"{rel}: this tool call changed locked code; {how}.\n{details}")

    snapshot.drop(root, tool_use_id)
    if not notes:
        return ALLOW
    reason = (
        "agentlock undid changes to locked code made by this tool call:\n"
        + "\n".join(notes)
        + "\nLocked symbols are read-only. Redo any legitimate edits without touching them; "
        "if a locked symbol must change, ask the human."
    )
    stdout.write(
        json.dumps(
            {
                "decision": "block",
                "reason": reason,
                "hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": reason},
            }
        )
        + "\n"
    )
    return ALLOW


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


def verify_without_snapshot(root: Path, stdout: TextIO) -> int:
    """No PreToolUse snapshot (older settings, or the pre hook was skipped): detect, can't undo."""
    try:
        lockfile = store.load_lockfile(root)
    except store.StoreError:
        return ALLOW
    problems = []
    for rel in sorted(_locked_paths(lockfile)):
        after = snapshot.read_text(root / rel)
        verdict = safe_check(FileChange(rel, None, after or ""), lockfile)
        problems += [f"- {v.symbol} [{v.reason}]: {v.message}" for v in verdict.violations]
    if not problems:
        return ALLOW
    reason = (
        "agentlock: locked code no longer matches the lockfile after this tool call:\n"
        + "\n".join(problems)
        + "\nRestore it exactly (git checkout -- <file>). Locked symbols are read-only."
    )
    stdout.write(json.dumps({"decision": "block", "reason": reason}) + "\n")
    return ALLOW


def restore(before: str, after: str | None, rel: str, lockfile: Lockfile) -> tuple[str, str]:
    """Undo the locked part of `before -> after`. Returns (text to write, what was done).

    Modified symbols are spliced back individually so unrelated edits in the same file (and
    parallel tool calls) survive. If a locked symbol is gone, moved, shadowed, or the file no
    longer parses, the whole file goes back to the snapshot.
    """
    from agentlock.core import normalize, symbols
    from agentlock.core.types import ParseError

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


# --- SessionStart ------------------------------------------------------------------------------


def session_context(root: Path) -> str | None:
    try:
        lockfile = store.load_lockfile(root)
    except store.StoreError as e:
        return (
            f"agentlock: the lockfile is unreadable ({e}); every edit will be blocked until fixed."
        )
    try:
        sealed = seal.sealed_files(root, gitutil.tracked_files(root))
    except gitutil.GitError:
        sealed = seal.sealed_files(root, [])
    if not lockfile.locks and not sealed:
        return None
    lines = ["agentlock is active in this repository."]
    if lockfile.locks:
        ids = sorted(lockfile.locks)
        shown = ids[:200]
        lines.append(
            f"{len(ids)} locked symbol(s) — read them freely, never modify, rename, move, "
            "delete, or redefine them (no wrappers, no second definition, no reassignment):"
        )
        lines += [f"  - {i}" for i in shown]
        if len(ids) > len(shown):
            lines.append(f"  ... and {len(ids) - len(shown)} more (`agentlock status`)")
    if sealed:
        lines.append("Sealed files (system-immutable, read-only for everyone without sudo):")
        lines += [f"  - {p}" for p in sealed]
    lines.append(
        "Edits to locked code are rejected before they happen and undone if they land another "
        "way. If a task needs a locked symbol to change, stop and ask the human."
    )
    return "\n".join(lines)


def session_start(
    stdin: TextIO | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> int:
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    try:
        payload = json.loads(stdin.read() or "{}")
    except json.JSONDecodeError:
        payload = {}
    root = _root_for(payload if isinstance(payload, dict) else {})
    context = session_context(root)
    if context:
        stdout.write(context + "\n")
    return 0


# --- entry -------------------------------------------------------------------------------------


def run(
    stdin: TextIO | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> int:
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    try:
        payload = json.loads(stdin.read())
        event = payload.get("hook_event_name", "PreToolUse")
    except (json.JSONDecodeError, AttributeError) as e:
        return _block(stderr, f"agentlock: could not parse hook input, failing closed: {e}")

    try:
        if event == "PostToolUse":
            return handle_post(payload, stdout, stderr)
        return handle_pre(payload, stdout, stderr)
    except Exception as e:
        return _block(stderr, f"agentlock: internal error, failing closed: {e!r}")


# --- install -----------------------------------------------------------------------------------


def install_settings(root: Path) -> str:
    """Merge our PreToolUse/PostToolUse/SessionStart hooks into .claude/settings.json."""
    path = root / ".claude" / "settings.json"
    settings = json.loads(path.read_text() or "{}") if path.exists() else {}
    hooks = settings.setdefault("hooks", {})
    wanted = {
        "PreToolUse": ({"matcher": HOOK_MATCHER}, hook_command(CLAUDE_HOOK_ARGS)),
        "PostToolUse": ({"matcher": HOOK_MATCHER}, hook_command(CLAUDE_HOOK_ARGS)),
        "SessionStart": ({}, hook_command(SESSION_START_ARGS)),
    }
    changed = False
    for event, (matcher, command) in wanted.items():
        entries = hooks.setdefault(event, [])
        kept = []
        for entry in entries:
            ours = any(
                LEGACY_HOOK_COMMAND in h.get("command", "")
                or "-m agentlock.hook" in h.get("command", "")
                for h in entry.get("hooks", [])
            )
            if not ours:
                kept.append(entry)
        entry = {**matcher, "hooks": [{"type": "command", "command": command}]}
        if kept + [entry] != entries:
            changed = True
        hooks[event] = kept + [entry]
    deny = settings.setdefault("permissions", {}).setdefault("deny", [])
    if LOCKFILE_DENY_RULE not in deny:
        deny.append(LOCKFILE_DENY_RULE)
        changed = True
    if not changed:
        return f"Claude Code hooks already present ({path.relative_to(root)})"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n")
    rel = path.relative_to(root)
    return (
        f"installed Claude Code hooks (PreToolUse, PostToolUse, SessionStart) "
        f"and the {LOCKFILE_DENY_RULE} permission rule ({rel})"
    )

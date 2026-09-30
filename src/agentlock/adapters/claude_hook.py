import json
import re
import sys
from pathlib import Path
from typing import TextIO

from agentlock import gitutil, store
from agentlock.config import (
    BLOCKED_SHELL_PATTERNS,
    COMMIT_NO_VERIFY_PATTERN,
    HOOK_ARGS,
    PROTECTED_PATHS,
    SETTINGS_NAMES,
    SOURCE_SUFFIX,
)
from agentlock.runner import FileChange, safe_check

EDIT_TOOLS = {"Edit", "MultiEdit", "Write"}
ALLOW, BLOCK = 0, 2


class EditMismatch(Exception):
    pass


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


def _resolve(file_path: str, cwd: str | None) -> Path:
    path = Path(file_path).expanduser()
    if not path.is_absolute():
        path = Path(cwd or Path.cwd()) / path
    return path.resolve()


def _relative(path: Path, root: Path) -> str | None:
    try:
        return path.relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _block(stderr: TextIO, message: str) -> int:
    stderr.write(message.rstrip() + "\n")
    return BLOCK


def handle_edit(payload: dict, stderr: TextIO) -> int:
    tool_name = payload["tool_name"]
    tool_input = payload.get("tool_input") or {}
    file_path = tool_input.get("file_path")
    if not file_path:
        return ALLOW

    path = _resolve(file_path, payload.get("cwd"))
    current = path.read_text() if path.exists() else None
    try:
        after = post_edit_text(tool_name, tool_input, current)
    except EditMismatch:
        return ALLOW  # the tool itself will reject this edit; nothing would be written

    if is_claude_settings(path):
        problem = settings_problem(current, after)
        if problem:
            return _block(stderr, f"agentlock: this edit to {path.name} {problem}; not allowed.")
        return ALLOW

    if ".git" in path.parts:
        return _block(stderr, "agentlock: files inside .git are managed by the human.")

    root = gitutil.find_root(path.parent if path.parent.exists() else Path(payload.get("cwd", ".")))
    rel = _relative(path, root)
    if rel is None:
        return ALLOW
    if rel in PROTECTED_PATHS:
        return _block(
            stderr,
            f"agentlock: {rel} is managed by the human; agents may not edit it.",
        )
    if not rel.endswith(SOURCE_SUFFIX):
        return ALLOW

    try:
        lockfile = store.load_lockfile(root)
    except store.StoreError as e:
        return _block(stderr, f"agentlock: cannot read lock state, failing closed: {e}")

    verdict = safe_check(FileChange(rel, current, after), lockfile)
    if verdict.ok:
        return ALLOW
    return _block(stderr, verdict.agent_message())


def is_claude_settings(path: Path) -> bool:
    return path.parent.name == ".claude" and path.name in SETTINGS_NAMES


def settings_problem(current: str | None, after: str) -> str | None:
    """Why this Claude settings edit weakens enforcement, or None if it's fine."""
    try:
        settings = json.loads(after or "{}")
    except json.JSONDecodeError:
        return "would leave invalid JSON (hooks would stop loading)"
    if isinstance(settings, dict) and settings.get("disableAllHooks"):
        return "turns on disableAllHooks"
    hook = f"agentlock {HOOK_ARGS}"
    if current and hook in current and hook not in after:
        return "removes the agentlock hook"
    return None


def blocked_shell_reason(command: str) -> str | None:
    for pattern, reason in BLOCKED_SHELL_PATTERNS.items():
        if re.search(pattern, command):
            return reason

    without_quotes = re.sub(r"'[^']*'|\"[^\"]*\"", "''", command)
    if re.search(COMMIT_NO_VERIFY_PATTERN, without_quotes):
        return "skips the pre-commit hook (-n)"

    return None


def handle_bash(payload: dict, stdout: TextIO, stderr: TextIO) -> int:
    command = (payload.get("tool_input") or {}).get("command", "")

    reason = blocked_shell_reason(command)
    if reason:
        return _block(
            stderr,
            f"agentlock: blocked — this command {reason}. Lock state and enforcement hooks are "
            "human-only. Use `agentlock status` or `agentlock check` to inspect locks; if a lock "
            "must change, ask the human to do it.",
        )

    root = gitutil.find_root(Path(payload.get("cwd") or Path.cwd()))
    try:
        locked_files = {s.split("::", 1)[0] for s in store.load_lockfile(root).locks}
    except store.StoreError:
        locked_files = set()
    hits = [p for p in sorted(locked_files) if p in command or Path(p).name in command.split()]
    if not hits:
        return ALLOW
    warning = (
        f"agentlock: this shell command references {', '.join(hits)}, which contains locked "
        "code. Shell writes aren't checked here — do not modify locked symbols; the git "
        "pre-commit hook will reject such changes."
    )
    output = {
        "systemMessage": warning,
        "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": warning},
    }
    stdout.write(json.dumps(output) + "\n")
    return ALLOW


def run(
    stdin: TextIO | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> int:
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    try:
        payload = json.loads(stdin.read())
        tool_name = payload.get("tool_name")
    except (json.JSONDecodeError, AttributeError) as e:
        return _block(stderr, f"agentlock: could not parse hook input, failing closed: {e}")

    if tool_name in EDIT_TOOLS:
        try:
            return handle_edit(payload, stderr)
        except Exception as e:
            return _block(stderr, f"agentlock: internal error, failing closed: {e!r}")
    if tool_name == "Bash":
        try:
            return handle_bash(payload, stdout, stderr)
        except Exception as e:
            return _block(stderr, f"agentlock: internal error, failing closed: {e!r}")
    return ALLOW


def install_settings(root: Path) -> str:
    """Merge the PreToolUse hook into .claude/settings.json without clobbering other settings."""
    from agentlock.config import HOOK_ARGS, HOOK_MATCHER, agentlock_command

    path = root / ".claude" / "settings.json"
    settings = json.loads(path.read_text() or "{}") if path.exists() else {}
    pre_tool_use = settings.setdefault("hooks", {}).setdefault("PreToolUse", [])
    command = agentlock_command(HOOK_ARGS)
    ours = [
        h
        for entry in pre_tool_use
        for h in entry.get("hooks", [])
        if f"agentlock {HOOK_ARGS}" in h.get("command", "")
    ]
    if ours and all(h["command"] == command for h in ours):
        return f"Claude Code hook already present ({path.relative_to(root)})"
    for h in ours:
        h["command"] = command
    if not ours:
        pre_tool_use.append(
            {"matcher": HOOK_MATCHER, "hooks": [{"type": "command", "command": command}]}
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n")
    return f"added Claude Code PreToolUse hook ({path.relative_to(root)})"

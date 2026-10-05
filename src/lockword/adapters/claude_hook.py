"""Claude Code adapter: PreToolUse, PostToolUse and SessionStart, translated to `guard`.

Claude Code sends JSON on stdin. PreToolUse blocks with exit code 2 (reason on stderr);
PostToolUse reports undone changes as `{"decision": "block", "reason": ...}` on stdout.
Edit/Write/MultiEdit are simulated up front; everything else is caught by the outcome check.
"""

import json
import os  # noqa: F401  (tests patch os.geteuid through this module)
import sys
from pathlib import Path
from typing import TextIO

from lockword import guard, paths, seal  # noqa: F401  (seal: tests patch it through here)
from lockword.config import (
    CLAUDE_HOOK_ARGS,
    EDIT_TOOLS,
    HOOK_MATCHER,
    LEGACY_HOOK_COMMANDS,
    LOCKFILE_DENY_RULE,
    READ_ONLY_TOOLS,
    SESSION_START_ARGS,
    SETTINGS_NAMES,
    hook_command,
)
from lockword.guard import enforcer_paths, running_as_root  # noqa: F401  (used by cli, tests)

ALLOW, BLOCK = 0, 2


class EditMismatch(guard.CannotSimulate):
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


def to_call(payload: dict) -> guard.ToolCall:
    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input") or {}
    common = {"agent": "claude", "cwd": payload.get("cwd"), "call_id": payload.get("tool_use_id")}
    if tool_name in READ_ONLY_TOOLS:
        return guard.ToolCall(kind="read", **common)
    if tool_name in EDIT_TOOLS:
        return guard.ToolCall(
            kind="edit",
            file_path=tool_input.get("file_path"),
            simulate=lambda current: post_edit_text(tool_name, tool_input, current),
            **common,
        )
    if tool_name == "Bash":
        return guard.ToolCall(kind="shell", command=tool_input.get("command", ""), **common)
    return guard.ToolCall(kind="other", **common)


# --- Claude settings ------------------------------------------------------------------------


def has_lockword_hooks(settings: dict) -> bool:
    """True if these settings still run lockword on every tool call and at session start."""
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
    return command.strip().endswith(f"-m lockword.hook {args}")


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
    had_ours = has_lockword_hooks(before) or (
        current is not None and any(c in current for c in LEGACY_HOOK_COMMANDS)
    )
    if had_ours and not has_lockword_hooks(settings):
        return "removes or weakens the lockword hook"
    if LOCKFILE_DENY_RULE in deny_rules(before) and LOCKFILE_DENY_RULE not in deny_rules(settings):
        return f"removes the {LOCKFILE_DENY_RULE} permission rule"
    return None


CONFIG_GUARD = guard.ConfigGuard(
    matches=paths.is_claude_settings,
    repo_files=tuple(f".claude/{name}" for name in SETTINGS_NAMES),
    problem=settings_problem,
)


# --- entry -------------------------------------------------------------------------------------


def run(
    stdin: TextIO | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> int:
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    try:
        payload = json.loads(stdin.read())
        event = payload.get("hook_event_name", "PreToolUse")
        call = to_call(payload)
    except (json.JSONDecodeError, AttributeError) as e:
        return _block(stderr, f"lockword: could not parse hook input, failing closed: {e}")

    try:
        if event == "PostToolUse":
            reason = guard.post(call)
            if reason:
                output = {
                    "decision": "block",
                    "reason": reason,
                    "hookSpecificOutput": {
                        "hookEventName": "PostToolUse",
                        "additionalContext": reason,
                    },
                }
                stdout.write(json.dumps(output) + "\n")
            return ALLOW
        decision = guard.pre(call)
    except Exception as e:
        return _block(stderr, f"lockword: internal error, failing closed: {e!r}")

    if decision.block:
        return _block(stderr, decision.block)
    if decision.context:
        output = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "additionalContext": decision.context,
            }
        }
        stdout.write(json.dumps(output) + "\n")
    return ALLOW


def session_start(
    stdin: TextIO | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> int:
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    try:
        payload = json.loads(stdin.read() or "{}")
    except json.JSONDecodeError:
        payload = {}
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    context = guard.session_context(guard.root_for(cwd))
    if context:
        stdout.write(context + "\n")
    return 0


def _block(stderr: TextIO, message: str) -> int:
    stderr.write(message.rstrip() + "\n")
    return BLOCK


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
                any(c in h.get("command", "") for c in LEGACY_HOOK_COMMANDS)
                or "-m lockword.hook" in h.get("command", "")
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

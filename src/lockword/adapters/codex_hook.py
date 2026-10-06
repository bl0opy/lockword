"""OpenAI Codex adapter: PreToolUse, PostToolUse and SessionStart, translated to `guard`.

Codex's hook protocol matches Claude Code's: JSON on stdin with `hook_event_name`, `cwd`,
`tool_name`, `tool_input` and `tool_use_id`; exit code 2 blocks a PreToolUse call; PostToolUse
reports with `{"decision": "block", "reason": ...}`. Hooks live in `<repo>/.codex/hooks.json`
and only run after the human trusts them with `/hooks` in Codex, so an agent that rewrites a
hook definition disables nothing until the human re-approves it.

File edits arrive as one `apply_patch` call whose `tool_input.command` holds the patch:

    *** Begin Patch
    *** Update File: app.py
    @@ def apply(p):
    -    p = min(p, 50)
    +    p = min(p, 90)
    *** End Patch

Every file in the patch is simulated and checked up front. A hunk that doesn't match the file
exactly and uniquely isn't guessed at: the call runs and the post check undoes any change to
locked code, so approximating Codex's fuzzy matching can never cause a false block.
"""

import json
import re
import sys
from pathlib import Path
from typing import TextIO

from lockword import guard
from lockword.config import (
    CODEX_HOOK_ARGS,
    HOOK_MATCHER,
    LEGACY_HOOK_COMMANDS,
    hook_command,
    is_hook_command,
)

ALLOW, BLOCK = 0, 2
HOOKS_FILE = ".codex/hooks.json"
READ_ONLY_TOOLS = frozenset({"update_plan", "view_image", "web_search"})


# --- apply_patch ------------------------------------------------------------------------------


class PatchError(guard.CannotSimulate):
    pass


def parse_patch(text: str) -> list[dict]:
    """File operations in a patch: {"op": "add"|"delete"|"update", "path", "move_to", "body"}."""
    match = re.search(r"\*\*\* Begin Patch\n(.*?)\*\*\* End Patch", text, re.DOTALL)
    if not match:
        raise PatchError("no *** Begin Patch / *** End Patch block")
    ops: list[dict] = []
    for line in match.group(1).split("\n"):
        header = re.match(r"\*\*\* (Add|Delete|Update) File: (.+)$", line)
        if header:
            ops.append({"op": header.group(1).lower(), "path": header.group(2).strip(), "body": []})
            continue
        moved = re.match(r"\*\*\* Move to: (.+)$", line)
        if moved and ops and ops[-1]["op"] == "update":
            ops[-1]["move_to"] = moved.group(1).strip()
            continue
        if ops:
            ops[-1]["body"].append(line)
        elif line.strip():
            raise PatchError(f"text before the first file header: {line[:60]!r}")
    return ops


def _hunks(body: list[str]) -> list[tuple[str | None, list[str], list[str], bool]]:
    """(header, old lines, new lines, at end of file) for each `@@` hunk."""
    hunks = []
    current = None
    for line in body:
        if line.startswith("@@"):
            current = [line[2:].strip() or None, [], [], False]
            hunks.append(current)
        elif line == "*** End of File":
            if current is None:
                raise PatchError("*** End of File outside a hunk")
            current[3] = True
        elif line == "" and current is not None:
            continue  # trailing blank line in the patch text
        else:
            if current is None:  # a hunk with no @@ line
                current = [None, [], [], False]
                hunks.append(current)
            prefix, rest = line[:1], line[1:]
            if prefix == " ":
                current[1].append(rest)
                current[2].append(rest)
            elif prefix == "-":
                current[1].append(rest)
            elif prefix == "+":
                current[2].append(rest)
            else:
                raise PatchError(f"bad hunk line {line[:60]!r}")
    return [tuple(h) for h in hunks]


def _find_once(lines: list[str], block: list[str], start: int) -> int:
    hits = [
        i for i in range(start, len(lines) - len(block) + 1) if lines[i : i + len(block)] == block
    ]
    if len(hits) != 1:
        raise PatchError("a hunk doesn't match the file exactly once")
    return hits[0]


def apply_update(text: str, body: list[str]) -> str:
    """Apply an Update File body only where every hunk matches exactly and unambiguously."""
    ends_with_newline = text.endswith("\n")
    lines = text.split("\n")
    if ends_with_newline:
        lines.pop()
    cursor = 0
    for header, old, new, at_end in _hunks(body):
        if header is not None:
            cursor = _find_once(lines, [header], cursor) if header in lines[cursor:] else cursor
        if not old:
            if not at_end and lines:
                raise PatchError("a pure insertion without context")
            lines.extend(new)
            cursor = len(lines)
            continue
        at = _find_once(lines, old, cursor)
        if at_end and at + len(old) != len(lines):
            raise PatchError("an end-of-file hunk doesn't match the end of the file")
        lines[at : at + len(old)] = new
        cursor = at + len(new)
    return "\n".join(lines) + ("\n" if ends_with_newline or not lines else "")


def file_edits(patch: str) -> list[tuple[str, object]]:
    """(path, current text -> new text) for every file the patch writes or removes."""
    edits: list[tuple[str, object]] = []
    for op in parse_patch(patch):
        body = op["body"]
        if op["op"] == "add":
            content = "\n".join(line[1:] for line in body if line.startswith("+"))
            edits.append((op["path"], lambda _current, c=content: c + "\n"))
        elif op["op"] == "delete":
            edits.append((op["path"], lambda _current: ""))
        else:

            def updated(current, body=body):
                if current is None:
                    raise PatchError("updating a file that doesn't exist")
                return apply_update(current, body)

            if "move_to" in op:
                edits.append((op["path"], lambda _current: ""))  # the old path loses everything
                edits.append((op["move_to"], _moved_here))  # content comes from another file
            else:
                edits.append((op["path"], updated))
    return edits


def _moved_here(_current: str | None) -> str:
    raise PatchError("content moved from another file")  # not simulated: the post check covers it


# --- translation ------------------------------------------------------------------------------


def to_calls(payload: dict) -> list[guard.ToolCall]:
    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input") or {}
    common = {"agent": "codex", "cwd": payload.get("cwd"), "call_id": payload.get("tool_use_id")}
    if tool_name in READ_ONLY_TOOLS:
        return [guard.ToolCall(kind="read", **common)]
    if tool_name == "apply_patch" or (tool_name in ("Edit", "Write") and "command" in tool_input):
        patch = tool_input.get("command") or tool_input.get("patch") or ""
        if isinstance(patch, list):
            patch = "\n".join(patch)
        try:
            edits = file_edits(patch)
        except guard.CannotSimulate:
            return [guard.ToolCall(kind="other", **common)]  # unreadable patch: post checks it
        calls = [
            guard.ToolCall(kind="edit", file_path=path, simulate=simulate, strict=False, **common)
            for path, simulate in edits
        ]
        return calls or [guard.ToolCall(kind="other", **common)]
    if tool_name in ("Bash", "shell", "exec_command"):
        command = tool_input.get("command", "")
        if isinstance(command, list):
            command = " ".join(command)
        return [guard.ToolCall(kind="shell", command=command, **common)]
    return [guard.ToolCall(kind="other", **common)]


# --- Codex hook settings --------------------------------------------------------------------


def has_lockword_hooks(settings: dict) -> bool:
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    if not isinstance(hooks, dict):
        return False

    def covered(event: str) -> bool:
        for entry in hooks.get(event) or []:
            if not isinstance(entry, dict) or entry.get("matcher", "*") not in ("*", ""):
                continue
            for hook in entry.get("hooks") or []:
                command = hook.get("command", "") if isinstance(hook, dict) else ""
                if is_hook_command(command, CODEX_HOOK_ARGS):
                    return True
        return False

    return all(covered(event) for event in ("PreToolUse", "PostToolUse", "SessionStart"))


def settings_problem(current: str | None, after: str) -> str | None:
    """Why this edit to .codex/hooks.json weakens enforcement, or None if it's fine."""
    try:
        before = json.loads(current) if current else {}
    except json.JSONDecodeError:
        before = {}
    if not has_lockword_hooks(before):
        return None
    try:
        settings = json.loads(after or "{}")
    except json.JSONDecodeError:
        return "would leave invalid JSON (hooks would stop loading)"
    if not has_lockword_hooks(settings):
        return "removes or weakens the lockword hook"
    return None


def _is_codex_hooks(path: Path) -> bool:
    return path.name.lower() == "hooks.json" and path.parent.name.lower() == ".codex"


CONFIG_GUARD = guard.ConfigGuard(
    matches=_is_codex_hooks, repo_files=(HOOKS_FILE,), problem=settings_problem
)


# --- entry -------------------------------------------------------------------------------------


def run(
    stdin: TextIO | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> int:
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    try:
        payload = json.loads(stdin.read())
        event = payload.get("hook_event_name", "PreToolUse")
    except (json.JSONDecodeError, AttributeError) as e:
        return _block(stderr, f"lockword: could not parse hook input, failing closed: {e}")

    try:
        if event == "SessionStart":
            context = guard.session_context(guard.root_for(payload.get("cwd")))
            if context:
                output = {
                    "hookSpecificOutput": {
                        "hookEventName": "SessionStart",
                        "additionalContext": context,
                    }
                }
                stdout.write(json.dumps(output) + "\n")
            return ALLOW
        calls = to_calls(payload)
        if event == "PostToolUse":
            reason = guard.post(calls[0])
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
        contexts = []
        for call in calls:
            decision = guard.pre(call)
            if decision.block:
                return _block(stderr, decision.block)
            if decision.context:
                contexts.append(decision.context)
    except Exception as e:
        return _block(stderr, f"lockword: internal error, failing closed: {e!r}")

    if contexts:
        output = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "additionalContext": "\n".join(contexts),
            }
        }
        stdout.write(json.dumps(output) + "\n")
    return ALLOW


def _block(stderr: TextIO, message: str) -> int:
    stderr.write(message.rstrip() + "\n")
    return BLOCK


# --- install -----------------------------------------------------------------------------------


def install_settings(root: Path) -> str:
    """Merge our PreToolUse/PostToolUse/SessionStart hooks into .codex/hooks.json."""
    path = root / HOOKS_FILE
    settings = json.loads(path.read_text() or "{}") if path.exists() else {}
    hooks = settings.setdefault("hooks", {})
    command = hook_command(CODEX_HOOK_ARGS)
    changed = False
    for event in ("PreToolUse", "PostToolUse", "SessionStart"):
        entries = hooks.setdefault(event, [])
        kept = [
            entry
            for entry in entries
            if not any(
                is_hook_command(h.get("command", ""))
                or any(c in h.get("command", "") for c in LEGACY_HOOK_COMMANDS)
                for h in entry.get("hooks", [])
            )
        ]
        entry = {"matcher": HOOK_MATCHER, "hooks": [{"type": "command", "command": command}]}
        if kept + [entry] != entries:
            changed = True
        hooks[event] = kept + [entry]
    rel = path.relative_to(root)
    if not changed:
        return f"Codex hooks already present ({rel})"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n")
    return (
        f"installed Codex hooks (PreToolUse, PostToolUse, SessionStart) in {rel}; "
        "open Codex in this repo and approve them with /hooks"
    )

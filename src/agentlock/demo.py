import io
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from agentlock import ops, store
from agentlock.adapters import claude_hook
from agentlock.core.types import Lockfile

SAMPLE = """\
# @lock
def parse_config(text: str) -> dict:
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {k.strip(): v.strip() for k, v in pairs}


def greet(name: str) -> str:
    return f"hello {name}"
"""

EDITS = [
    (
        "agent edits the locked parse_config",
        "return {k.strip(): v.strip() for k, v in pairs}",
        "return {k.lower(): v for k, v in pairs}",
    ),
    (
        "agent edits the unlocked greet",
        'return f"hello {name}"',
        'return f"hi {name}!"',
    ),
]
SHELL_EDIT = "sed -i.bak 's/k.strip()/k.lower()/' app.py && rm -f app.py.bak"


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _hook(payload: dict) -> tuple[int, str, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    code = claude_hook.run(io.StringIO(json.dumps(payload)), stdout, stderr)
    return code, stdout.getvalue(), stderr.getvalue()


def _simulate(root: Path, old: str, new: str) -> tuple[int, str]:
    payload = {
        "hook_event_name": "PreToolUse",
        "cwd": str(root),
        "tool_use_id": "demo-edit",
        "tool_name": "Edit",
        "tool_input": {"file_path": str(root / "app.py"), "old_string": old, "new_string": new},
    }
    code, _, err = _hook(payload)
    return code, err


def _shell(root: Path, command: str) -> str:
    base = {"cwd": str(root), "tool_use_id": "demo-bash", "tool_name": "Bash"}
    pre = {**base, "hook_event_name": "PreToolUse", "tool_input": {"command": command}}
    code, out, err = _hook(pre)
    if code != claude_hook.ALLOW:
        return "BLOCKED before running: " + err.strip()
    subprocess.run(command, shell=True, cwd=root, check=False, capture_output=True)
    post = {**base, "hook_event_name": "PostToolUse", "tool_input": {"command": command}}
    _, out, _ = _hook(post)
    if not out.strip():
        return "allowed, nothing locked changed"
    return "ran, then UNDONE: " + json.loads(out)["reason"]


def run_demo(keep: bool = False) -> int:
    root = Path(tempfile.mkdtemp(prefix="agentlock-demo-"))
    cache = Path(tempfile.mkdtemp(prefix="agentlock-demo-cache-"))
    os.environ["AGENTLOCK_CACHE_DIR"] = str(cache)
    try:
        _git(root, "init", "-q")
        (root / "app.py").write_text(SAMPLE)
        try:
            locks = ops.scan_locked(root)
        except NotImplementedError:
            print("demo needs the agentlock core (src/agentlock/core) to be implemented first")
            return 1
        store.save_lockfile(root, Lockfile(store.empty_lockfile().scheme_version, locks))
        print(f"demo repo: {root}")
        print(f"locked: {', '.join(sorted(locks)) or '(nothing)'}\n")
        print(SAMPLE)
        for title, old, new in EDITS:
            code, message = _simulate(root, old, new)
            print(f"→ {title}: {'BLOCKED' if code == claude_hook.BLOCK else 'allowed'}")
            if message:
                print("  " + message.strip().replace("\n", "\n  "))
        print(f"→ agent runs `{SHELL_EDIT}`:")
        print("  " + _shell(root, SHELL_EDIT).replace("\n", "\n  "))
        final = "unchanged" if (root / "app.py").read_text() == SAMPLE else "CHANGED"
        print(f"\napp.py after all that: {final}")
        return 0
    finally:
        shutil.rmtree(cache, ignore_errors=True)
        if keep:
            print(f"\nkept {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)

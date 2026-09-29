import io
import json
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


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _simulate(root: Path, old: str, new: str) -> tuple[int, str]:
    payload = {
        "hook_event_name": "PreToolUse",
        "cwd": str(root),
        "tool_name": "Edit",
        "tool_input": {"file_path": str(root / "app.py"), "old_string": old, "new_string": new},
    }
    stderr = io.StringIO()
    code = claude_hook.run(io.StringIO(json.dumps(payload)), io.StringIO(), stderr)
    return code, stderr.getvalue()


def run_demo(keep: bool = False) -> int:
    root = Path(tempfile.mkdtemp(prefix="agentlock-demo-"))
    try:
        _git(root, "init", "-q")
        (root / "app.py").write_text(SAMPLE)
        try:
            locks = ops.scan_marked(root)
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
        return 0
    finally:
        if keep:
            print(f"\nkept {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)

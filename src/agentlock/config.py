import shlex
import sys

SCHEME_VERSION = 1
LOCKFILE_NAME = ".agentlock.json"
SCOPE_PATH = ".agentlock/scope"
PROTECTED_PATHS = (LOCKFILE_NAME, SCOPE_PATH)
MARKER = "# @lock"
REGION_START = "# @lock-start"  # followed by a name: "# @lock-start db-settings"
REGION_END = "# @lock-end"
SOURCE_SUFFIX = ".py"
HOOK_ARGS = "hook claude"
HOOK_MATCHER = "Edit|MultiEdit|Write|Bash"
PRECOMMIT_ARGS = "check --staged"
SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist"})


def agentlock_command(args: str) -> str:
    """Pin hooks to the interpreter agentlock is installed in, so they work regardless of PATH."""
    return f"{shlex.quote(sys.executable)} -m agentlock {args}"

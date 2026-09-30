import shlex
import sys

SCHEME_VERSION = 1
LOCKFILE_NAME = ".agentlock.json"
PROTECTED_PATHS = (LOCKFILE_NAME,)
SETTINGS_NAMES = ("settings.json", "settings.local.json")  # inside any .claude/ directory

# Shell commands an agent may not run: they touch lock state or switch enforcement off.
BLOCKED_SHELL_PATTERNS = {
    r"agentlock\.json": "reads or writes the lockfile",
    r"\bagentlock\s+(sync|init|seal|unseal)\b": "changes the lockfile or its seal",
    r"\bsudo\b": "runs as root",
    r"\.git/hooks": "touches git hooks",
    r"core\.hooksPath": "redirects git hooks",
    r"--no-verify": "skips the pre-commit hook",
    r"\.claude/settings": "edits Claude Code settings",
    r"disableAllHooks": "disables Claude Code hooks",
    r"\bchflags\b": "changes file protection flags",
}
# Checked with quoted text removed, so a commit message mentioning "-n" is fine.
COMMIT_NO_VERIFY_PATTERN = r"\bgit\b[^;&|]*\bcommit\b[^;&|]*\s-[a-zA-Z]*n"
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

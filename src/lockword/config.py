import re
import shlex
import sys

SCHEME_VERSION = 2
LOCKFILE_NAME = ".lockword.json"
PROTECTED_PATHS = (LOCKFILE_NAME,)
SETTINGS_NAMES = ("settings.json", "settings.local.json")  # inside any .claude/ directory
MARKER = "# @lock"  # optionally followed by a mode: "# @lock signature"
TESTS_DIRECTIVE = "# @lock tests"  # once, at the top level of a file: lock every test in it
SIGNATURE_SUFFIX = "#signature"  # lock id suffix for signature locks: "app.py::charge#signature"
REGION_START = "# @lock-start"  # followed by a name: "# @lock-start db-settings"
REGION_END = "# @lock-end"
SOURCE_SUFFIX = ".py"
SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist"})

# --- Claude Code hook -------------------------------------------------------------------------

CLAUDE_HOOK_ARGS = "claude"  # PreToolUse and PostToolUse; the hook reads hook_event_name
SESSION_START_ARGS = "session-start"
CODEX_HOOK_ARGS = "codex"  # every Codex event; the hook reads hook_event_name
HOOK_MATCHER = "*"  # every tool, MCP tools included: the outcome check must see all writes
# Hook commands from before the rename (and pre-v1 installs); `init` replaces them.
LEGACY_HOOK_COMMANDS = ("agentlock hook claude", "-m agentlock.hook", "lockword hook claude")
# Native Claude Code deny rule: evaluated before hooks, in every permission mode, and applied by
# Claude Code to `sed`/`tee`/redirect targets in Bash as well. A bare filename matches at any depth.
LOCKFILE_DENY_RULE = f"Edit({LOCKFILE_NAME})"

# Tools that never write to the filesystem: no snapshot, no outcome check.
READ_ONLY_TOOLS = frozenset(
    {
        "Read",
        "Grep",
        "Glob",
        "LS",
        "WebFetch",
        "WebSearch",
        "TodoWrite",
        "TodoRead",
        "AskUserQuestion",
        "ExitPlanMode",
        "EnterPlanMode",
        "ListMcpResourcesTool",
        "ReadMcpResourceTool",
        "BashOutput",
        "KillShell",
        "TaskList",
        "TaskGet",
        "TaskCreate",
        "TaskUpdate",
    }
)
EDIT_TOOLS = frozenset({"Edit", "MultiEdit", "Write"})

# Shell commands an agent may not run: they change lock state or switch enforcement off.
# Matched case-insensitively (git config keys are case-insensitive, APFS paths too).
BLOCKED_SHELL_PATTERNS = {
    r"\blockword\s+(sync|init|seal|unseal)\b": "changes the lockfile or its seal",
    r"\bsudo\b|\bdoas\b": "runs as root",
    r"\.git[\\/]hooks": "touches git hooks",
    r"hookspath": "redirects git hooks",
    r"\bGIT_CONFIG_(COUNT|KEY|VALUE|GLOBAL|SYSTEM|NOSYSTEM)": "overrides git config from the "
    "environment",
    r"--no-ver": "skips the git hooks",
    r"\bupdate-index\b|\bcommit-tree\b|\bupdate-ref\b|\bhash-object\b": "writes git internals "
    "directly",
    r"\bgit\b[^;&|]*\bconfig\b[^;&|]*\balias\.": "defines a git alias",
    r"disableAllHooks|allowManagedHooksOnly": "changes Claude Code hook settings",
    r"\bchflags\b|\bchattr\b": "changes file protection flags",
}
# Paths that may be read from a shell but not written: `cat` is fine, `sed -i` is not.
GUARDED_PATH_PATTERNS = {
    r"lockword\.json": "writes the lockfile",
    r"\.claude[\\/]settings": "edits Claude Code settings",
    r"\.codex[\\/](hooks\.json|config\.toml)": "edits Codex hook settings",
}
# Commands that only read: `cat .lockword.json` is fine, `sed -i ... .lockword.json` is not.
READ_ONLY_COMMANDS = frozenset(
    {"cat", "head", "tail", "less", "more", "grep", "rg", "jq", "diff", "wc", "file", "stat", "ls"}
)
READ_ONLY_GIT_SUBCOMMANDS = frozenset({"diff", "show", "log", "status", "blame", "cat-file"})

# --- git hooks --------------------------------------------------------------------------------

GIT_HOOKS = ("pre-commit", "pre-merge-commit", "pre-push", "post-checkout")

# --- snapshots (PreToolUse -> PostToolUse) ----------------------------------------------------

SNAPSHOT_MAX_AGE_SECONDS = 6 * 3600


def frozen() -> bool:
    """True inside the compiled app: Nuitka sets `__compiled__` in every compiled module."""
    return "__compiled__" in globals()


def program() -> str:
    """What hooks should run. In the compiled app, the app itself as it was invoked (a symlink on
    PATH stays a symlink, so hooks survive upgrades); `sys.executable` there names a Python that
    doesn't exist. Otherwise, the Python lockword is installed in."""
    if not frozen():
        return sys.executable
    import os
    import shutil

    invoked = sys.argv[0]
    if os.sep not in invoked:
        invoked = shutil.which(invoked) or invoked
    return os.path.abspath(invoked)


def lockword_command(args: str) -> str:
    """Pin hooks to the lockword being run now, so they work regardless of PATH."""
    if frozen():
        return f"{shlex.quote(program())} {args}"
    return f"{shlex.quote(program())} -m lockword {args}"


def hook_command(args: str) -> str:
    """Lightweight entry point (no CLI framework import) for hooks that run on every tool call."""
    if frozen():
        return f"{shlex.quote(program())} hook {args}"
    return f"{shlex.quote(program())} -m lockword.hook {args}"


def is_hook_command(command: str, args: str | None = None) -> bool:
    """Exactly our hook, from either install: `<python> -m lockword.hook <args>` or
    `<path>/lockword hook <args>`, and nothing else on the line, so `true; echo lockword hook
    claude` doesn't pass for it. Without `args`, any of our hook events counts.
    """
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    program = tokens[0].rsplit("/", 1)[-1] if tokens else ""
    if len(tokens) == 4 and tokens[1:3] == ["-m", "lockword.hook"]:
        if not re.fullmatch(r"python[0-9.]*", program):
            return False
        event = tokens[3]
    elif len(tokens) == 3 and tokens[1] == "hook" and program == "lockword":
        event = tokens[2]
    else:
        return False
    return event == args if args is not None else bool(re.fullmatch(r"[a-z-]+", event))

SCHEME_VERSION = 1
LOCKFILE_NAME = ".agentlock.json"
SCOPE_PATH = ".agentlock/scope"
PROTECTED_PATHS = (LOCKFILE_NAME, SCOPE_PATH)
MARKER = "# @lock"
SOURCE_SUFFIX = ".py"
HOOK_COMMAND = "agentlock hook claude"
HOOK_MATCHER = "Edit|MultiEdit|Write|Bash"
PRECOMMIT_COMMAND = "agentlock check --staged"
SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist"})

ACTION_SNIPPET = """\
# .github/workflows/agentlock.yml
name: agentlock
on: pull_request
jobs:
  agentlock:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: bl0opy/agentlock@v1
"""

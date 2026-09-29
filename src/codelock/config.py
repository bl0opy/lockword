SCHEME_VERSION = 1
LOCKFILE_NAME = ".codelock.json"
SCOPE_PATH = ".codelock/scope"
PROTECTED_PATHS = (LOCKFILE_NAME, SCOPE_PATH)
MARKER = "# @lock"
SOURCE_SUFFIX = ".py"
HOOK_COMMAND = "codelock hook claude"
HOOK_MATCHER = "Edit|MultiEdit|Write|Bash"
PRECOMMIT_COMMAND = "codelock check --staged"
SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist"})

ACTION_SNIPPET = """\
# .github/workflows/codelock.yml
name: codelock
on: pull_request
jobs:
  codelock:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: bl0opy/codelock@v1
"""

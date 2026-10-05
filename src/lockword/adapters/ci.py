"""GitHub Actions workflow: the required check that every change to the default branch passes.

Local hooks can be missing on a machine; a required status check sees every pull request,
whoever or whatever wrote it. The workflow runs on `pull_request_target`, so GitHub always uses
the copy on the base branch: a pull request can't edit the workflow to skip the check. It only
checks out and parses the PR's code (nothing from the PR is executed), installs lockword from
PyPI rather than from the PR, and reads lock state from the merge base (`check --base`).
"""

from pathlib import Path

from lockword import __version__

WORKFLOW_PATH = ".github/workflows/lockword.yml"

WORKFLOW = """\
# installed by lockword. Make "lockword / check" a required status check in your branch
# protection rules so pull requests that change locked code can't be merged.
name: lockword
on:
  pull_request_target:

permissions:
  contents: read

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{{{ github.event.pull_request.head.sha }}}}
          fetch-depth: 0
          persist-credentials: false
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - run: pip install "lockword=={version}"
      - name: Check locks against the base branch
        env:
          BASE_REF: ${{{{ github.event.pull_request.base.ref }}}}
        run: |
          git fetch --no-tags origin "$BASE_REF"
          lockword check --base "origin/$BASE_REF"
"""


def workflow_text() -> str:
    return WORKFLOW.format(version=__version__)


def install_workflow(root: Path) -> str:
    path = root / WORKFLOW_PATH
    text = workflow_text()
    if path.exists() and path.read_text() == text:
        return f"GitHub Actions check already present ({WORKFLOW_PATH})"
    if path.exists() and "installed by lockword" not in path.read_text():
        return f"{WORKFLOW_PATH} exists and wasn't written by lockword; not modified"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return (
        f"installed the GitHub Actions check ({WORKFLOW_PATH}); commit it, then make "
        '"lockword / check" a required status check for your default branch'
    )

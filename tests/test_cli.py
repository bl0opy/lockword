import json

import pytest
from typer.testing import CliRunner

from lockword import store
from lockword.cli import app
from lockword.config import LOCKFILE_NAME, SCHEME_VERSION
from lockword.core.types import Lockfile
from tests.conftest import commit_all, git

runner = CliRunner()

SOURCE = """\
# @lock
def parse_config(text):
    return dict(line.split("=") for line in text.splitlines())


class Client:
    # @lock
    def send(self):
        return 1

    def close(self):
        return 2


def greet(name):
    return f"hello {name}"


# @lock-start db
HOST = "prod"
# @lock-end
"""

LOCKED = {"app.py::parse_config", "app.py::Client.send", "app.py::@db"}
EDIT_LOCKED = ('split("=")', 'split(":")')


def cli(*args: str, input: str | None = None):
    return runner.invoke(app, list(args), input=input)


@pytest.fixture
def project(repo, fake_core):
    (repo / "app.py").write_text(SOURCE)
    fake_core.use_simple_policy()
    return repo


def locks(root) -> dict:
    return store.load_lockfile(root).locks


def edit(root, old: str, new: str) -> None:
    path = root / "app.py"
    path.write_text(path.read_text().replace(old, new))


def test_version_and_help():
    assert "lockword" in cli("--version").output
    output = cli("--help").output
    assert "sync" in output and "scope" not in output


def test_init_locks_markers_and_installs_hooks(project):
    result = cli("init")
    assert result.exit_code == 0, result.output
    assert set(locks(project)) == LOCKED
    for name in ("pre-commit", "pre-merge-commit", "pre-push", "post-checkout"):
        assert (project / ".git" / "hooks" / name).exists()
    settings = json.loads((project / ".claude" / "settings.json").read_text())
    command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert command.endswith("-m lockword.hook claude")
    assert settings["hooks"]["PostToolUse"][0]["matcher"] == "*"
    assert "SessionStart" in settings["hooks"]
    assert not (project / ".github").exists()
    assert "lockword init --ci" in result.output


def test_init_ci_writes_pull_request_check(project):
    result = cli("init", "--ci")
    assert result.exit_code == 0, result.output
    workflow = (project / ".github" / "workflows" / "lockword.yml").read_text()
    assert "pull_request_target" in workflow  # the base branch's copy runs, not the PR's
    assert "persist-credentials: false" in workflow
    assert 'lockword check --base "origin/$BASE_REF"' in workflow
    assert "${{ github.event.pull_request.head.sha }}" in workflow
    assert "already present" in cli("init", "--ci").output


def test_init_ci_leaves_foreign_workflow_alone(project):
    path = project / ".github" / "workflows" / "lockword.yml"
    path.parent.mkdir(parents=True)
    path.write_text("name: mine\n")
    assert "not modified" in cli("init", "--ci").output
    assert path.read_text() == "name: mine\n"


def test_init_no_claude(project):
    assert cli("init", "--no-claude").exit_code == 0
    assert not (project / ".claude").exists()


def test_init_without_core_still_installs_hooks(repo, no_core):
    (repo / "app.py").write_text(SOURCE)
    result = cli("init")
    assert result.exit_code == 0
    assert "not implemented" in result.output
    assert (repo / ".git" / "hooks" / "pre-commit").exists()


def test_sync_tracks_marker_changes(project):
    cli("init")
    edit(project, "def greet", "# @lock\ndef greet")
    edit(project, "# @lock\ndef parse_config", "def parse_config")
    result = cli("sync")
    assert result.exit_code == 0
    assert "1 added" in result.output and "1 removed" in result.output
    assert set(locks(project)) == LOCKED - {"app.py::parse_config"} | {"app.py::greet"}


def test_sync_after_human_edit_updates_hash(project):
    cli("init")
    before = locks(project)["app.py::parse_config"]
    edit(project, *EDIT_LOCKED)
    result = cli("sync")
    assert "1 updated" in result.output
    assert locks(project)["app.py::parse_config"] != before


def test_sync_without_core_errors(repo, no_core):
    (repo / "app.py").write_text(SOURCE)
    result = cli("sync")
    assert result.exit_code == 1 and "not implemented" in result.output


def test_sync_reports_broken_region(project):
    edit(project, "# @lock-end\n", "")
    result = cli("sync")
    assert result.exit_code == 1 and "unclosed region" in result.output


def test_check_working_tree(project):
    cli("init")
    commit_all(project)
    edit(project, "hello", "hi")
    assert cli("check").exit_code == 0

    edit(project, *EDIT_LOCKED)
    result = cli("check")
    assert result.exit_code == 1
    assert "app.py::parse_config [locked_modified]" in result.output


def test_check_region(project):
    cli("init")
    commit_all(project)
    edit(project, '"prod"', '"dev"')
    result = cli("check")
    assert result.exit_code == 1 and "app.py::@db [locked_modified]" in result.output


def test_check_explicit_files(project, fake_core):
    cli("init")
    commit_all(project)
    edit(project, *EDIT_LOCKED)
    assert cli("check", "app.py").exit_code == 1
    assert fake_core.calls[-1]["before"] == SOURCE


def test_check_staged(project):
    cli("init")
    commit_all(project)
    edit(project, *EDIT_LOCKED)
    assert cli("check", "--staged").exit_code == 0
    git(project, "add", "app.py")
    assert cli("check", "--staged").exit_code == 1


def test_check_staged_accepts_human_edit_with_sync(project):
    cli("init")
    commit_all(project)
    edit(project, *EDIT_LOCKED)
    cli("sync")
    git(project, "add", "-A")
    result = cli("check", "--staged")
    assert result.exit_code == 0 and "staged" in result.output


def test_check_base_ignores_lockfile_edit_on_branch(project):
    cli("init")
    commit_all(project)
    git(project, "checkout", "-q", "-b", "feature")
    edit(project, *EDIT_LOCKED)
    cli("sync")
    commit_all(project)
    result = cli("check", "--base", "main")
    assert result.exit_code == 1
    assert "!!!" in result.output and "locked_modified" in result.output


def test_check_rejects_mixed_modes(project):
    assert cli("check", "--staged", "--base", "main").exit_code == 1


def test_check_fails_closed_without_core(repo, no_core):
    (repo / "app.py").write_text(SOURCE)
    result = cli("check")
    assert result.exit_code == 1 and "parse_error" in result.output


def test_status(project):
    cli("init")
    edit(project, *EDIT_LOCKED)
    edit(project, "def greet", "# @lock\ndef greet")
    edit(project, "    # @lock\n    def send", "    def send")
    output = cli("status").output
    assert "modified  app.py::parse_config" in output
    assert "unsynced  app.py::greet" in output
    assert "missing   app.py::Client.send" in output
    assert "ok        app.py::@db" in output
    assert "lockword sync" in output


def test_status_no_locks(repo, fake_core):
    assert "no locks" in cli("status").output


def test_status_without_core(repo, no_core):
    store.save_lockfile(repo, Lockfile(SCHEME_VERSION, {"a.py::f": "x"}))
    (repo / "a.py").write_text("def f():\n    pass\n")
    result = cli("status")
    assert result.exit_code == 1 and "not implemented" in result.output


def test_sync_migrates_old_scheme(project):
    (project / LOCKFILE_NAME).write_text('{"scheme_version": 1, "locks": {"a.py::f": "x"}}\n')
    result = cli("sync")
    assert result.exit_code == 0, result.output
    assert "scheme" in result.output
    assert store.load_lockfile(project).scheme_version == SCHEME_VERSION
    assert set(locks(project)) == LOCKED


def test_status_symlinked_source_is_not_scanned(project):
    cli("init", "--no-claude")
    (project / "link.py").symlink_to("app.py")
    assert "link.py" not in cli("status").output


def test_hook_claude_command(project):
    cli("init")
    payload = {
        "tool_name": "Edit",
        "cwd": str(project),
        "tool_input": {
            "file_path": str(project / "app.py"),
            "old_string": EDIT_LOCKED[0],
            "new_string": EDIT_LOCKED[1],
        },
    }
    result = cli("hook", "claude", input=json.dumps(payload))
    assert result.exit_code == 2
    assert "parse_config" in result.output


def test_demo(fake_core):
    fake_core.use_simple_policy()
    result = cli("demo")
    assert result.exit_code == 0, result.output
    assert "parse_config: BLOCKED" in result.output
    assert "greet: allowed" in result.output


def test_demo_without_core(no_core):
    result = cli("demo")
    assert result.exit_code == 1 and "implemented" in result.output


def test_doctor(project):
    assert cli("doctor").exit_code == 1  # nothing installed yet
    cli("init")
    result = cli("doctor")
    assert result.exit_code == 0, result.output
    assert "all good" in result.output
    (project / ".git" / "hooks" / "pre-push").unlink()
    result = cli("doctor")
    assert result.exit_code == 1 and "pre-push" in result.output


def test_init_adds_lockfile_deny_rule(project):
    cli("init")
    settings = json.loads((project / ".claude" / "settings.json").read_text())
    assert "Edit(.lockword.json)" in settings["permissions"]["deny"]


def test_init_installs_codex_hooks_only_when_codex_is_around(project, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert cli("init").exit_code == 0
    assert not (project / ".codex").exists()

    (project / ".codex").mkdir()
    result = cli("init")
    assert result.exit_code == 0, result.output
    assert "/hooks" in result.output
    assert (project / ".codex" / "hooks.json").exists()


def test_init_codex_flag_forces_install(project, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert cli("init", "--codex").exit_code == 0
    assert (project / ".codex" / "hooks.json").exists()

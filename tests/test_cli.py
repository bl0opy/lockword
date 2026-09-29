import json

import pytest
from typer.testing import CliRunner

from agentlock import store
from agentlock.cli import app
from agentlock.config import LOCKFILE_NAME
from agentlock.core.types import Lockfile, Scope
from tests.conftest import commit_all, git

runner = CliRunner()

SOURCE = """\
# @lock
def parse_config(text):
    return dict(line.split("=") for line in text.splitlines())


class Client:
    def send(self):
        return 1

    def close(self):
        return 2


def greet(name):
    return f"hello {name}"
"""


def cli(*args: str, input: str | None = None):
    return runner.invoke(app, list(args), input=input)


@pytest.fixture
def project(repo, fake_core):
    (repo / "app.py").write_text(SOURCE)
    fake_core.use_simple_policy()
    return repo


def locks(root) -> dict:
    return store.load_lockfile(root).locks


def test_version_and_help():
    assert "agentlock" in cli("--version").output
    assert "scope" in cli("--help").output


def test_init_locks_markers_and_installs_hooks(project):
    (project / ".claude").mkdir()
    result = cli("init")
    assert result.exit_code == 0, result.output
    assert set(locks(project)) == {"app.py::parse_config"}
    assert (project / ".git" / "hooks" / "pre-commit").exists()
    settings = json.loads((project / ".claude" / "settings.json").read_text())
    assert settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "agentlock hook claude"
    assert "actions/checkout" in result.output


def test_init_skips_claude_without_flag(project):
    assert cli("init").exit_code == 0
    assert not (project / ".claude").exists()
    assert cli("init", "--claude").exit_code == 0
    assert (project / ".claude" / "settings.json").exists()


def test_init_preserves_existing_locks(project):
    cli("lock", "app.py::greet")
    cli("init")
    assert set(locks(project)) == {"app.py::parse_config", "app.py::greet"}


def test_init_without_core_still_writes_lockfile(repo):
    (repo / "app.py").write_text(SOURCE)
    result = cli("init")
    assert result.exit_code == 0
    assert (repo / LOCKFILE_NAME).exists()
    assert "not implemented" in result.output


def test_lock_and_unlock(project):
    result = cli("lock", "app.py::Client.send")
    assert result.exit_code == 0, result.output
    assert "app.py::Client.send" in locks(project)
    assert cli("unlock", "app.py::Client.send").exit_code == 0
    assert locks(project) == {}


def test_lock_from_subdirectory_uses_repo_relative_ids(project, monkeypatch):
    pkg = project / "pkg"
    pkg.mkdir()
    (pkg / "mod.py").write_text("def f():\n    pass\n")
    monkeypatch.chdir(pkg)
    assert cli("lock", "mod.py::f").exit_code == 0
    assert "pkg/mod.py::f" in locks(project)


@pytest.mark.parametrize("arg", ["app.py::missing", "nope.py::f", "no-separator"])
def test_lock_errors(project, arg):
    result = cli("lock", arg)
    assert result.exit_code == 1
    assert locks(project) == {}


def test_lock_without_core_errors(repo):
    (repo / "app.py").write_text(SOURCE)
    result = cli("lock", "app.py::greet")
    assert result.exit_code == 1 and "not implemented" in result.output


def test_unlock_not_locked(project):
    assert cli("unlock", "app.py::greet").exit_code == 1


def test_relock_updates_hash(project):
    cli("lock", "app.py::greet")
    before = locks(project)["app.py::greet"]
    (project / "app.py").write_text(SOURCE.replace("hello", "hi"))
    result = cli("relock")
    assert result.exit_code == 0 and "1 hash(es) updated" in result.output
    assert locks(project)["app.py::greet"] != before


def test_relock_fails_for_missing_symbol(project):
    cli("lock", "app.py::greet")
    (project / "app.py").write_text("x = 1\n")
    result = cli("relock")
    assert result.exit_code == 1 and "app.py::greet" in result.output


def test_scope_set_show_clear(project):
    result = cli("scope", "parse_config", "Client.send", "app.py::greet")
    assert result.exit_code == 0, result.output
    expected = {"app.py::parse_config", "app.py::Client.send", "app.py::greet"}
    assert store.load_scope(project).allowed == expected
    assert "app.py::Client.send" in cli("scope", "--show").output
    assert cli("scope", "--clear").exit_code == 0
    assert store.load_scope(project) == Scope(frozenset())
    assert "no active scope" in cli("scope").output


def test_scope_method_short_name(project):
    assert cli("scope", "send").exit_code == 0
    assert store.load_scope(project).allowed == {"app.py::Client.send"}


def test_scope_unknown_and_ambiguous(project):
    (project / "other.py").write_text("def greet():\n    pass\n")
    assert "no symbol" in cli("scope", "nothing").output
    result = cli("scope", "greet")
    assert result.exit_code == 1 and "ambiguous" in result.output


def test_check_working_tree(project):
    cli("init")
    commit_all(project)
    (project / "app.py").write_text(SOURCE.replace("hello", "hi"))
    assert cli("check").exit_code == 0

    (project / "app.py").write_text(SOURCE.replace('split("=")', 'split(":")'))
    result = cli("check")
    assert result.exit_code == 1
    assert "app.py::parse_config [locked_modified]" in result.output


def test_check_explicit_files(project, fake_core):
    cli("init")
    commit_all(project)
    (project / "app.py").write_text(SOURCE.replace('split("=")', 'split(":")'))
    assert cli("check", "app.py").exit_code == 1
    assert fake_core.calls[-1]["before"] == SOURCE


def test_check_staged(project):
    cli("init")
    commit_all(project)
    (project / "app.py").write_text(SOURCE.replace('split("=")', 'split(":")'))
    assert cli("check", "--staged").exit_code == 0
    git(project, "add", "app.py")
    assert cli("check", "--staged").exit_code == 1


def test_check_base_ignores_lockfile_edit_in_pr(project):
    cli("init")
    commit_all(project)
    git(project, "checkout", "-q", "-b", "pr")
    cli("unlock", "app.py::parse_config")
    (project / "app.py").write_text(SOURCE.replace('split("=")', 'split(":")'))
    commit_all(project)
    result = cli("check", "--base", "main")
    assert result.exit_code == 1
    assert "!!!" in result.output and "locked_modified" in result.output


def test_check_rejects_mixed_modes(project):
    assert cli("check", "--staged", "--base", "main").exit_code == 1


def test_check_fails_closed_without_core(repo):
    (repo / "app.py").write_text(SOURCE)
    result = cli("check")
    assert result.exit_code == 1 and "parse_error" in result.output


def test_status(project):
    cli("init")
    cli("lock", "app.py::greet")
    cli("lock", "app.py::Client.close")
    cli("scope", "app.py::greet")
    (project / "app.py").write_text(SOURCE.replace("hello", "hi").replace("return 2", "pass"))
    output = cli("status").output
    assert "ok        app.py::parse_config" in output
    assert "modified  app.py::greet" in output
    assert "scope:\n  app.py::greet" in output


def test_status_without_core(repo):
    (repo / "a.py").write_text("def f():\n    pass\n")
    store.save_lockfile(repo, Lockfile(1, {"a.py::f": "x"}))
    result = cli("status")
    assert result.exit_code == 0 and "?" in result.output and "scope: none" in result.output


def test_hook_claude_command(project):
    cli("init")
    payload = {
        "tool_name": "Edit",
        "cwd": str(project),
        "tool_input": {
            "file_path": str(project / "app.py"),
            "old_string": 'split("=")',
            "new_string": 'split(":")',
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


def test_demo_without_core():
    result = cli("demo")
    assert result.exit_code == 1 and "implemented" in result.output

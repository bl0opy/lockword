"""PreToolUse snapshot -> PostToolUse verify/restore, settings validation, path handling."""

import io
import json

import pytest

from lockword import paths, snapshot, store
from lockword.adapters import claude_hook
from lockword.config import LOCKFILE_NAME
from lockword.core.types import Lockfile
from tests.fakes import fake_extract_symbols, fake_symbol_hash

SOURCE = "# @lock\ndef locked():\n    return 1\n\n\ndef free():\n    return 2\n"


def run_hook(payload) -> tuple[int, str, str]:
    stdin = io.StringIO(json.dumps(payload))
    stdout, stderr = io.StringIO(), io.StringIO()
    code = claude_hook.run(stdin, stdout, stderr)
    return code, stdout.getvalue(), stderr.getvalue()


def lock(root, path, name):
    source = (root / path).read_text()
    symbol = fake_extract_symbols(source, path)[f"{path}::{name}"]
    current = store.load_lockfile(root)
    locks = {**current.locks, symbol.id: fake_symbol_hash(source, symbol)}
    store.save_lockfile(root, Lockfile(current.scheme_version, locks))


@pytest.fixture
def app_repo(repo, fake_core):
    (repo / "app.py").write_text(SOURCE)
    lock(repo, "app.py", "locked")
    fake_core.use_simple_policy()
    return repo


def pre(root, tool="Bash", tool_input=None, tool_use_id="t1"):
    return {
        "hook_event_name": "PreToolUse",
        "cwd": str(root),
        "tool_use_id": tool_use_id,
        "tool_name": tool,
        "tool_input": tool_input or {"command": "true"},
    }


def post(root, tool="Bash", tool_use_id="t1"):
    return {**pre(root, tool, None, tool_use_id), "hook_event_name": "PostToolUse"}


def decision(out: str) -> dict:
    return json.loads(out) if out.strip() else {}


# --- snapshots ------------------------------------------------------------------------------


def test_pre_snapshots_locked_files_and_lockfile(app_repo):
    (app_repo / "other.py").write_text("x = 1\n")
    assert run_hook(pre(app_repo))[0] == 0
    snap = snapshot.load(app_repo, "t1")
    assert snap.files == {"app.py": SOURCE}
    assert snap.lockfile == (app_repo / LOCKFILE_NAME).read_text()


def test_read_only_tools_take_no_snapshot(app_repo):
    assert run_hook(pre(app_repo, "Read", {"file_path": "app.py"}))[0] == 0
    assert snapshot.load(app_repo, "t1") is None
    assert run_hook(post(app_repo, "Read")) == (0, "", "")


def test_snapshot_is_dropped_after_post(app_repo):
    run_hook(pre(app_repo))
    assert run_hook(post(app_repo)) == (0, "", "")
    assert snapshot.load(app_repo, "t1") is None


# --- outcome check --------------------------------------------------------------------------


def test_shell_edit_to_locked_symbol_is_undone(app_repo):
    run_hook(pre(app_repo, tool_input={"command": "sed -i s/1/9/ app.py"}))
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    code, out, _ = run_hook(post(app_repo))
    assert code == 0
    result = decision(out)
    assert result["decision"] == "block"
    assert "app.py::locked [locked_modified]" in result["reason"]
    assert "undid" in result["reason"]
    assert (app_repo / "app.py").read_text() == SOURCE


def test_restore_keeps_unlocked_edits_in_same_file(app_repo):
    run_hook(pre(app_repo))
    after = SOURCE.replace("return 1", "return 9").replace("return 2", "return 22")
    (app_repo / "app.py").write_text(after)
    _, out, _ = run_hook(post(app_repo))
    assert "kept your other edits" in decision(out)["reason"]
    assert (app_repo / "app.py").read_text() == SOURCE.replace("return 2", "return 22")


def test_removed_symbol_restores_whole_file(app_repo):
    run_hook(pre(app_repo))
    (app_repo / "app.py").write_text("def free():\n    return 2\n")
    _, out, _ = run_hook(post(app_repo))
    assert "locked_removed" in decision(out)["reason"]
    assert "whole file" in decision(out)["reason"]
    assert (app_repo / "app.py").read_text() == SOURCE


def test_deleted_file_is_restored(app_repo):
    run_hook(pre(app_repo))
    (app_repo / "app.py").unlink()
    _, out, _ = run_hook(post(app_repo))
    assert decision(out)["decision"] == "block"
    assert (app_repo / "app.py").read_text() == SOURCE


def test_symlink_replacing_locked_file_is_undone(app_repo):
    run_hook(pre(app_repo))
    (app_repo / "evil.py").write_text(SOURCE.replace("return 1", "return 9"))
    (app_repo / "app.py").unlink()
    (app_repo / "app.py").symlink_to("evil.py")
    _, out, _ = run_hook(post(app_repo))
    assert decision(out)["decision"] == "block"
    assert not (app_repo / "app.py").is_symlink()
    assert (app_repo / "app.py").read_text() == SOURCE


def test_hardlink_edit_is_undone(app_repo):
    """ISSUES #4: an alias with a non-.py name still changes the locked file on disk."""
    run_hook(pre(app_repo))
    (app_repo / "notes.txt").hardlink_to(app_repo / "app.py")
    (app_repo / "notes.txt").write_text(SOURCE.replace("return 1", "return 9"))
    _, out, _ = run_hook(post(app_repo))
    assert decision(out)["decision"] == "block"
    assert (app_repo / "app.py").read_text() == SOURCE


def test_unlocked_edit_passes_silently(app_repo):
    run_hook(pre(app_repo))
    (app_repo / "app.py").write_text(SOURCE.replace("return 2", "return 22"))
    assert run_hook(post(app_repo)) == (0, "", "")
    assert "return 22" in (app_repo / "app.py").read_text()


def test_lockfile_change_is_undone(app_repo):
    original = (app_repo / LOCKFILE_NAME).read_text()
    run_hook(pre(app_repo))
    (app_repo / LOCKFILE_NAME).write_text("{}")
    _, out, _ = run_hook(post(app_repo))
    assert LOCKFILE_NAME in decision(out)["reason"]
    assert (app_repo / LOCKFILE_NAME).read_text() == original


def test_lockfile_deletion_is_undone(app_repo):
    original = (app_repo / LOCKFILE_NAME).read_text()
    run_hook(pre(app_repo))
    (app_repo / LOCKFILE_NAME).unlink()
    run_hook(post(app_repo))
    assert (app_repo / LOCKFILE_NAME).read_text() == original


def test_parallel_tool_calls_restore_only_their_own_spans(app_repo):
    """Two calls in flight: the second's legitimate edit must survive the first's restore."""
    run_hook(pre(app_repo, tool_use_id="a"))
    run_hook(pre(app_repo, tool_use_id="b"))
    (app_repo / "app.py").write_text(SOURCE.replace("return 2", "return 22"))  # call b, fine
    (app_repo / "app.py").write_text(
        SOURCE.replace("return 2", "return 22").replace("return 1", "return 9")
    )  # call a, bad
    _, out, _ = run_hook(post(app_repo, tool_use_id="a"))
    assert decision(out)["decision"] == "block"
    assert (app_repo / "app.py").read_text() == SOURCE.replace("return 2", "return 22")
    assert run_hook(post(app_repo, tool_use_id="b")) == (0, "", "")


def test_post_without_snapshot_still_detects(app_repo):
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    _, out, _ = run_hook(post(app_repo, tool_use_id="never-snapshotted"))
    result = decision(out)
    assert result["decision"] == "block" and "no longer matches" in result["reason"]


def test_mcp_tool_is_covered(app_repo):
    run_hook(pre(app_repo, tool="mcp__fs__write_file", tool_input={"path": "app.py"}))
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    _, out, _ = run_hook(post(app_repo, tool="mcp__fs__write_file"))
    assert decision(out)["decision"] == "block"
    assert (app_repo / "app.py").read_text() == SOURCE


def test_root_guard(app_repo, monkeypatch):
    monkeypatch.delenv("LOCKWORD_ALLOW_ROOT")
    monkeypatch.setattr(claude_hook.os, "geteuid", lambda: 0)
    code, _, err = run_hook(pre(app_repo))
    assert code == 2 and "root" in err
    assert run_hook(pre(app_repo, "Read", {"file_path": "x"}))[0] == 0
    monkeypatch.setattr(claude_hook.os, "geteuid", lambda: 501)
    assert run_hook(pre(app_repo))[0] == 0


# --- settings validation (ISSUES #3) ----------------------------------------------------


def write_settings(root, content, name="settings.json"):
    payload = {"tool_name": "Write", "cwd": str(root)}
    payload["tool_input"] = {"file_path": str(root / ".claude" / name), "content": content}
    return run_hook(payload)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s["hooks"]["PreToolUse"][0].update(matcher="NoSuchTool"),
        lambda s: s["hooks"].update(PreToolUse=[]),
        lambda s: s["hooks"].update(PostToolUse=[]),
        lambda s: s["hooks"].update(SessionStart=[]),
        lambda s: s["hooks"]["PreToolUse"][0]["hooks"][0].update(
            command="true # lockword hook claude"
        ),
        lambda s: s["hooks"]["PreToolUse"][0]["hooks"][0].update(type="prompt"),
        lambda s: s.update(hooks={"PostToolUse": s["hooks"]["PreToolUse"]}),
        lambda s: s.update(disableAllHooks=True),
    ],
)
def test_weakening_settings_is_blocked(app_repo, mutate):
    claude_hook.install_settings(app_repo)
    settings = json.loads((app_repo / ".claude" / "settings.json").read_text())
    mutate(settings)
    code, _, err = write_settings(app_repo, json.dumps(settings))
    assert code == 2, err


def test_settings_edit_that_keeps_hooks_is_allowed(app_repo):
    claude_hook.install_settings(app_repo)
    settings = json.loads((app_repo / ".claude" / "settings.json").read_text())
    settings["model"] = "opus"
    settings["hooks"]["PreToolUse"].insert(
        0, {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    )
    assert write_settings(app_repo, json.dumps(settings))[0] == 0


def test_settings_case_variants_are_protected(app_repo):
    claude_hook.install_settings(app_repo)
    payload = {"tool_name": "Write", "cwd": str(app_repo)}
    payload["tool_input"] = {
        "file_path": str(app_repo / ".Claude" / "Settings.json"),
        "content": "{}",
    }
    if not (app_repo / ".Claude" / "Settings.json").exists():
        pytest.skip("case-sensitive filesystem")
    assert run_hook(payload)[0] == 2


# --- paths (ISSUES #1, #5) ----------------------------------------------------------------


def test_true_case_restores_on_disk_spelling(tmp_path):
    (tmp_path / "Dir").mkdir()
    (tmp_path / "Dir" / "File.py").write_text("")
    if not (tmp_path / "dir" / "file.py").exists():
        pytest.skip("case-sensitive filesystem")
    assert paths.true_case(tmp_path / "dir" / "file.py") == tmp_path / "Dir" / "File.py"
    assert paths.true_case(tmp_path / "dir" / "new.py") == tmp_path / "Dir" / "new.py"


def test_lockfile_and_git_checks_ignore_case(app_repo):
    assert paths.is_lockfile(".LOCKWORD.JSON")
    assert paths.inside_git_dir(app_repo / ".GIT" / "hooks" / "pre-commit")
    assert paths.is_claude_settings(app_repo / ".Claude" / "Settings.local.json")


def test_hook_blocks_edits_to_lockword_itself(app_repo):
    payload = {"tool_name": "Write", "cwd": str(app_repo)}
    payload["tool_input"] = {
        "file_path": str(claude_hook.enforcer_paths()[0] / "core" / "policy.py"),
        "content": "",
    }
    code, _, err = run_hook(payload)
    assert code == 2 and "lockword itself" in err


def test_hook_blocks_edits_to_sealed_file(app_repo, monkeypatch):
    monkeypatch.setattr(claude_hook.seal, "is_sealed", lambda p: p.name == "app.py")
    payload = {"tool_name": "Write", "cwd": str(app_repo)}
    payload["tool_input"] = {"file_path": str(app_repo / "app.py"), "content": "x = 1\n"}
    code, _, err = run_hook(payload)
    assert code == 2 and "sealed" in err


# --- session start --------------------------------------------------------------------------


def test_session_start_lists_locks(app_repo, monkeypatch):
    monkeypatch.setattr(claude_hook.seal, "sealed_files", lambda root, c: [LOCKFILE_NAME])
    out = io.StringIO()
    code = claude_hook.session_start(io.StringIO(json.dumps({"cwd": str(app_repo)})), out)
    assert code == 0
    text = out.getvalue()
    assert "app.py::locked" in text and "Sealed files" in text and LOCKFILE_NAME in text
    assert "ask the human" in text


def test_session_start_silent_without_locks(repo, monkeypatch):
    monkeypatch.setattr(claude_hook.seal, "sealed_files", lambda root, c: [])
    out = io.StringIO()
    claude_hook.session_start(io.StringIO(json.dumps({"cwd": str(repo)})), out)
    assert out.getvalue() == ""


# --- git-provided content is not an agent edit --------------------------------------------


def test_branch_switch_inside_a_tool_call_is_not_undone(app_repo):
    """A checkout changes locked files legitimately; pre-push checks the commits instead."""
    from tests.conftest import commit_all, git

    commit_all(app_repo)
    git(app_repo, "checkout", "-q", "-b", "feature")
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    lock(app_repo, "app.py", "locked")  # human synced on that branch
    commit_all(app_repo)
    git(app_repo, "checkout", "-q", "main")

    run_hook(pre(app_repo, tool_input={"command": "git checkout feature"}))
    git(app_repo, "checkout", "-q", "feature")
    assert run_hook(post(app_repo)) == (0, "", "")
    assert "return 9" in (app_repo / "app.py").read_text()
    assert git(app_repo, "status", "--short") == ""


def test_git_add_does_not_launder_an_edit(app_repo):
    from tests.conftest import commit_all, git

    commit_all(app_repo)
    run_hook(pre(app_repo))
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    git(app_repo, "add", "app.py")
    _, out, _ = run_hook(post(app_repo))
    assert decision(out)["decision"] == "block"
    assert (app_repo / "app.py").read_text() == SOURCE


# --- enforcement files are restored too -------------------------------------------------


def test_weakened_settings_written_by_shell_are_restored(app_repo):
    claude_hook.install_settings(app_repo)
    settings = app_repo / ".claude" / "settings.json"
    good = settings.read_text()
    run_hook(pre(app_repo, tool_input={"command": "cd .claude && echo '{}' > settings.json"}))
    settings.write_text("{}")
    _, out, _ = run_hook(post(app_repo))
    assert "weakens lockword" in decision(out)["reason"]
    assert settings.read_text() == good

    run_hook(pre(app_repo))
    harmless = json.loads(good)
    harmless["model"] = "opus"
    settings.write_text(json.dumps(harmless))
    assert run_hook(post(app_repo)) == (0, "", "")
    assert json.loads(settings.read_text())["model"] == "opus"


def test_removed_git_hook_and_hookspath_are_restored(app_repo):
    from lockword.adapters import githooks
    from tests.conftest import git

    githooks.install(app_repo)
    hook = app_repo / ".git" / "hooks" / "pre-commit"
    script = hook.read_text()
    run_hook(pre(app_repo))
    hook.write_text("#!/bin/sh\nexit 0\n")
    git(app_repo, "config", "core.hooksPath", "/dev/null")
    _, out, _ = run_hook(post(app_repo))
    reason = decision(out)["reason"]
    assert "pre-commit" in reason and "hooksPath" in reason
    assert hook.read_text() == script
    assert git(app_repo, "config", "--get", "core.hooksPath", check=False) == ""


def test_removing_lockfile_deny_rule_is_blocked(app_repo):
    claude_hook.install_settings(app_repo)
    settings = json.loads((app_repo / ".claude" / "settings.json").read_text())
    settings["permissions"]["deny"] = []
    assert write_settings(app_repo, json.dumps(settings))[0] == 2


# --- locked code changed by a human, not synced yet -----------------------


HUMAN = SOURCE.replace("return 1", "return 7")  # locked() edited by hand, lockfile not synced


def test_agent_edit_elsewhere_is_allowed_with_a_sync_note(app_repo):
    (app_repo / "app.py").write_text(HUMAN)
    payload = pre(
        app_repo,
        "Edit",
        {
            "file_path": str(app_repo / "app.py"),
            "old_string": "return 2",
            "new_string": "return 20",
        },
    )
    code, out, err = run_hook(payload)
    assert (code, err) == (0, "")
    note = decision(out)["hookSpecificOutput"]["additionalContext"]
    assert "lockword sync" in note and "locked" in note


def test_agent_edit_to_the_human_edited_lock_is_still_blocked(app_repo):
    (app_repo / "app.py").write_text(HUMAN)
    payload = pre(
        app_repo,
        "Edit",
        {
            "file_path": str(app_repo / "app.py"),
            "old_string": "return 7",
            "new_string": "return 99",
        },
    )
    code, _, err = run_hook(payload)
    assert code == 2 and "app.py::locked" in err


def test_post_does_not_undo_the_humans_unsynced_change(app_repo):
    (app_repo / "app.py").write_text(HUMAN)
    assert run_hook(pre(app_repo))[0] == 0
    (app_repo / "app.py").write_text(HUMAN.replace("return 2", "return 20"))  # agent, via shell
    assert run_hook(post(app_repo)) == (0, "", "")
    assert (app_repo / "app.py").read_text() == HUMAN.replace("return 2", "return 20")

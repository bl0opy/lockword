import io
import json

import pytest

from lockword import store
from lockword.adapters import branch, claude_hook, githooks, precommit
from lockword.config import LOCKFILE_NAME
from lockword.core.types import Lockfile, Verdict
from lockword.runner import FileChange, check_all, safe_check
from tests.conftest import commit_all, git
from tests.fakes import fake_extract_symbols, fake_symbol_hash

SOURCE = "# @lock\ndef locked():\n    return 1\n\n\ndef free():\n    return 2\n"


def run_hook(payload) -> tuple[int, str, str]:
    stdin = io.StringIO(payload if isinstance(payload, str) else json.dumps(payload))
    stdout, stderr = io.StringIO(), io.StringIO()
    code = claude_hook.run(stdin, stdout, stderr)
    return code, stdout.getvalue(), stderr.getvalue()


def lock(root, path, name):
    source = (root / path).read_text()
    symbol = fake_extract_symbols(source, path)[f"{path}::{name}"]
    current = store.load_lockfile(root)
    locks = {**current.locks, symbol.id: fake_symbol_hash(source, symbol)}
    store.save_lockfile(root, Lockfile(current.scheme_version, locks))


def edit_payload(root, old, new, tool="Edit", path="app.py", **extra):
    return {
        "hook_event_name": "PreToolUse",
        "cwd": str(root),
        "tool_name": tool,
        "tool_input": {
            "file_path": str(root / path),
            "old_string": old,
            "new_string": new,
            **extra,
        },
    }


@pytest.fixture
def app_repo(repo, fake_core):
    (repo / "app.py").write_text(SOURCE)
    lock(repo, "app.py", "locked")
    fake_core.use_simple_policy()
    return repo


# --- runner ---------------------------------------------------------------


def test_safe_check_fails_closed_on_exception(fake_core):
    fake_core.raise_(RuntimeError("kaboom"))
    verdict = safe_check(FileChange("a.py", None, ""), Lockfile(1, {}))
    assert not verdict.ok
    assert verdict.violations[0].reason == "parse_error"
    assert "kaboom" in verdict.violations[0].message


def test_safe_check_fails_closed_on_stub(no_core):
    verdict = safe_check(FileChange("a.py", None, ""), Lockfile(1, {}))
    assert not verdict.ok and "not implemented" in verdict.violations[0].message


def test_safe_check_rejects_reasonless_failure(fake_core):
    fake_core.verdict = Verdict(ok=False)
    assert safe_check(FileChange("a.py", None, ""), Lockfile(1, {})).violations


def test_check_all_collects_violations(fake_core):
    fake_core.reject("a.py::f")
    changes = [FileChange("a.py", None, ""), FileChange("b.py", None, "")]
    verdict = check_all(changes, Lockfile(1, {}))
    assert not verdict.ok and len(verdict.violations) == 2
    assert [c["path"] for c in fake_core.calls] == ["a.py", "b.py"]


def test_agent_message_lists_violations(fake_core):
    fake_core.reject("a.py::f", "locked_removed", "gone")
    message = safe_check(FileChange("a.py", None, ""), Lockfile(1, {}))
    text = message.agent_message()
    assert "a.py::f [locked_removed]: gone" in text
    assert "ask the human" in text


# --- claude hook: edit reconstruction -------------------------------------


def test_post_edit_text_variants():
    assert claude_hook.post_edit_text("Write", {"content": "x"}, "old") == "x"
    assert claude_hook.post_edit_text("Write", {"file_text": "y"}, None) == "y"
    edit = {"old_string": "a", "new_string": "b"}
    assert claude_hook.post_edit_text("Edit", edit, "a c") == "b c"
    assert claude_hook.post_edit_text("Edit", {"old_str": "a", "new_str": "b"}, "a") == "b"
    everywhere = {"old_string": "a", "new_string": "b", "replace_all": True}
    assert claude_hook.post_edit_text("Edit", everywhere, "a a") == "b b"
    multi = {
        "edits": [{"old_string": "a", "new_string": "b"}, {"old_string": "b", "new_string": "c"}]
    }
    assert claude_hook.post_edit_text("MultiEdit", multi, "a") == "c"
    assert claude_hook.post_edit_text("Edit", {"old_string": "", "new_string": "n"}, None) == "n"


@pytest.mark.parametrize("text", ["zzz", "a a"])
def test_post_edit_text_mismatch(text):
    with pytest.raises(claude_hook.EditMismatch):
        claude_hook.post_edit_text("Edit", {"old_string": "a", "new_string": "b"}, text)


# --- claude hook: end to end ----------------------------------------------


def test_hook_blocks_edit_to_locked_symbol(app_repo, fake_core):
    code, _, err = run_hook(edit_payload(app_repo, "return 1", "return 100"))
    assert code == 2
    assert "app.py::locked [locked_modified]" in err
    call = fake_core.calls[-1]
    assert call["path"] == "app.py" and call["before"] == SOURCE and "return 100" in call["after"]


def test_hook_allows_edit_to_free_symbol(app_repo):
    code, _, err = run_hook(edit_payload(app_repo, "return 2", "return 200"))
    assert (code, err) == (0, "")


def test_hook_multiedit_blocks_if_any_edit_hits_lock(app_repo):
    payload = edit_payload(app_repo, "", "", tool="MultiEdit")
    payload["tool_input"] = {
        "file_path": str(app_repo / "app.py"),
        "edits": [
            {"old_string": "return 2", "new_string": "return 3"},
            {"old_string": "return 1", "new_string": "return 4"},
        ],
    }
    assert run_hook(payload)[0] == 2


def test_hook_write_new_file_calls_check_with_none_before(app_repo, fake_core):
    payload = {
        "tool_name": "Write",
        "cwd": str(app_repo),
        "tool_input": {"file_path": "pkg/new.py", "content": "def f():\n    pass\n"},
    }
    assert run_hook(payload)[0] == 0
    assert fake_core.calls[-1]["before"] is None
    assert fake_core.calls[-1]["path"] == "pkg/new.py"


def test_hook_write_replacing_locked_symbol_blocks(app_repo):
    payload = {
        "tool_name": "Write",
        "cwd": str(app_repo),
        "tool_input": {"file_path": str(app_repo / "app.py"), "content": "x = 1\n"},
    }
    code, _, err = run_hook(payload)
    assert code == 2 and "locked_removed" in err


def test_hook_blocks_marker_removal(app_repo):
    code, _, err = run_hook(edit_payload(app_repo, "# @lock\n", ""))
    assert code == 2 and "locked_removed" in err


def test_hook_blocks_region_edit(repo, fake_core):
    (repo / "app.py").write_text("# @lock-start cfg\nHOST = 'prod'\n# @lock-end\n")
    lock(repo, "app.py", "@cfg")
    fake_core.use_simple_policy()
    code, _, err = run_hook(edit_payload(repo, "'prod'", "'dev'"))
    assert code == 2 and "app.py::@cfg [locked_modified]" in err


def test_hook_skips_non_python(app_repo, fake_core):
    (app_repo / "README.md").write_text("hi")
    assert run_hook(edit_payload(app_repo, "hi", "yo", path="README.md"))[0] == 0
    assert fake_core.calls == []


def test_hook_skips_files_outside_repo(app_repo, tmp_path, fake_core):
    outside = tmp_path / "outside.py"
    outside.write_text("x = 1\n")
    payload = edit_payload(app_repo, "x = 1", "x = 2")
    payload["tool_input"]["file_path"] = str(outside)
    assert run_hook(payload)[0] == 0


def test_hook_blocks_lockfile_edits(app_repo):
    payload = {"tool_name": "Write", "cwd": str(app_repo)}
    payload["tool_input"] = {"file_path": str(app_repo / LOCKFILE_NAME), "content": "{}"}
    code, _, err = run_hook(payload)
    assert code == 2 and "managed by the human" in err


def test_hook_fails_closed_on_mismatched_edit(app_repo, fake_core):
    """Claude's Edit matches more loosely than we simulate (ISSUES #2): can't verify -> block."""
    code, _, err = run_hook(edit_payload(app_repo, "not in file", "x"))
    assert code == 2 and "can't simulate" in err
    assert fake_core.calls == []


def test_hook_allows_mismatched_edit_to_file_without_locks(app_repo, fake_core):
    (app_repo / "free.py").write_text("x = 1\n")
    assert run_hook(edit_payload(app_repo, "not in file", "x", path="free.py"))[0] == 2


def test_hook_fails_closed_on_core_error(app_repo, fake_core):
    fake_core.raise_(RuntimeError("boom"))
    code, _, err = run_hook(edit_payload(app_repo, "return 2", "return 3"))
    assert code == 2 and "parse_error" in err


def test_hook_fails_closed_on_bad_lockfile(app_repo):
    (app_repo / LOCKFILE_NAME).write_text("{broken")
    code, _, err = run_hook(edit_payload(app_repo, "return 2", "return 3"))
    assert code == 2 and "failing closed" in err


def test_hook_fails_closed_on_garbage_stdin():
    code, _, err = run_hook("not json")
    assert code == 2 and "could not parse" in err


def test_hook_ignores_other_tools(app_repo):
    assert run_hook({"tool_name": "Read", "tool_input": {"file_path": "app.py"}})[0] == 0


def test_hook_bash_warns_on_locked_file(app_repo):
    command = "sed -i s/1/2/ app.py"
    payload = {"tool_name": "Bash", "cwd": str(app_repo), "tool_input": {"command": command}}
    code, out, _ = run_hook(payload)
    assert code == 0
    data = json.loads(out)
    assert "app.py" in data["hookSpecificOutput"]["additionalContext"]
    assert data["hookSpecificOutput"]["hookEventName"] == "PreToolUse"


def test_hook_bash_silent_otherwise(app_repo):
    payload = {"tool_name": "Bash", "cwd": str(app_repo), "tool_input": {"command": "ls -la"}}
    assert run_hook(payload) == (0, "", "")


# --- claude settings ------------------------------------------------------


def test_install_settings_merges_and_is_idempotent(tmp_path):
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "x"}]}
    existing = {"model": "opus", "hooks": {"PreToolUse": [other]}}
    settings.write_text(json.dumps(existing))
    claude_hook.install_settings(tmp_path)
    claude_hook.install_settings(tmp_path)
    data = json.loads(settings.read_text())
    assert data["model"] == "opus"
    entries = data["hooks"]["PreToolUse"]
    assert len(entries) == 2
    assert entries[1]["hooks"][0]["command"].endswith("-m lockword.hook claude")
    assert entries[1]["matcher"] == "*"
    assert data["hooks"]["PostToolUse"][0]["hooks"][0]["command"].endswith(
        "-m lockword.hook claude"
    )
    assert data["hooks"]["SessionStart"][0]["hooks"][0]["command"].endswith("session-start")
    assert claude_hook.has_lockword_hooks(data)


# --- pre-commit -----------------------------------------------------------


def test_githooks_install(repo):
    messages = githooks.install(repo)
    assert len(messages) == 4 and all("installed" in m for m in messages)
    for name in ("pre-commit", "pre-merge-commit", "pre-push", "post-checkout"):
        hook = repo / ".git" / "hooks" / name
        assert f"-m lockword.hook {name}" in hook.read_text()
        assert hook.stat().st_mode & 0o111
    githooks.install(repo)
    assert (repo / ".git" / "hooks" / "pre-push").read_text() == githooks.hook_script("pre-push")


def test_githooks_install_leaves_foreign_hook(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/sh\nmake lint\n")
    assert any("not modified" in m for m in githooks.install(repo))
    assert hook.read_text() == "#!/bin/sh\nmake lint\n"
    assert (repo / ".git" / "hooks" / "pre-push").exists()


def test_precommit_collect_staged_vs_head(app_repo):
    commit_all(app_repo)
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    (app_repo / "unstaged.py").write_text("x = 1\n")
    git(app_repo, "add", "app.py")
    changes, warnings = precommit.collect(app_repo)
    assert [c.path for c in changes] == ["app.py"]
    assert changes[0].before == SOURCE and "return 9" in changes[0].after
    assert warnings == []


def test_precommit_collect_deleted_file_and_lockfile_warning(app_repo):
    commit_all(app_repo)
    git(app_repo, "rm", "-q", "app.py")
    store.save_lockfile(app_repo, Lockfile(1, {}))
    git(app_repo, "add", LOCKFILE_NAME)
    changes, warnings = precommit.collect(app_repo)
    assert changes == [FileChange("app.py", SOURCE, "")]
    assert any(LOCKFILE_NAME in w for w in warnings)


# --- branch -------------------------------------------------------------------


def test_branch_reads_lock_state_from_base(app_repo):
    commit_all(app_repo)
    git(app_repo, "checkout", "-q", "-b", "pr")
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    store.save_lockfile(app_repo, Lockfile(1, {}))
    commit_all(app_repo)

    changes, warnings = branch.collect(app_repo, "main")
    lockfile = branch.lock_state(app_repo, "main")
    assert "app.py::locked" in lockfile.locks
    assert [c.path for c in changes] == ["app.py"]
    assert any(w.startswith("!!!") and LOCKFILE_NAME in w for w in warnings)
    assert not check_all(changes, lockfile).ok


@pytest.mark.parametrize(
    "stale_command",
    [
        "/old/python -m lockword hook claude",
        "/old/python -m agentlock.hook claude",  # installed before the rename
    ],
)
def test_install_settings_refreshes_stale_interpreter(tmp_path, stale_command):
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    stale = {"type": "command", "command": stale_command}
    settings.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "x", "hooks": [stale]}]}}))
    claude_hook.install_settings(tmp_path)
    entries = json.loads(settings.read_text())["hooks"]["PreToolUse"]
    assert len(entries) == 1
    assert not entries[0]["hooks"][0]["command"].startswith("/old/")
    assert entries[0]["matcher"] == "*"


# --- tamper protection ----------------------------------------------------


def bash(root, command):
    return run_hook({"tool_name": "Bash", "cwd": str(root), "tool_input": {"command": command}})


@pytest.mark.parametrize(
    "command",
    [
        "sed -i '' 's/abc/def/' .lockword.json",
        "python -c \"import json; json.dump({}, open('.lockword.json', 'w'))\"",
        "jq 'del(.locks)' .lockword.json > /tmp/x && mv /tmp/x .lockword.json",
        "echo '{}' > .lockword.json",
        "cp x .LOCKWORD.JSON",
        "lockword sync",
        "python -m lockword sync",
        "lockword init --no-claude",
        "rm .git/hooks/pre-commit",
        "git config core.hooksPath /dev/null",
        "git commit --no-verify -m wip",
        "git commit -n -m wip",
        "git commit -anm wip",
        "echo '{\"disableAllHooks\": true}' > .claude/settings.local.json",
        "chflags nouchg app.py",
        "lockword unseal",
        "sudo chflags noschg .lockword.json",
        "sudo -n true",
        "chattr -i .lockword.json",
        # ISSUES #9
        "git -c core.hookspath=/dev/null commit -am x",
        "git commit --no-verif -am x",
        'git "commit" -n -am x',
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/x git commit -am x",
        "git config alias.c 'commit -n'",
        "git update-index --cacheinfo 100644,abc,.lockword.json",
        "git hash-object -w --stdin",
        "cat .Claude/Settings.json | sed s/a/b/ > .claude/settings.json",
    ],
)
def test_hook_blocks_tampering_commands(app_repo, command):
    code, _, err = bash(app_repo, command)
    assert code == 2, command
    assert "human-only" in err


@pytest.mark.parametrize(
    "command",
    [
        "lockword status",
        "lockword check --staged",
        "git commit -m 'add -n flag handling'",
        "git commit -am 'update'",
        "git status && git diff",
        "pytest -q",
        "ls -la .claude",
        # ISSUES #15: reading is fine
        "cat .lockword.json",
        "git diff .lockword.json",
        "git show HEAD:.lockword.json",
        "jq .locks .lockword.json | head",
        "cat .claude/settings.json",
        "git log -n 5",
        "grep -n lock .lockword.json",
    ],
)
def test_hook_allows_harmless_commands(app_repo, command):
    assert bash(app_repo, command)[0] == 0, command


@pytest.mark.parametrize("path", [".git/hooks/pre-commit", ".git/config"])
def test_hook_blocks_git_dir_edits(app_repo, path):
    payload = {"tool_name": "Write", "cwd": str(app_repo)}
    payload["tool_input"] = {"file_path": str(app_repo / path), "content": "#!/bin/sh\n"}
    code, _, err = run_hook(payload)
    assert code == 2 and ".git" in err


def settings_edit(root, name, content):
    payload = {"tool_name": "Write", "cwd": str(root)}
    payload["tool_input"] = {"file_path": str(root / ".claude" / name), "content": content}
    return run_hook(payload)


def test_hook_protects_claude_settings(app_repo):
    claude_hook.install_settings(app_repo)
    settings = json.loads((app_repo / ".claude" / "settings.json").read_text())

    assert settings_edit(app_repo, "settings.json", "{}")[0] == 2
    assert settings_edit(app_repo, "settings.json", "not json")[0] == 2
    disabled = json.dumps({**settings, "disableAllHooks": True})
    assert settings_edit(app_repo, "settings.json", disabled)[0] == 2
    assert settings_edit(app_repo, "settings.local.json", '{"disableAllHooks": true}')[0] == 2

    harmless = json.dumps({**settings, "model": "opus"})
    assert settings_edit(app_repo, "settings.json", harmless)[0] == 0
    assert settings_edit(app_repo, "settings.local.json", '{"model": "opus"}')[0] == 0


def test_hook_protects_user_level_claude_settings(tmp_path):
    home_settings = tmp_path / "home" / ".claude"
    home_settings.mkdir(parents=True)
    payload = {"tool_name": "Write", "cwd": str(tmp_path)}
    payload["tool_input"] = {
        "file_path": str(home_settings / "settings.json"),
        "content": '{"disableAllHooks": true}',
    }
    assert run_hook(payload)[0] == 2


# --- audit log ------------------------------------------------------------


def test_blocked_edit_is_recorded_in_the_audit_log(app_repo):
    from typer.testing import CliRunner

    from lockword.cli import app
    from lockword.snapshot import cache_dir

    code, _, _ = run_hook(edit_payload(app_repo, "return 1", "return 99"))
    assert code == 2
    entries = [
        json.loads(line) for line in (cache_dir(app_repo) / "audit.jsonl").read_text().splitlines()
    ]
    assert entries[-1]["agent"] == "claude"
    assert entries[-1]["action"] == "blocked"
    assert entries[-1]["path"].endswith("app.py")
    assert "return 99" not in json.dumps(entries)  # metadata only, never the code itself

    output = CliRunner().invoke(app, ["log"]).output
    assert "claude  blocked" in output and "app.py" in output


def test_log_with_nothing_recorded(app_repo):
    from typer.testing import CliRunner

    from lockword.cli import app

    assert "no blocked or undone" in CliRunner().invoke(app, ["log"]).output


# --- hook commands: python install vs compiled app -----------------------


@pytest.mark.parametrize(
    "command, args, ours",
    [
        ("/venv/bin/python -m lockword.hook claude", "claude", True),
        ("'/my venv/bin/python3.11' -m lockword.hook claude", "claude", True),
        ("/Users/a/.local/bin/lockword hook claude", "claude", True),
        ("/Users/a/.local/bin/lockword hook codex", "codex", True),
        ("/Users/a/.local/bin/lockword hook codex", "claude", False),
        ("true; echo lockword hook claude", "claude", False),
        ("echo -m lockword.hook claude", "claude", False),
        ("/venv/bin/python -m lockword.hook claude && true", "claude", False),
        ("/bin/notlockword hook claude", "claude", False),
        ("/Users/a/.local/bin/lockword hook pre-commit", None, True),
        ("echo hi", None, False),
    ],
)
def test_is_hook_command(command, args, ours):
    from lockword.config import is_hook_command

    assert is_hook_command(command, args) is ours


def test_compiled_app_installs_and_recognises_its_own_hooks(tmp_path, monkeypatch):
    from lockword import config

    monkeypatch.setattr(config, "frozen", lambda: True)
    monkeypatch.setattr(config.sys, "executable", "/opt/lockword.dist/python")  # doesn't exist
    monkeypatch.setattr(config.sys, "argv", ["/Users/a/.local/bin/lockword", "init"])
    claude_hook.install_settings(tmp_path)
    settings = json.loads((tmp_path / ".claude" / "settings.json").read_text())
    command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert command == "/Users/a/.local/bin/lockword hook claude"
    assert claude_hook.has_lockword_hooks(settings)
    assert githooks.hook_script("pre-commit").splitlines()[-1] == (
        '/Users/a/.local/bin/lockword hook pre-commit "$@"'
    )

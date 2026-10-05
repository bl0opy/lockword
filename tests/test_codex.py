"""OpenAI Codex adapter: apply_patch simulation, pre/post enforcement, hook settings."""

import io
import json

import pytest

from lockword import snapshot, store
from lockword.adapters import codex_hook
from lockword.adapters.codex_hook import PatchError, apply_update, file_edits, parse_patch
from lockword.config import SCHEME_VERSION
from lockword.core.types import Lockfile
from tests.fakes import fake_extract_symbols, fake_symbol_hash

SOURCE = "# @lock\ndef locked():\n    return 1\n\n\ndef free():\n    return 2\n"


def patch(*body: str) -> str:
    return "*** Begin Patch\n" + "\n".join(body) + "\n*** End Patch\n"


def run_hook(payload) -> tuple[int, str, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    code = codex_hook.run(io.StringIO(json.dumps(payload)), stdout, stderr)
    return code, stdout.getvalue(), stderr.getvalue()


def event(root, name="PreToolUse", tool="apply_patch", command="true", tool_use_id="c1"):
    return {
        "hook_event_name": name,
        "session_id": "s",
        "turn_id": "t",
        "cwd": str(root),
        "model": "gpt-5-codex",
        "tool_use_id": tool_use_id,
        "tool_name": tool,
        "tool_input": {"command": command},
    }


@pytest.fixture
def app_repo(repo, fake_core):
    (repo / "app.py").write_text(SOURCE)
    symbol = fake_extract_symbols(SOURCE, "app.py")["app.py::locked"]
    store.save_lockfile(
        repo, Lockfile(SCHEME_VERSION, {symbol.id: fake_symbol_hash(SOURCE, symbol)})
    )
    fake_core.use_simple_policy()
    return repo


# --- apply_patch ------------------------------------------------------------------------------


def test_update_hunk_applies_exactly():
    body = ["@@ def free():", "-    return 2", "+    return 3"]
    assert apply_update(SOURCE, body) == SOURCE.replace("return 2", "return 3")


def test_ambiguous_hunk_is_not_guessed():
    text = "a\nx\nb\nx\n"
    with pytest.raises(PatchError):
        apply_update(text, ["-x", "+y"])


def test_hunk_that_does_not_match_is_not_guessed():
    with pytest.raises(PatchError):
        apply_update(SOURCE, ["-    return 42", "+    return 43"])


def test_parse_add_delete_update_and_move():
    ops = parse_patch(
        patch(
            "*** Add File: new.py",
            "+x = 1",
            "*** Delete File: old.py",
            "*** Update File: a.py",
            "*** Move to: b.py",
            "@@",
            "-1",
            "+2",
        )
    )
    assert [(o["op"], o["path"], o.get("move_to")) for o in ops] == [
        ("add", "new.py", None),
        ("delete", "old.py", None),
        ("update", "a.py", "b.py"),
    ]
    edits = dict(file_edits(patch("*** Add File: new.py", "+x = 1", "*** Delete File: old.py")))
    assert edits["new.py"](None) == "x = 1\n"
    assert edits["old.py"]("anything") == ""


def test_no_patch_block_raises():
    with pytest.raises(PatchError):
        parse_patch("echo hi")


# --- enforcement ------------------------------------------------------------------------------


def test_patch_to_locked_symbol_is_blocked(app_repo):
    command = patch("*** Update File: app.py", "@@", "-    return 1", "+    return 99")
    code, _, err = run_hook(event(app_repo, command=command))
    assert code == 2
    assert "app.py::locked" in err
    assert (app_repo / "app.py").read_text() == SOURCE


def test_patch_to_free_symbol_is_allowed(app_repo):
    command = patch("*** Update File: app.py", "@@", "-    return 2", "+    return 3")
    assert run_hook(event(app_repo, command=command)) == (0, "", "")


def test_deleting_a_locked_file_is_blocked(app_repo):
    code, _, err = run_hook(event(app_repo, command=patch("*** Delete File: app.py")))
    assert code == 2 and "app.py::locked" in err


def test_unsimulatable_patch_runs_and_post_undoes_locked_change(app_repo):
    # the hunk doesn't match exactly, so the pre check lets it through...
    command = patch("*** Update File: app.py", "@@", "-  return 1", "+  return 99")
    assert run_hook(event(app_repo, command=command))[0] == 0
    assert snapshot.load(app_repo, "c1") is not None
    # ...Codex applies it with its own fuzzy matching...
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 99"))
    # ...and the post check undoes it
    code, out, _ = run_hook(event(app_repo, "PostToolUse", command=command))
    assert code == 0
    assert json.loads(out)["decision"] == "block"
    assert (app_repo / "app.py").read_text() == SOURCE


def test_blocked_patch_is_audited_as_codex(app_repo):
    command = patch("*** Update File: app.py", "@@", "-    return 1", "+    return 99")
    run_hook(event(app_repo, command=command))
    log = (snapshot.cache_dir(app_repo) / "audit.jsonl").read_text().splitlines()
    assert json.loads(log[-1])["agent"] == "codex"


def test_lockfile_patch_is_blocked(app_repo):
    command = patch("*** Update File: .lockword.json", "@@", "-{", "+{}")
    code, _, err = run_hook(event(app_repo, command=command))
    assert code == 2 and "managed by the human" in err


def test_shell_command_that_disables_hooks_is_blocked(app_repo):
    code, _, err = run_hook(event(app_repo, tool="Bash", command="git commit --no-verify -m x"))
    assert code == 2 and "skips the git hooks" in err


def test_session_start_lists_locks(app_repo):
    code, out, _ = run_hook(event(app_repo, "SessionStart"))
    context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert code == 0 and "app.py::locked" in context


def test_bad_json_fails_closed():
    stderr = io.StringIO()
    assert codex_hook.run(io.StringIO("{nope"), io.StringIO(), stderr) == 2


# --- hook settings ----------------------------------------------------------------------------


def test_install_writes_hooks_json_and_is_idempotent(tmp_path):
    message = codex_hook.install_settings(tmp_path)
    assert "/hooks" in message
    settings = json.loads((tmp_path / ".codex" / "hooks.json").read_text())
    assert codex_hook.has_lockword_hooks(settings)
    for event_name in ("PreToolUse", "PostToolUse", "SessionStart"):
        command = settings["hooks"][event_name][0]["hooks"][0]["command"]
        assert command.endswith("-m lockword.hook codex")
    assert "already present" in codex_hook.install_settings(tmp_path)


def test_install_keeps_other_hooks(tmp_path):
    path = tmp_path / ".codex" / "hooks.json"
    path.parent.mkdir()
    mine = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}
    path.write_text(json.dumps({"hooks": {"PreToolUse": [mine]}}))
    codex_hook.install_settings(tmp_path)
    assert json.loads(path.read_text())["hooks"]["PreToolUse"][0] == mine


def test_patch_removing_our_codex_hooks_is_blocked(app_repo):
    codex_hook.install_settings(app_repo)
    code, _, err = run_hook(event(app_repo, command=patch("*** Delete File: .codex/hooks.json")))
    assert code == 2 and "removes or weakens" in err


def test_unverifiable_patch_to_codex_hooks_fails_closed(app_repo):
    codex_hook.install_settings(app_repo)
    path = app_repo / ".codex" / "hooks.json"
    ours = [line for line in path.read_text().splitlines() if "lockword.hook" in line][0]
    # the same line appears once per event, so the hunk is ambiguous: blocked, not guessed
    command = patch("*** Update File: .codex/hooks.json", "@@", f"-{ours}", "+x")
    code, _, err = run_hook(event(app_repo, command=command))
    assert code == 2 and "can't simulate" in err


def test_post_restores_codex_hooks_removed_by_shell(app_repo):
    codex_hook.install_settings(app_repo)
    path = app_repo / ".codex" / "hooks.json"
    original = path.read_text()
    assert run_hook(event(app_repo, tool="Bash", command="python fix.py"))[0] == 0
    path.write_text("{}")
    code, out, _ = run_hook(event(app_repo, "PostToolUse", tool="Bash", command="python fix.py"))
    assert code == 0 and "weakens lockword" in out
    assert path.read_text() == original

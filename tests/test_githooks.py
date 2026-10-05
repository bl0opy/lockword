"""git layer: type changes, sealed lockfile as the source of truth, pre-push, post-checkout."""

import io
import json

import pytest

from lockword import seal, store
from lockword.adapters import githooks, precommit
from lockword.config import LOCKFILE_NAME
from lockword.core.types import Lockfile
from tests.conftest import commit_all, git
from tests.fakes import fake_extract_symbols, fake_symbol_hash

SOURCE = "# @lock\ndef locked():\n    return 1\n\n\ndef free():\n    return 2\n"


def lock(root, path, name):
    source = (root / path).read_text()
    symbol = fake_extract_symbols(source, path)[f"{path}::{name}"]
    current = store.load_lockfile(root)
    locks = {**current.locks, symbol.id: fake_symbol_hash(source, symbol)}
    store.save_lockfile(root, Lockfile(current.scheme_version, locks))


@pytest.fixture
def app_repo(repo, fake_core, monkeypatch):
    (repo / "app.py").write_text(SOURCE)
    lock(repo, "app.py", "locked")
    fake_core.use_simple_policy()
    commit_all(repo)
    monkeypatch.chdir(repo)
    return repo


def run_pre_commit() -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    return githooks.pre_commit(out, err), out.getvalue(), err.getvalue()


def run_pre_push(lines: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = githooks.pre_push(["origin", "url"], io.StringIO(lines), out, err)
    return code, out.getvalue(), err.getvalue()


# --- pre-commit ---------------------------------------------------------------------------------


def test_pre_commit_blocks_locked_change(app_repo):
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    git(app_repo, "add", "app.py")
    code, out, _ = run_pre_commit()
    assert code == 1 and "app.py::locked [locked_modified]" in out


def test_pre_commit_passes_free_change(app_repo):
    (app_repo / "app.py").write_text(SOURCE.replace("return 2", "return 22"))
    git(app_repo, "add", "app.py")
    assert run_pre_commit()[0] == 0


def test_pre_commit_catches_symlink_type_change(app_repo):
    """ISSUES #7: replacing a locked file with a symlink is a type change, not a modification."""
    (app_repo / "evil.py").write_text(SOURCE.replace("return 1", "return 9"))
    (app_repo / "app.py").unlink()
    (app_repo / "app.py").symlink_to("evil.py")
    git(app_repo, "add", "-A")
    code, out, _ = run_pre_commit()
    assert code == 1 and "app.py::locked [locked_removed]" in out


def test_pre_commit_catches_deletion(app_repo):
    git(app_repo, "rm", "-q", "app.py")
    code, out, _ = run_pre_commit()
    assert code == 1 and "locked_removed" in out


def test_pre_commit_case_variant_suffix_is_checked(app_repo):
    (app_repo / "b.PY").write_text("x = 1\n")
    git(app_repo, "add", "b.PY")
    lock(app_repo, "app.py", "locked")
    changes, _ = precommit.collect(app_repo)
    assert [c.path for c in changes] == ["b.PY"]


def sealed(monkeypatch, root, yes=True):
    monkeypatch.setattr(
        seal, "is_sealed", lambda p: yes and p.resolve() == (root / LOCKFILE_NAME).resolve()
    )


def test_sealed_lockfile_is_the_truth_for_pre_commit(app_repo, monkeypatch):
    """ISSUES #6: a forged lockfile in the index is rejected when the on-disk one is sealed."""
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    git(app_repo, "add", "app.py")
    forged = git(
        app_repo,
        "hash-object",
        "-w",
        "--stdin",
        input=json.dumps({"scheme_version": 2, "locks": {}}),
    )
    git(app_repo, "update-index", "--cacheinfo", f"100644,{forged.strip()},{LOCKFILE_NAME}")
    sealed(monkeypatch, app_repo, yes=False)
    assert run_pre_commit()[0] == 0  # unsealed: the index wins (with a warning)
    sealed(monkeypatch, app_repo)
    code, _, err = run_pre_commit()
    assert code == 1 and "differs from the sealed" in err


def test_sealed_lockfile_synced_but_not_staged_is_used(app_repo, monkeypatch):
    """Human ran sync (sudo wrote the sealed file) and forgot `git add`: the disk version wins."""
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    lock(app_repo, "app.py", "locked")  # like `lockword sync`
    git(app_repo, "add", "app.py")
    sealed(monkeypatch, app_repo)
    assert run_pre_commit()[0] == 0


# --- pre-push ---------------------------------------------------------------------------------


def setup_remote(root):
    remote = root.parent / "remote.git"
    git(root, "init", "-q", "--bare", str(remote))
    git(root, "remote", "add", "origin", str(remote))
    git(root, "push", "-q", "origin", "main")
    return remote


def test_pre_push_blocks_locked_change_in_any_commit(app_repo):
    setup_remote(app_repo)
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    commit_all(app_repo, "bad")  # bypassed pre-commit (--no-verify in commit_all)
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9").replace("2", "3"))
    commit_all(app_repo, "more")
    head = git(app_repo, "rev-parse", "HEAD").strip()
    remote = git(app_repo, "rev-parse", "origin/main").strip()
    code, out, _ = run_pre_push(f"refs/heads/main {head} refs/heads/main {remote}\n")
    assert code == 1 and "locked_modified" in out


def test_pre_push_new_branch_checks_unpushed_commits(app_repo):
    setup_remote(app_repo)
    git(app_repo, "checkout", "-q", "-b", "feature")
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    commit_all(app_repo, "bad")
    head = git(app_repo, "rev-parse", "HEAD").strip()
    code, out, _ = run_pre_push(f"refs/heads/feature {head} refs/heads/feature {'0' * 40}\n")
    assert code == 1 and "locked_modified" in out


def test_pre_push_passes_clean_and_skips_deletes(app_repo):
    setup_remote(app_repo)
    (app_repo / "app.py").write_text(SOURCE.replace("return 2", "return 22"))
    commit_all(app_repo, "fine")
    head = git(app_repo, "rev-parse", "HEAD").strip()
    remote = git(app_repo, "rev-parse", "origin/main").strip()
    lines = f"refs/heads/main {head} refs/heads/main {remote}\n"
    lines += f"(delete) {'0' * 40} refs/heads/x {remote}\n"
    code, out, _ = run_pre_push(lines)
    assert code == 0 and "1 file(s) ok" in out


def test_pre_push_uses_pushed_lockfile_with_warning_when_unsealed(app_repo, monkeypatch):
    setup_remote(app_repo)
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    lock(app_repo, "app.py", "locked")
    commit_all(app_repo, "human edit + sync")
    head = git(app_repo, "rev-parse", "HEAD").strip()
    remote = git(app_repo, "rev-parse", "origin/main").strip()
    sealed(monkeypatch, app_repo, yes=False)
    code, _, err = run_pre_push(f"refs/heads/main {head} refs/heads/main {remote}\n")
    assert code == 0 and "Seal the lockfile" in err


def test_pre_push_uses_sealed_lockfile(app_repo, monkeypatch):
    setup_remote(app_repo)
    (app_repo / "app.py").write_text(SOURCE.replace("return 1", "return 9"))
    store.save_lockfile(app_repo, Lockfile(2, {}))  # forged in a commit
    commit_all(app_repo, "forged")
    head = git(app_repo, "rev-parse", "HEAD").strip()
    remote = git(app_repo, "rev-parse", "origin/main").strip()
    git(
        app_repo, "checkout", "-q", "HEAD~1", "--", LOCKFILE_NAME
    )  # sealed file still has real hashes
    sealed(monkeypatch, app_repo)
    code, out, _ = run_pre_push(f"refs/heads/main {head} refs/heads/main {remote}\n")
    assert code == 1 and "locked_modified" in out


# --- post-checkout ----------------------------------------------------------------------------


def test_post_checkout_warns_about_stale_sealed_file(app_repo, monkeypatch):
    git(app_repo, "checkout", "-q", "-b", "other")
    (app_repo / "app.py").write_text(SOURCE.replace("return 2", "return 22"))
    commit_all(app_repo)
    git(app_repo, "checkout", "-q", "main")
    (app_repo / "app.py").write_text(
        SOURCE.replace("return 2", "return 22")
    )  # git "couldn't" update it
    monkeypatch.setattr(seal, "is_sealed", lambda p: p.name == "app.py")
    err = io.StringIO()
    assert githooks.post_checkout(["a", "b", "1"], err) == 0
    assert "app.py" in err.getvalue() and "unseal" in err.getvalue()
    (app_repo / "app.py").write_text(SOURCE)
    err = io.StringIO()
    githooks.post_checkout(["a", "b", "1"], err)
    assert err.getvalue() == ""


def test_install_replaces_hooks_from_before_the_rename(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text(
        "#!/bin/sh\n# installed by agentlock\n/old/python -m agentlock.hook pre-commit\n"
    )
    githooks.install(repo)
    assert "-m lockword.hook pre-commit" in hook.read_text()
    assert "-m agentlock.hook" not in hook.read_text()

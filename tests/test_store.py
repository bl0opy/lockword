import json

import pytest

from agentlock import gitutil, store
from agentlock.config import LOCKFILE_NAME, SCHEME_VERSION, SCOPE_PATH
from agentlock.core.types import Lockfile, Scope
from tests.conftest import commit_all, git


def test_missing_files_give_empty_defaults(tmp_path):
    assert store.load_lockfile(tmp_path) == Lockfile(SCHEME_VERSION, {})
    assert store.load_scope(tmp_path) == Scope(frozenset())


def test_lockfile_roundtrip_is_stable(tmp_path):
    lockfile = Lockfile(SCHEME_VERSION, {"b.py::z": "2", "a.py::y": "1"})
    store.save_lockfile(tmp_path, lockfile)
    text = (tmp_path / LOCKFILE_NAME).read_text()
    assert text.endswith("}\n")
    assert list(json.loads(text)["locks"]) == ["a.py::y", "b.py::z"]
    assert json.loads(text)["scheme_version"] == SCHEME_VERSION
    assert store.load_lockfile(tmp_path) == lockfile
    store.save_lockfile(tmp_path, store.load_lockfile(tmp_path))
    assert (tmp_path / LOCKFILE_NAME).read_text() == text


def test_invalid_lockfile_raises(tmp_path):
    (tmp_path / LOCKFILE_NAME).write_text("{nope")
    with pytest.raises(store.StoreError):
        store.load_lockfile(tmp_path)


def test_wrong_scheme_version_raises():
    with pytest.raises(store.StoreError, match="scheme"):
        store.parse_lockfile(json.dumps({"scheme_version": 999, "locks": {}}))


def test_scope_roundtrip_and_clear(tmp_path):
    scope = Scope(frozenset({"b.py::f", "a.py::g"}))
    store.save_scope(tmp_path, scope)
    assert (tmp_path / SCOPE_PATH).read_text() == "a.py::g\nb.py::f\n"
    assert store.load_scope(tmp_path) == scope
    store.save_scope(tmp_path, Scope(frozenset()))
    assert not (tmp_path / SCOPE_PATH).exists()


def test_parse_scope_ignores_blanks_and_comments():
    assert store.parse_scope("# note\n\na.py::f\n").allowed == {"a.py::f"}


def test_git_helpers(repo):
    (repo / "a.py").write_text("x = 1\n")
    (repo / "notes.txt").write_text("hi\n")
    commit_all(repo)
    assert gitutil.repo_root(repo / ".") == repo.resolve()

    (repo / "a.py").write_text("x = 2\n")
    (repo / "b.py").write_text("y = 1\n")
    git(repo, "add", "a.py")
    assert gitutil.staged_files(repo) == ["a.py"]
    assert gitutil.show_head(repo, "a.py") == "x = 1\n"
    assert gitutil.show_staged(repo, "a.py") == "x = 2\n"
    assert gitutil.show_head(repo, "b.py") is None
    assert gitutil.working_changes(repo) == ["a.py", "b.py"]
    assert gitutil.source_files(repo) == ["a.py", "b.py"]


def test_git_diff_against_base(repo):
    (repo / "a.py").write_text("x = 1\n")
    commit_all(repo)
    git(repo, "checkout", "-q", "-b", "feature")
    (repo / "a.py").write_text("x = 2\n")
    (repo / "c.py").write_text("z = 1\n")
    commit_all(repo)
    base = gitutil.merge_base(repo, "main")
    assert gitutil.changed_files(repo, base) == ["a.py", "c.py"]
    assert gitutil.show(repo, base, "a.py") == "x = 1\n"


def test_find_root_falls_back_outside_git(tmp_path):
    assert gitutil.find_root(tmp_path) == tmp_path.resolve()
    with pytest.raises(gitutil.GitError):
        gitutil.repo_root(tmp_path)

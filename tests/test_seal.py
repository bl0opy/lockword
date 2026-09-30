import subprocess
import sys

import pytest
from typer.testing import CliRunner

from agentlock import seal, store
from agentlock.cli import app
from agentlock.config import LOCKFILE_NAME, SCHEME_VERSION
from agentlock.core.types import Lockfile

runner = CliRunner()

SOURCE = "# @lock\ndef f():\n    return 1\n"


class FakeChflags:
    """Stands in for `sudo chflags`: records calls and tracks which files are sealed."""

    def __init__(self):
        self.calls: list[str] = []
        self.sealed: set = set()
        self.fail = False

    def set_flag(self, path, flag):
        if self.fail:
            raise seal.SealError("cancelled")
        self.calls.append(flag)
        if flag == "schg":
            self.sealed.add(path.resolve())
        else:
            self.sealed.discard(path.resolve())

    def is_sealed(self, path):
        return path.resolve() in self.sealed


@pytest.fixture
def chflags(monkeypatch) -> FakeChflags:
    fake = FakeChflags()
    monkeypatch.setattr(seal, "_set_flag", fake.set_flag)
    monkeypatch.setattr(seal, "is_sealed", fake.is_sealed)
    monkeypatch.setattr(seal, "supported", lambda: True)
    return fake


@pytest.fixture
def project(repo, fake_core):
    (repo / "app.py").write_text(SOURCE)
    fake_core.use_simple_policy()
    return repo


def cli(*args):
    return runner.invoke(app, list(args))


def test_seal_and_unseal(project, chflags):
    cli("init", "--no-claude")
    assert "sealed" in cli("seal").output
    assert chflags.calls == ["schg"]
    assert "already sealed" in cli("seal").output
    assert "sealed: .agentlock.json" in cli("status").output

    assert "unsealed" in cli("unseal").output
    assert chflags.calls == ["schg", "noschg"]
    assert "not sealed" in cli("unseal").output


def test_seal_any_file(project, chflags):
    cli("init", "--no-claude")
    result = cli("seal", "app.py")
    assert result.exit_code == 0 and "sealed app.py" in result.output
    assert seal.is_sealed(project / "app.py")
    assert "sealed: app.py" in cli("status").output
    assert "unsealed app.py" in cli("unseal", "app.py").output
    assert cli("seal", "nope.py").exit_code == 1
    assert cli("seal", "/etc/hosts").exit_code == 1


def test_seal_without_lockfile_fails(project, chflags):
    result = cli("seal")
    assert result.exit_code == 1 and "init" in result.output
    assert chflags.calls == []


def test_sync_unseals_writes_and_reseals(project, chflags):
    cli("init", "--no-claude")
    cli("seal")
    (project / "app.py").write_text(SOURCE.replace("return 1", "return 2"))
    result = cli("sync")
    assert result.exit_code == 0, result.output
    assert chflags.calls == ["schg", "noschg", "schg"]
    assert seal.lockfile_sealed(project)


def test_sync_with_no_changes_asks_for_nothing(project, chflags):
    cli("init", "--no-claude")
    cli("seal")
    result = cli("sync")
    assert "up to date" in result.output
    assert chflags.calls == ["schg"]


def test_sync_fails_cleanly_when_unseal_is_cancelled(project, chflags):
    cli("init", "--no-claude")
    cli("seal")
    before = (project / LOCKFILE_NAME).read_text()
    (project / "app.py").write_text(SOURCE.replace("return 1", "return 2"))
    chflags.fail = True
    result = cli("sync")
    assert result.exit_code == 1 and "sealed" in result.output
    assert (project / LOCKFILE_NAME).read_text() == before


def test_unsealed_file_writes_without_sudo(project, chflags):
    cli("init", "--no-claude")
    (project / "app.py").write_text(SOURCE.replace("return 1", "return 2"))
    assert cli("sync").exit_code == 0
    assert chflags.calls == []


@pytest.mark.skipif(sys.platform != "darwin", reason="chflags is macOS")
def test_user_immutable_flag_is_not_a_seal(tmp_path):
    store.save_lockfile(tmp_path, Lockfile(SCHEME_VERSION, {}))
    path = tmp_path / LOCKFILE_NAME
    subprocess.run(["chflags", "uchg", str(path)], check=True)
    try:
        assert not seal.is_sealed(path)  # uchg can be cleared without sudo, so it doesn't count
    finally:
        subprocess.run(["chflags", "nouchg", str(path)], check=True)


def test_sealing_needs_a_supported_platform(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(seal.SealError, match="isn't supported"):
        seal._set_flag(tmp_path / LOCKFILE_NAME, "schg")
    assert not seal.supported()


def test_is_sealed_never_raises(tmp_path):
    assert seal.is_sealed(tmp_path / "missing") is False

import subprocess
from pathlib import Path

import pytest

from agentlock.core import normalize, policy, symbols
from tests.fakes import FakeChecker, fake_extract_symbols, fake_symbol_hash


@pytest.hookimpl(wrapper=True)
def pytest_pyfunc_call(pyfuncitem):
    try:
        return (yield)
    except NotImplementedError:
        if pyfuncitem.get_closest_marker("core"):
            pytest.skip("core not implemented yet")
        raise


@pytest.fixture
def fake_core(monkeypatch) -> FakeChecker:
    checker = FakeChecker()
    monkeypatch.setattr(policy, "check", checker)
    monkeypatch.setattr(symbols, "extract_symbols", fake_extract_symbols)
    monkeypatch.setattr(normalize, "symbol_hash", fake_symbol_hash)
    return checker


@pytest.fixture
def no_core(monkeypatch) -> None:
    """Simulate the core stubs, however much of the real core exists."""

    def stub(*_):
        raise NotImplementedError

    for module, name in [
        (policy, "check"),
        (symbols, "extract_symbols"),
        (normalize, "symbol_hash"),
    ]:
        monkeypatch.setattr(module, name, stub)


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "test")
    git(root, "config", "commit.gpgsign", "false")
    monkeypatch.chdir(root)
    return root


def commit_all(root: Path, message: str = "commit") -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "--no-verify", "-m", message)

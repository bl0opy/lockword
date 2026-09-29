"""Runs every case in tests/fixtures/core/ against the real core. See that folder's README."""

import json
from pathlib import Path

import pytest

from agentlock.config import SCHEME_VERSION
from agentlock.core import diff, normalize, policy, symbols
from agentlock.core.types import Lockfile, Scope

CASES_DIR = Path(__file__).parent / "fixtures" / "core"
CASES = sorted(p for p in CASES_DIR.iterdir() if p.is_dir()) if CASES_DIR.exists() else []


def load_case(case: Path):
    config_file = case / "config.json"
    config = json.loads(config_file.read_text()) if config_file.exists() else {}
    before_file = case / "before.py"
    before = before_file.read_text() if before_file.exists() else None
    after = (case / "after.py").read_text()
    expected = json.loads((case / "expected.json").read_text())
    return config, before, after, expected


@pytest.mark.core
@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_core_case(case: Path):
    config, before, after, expected = load_case(case)
    path = config.get("path", "mod.py")

    locks = {}
    if config.get("locks"):
        extracted = symbols.extract_symbols(before or "", path)
        locks = {s: normalize.symbol_hash(before or "", extracted[s]) for s in config["locks"]}
    lockfile = Lockfile(SCHEME_VERSION, locks)
    scope = Scope(frozenset(config.get("scope", [])))

    if "changed" in expected:
        assert diff.changed_symbols(before or "", after, path) == set(expected["changed"])

    verdict = policy.check(before, after, path, lockfile, scope)
    actual = {(v.symbol, v.reason) for v in verdict.violations}
    wanted = {(v["symbol"], v["reason"]) for v in expected.get("violations", [])}
    assert actual == wanted
    assert verdict.ok == (not wanted)

import json
from pathlib import Path

from agentlock.config import LOCKFILE_NAME, SCHEME_VERSION, SCOPE_PATH
from agentlock.core.types import Lockfile, Scope


class StoreError(Exception):
    pass


def empty_lockfile() -> Lockfile:
    return Lockfile(scheme_version=SCHEME_VERSION, locks={})


def parse_lockfile(text: str | None) -> Lockfile:
    if not text or not text.strip():
        return empty_lockfile()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise StoreError(f"{LOCKFILE_NAME} is not valid JSON: {e}") from e
    version = data.get("scheme_version", SCHEME_VERSION)
    if version != SCHEME_VERSION:
        raise StoreError(
            f"{LOCKFILE_NAME} uses hash scheme {version}, this agentlock expects {SCHEME_VERSION}"
        )
    locks = data.get("locks", {})
    if not isinstance(locks, dict):
        raise StoreError(f"{LOCKFILE_NAME}: 'locks' must be an object")
    return Lockfile(scheme_version=version, locks=dict(locks))


def dump_lockfile(lockfile: Lockfile) -> str:
    data = {
        "scheme_version": lockfile.scheme_version,
        "locks": dict(sorted(lockfile.locks.items())),
    }
    return json.dumps(data, indent=2) + "\n"


def load_lockfile(root: Path) -> Lockfile:
    path = root / LOCKFILE_NAME
    return parse_lockfile(path.read_text() if path.exists() else None)


def save_lockfile(root: Path, lockfile: Lockfile) -> None:
    (root / LOCKFILE_NAME).write_text(dump_lockfile(lockfile))


def parse_scope(text: str | None) -> Scope:
    if not text:
        return Scope(allowed=frozenset())
    ids = (line.strip() for line in text.splitlines())
    return Scope(allowed=frozenset(i for i in ids if i and not i.startswith("#")))


def dump_scope(scope: Scope) -> str:
    return "".join(f"{symbol}\n" for symbol in sorted(scope.allowed))


def load_scope(root: Path) -> Scope:
    path = root / SCOPE_PATH
    return parse_scope(path.read_text() if path.exists() else None)


def save_scope(root: Path, scope: Scope) -> None:
    path = root / SCOPE_PATH
    if not scope.allowed:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_scope(scope))

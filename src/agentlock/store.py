import json
from pathlib import Path

from agentlock.config import LOCKFILE_NAME, SCHEME_VERSION
from agentlock.core.types import Lockfile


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

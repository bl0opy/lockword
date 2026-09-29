from agentlock.core.types import Lockfile, Scope, Verdict


def check(before: str | None, after: str, path: str, lockfile: Lockfile, scope: Scope) -> Verdict:
    """Single entry point used by every adapter. before=None means new file."""
    raise NotImplementedError

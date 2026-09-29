from dataclasses import dataclass

from codelock.core import policy
from codelock.core.types import Lockfile, Scope, Verdict, Violation


@dataclass(frozen=True)
class FileChange:
    path: str
    before: str | None
    after: str


def safe_check(change: FileChange, lockfile: Lockfile, scope: Scope) -> Verdict:
    """Call the core, failing closed: any exception becomes a parse_error violation."""
    try:
        verdict = policy.check(change.before, change.after, change.path, lockfile, scope)
    except Exception as e:
        detail = "core not implemented" if isinstance(e, NotImplementedError) else repr(e)
        message = f"codelock could not verify {change.path}: {detail}"
        return Verdict(ok=False, violations=[Violation(change.path, "parse_error", message)])
    if not isinstance(verdict, Verdict):
        message = f"core returned {type(verdict).__name__}, expected Verdict"
        return Verdict(ok=False, violations=[Violation(change.path, "parse_error", message)])
    if not verdict.ok and not verdict.violations:
        message = f"core rejected {change.path} without giving a reason"
        return Verdict(ok=False, violations=[Violation(change.path, "parse_error", message)])
    return verdict


def check_all(changes: list[FileChange], lockfile: Lockfile, scope: Scope) -> Verdict:
    violations = [
        v for change in changes for v in safe_check(change, lockfile, scope).violations
    ]
    return Verdict(ok=not violations, violations=violations)

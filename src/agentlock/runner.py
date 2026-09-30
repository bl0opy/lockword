from dataclasses import dataclass

from agentlock.core.types import Lockfile, Verdict, Violation


@dataclass(frozen=True)
class FileChange:
    path: str
    before: str | None
    after: str


def safe_check(change: FileChange, lockfile: Lockfile) -> Verdict:
    """Call the core, failing closed: any exception becomes a parse_error violation."""
    from agentlock.core import policy  # lazy: tree-sitter loads only when a check is needed

    try:
        verdict = policy.check(change.before, change.after, change.path, lockfile)
    except Exception as e:
        detail = "core not implemented" if isinstance(e, NotImplementedError) else repr(e)
        message = f"agentlock could not verify {change.path}: {detail}"
        return Verdict(ok=False, violations=[Violation(change.path, "parse_error", message)])
    if not isinstance(verdict, Verdict):
        message = f"core returned {type(verdict).__name__}, expected Verdict"
        return Verdict(ok=False, violations=[Violation(change.path, "parse_error", message)])
    if not verdict.ok and not verdict.violations:
        message = f"core rejected {change.path} without giving a reason"
        return Verdict(ok=False, violations=[Violation(change.path, "parse_error", message)])
    return verdict


def check_all(changes: list[FileChange], lockfile: Lockfile) -> Verdict:
    violations = [v for change in changes for v in safe_check(change, lockfile).violations]
    return Verdict(ok=not violations, violations=violations)


def format_report(verdict: Verdict, checked: int) -> str:
    if verdict.ok:
        return f"agentlock: {checked} file(s) ok"
    lines = [f"✗ {v.symbol} [{v.reason}] {v.message}" for v in verdict.violations]
    lines.append(f"agentlock: {len(verdict.violations)} violation(s)")
    return "\n".join(lines)

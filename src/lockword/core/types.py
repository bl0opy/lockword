from dataclasses import dataclass, field
from typing import Literal

# "path/to/file.py::Class.method", "path/to/file.py::@region" (module level) or
# "path/to/file.py::Class.method@region" (region inside a symbol) — repo-relative, POSIX
SymbolId = str


class ParseError(Exception):
    pass


@dataclass(frozen=True)
class Span:
    start_byte: int
    end_byte: int
    start_line: int  # 1-based
    end_line: int


@dataclass(frozen=True)
class Symbol:
    id: SymbolId
    kind: Literal["function", "class", "method", "region"]
    span: Span
    anchor: str = ""  # regions only: position inside the parent, e.g. "0/if_statement/1"
    # "full": the whole definition · "signature": name, parameters, annotations, decorators (or a
    # class header) · "test": a test or fixture locked by a file's `# @lock tests`
    mode: Literal["full", "signature", "test"] = "full"


@dataclass(frozen=True)
class Lockfile:
    scheme_version: int
    locks: dict[SymbolId, str]  # symbol -> normalized hash


Reason = Literal["locked_modified", "locked_removed", "locked_shadowed", "parse_error"]


@dataclass(frozen=True)
class Violation:
    symbol: SymbolId
    reason: Reason
    message: str  # human/agent-readable


_REASON_HINTS = {
    "locked_modified": "locked symbols are read-only; revert your changes to them",
    "locked_removed": "locked symbols and their `# @lock` markers must not be removed, renamed "
    "or moved",
    "locked_shadowed": "a locked name may not be redefined, reassigned, imported or wrapped in "
    "the same scope; that would replace the locked code without editing it",
    "parse_error": "the resulting file could not be verified; lockword fails closed",
}


@dataclass(frozen=True)
class Verdict:
    ok: bool
    violations: list[Violation] = field(default_factory=list)

    def agent_message(self) -> str:
        """Concise message fed back to an AI agent on rejection."""
        if self.ok:
            return "lockword: ok"
        lines = ["lockword blocked this change:"]
        lines += [f"- {v.symbol} [{v.reason}]: {v.message}" for v in self.violations]
        reasons = dict.fromkeys(v.reason for v in self.violations)
        lines += [f"Note: {_REASON_HINTS[r]}." for r in reasons if r in _REASON_HINTS]
        lines.append(
            "Do not try to work around this. If the change is required, ask the human to make "
            "it themselves."
        )
        return "\n".join(lines)

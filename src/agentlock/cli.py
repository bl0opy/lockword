from pathlib import Path
from typing import Annotated

import typer

from agentlock import __version__, gitutil, ops, seal, store
from agentlock.adapters import branch, claude_hook, precommit
from agentlock.config import LOCKFILE_NAME
from agentlock.core.types import Lockfile, Verdict
from agentlock.runner import FileChange, check_all

app = typer.Typer(
    help="Lock Python symbols so AI agents can read them but not change them.",
    no_args_is_help=True,
    add_completion=False,
)
hook_app = typer.Typer(help="Entry points called by agent tools.", no_args_is_help=True)
app.add_typer(hook_app, name="hook")

CORE_MISSING = "the agentlock core is not implemented yet (src/agentlock/core)"


def fail(message: str) -> None:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(1)


def warn(message: str) -> None:
    typer.echo(f"warning: {message}", err=True)


def root() -> Path:
    return gitutil.find_root()


def load_lockfile(repo: Path) -> Lockfile:
    try:
        return store.load_lockfile(repo)
    except store.StoreError as e:
        fail(str(e))


def scan(repo: Path) -> dict[str, str]:
    try:
        return ops.scan_locked(repo)
    except NotImplementedError:
        fail(CORE_MISSING)
    except Exception as e:
        fail(f"could not scan for locks: {e}")


def write_locks(repo: Path, current: dict[str, str]) -> None:
    old = load_lockfile(repo).locks
    if current == old and (repo / LOCKFILE_NAME).exists():
        typer.echo(f"{LOCKFILE_NAME} is up to date ({len(current)} lock(s))")
        return

    lockfile = Lockfile(store.empty_lockfile().scheme_version, current)
    try:
        with seal.unsealed(repo):
            store.save_lockfile(repo, lockfile)
    except seal.SealError as e:
        fail(f"{LOCKFILE_NAME} is sealed and couldn't be unsealed: {e}")

    added = len(current.keys() - old.keys())
    removed = len(old.keys() - current.keys())
    updated = sum(old[k] != v for k, v in current.items() if k in old)
    typer.echo(
        f"wrote {LOCKFILE_NAME}: {len(current)} lock(s) "
        f"({added} added, {updated} updated, {removed} removed)"
    )


def report(verdict: Verdict, checked: int) -> None:
    if verdict.ok:
        typer.echo(f"agentlock: {checked} file(s) ok")
        return
    for v in verdict.violations:
        typer.echo(f"✗ {v.symbol} [{v.reason}] {v.message}")
    typer.echo(f"agentlock: {len(verdict.violations)} violation(s)")
    raise typer.Exit(1)


def version_callback(value: bool) -> None:
    if value:
        typer.echo(f"agentlock {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=version_callback, is_eager=True)
    ] = False,
) -> None:
    pass


@app.command()
def init(
    claude: Annotated[
        bool, typer.Option("--claude/--no-claude", help="Install the Claude Code hook.")
    ] = True,
) -> None:
    """Lock every `# @lock` symbol and install the pre-commit and Claude Code hooks."""
    repo = root()
    try:
        write_locks(repo, ops.scan_locked(repo))
    except NotImplementedError:
        warn(f"{CORE_MISSING}; lockfile not written")
    except Exception as e:
        fail(f"could not scan for locks: {e}")

    try:
        typer.echo(precommit.install(repo))
    except gitutil.GitError:
        warn("not a git repository; pre-commit hook not installed")

    if claude:
        typer.echo(claude_hook.install_settings(repo))

    typer.echo("\nnext: mark code with `# @lock`, then run `agentlock sync`")


@app.command()
def sync() -> None:
    """Rewrite the lockfile from the `# @lock` markers in your code.

    Run after adding or removing markers, or after editing locked code yourself.
    """
    repo = root()
    write_locks(repo, scan(repo))


@app.command("seal")
def seal_command() -> None:
    """Make the lockfile system-immutable so only sudo can change it (asks for your password)."""
    repo = root()
    if seal.is_sealed(repo):
        typer.echo(f"{LOCKFILE_NAME} is already sealed")
        return
    try:
        seal.seal(repo)
    except seal.SealError as e:
        fail(str(e))
    typer.echo(f"sealed {LOCKFILE_NAME} — `agentlock sync` will ask for your password to update it")


@app.command("unseal")
def unseal_command() -> None:
    """Remove the seal, e.g. before switching branches (asks for your password)."""
    repo = root()
    if not seal.is_sealed(repo):
        typer.echo(f"{LOCKFILE_NAME} is not sealed")
        return
    try:
        seal.unseal(repo)
    except seal.SealError as e:
        fail(str(e))
    typer.echo(f"unsealed {LOCKFILE_NAME} — run `agentlock seal` when you're done")


@app.command()
def check(
    files: Annotated[list[Path] | None, typer.Argument(help="Files to check against HEAD.")] = None,
    staged: Annotated[bool, typer.Option("--staged", help="Check staged changes vs HEAD.")] = False,
    base: Annotated[
        str | None, typer.Option("--base", help="Check this branch vs its merge base with a ref.")
    ] = None,
) -> None:
    """Check changes against the lockfile."""
    if sum([bool(files), staged, base is not None]) > 1:
        fail("use only one of --staged, --base, or file arguments")
    repo = root()
    warnings: list[str] = []
    try:
        if staged:
            changes, warnings = precommit.collect(repo)
            lockfile = precommit.lock_state(repo)
        elif base is not None:
            changes, warnings = branch.collect(repo, base)
            lockfile = branch.lock_state(repo, base)
        else:
            changes = collect_working(repo, files)
            lockfile = load_lockfile(repo)
    except gitutil.GitError as e:
        fail(str(e))
    except store.StoreError as e:
        fail(str(e))
    for message in warnings:
        warn(message)
    report(check_all(changes, lockfile), len(changes))


def collect_working(repo: Path, files: list[Path] | None) -> list[FileChange]:
    if files:
        paths = []
        for file in files:
            try:
                paths.append(file.resolve().relative_to(repo.resolve()).as_posix())
            except ValueError:
                fail(f"{file} is outside the repository")
    else:
        try:
            paths = gitutil.working_changes(repo)
        except gitutil.GitError:
            fail("not a git repository; pass files explicitly")
    changes = []
    for path in paths:
        file = repo / path
        after = file.read_text() if file.exists() else ""
        changes.append(FileChange(path, gitutil.show_head(repo, path), after))
    return changes


@app.command()
def status() -> None:
    """Compare the lockfile with the `# @lock` markers currently in your code."""
    repo = root()
    locked = load_lockfile(repo).locks
    current = scan(repo)
    if not locked and not current:
        typer.echo("no locks — mark code with `# @lock`")
        return
    for symbol_id in sorted(locked.keys() | current.keys()):
        if symbol_id not in current:
            state = "missing"
        elif symbol_id not in locked:
            state = "unsynced"
        else:
            state = "ok" if locked[symbol_id] == current[symbol_id] else "modified"
        typer.echo(f"  {state:<9} {symbol_id}")
    if locked != current:
        typer.echo("run `agentlock sync` if these changes are yours")
    if seal.is_sealed(repo):
        typer.echo(f"{LOCKFILE_NAME}: sealed")
    else:
        typer.echo(f"{LOCKFILE_NAME}: not sealed (run `agentlock seal` to make it immutable)")


@app.command()
def demo(
    keep: Annotated[bool, typer.Option("--keep", help="Keep the demo repo on disk.")] = False,
) -> None:
    """Create a sample repo and show a blocked and an allowed agent edit."""
    from agentlock.demo import run_demo

    raise typer.Exit(run_demo(keep=keep))


@hook_app.command("claude")
def hook_claude() -> None:
    """Claude Code PreToolUse hook (reads JSON on stdin)."""
    raise typer.Exit(claude_hook.run())


if __name__ == "__main__":
    app()

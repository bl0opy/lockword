from pathlib import Path
from typing import Annotated

import typer

from agentlock import __version__, gitutil, ops, store
from agentlock.adapters import ci, claude_hook, precommit
from agentlock.config import ACTION_SNIPPET, LOCKFILE_NAME
from agentlock.core.types import Lockfile, Scope, Verdict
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


def load_state(repo: Path) -> tuple[Lockfile, Scope]:
    try:
        return store.load_lockfile(repo), store.load_scope(repo)
    except store.StoreError as e:
        fail(str(e))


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
    claude: Annotated[bool, typer.Option("--claude", help="Install the Claude Code hook.")] = False,
) -> None:
    """Create the lockfile, lock `# @lock` symbols, and install enforcement hooks."""
    repo = root()
    lockfile, _ = load_state(repo)
    try:
        marked = ops.scan_marked(repo)
    except NotImplementedError:
        marked = {}
        warn(f"{CORE_MISSING}; skipping `# @lock` scan")
    except Exception as e:
        fail(f"could not scan markers: {e}")
    store.save_lockfile(repo, Lockfile(lockfile.scheme_version, {**lockfile.locks, **marked}))
    typer.echo(f"wrote {LOCKFILE_NAME} ({len(lockfile.locks | marked)} lock(s))")

    try:
        typer.echo(precommit.install(repo))
    except gitutil.GitError:
        warn("not a git repository; pre-commit hook not installed")

    if claude or (repo / ".claude").is_dir():
        typer.echo(claude_hook.install_settings(repo))

    typer.echo("\nAdd this GitHub Action to enforce locks on pull requests:\n")
    typer.echo(ACTION_SNIPPET)


@app.command()
def lock(symbol: Annotated[str, typer.Argument(help="path/to/file.py::Symbol")]) -> None:
    """Lock a symbol."""
    repo = root()
    lockfile, _ = load_state(repo)
    try:
        symbol_id = ops.normalize_id(repo, symbol)
        digest = ops.current_hash(repo, symbol_id)
    except ops.OpsError as e:
        fail(str(e))
    except NotImplementedError:
        fail(CORE_MISSING)
    except Exception as e:
        fail(f"could not hash {symbol}: {e}")
    if digest is None:
        fail(f"{symbol_id} not found")
    store.save_lockfile(
        repo, Lockfile(lockfile.scheme_version, {**lockfile.locks, symbol_id: digest})
    )
    typer.echo(f"locked {symbol_id}")


@app.command()
def unlock(symbol: Annotated[str, typer.Argument(help="path/to/file.py::Symbol")]) -> None:
    """Unlock a symbol."""
    repo = root()
    lockfile, _ = load_state(repo)
    try:
        symbol_id = ops.normalize_id(repo, symbol)
    except ops.OpsError as e:
        fail(str(e))
    if symbol_id not in lockfile.locks:
        fail(f"{symbol_id} is not locked")
    locks = {k: v for k, v in lockfile.locks.items() if k != symbol_id}
    store.save_lockfile(repo, Lockfile(lockfile.scheme_version, locks))
    typer.echo(f"unlocked {symbol_id}")
    path = repo / symbol_id.split("::", 1)[0]
    if path.exists() and "@lock" in path.read_text():
        warn("if this symbol has a `# @lock` marker, remove it too or it will be relocked")


@app.command()
def relock() -> None:
    """Recompute hashes for all current locks (after an intentional human edit)."""
    repo = root()
    lockfile, _ = load_state(repo)
    locks, missing = {}, []
    for symbol_id in lockfile.locks:
        try:
            digest = ops.current_hash(repo, symbol_id)
        except NotImplementedError:
            fail(CORE_MISSING)
        except Exception as e:
            fail(f"could not hash {symbol_id}: {e}")
        if digest is None:
            missing.append(symbol_id)
        else:
            locks[symbol_id] = digest
    if missing:
        fail("locked symbols not found (unlock them first): " + ", ".join(missing))
    changed = sum(lockfile.locks[k] != v for k, v in locks.items())
    store.save_lockfile(repo, Lockfile(lockfile.scheme_version, locks))
    typer.echo(f"relocked {len(locks)} symbol(s), {changed} hash(es) updated")


@app.command()
def scope(
    symbols: Annotated[
        list[str] | None, typer.Argument(help="Symbols allowed to change: name or path::Symbol")
    ] = None,
    clear: Annotated[bool, typer.Option("--clear", help="Remove the active scope.")] = False,
    show: Annotated[bool, typer.Option("--show", help="Print the active scope.")] = False,
) -> None:
    """Restrict changes to the given symbols until `agentlock scope --clear`."""
    repo = root()
    if clear:
        store.save_scope(repo, Scope(frozenset()))
        typer.echo("scope cleared")
        return
    if show or not symbols:
        _, current = load_state(repo)
        if not current.allowed:
            typer.echo("no active scope")
        for symbol_id in sorted(current.allowed):
            typer.echo(symbol_id)
        return
    try:
        ids = ops.resolve_names(repo, symbols)
    except ops.OpsError as e:
        fail(str(e))
    except NotImplementedError:
        fail(f"{CORE_MISSING}; pass full path::Symbol ids instead")
    store.save_scope(repo, Scope(frozenset(ids)))
    typer.echo(f"scope set: {', '.join(sorted(ids))}")


@app.command()
def check(
    files: Annotated[list[Path] | None, typer.Argument(help="Files to check against HEAD.")] = None,
    staged: Annotated[bool, typer.Option("--staged", help="Check staged changes vs HEAD.")] = False,
    base: Annotated[
        str | None, typer.Option("--base", help="Check HEAD vs its merge base with this ref.")
    ] = None,
) -> None:
    """Check changes against locks and scope."""
    if sum([bool(files), staged, base is not None]) > 1:
        fail("use only one of --staged, --base, or file arguments")
    repo = root()
    warnings: list[str] = []
    try:
        if staged:
            changes, warnings = precommit.collect(repo)
            lockfile, current_scope = precommit.lock_state(repo)
        elif base is not None:
            changes, warnings = ci.collect(repo, base)
            lockfile, current_scope = ci.lock_state(repo, base)
        else:
            changes = collect_working(repo, files)
            lockfile, current_scope = load_state(repo)
    except gitutil.GitError as e:
        fail(str(e))
    except store.StoreError as e:
        fail(str(e))
    for message in warnings:
        warn(message)
    report(check_all(changes, lockfile, current_scope), len(changes))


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
    """List locks, the active scope, and locks whose code has changed."""
    repo = root()
    lockfile, current_scope = load_state(repo)
    if not lockfile.locks:
        typer.echo("no locks")
    core_ok = True
    for symbol_id, digest in sorted(lockfile.locks.items()):
        if not core_ok:
            state = "?"
        else:
            try:
                now = ops.current_hash(repo, symbol_id)
                state = "missing" if now is None else ("ok" if now == digest else "modified")
            except NotImplementedError:
                core_ok, state = False, "?"
            except Exception as e:
                state = f"error: {e}"
        typer.echo(f"  {state:<9} {symbol_id}")
    if not core_ok:
        warn(f"{CORE_MISSING}; lock states unknown")
    if current_scope.allowed:
        typer.echo("scope:")
        for symbol_id in sorted(current_scope.allowed):
            typer.echo(f"  {symbol_id}")
    else:
        typer.echo("scope: none")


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

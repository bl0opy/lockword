from pathlib import Path
from typing import Annotated

import typer

from lockword import gitutil, hook, ops, seal, store
from lockword.adapters import branch, ci, claude_hook, codex_hook, githooks, precommit
from lockword.config import LOCKFILE_NAME, SCHEME_VERSION
from lockword.core.types import Lockfile, Verdict
from lockword.runner import FileChange, check_all, format_report

app = typer.Typer(
    help="Lock code so AI coding agents can read it but not change it.",
    no_args_is_help=True,
    add_completion=False,
)
hook_app = typer.Typer(help="Entry points called by agent tools and git.", no_args_is_help=True)
app.add_typer(hook_app, name="hook")

CORE_MISSING = "the lockword core is not implemented yet (src/lockword/core)"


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
    try:
        old = store.load_lockfile(repo).locks
    except store.StoreError as e:
        if "scheme" not in str(e):
            fail(str(e))
        warn(f"{e}; rewriting it with scheme {SCHEME_VERSION}")
        old = {}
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
    typer.echo(format_report(verdict, checked))
    if not verdict.ok:
        raise typer.Exit(1)


def version_callback(value: bool) -> None:
    if value:
        from lockword import __version__

        typer.echo(f"lockword {__version__}")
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
        bool, typer.Option("--claude/--no-claude", help="Install the Claude Code hooks.")
    ] = True,
    codex: Annotated[
        bool | None,
        typer.Option(
            "--codex/--no-codex",
            help="Install the OpenAI Codex hooks (default: if .codex/ exists or codex is on PATH).",
            show_default=False,
        ),
    ] = None,
    ci_check: Annotated[
        bool,
        typer.Option("--ci/--no-ci", help="Write a GitHub Actions workflow that checks every PR."),
    ] = False,
) -> None:
    """Lock every `# @lock` symbol and install the git and agent hooks."""
    repo = root()
    try:
        write_locks(repo, ops.scan_locked(repo))
    except NotImplementedError:
        warn(f"{CORE_MISSING}; lockfile not written")
    except Exception as e:
        fail(f"could not scan for locks: {e}")

    try:
        for line in githooks.install(repo):
            typer.echo(line)
    except gitutil.GitError:
        warn("not a git repository; git hooks not installed")

    if claude:
        typer.echo(claude_hook.install_settings(repo))
    if codex is None:
        import shutil

        codex = (repo / ".codex").is_dir() or shutil.which("codex") is not None
    if codex:
        typer.echo(codex_hook.install_settings(repo))
    if ci_check:
        typer.echo(ci.install_workflow(repo))

    typer.echo("\nnext: mark code with `# @lock`, then run `lockword sync`")
    if not ci_check and not (repo / ci.WORKFLOW_PATH).exists():
        typer.echo("      run `lockword init --ci` to check every pull request on GitHub")
    if seal.supported() and not seal.lockfile_sealed(repo):
        typer.echo(f"      run `lockword seal` to make {LOCKFILE_NAME} immutable (asks for sudo)")


@app.command()
def sync() -> None:
    """Rewrite the lockfile from the `# @lock` markers in your code.

    Run after adding or removing markers, or after editing locked code yourself.
    """
    repo = root()
    write_locks(repo, scan(repo))


def _seal_targets(repo: Path, files: list[Path] | None) -> list[Path]:
    if not files:
        return [seal.lockfile_path(repo)]
    targets = []
    for file in files:
        path = file.resolve()
        try:
            path.relative_to(repo.resolve())
        except ValueError:
            fail(f"{file} is outside the repository")
        targets.append(path)
    return targets


@app.command("seal")
def seal_command(
    files: Annotated[
        list[Path] | None, typer.Argument(help="Files to seal. Default: the lockfile.")
    ] = None,
) -> None:
    """Make a file system-immutable so only sudo can change it (asks for your password).

    With no arguments, seals the lockfile. Seal any file whose whole content must never change.
    """
    repo = root()
    for path in _seal_targets(repo, files):
        name = path.relative_to(repo.resolve()).as_posix()
        if not path.exists():
            fail(f"{name} doesn't exist" + ("; run `lockword init` first" if not files else ""))
        if seal.is_sealed(path):
            typer.echo(f"{name} is already sealed")
            continue
        try:
            seal.seal(path)
        except seal.SealError as e:
            fail(str(e))
        typer.echo(f"sealed {name}")
    if not files:
        typer.echo("`lockword sync` will ask for your password to update it")


@app.command("unseal")
def unseal_command(
    files: Annotated[
        list[Path] | None, typer.Argument(help="Files to unseal. Default: the lockfile.")
    ] = None,
) -> None:
    """Remove the seal, e.g. before switching branches (asks for your password)."""
    repo = root()
    for path in _seal_targets(repo, files):
        name = path.relative_to(repo.resolve()).as_posix()
        if not seal.is_sealed(path):
            typer.echo(f"{name} is not sealed")
            continue
        try:
            seal.unseal(path)
        except seal.SealError as e:
            fail(str(e))
        typer.echo(
            f"unsealed {name} — run `lockword seal {name if files else ''}`".rstrip()
            + " when you're done"
        )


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
    except (gitutil.GitError, store.StoreError, precommit.LockfileTampered) as e:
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
        after = file.read_text() if file.is_file() and not file.is_symlink() else ""
        changes.append(FileChange(path, gitutil.show_head(repo, path), after))
    return changes


@app.command()
def status() -> None:
    """Compare the lockfile with the `# @lock` markers in your code; list sealed files."""
    repo = root()
    locked = load_lockfile(repo).locks
    current = scan(repo)
    try:
        candidates = set(gitutil.tracked_files(repo)) | set(gitutil.source_files(repo))
    except gitutil.GitError:
        candidates = set(gitutil.source_files(repo))
    sealed = seal.sealed_files(repo, sorted(candidates))
    if not locked and not current:
        typer.echo("no locks — mark code with `# @lock`")
    for symbol_id in sorted(locked.keys() | current.keys()):
        if symbol_id not in current:
            state = "missing"
        elif symbol_id not in locked:
            state = "unsynced"
        else:
            state = "ok" if locked[symbol_id] == current[symbol_id] else "modified"
        typer.echo(f"  {state:<9} {symbol_id}")
    if locked != current:
        typer.echo("run `lockword sync` if these changes are yours")
    if any(s not in locked for s in current):
        typer.echo("unsynced markers are enforced by the agent hooks only; sync and commit them")
    if sealed:
        typer.echo("sealed: " + ", ".join(sealed))
    elif seal.supported():
        typer.echo(f"{LOCKFILE_NAME}: not sealed (run `lockword seal` to make it immutable)")


@app.command()
def doctor() -> None:
    """Check that every enforcement layer is installed, current, and able to run."""
    import json
    import os
    import shutil

    from lockword.config import GIT_HOOKS, LOCKFILE_DENY_RULE, hook_command

    repo = root()
    problems = 0

    def ok(message: str) -> None:
        typer.echo(f"  ok       {message}")

    def bad(message: str, fix: str) -> None:
        nonlocal problems
        problems += 1
        typer.echo(f"  PROBLEM  {message}\n           fix: {fix}")

    if (repo / LOCKFILE_NAME).exists():
        try:
            n = len(store.load_lockfile(repo).locks)
            ok(f"{LOCKFILE_NAME}: {n} lock(s), scheme {SCHEME_VERSION}")
        except store.StoreError as e:
            bad(str(e), "lockword sync")
    else:
        bad(f"{LOCKFILE_NAME} missing", "lockword init")

    try:
        hooks_dir = gitutil.hooks_dir(repo)
        for name in GIT_HOOKS:
            hook = hooks_dir / name
            text = hook.read_text() if hook.exists() else ""
            if hook_command(name) in text and os.access(hook, os.X_OK):
                ok(f"git {name} hook")
            elif "lockword" in text:
                bad(f"git {name} hook points at another Python", "lockword init")
            else:
                bad(f"git {name} hook missing or foreign", "lockword init")
        hooks_path = gitutil.config_get(repo, "core.hooksPath")
        if hooks_path:
            bad(
                f"core.hooksPath={hooks_path} bypasses .git/hooks",
                "git config --unset core.hooksPath",
            )
    except gitutil.GitError:
        bad("not a git repository", "git init")

    settings_path = repo / ".claude" / "settings.json"
    try:
        settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
    except json.JSONDecodeError:
        settings = None
    if settings is None:
        bad(f"{settings_path.relative_to(repo)} is not valid JSON", "fix it, then lockword init")
    elif not claude_hook.has_lockword_hooks(settings):
        bad("Claude Code hooks missing or weakened", "lockword init")
    elif hook_command("claude") not in json.dumps(settings):
        bad("Claude Code hooks point at another Python", "lockword init")
    else:
        ok("Claude Code hooks: PreToolUse, PostToolUse, SessionStart")
        if LOCKFILE_DENY_RULE in claude_hook.deny_rules(settings):
            ok(f"permission rule {LOCKFILE_DENY_RULE}")
        else:
            bad(f"permission rule {LOCKFILE_DENY_RULE} missing", "lockword init")
        if settings.get("disableAllHooks"):
            bad("disableAllHooks is on", "remove it from .claude/settings.json")

    codex_path = repo / codex_hook.HOOKS_FILE
    if codex_path.exists():
        try:
            codex_settings = json.loads(codex_path.read_text() or "{}")
        except json.JSONDecodeError:
            codex_settings = None
        if codex_settings is None:
            bad(f"{codex_hook.HOOKS_FILE} is not valid JSON", "fix it, then lockword init --codex")
        elif not codex_hook.has_lockword_hooks(codex_settings):
            bad("Codex hooks missing or weakened", "lockword init --codex")
        elif hook_command("codex") not in json.dumps(codex_settings):
            bad("Codex hooks point at another Python", "lockword init --codex")
        else:
            ok("Codex hooks: PreToolUse, PostToolUse, SessionStart (approve them with /hooks)")

    from lockword.config import program

    if not Path(program()).exists():
        bad(f"{program()} (what the hooks run) is gone", "lockword init")
    if claude_hook.running_as_root():
        bad("running as root: root clears seals", "run agents as a normal user")
    if seal.supported():
        sealed = "sealed" if seal.lockfile_sealed(repo) else "not sealed"
        ok(f"sealing supported; {LOCKFILE_NAME} {sealed}")
        if not shutil.which("sudo"):
            bad("sudo not found; seal/unseal need it", "install sudo")
    else:
        typer.echo("  note     sealing not supported on this platform (macOS or Linux+chattr)")

    if problems:
        typer.echo(f"{problems} problem(s)")
        raise typer.Exit(1)
    typer.echo("all good")


@app.command()
def log(
    limit: Annotated[int, typer.Option("-n", help="How many entries to show.")] = 20,
    as_json: Annotated[bool, typer.Option("--json", help="Print raw JSON lines.")] = False,
) -> None:
    """Show what agents tried to do to locked code in this repo, newest last."""
    import json
    import time

    from lockword.snapshot import cache_dir

    path = cache_dir(root()) / "audit.jsonl"
    lines = path.read_text().splitlines() if path.exists() else []
    if not lines:
        typer.echo("no blocked or undone agent actions recorded in this repo")
        return
    for line in lines[-limit:]:
        if as_json:
            typer.echo(line)
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.get("time", 0)))
        target = entry.get("path") or entry.get("command") or entry.get("tool")
        first = (entry.get("message") or "").splitlines()[0:2]
        typer.echo(f"{when}  {entry.get('agent')}  {entry.get('action')}  {target}")
        for text in first[1:] or first:
            typer.echo(f"    {text.strip()[:160]}")


@app.command()
def demo(
    keep: Annotated[bool, typer.Option("--keep", help="Keep the demo repo on disk.")] = False,
) -> None:
    """Create a sample repo and show a blocked and an allowed agent edit."""
    from lockword.demo import run_demo

    raise typer.Exit(run_demo(keep=keep))


@hook_app.command("claude")
def hook_claude() -> None:
    """Claude Code PreToolUse/PostToolUse hook (reads JSON on stdin)."""
    raise typer.Exit(hook.main(["claude"]))


@hook_app.command("codex")
def hook_codex() -> None:
    """OpenAI Codex PreToolUse/PostToolUse/SessionStart hook (reads JSON on stdin)."""
    raise typer.Exit(hook.main(["codex"]))


@hook_app.command("session-start")
def hook_session_start() -> None:
    """Claude Code SessionStart hook: prints the lock list for the agent."""
    raise typer.Exit(hook.main(["session-start"]))


@hook_app.command("pre-commit")
def hook_pre_commit() -> None:
    """git pre-commit / pre-merge-commit hook."""
    raise typer.Exit(hook.main(["pre-commit"]))


@hook_app.command(
    "pre-push", context_settings={"allow_extra_args": True, "ignore_unknown_options": True}
)
def hook_pre_push(ctx: typer.Context) -> None:
    """git pre-push hook (refs on stdin)."""
    raise typer.Exit(hook.main(["pre-push", *ctx.args]))


@hook_app.command(
    "post-checkout", context_settings={"allow_extra_args": True, "ignore_unknown_options": True}
)
def hook_post_checkout(ctx: typer.Context) -> None:
    """git post-checkout hook."""
    raise typer.Exit(hook.main(["post-checkout", *ctx.args]))


if __name__ == "__main__":
    app()

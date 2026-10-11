# Troubleshooting

Start with:

```bash
lockword doctor
```

It checks every layer and prints the fix for anything wrong.

## A commit is rejected and I changed the locked code on purpose

Accept your change, then commit again:

```bash
lockword sync
git commit -am "update charge"
```

## My formatter's changes count as changes to locked code

lockword ignores spaces, blank lines and line wrapping, but not every change a formatter makes. A
formatter that adds a trailing comma, switches quote style, or adds or removes parentheses changes
the code's tokens. After formatting, check what changed and accept it:

```bash
lockword status       # shows which locks the formatter touched
lockword sync
```

## The agent says the lock is out of date

You (or another tool) changed locked code without running `lockword sync`. The agent can still work
elsewhere in that file but won't touch the changed code. Run `lockword sync` if your change is
intended, or `git checkout -- <file>` to undo it.

## Every edit to a file is blocked with `parse_error`

A file containing locks has to parse and compile. Fix the syntax error and try again. The same
error appears for a broken region (a `# @lock-start` without `# @lock-end`) or an unknown lock mode
such as `# @lock frozen`.

## `lockword` reports "uses hash scheme N, this lockword expects M"

The lockfile was written by a different version of lockword. Run `lockword sync` to rewrite it with
the current version, then commit it.

## The hooks stopped working after I reinstalled or moved lockword

The hooks point at the lockword installation that ran `init`. Run `lockword init` again.

## Codex isn't blocking anything

Codex runs a repository's hooks only after you approve them. Open Codex in the repository and
approve the lockword hooks with `/hooks`. Also check that `.codex/hooks.json` exists; if not, run
`lockword init --codex`.

## Claude Code isn't blocking anything

- Open the repository folder itself in Claude Code; it reads hooks from the folder it was opened
  in.
- Check `.claude/settings.json` has the lockword hooks: `lockword doctor`.
- Make sure `disableAllHooks` isn't turned on.

## git won't switch branches because of a sealed file

git can't change a sealed file. Unseal it, switch, then seal it again:

```bash
lockword unseal path/to/file
git switch other-branch
lockword seal path/to/file
```

## "refusing to run as root"

lockword won't run as root, because root can clear any protection. Run your agent as your normal
user. In a throwaway container where that isn't possible, start the agent with
`LOCKWORD_ALLOW_ROOT=1` set.

## A lock seems to have disappeared

Run `lockword status`. A lock shows as `missing` if its marker was deleted or changed, or the code
was renamed or moved. Agents can't do this, so it came from an edit outside an agent session. Put
the marker back and run `lockword sync`.

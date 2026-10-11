# Getting started

## Requirements

- macOS or Linux
- A git repository
- Python code to protect (other languages are on the roadmap)
- Claude Code or OpenAI Codex for live enforcement while the agent works. Any other agent or tool
  is still caught at commit, push and pull request.

## Install

<!-- TODO before release: confirm these once the installer and Homebrew tap are live. -->

```bash
curl -fsSL https://lockword.dev/install.sh | sh
```

or with Homebrew:

```bash
brew install bl0opy/tap/lockword
```

Check it worked:

```bash
lockword --version
```

## Lock your first function

1. Put `# @lock` on the line directly above the function:

   ```python
   # @lock
   def charge(amount: float) -> float:
       return amount * 1.08
   ```

2. Set up lockword in the repository:

   ```bash
   cd your-repo
   lockword init
   ```

   This records every lock in `.lockword.json`, installs the git hooks, and installs the hooks
   for Claude Code (and for Codex, if it finds it).

3. Commit the lockfile and settings:

   ```bash
   git add .lockword.json .claude/settings.json
   git commit -m "lock charge"
   ```

4. Check everything is in place:

   ```bash
   lockword doctor
   ```

If you use Codex, open it in the repository and approve the lockword hooks once with `/hooks`.
Codex won't run a repository's hooks until you do.

## Try it

Ask your agent to change `charge`. The edit is rejected, and the agent is told the function is
locked. Ask it to use `sed` instead: the command runs, and lockword puts `charge` back right after
and tells the agent. Edits anywhere else in the file go through as normal.

To see it without an agent:

```bash
lockword demo
```

## Change locked code yourself

Locks stop agents, not you. Edit the code, then accept the new version:

```bash
lockword sync
git commit -am "update charge"
```

Until you run `lockword sync`, the git hooks reject commits that change locked code, and agents
are told to ask you to sync.

## Next

- [Locking code](locking.md): lock a signature only, lock every test in a file, lock regions.
- [AI agents](agents.md): what the agent sees, and setup for each agent.
<!-- TODO before release: the generated workflow installs lockword from PyPI; switch it to the
     closed-source binary download once that exists. -->
- Turn on the pull request check, the one layer every agent goes through:

  ```bash
  lockword init --ci
  ```

  Commit the workflow it writes, then make **lockword / check** a required status check in your
  repository's branch protection rules.

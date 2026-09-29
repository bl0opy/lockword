# Frozen: GitHub integration

Parked while agentlock is local-only. Nothing here runs.

- `action.yml` — composite GitHub Action running `agentlock check --base <PR base>`.
  Lock state comes from the base ref so a PR can't unlock code by editing `.agentlock.json`.
- `ci.yml` — this repo's own CI (ruff + pytest on 3.11–3.13).

To unfreeze:

```bash
git mv frozen/github/action.yml action.yml
mkdir -p .github/workflows && git mv frozen/github/ci.yml .github/workflows/ci.yml
```

Then, in a repo using agentlock, add `.github/workflows/agentlock.yml`:

```yaml
on: pull_request
jobs:
  agentlock:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: bl0opy/agentlock@v1
```

# Contributing

Issues and pull requests are welcome.

By submitting a contribution, you agree that it is licensed under this repository's
[license](LICENSE.md) (FSL-1.1-ALv2), the same terms as the rest of lockword.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Python 3.11+
pip install -e '.[dev]'
pytest && ruff check . && ruff format --check .
```

CI runs the same three commands on Python 3.11, 3.12 and 3.13.

## How the tests are laid out

- `tests/core/` and `tests/fixtures/core/` specify the policy engine. Each rule is a folder with
  `before.py`, `after.py` and `expected.json`. To change core behavior, add or edit a fixture
  first.
- Everything else uses a fake core (`tests/fakes.py`), so adapter and CLI tests don't depend on
  parsing details.

## Ground rules

- **Fail closed.** If a check errors or can't verify a change, the change must be rejected.
- **No false blocks.** Edits outside locked code must always pass. A bug that blocks legitimate
  work is as serious as one that lets a locked change through.
- **No network.** lockword never contacts anything, and enforcement never depends on it.
- **Update the limits honestly.** If a change opens or closes a gap, update the contract and
  Limitations sections of the README and the docs in the same pull request.

## Found a way around a lock?

That's a security issue: see [SECURITY.md](SECURITY.md) and don't open a public issue.

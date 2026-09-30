Unit tests for the core (`src/agentlock/core/`): symbol extraction, fingerprinting and policy.
Mark them `@pytest.mark.core` (e.g. `pytestmark = pytest.mark.core`). `test_normalize.py` pins
the token-stream fingerprint rules (hash scheme 2).

Rules that are easiest to state as a before/after edit belong in `tests/fixtures/core/` instead.

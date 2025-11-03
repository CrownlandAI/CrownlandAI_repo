# Tests Overview

- `auto/` — automated pytest suites that can run in CI (`pytest`).
- `manual/` — interactive or environment-dependent scripts for smoke checks and diagnostics.
- `assets/` — shared fixtures such as sample audio clips used by manual scripts.

Run automated coverage with `pytest`. Manual scripts should be invoked directly via `python tests/manual/<script>.py` when a local stack is running.

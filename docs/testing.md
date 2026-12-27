# Testing Strategy

This document describes how the CubeSat project is tested, how to run each
test suite, and what the current suites cover.

## Test Layout

The repository uses four test suites:

| Suite | Location | What it covers |
|-------|----------|----------------|
| Root tests | `tests/unit`, `tests/integration`, `tests/property` | HIL terminal, protocols, broker, bridge, telemetry server/dashboard, launcher, GPS flow, orbital propagators, command pipeline |
| Cubesat-sim tests | `ground-station/simulation/cubesat-sim/tests/` | Attitude, magnetic, power, thermal, sensor, interface, logging and simulator modules |
| Simulation tests | `ground-station/simulation/tests/` | Ground-station link/pass models |
| Microservices tests | `ground-station/microservices/tests/` | Canonical telemetry transformation and microservice integration |

Test files use `pytest` naming (`test_*.py`), with `pytest-mock` for patching
and `hypothesis` for property-based tests.

## Running Tests

Use the project virtual environment created by `./scripts/bootstrap.sh`:

```bash
# Root suite
.venv/bin/python -m pytest tests/

# Component suites (run from their directory)
(cd ground-station/simulation/cubesat-sim && ../../../.venv/bin/python -m pytest tests)
(cd ground-station/simulation && ../../.venv/bin/python -m pytest tests)
(cd ground-station/microservices && ../../.venv/bin/python -m pytest tests)
```

Useful variants:

```bash
.venv/bin/python -m pytest tests/unit
.venv/bin/python -m pytest tests/integration
.venv/bin/python -m pytest tests/property
.venv/bin/python -m pytest tests/ --no-cov
```

`scripts/run_tests.sh` provides the same root checks with flags for
`--unit-only`, `--integration-only`, `--no-lint`, `--no-format`,
`--no-type`, `--no-coverage`, and `--clean`.

## Last Recorded Results

Results verified on 2026-12-27 with Python 3.12.16:

| Suite | Result |
|-------|--------|
| Root (`tests/`) | 645 passed, 10 skipped |
| Cubesat-sim | 59 passed |
| Simulation | 19 passed |
| Microservices | 17 passed |
| `mypy .` | clean (88 source files) |

Skipped tests are optional-hardware or platform-dependent cases and are
reported explicitly rather than treated as passes.

## Static Checks

```bash
.venv/bin/black --check <files>
.venv/bin/flake8 . --select=E9,F63,F7,F82
.venv/bin/mypy .
```

Mypy covers the core modules; optional GUI viewer modules are explicitly
marked with `# mypy: ignore-errors` as tracked typing debt (see
`pyproject.toml`).

## Continuous Integration

`.github/workflows/ci.yml` defines these jobs:

- `lint` — flake8, black and mypy on the configured scope.
- `test-ground-station` — root HIL/ground-station suite (`tests/`).
- `test-microservices`, `test-simulation`, `test-cubesat-sim` — component
  suites from their directories.
- `actuator-emulator-doc-check` — verifies the planned-only actuator-emulator
  status.
- `submodule-check` — verifies the `cubesat-obc` submodule checkout.
- `build-docker` — builds the repository Docker image.

## Writing Tests

- Add behavior tests next to the relevant suite (`tests/unit` or
  `tests/integration` in the root, or the component suite).
- Cover the observable effects of a change: return values, published
  messages, emitted files/serial output, and error paths.
- Use temporary directories outside the repository for scratch state.
- Keep hardware-independent tests runnable with `--sim`/mock modes; hardware
  checks are tracked separately in `docs/verification_plan.md`.
- Do not assert on the current date or wall-clock ordering; use fake clocks or
  deterministic inputs.

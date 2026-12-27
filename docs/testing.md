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
| System testbench | `tests/system/` | Simulated full-system scenarios: real service subprocesses on ephemeral ports (broker, OBC/orbital/GS sims, bridge, telemetrium server, realtime HIL) |

Test files use `pytest` naming (`test_*.py`), with `pytest-mock` for patching
and `hypothesis` for property-based tests.

## Running Tests

Use the project virtual environment created by `./scripts/bootstrap.sh`:

```bash
# Root suite (includes the system testbench)
.venv/bin/python -m pytest tests/

# Simulated system testbench only
.venv/bin/python -m pytest tests/system --no-cov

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
.venv/bin/python -m pytest tests/ -m "not system"
.venv/bin/python -m pytest tests/ -m system
```

`scripts/run_tests.sh` provides the same root checks with flags for
`--unit-only`, `--integration-only`, `--no-lint`, `--no-format`,
`--no-type`, `--no-coverage`, and `--clean`.

## System Testbench

`tests/system/harness.py` boots the real services as subprocesses on
ephemeral free ports, so runs never collide with a local stack:

- launcher `--all` (broker, orbital sim, OBC sim, GS server), telemetry
  bridge, telemetrium server (`--broker-host/--broker-port`), and
  `realtime_hil --mock --publish --startup-wait 0 --no-log`.
- Readiness is checked with wait-for helpers and timeouts (no fixed sleeps);
  teardown always terminates every process and per-service logs are written to
  a temporary directory outside the repository.
- `BrokerClient` speaks the real newline-delimited JSON broker protocol and
  collects messages in a background thread.

Scenarios (marker `system`, selected with `-m system`):

| Module | Scenario |
|--------|----------|
| `test_system_telemetry_flow.py` | All services stay up; OBC sim and realtime HIL telemetry reach the broker; bridge forwards to `/api/latest` with canonical fields and CRC-valid parser metrics |
| `test_system_commands.py` | Dashboard `/api/command` → broker → mock HIL echo → `/api/responses`; OBC sim `set_state` response and nominal telemetry |
| `test_system_gps.py` | Orbital propagator publishes updating state; missing GPS fix surfaces `gps_source == "propagator"`; valid OBC GPS stays `gps_source == "obc"` and is never overwritten |
| `test_system_serial_stale.py` | `realtime_hil --gs` fed from a pty stops publishing after the 5 s stale timeout and resumes when frames return |
| `test_system_dashboard_contract.py` | `/api/health`, `/api/latest`, `/api/telemetry`, `/api/metrics`, `/api/responses` shapes consumed by the dashboard UI |

The simulated testbench does not use hardware; bench hardware checks stay in
`docs/verification_report.md`.

## Last Recorded Results

Results verified on 2026-12-27 with Python 3.12.16:

| Suite | Result |
|-------|--------|
| Root (`tests/`, includes 14 system-testbench scenarios) | 664 passed, 10 skipped |
| Cubesat-sim | 59 passed |
| Simulation | 19 passed |
| Microservices | 17 passed |
| `mypy .` | clean |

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
- `test-ground-station` — root HIL/ground-station suite (`tests/`, excluding
  the `system` marker).
- `test-system` — simulated system testbench (`tests/system`).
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

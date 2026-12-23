# Verification and Validation Plan

This plan describes how the CubeSat project is verified against its
requirements, what evidence exists today, and what remains pending.

## Scope

- Ground-station software: HIL terminal, broker, bridge, telemetry server and
  dashboard, OBC/orbital/ground-station simulators, launchers.
- Simulation models and realtime HIL pipeline.
- `flight-software/cubesat-obc` firmware is verified in its own repository;
  the parent project verifies the submodule pin and interface compatibility.
- `flight-software/actuator-emulator` is planned and has no code to verify.

## Verification Levels

| Level | Method | Location |
|-------|--------|----------|
| Unit | Isolated module tests | Root `tests/unit`, component `tests/` |
| Integration | Cross-module flows and protocol boundaries | Root `tests/integration` |
| Property-based | Invariants over generated inputs | Root `tests/property` |
| System / HIL | Simulated end-to-end runs with broker and dashboard | `realtime_hil --mock --publish`, component suites |
| Hardware | Bench runs with Pico 2W, serial adapters and sensors | Manual, evidence pending |

## Requirements Traceability

Requirements are defined in [SRS](srs.md). Each requirement maps to tests or
verification evidence:

| Requirement | Verification method | Evidence |
|-------------|---------------------|----------|
| SRS-GS-001 HIL terminal telemetry/UI | Unit + integration tests | `tests/unit/test_cubesat_hil.py`, `test_pico_comm.py`, `test_terminal_ui.py`, `tests/integration/test_protocol.py` |
| SRS-PROTO-001 Pico serial protocols | Unit + integration tests | `tests/unit/test_pico_comm.py`, `tests/integration/test_protocol.py`, `test_hc12_parser.py` |
| SRS-GPS-001 Unified GPS flow | Unit + end-to-end tests | `tests/unit/test_gps_data_flow.py`, `test_gps_hybrid.py`, `test_realtime_hil_gps.py`, `tests/property/test_gps_hybrid_properties.py` |
| SRS-NET-001 Broker pub/sub | Unit + integration tests | `tests/unit/test_comms_broker.py`, `tests/integration/test_command_pipeline.py` |
| SRS-BRG-001 Telemetry bridge contract | Unit + integration tests | `tests/integration/test_telemetry_bridge.py`, `test_bridge_contract.py`, `ground-station/microservices/tests/test_canonical_transformation.py` |
| SRS-SRV-001 Telemetry server and dashboard | Integration tests | `tests/integration/test_telemetry_server.py`, `test_dashboard_ui.py`, `tests/unit/test_telemetrium_commands.py`, `test_telemetrium_gps_fallback.py` |
| SRS-OBC-001 OBC simulator telemetry/commands | Integration tests | `tests/integration/test_command_pipeline.py`, `tests/unit/test_obc_sim_commands.py` |
| SRS-ORB-001 Orbital propagation | Unit tests | `tests/unit/test_orbital_propagator.py`, `test_telemetrium_gps_fallback.py` |
| SRS-SIM-001 Simulator models and logging | Component tests | `ground-station/simulation/cubesat-sim/tests/` (59 tests) |
| SRS-OPS-001 Launchers and configuration | Unit tests + manual | `tests/unit/test_start_hil.py`, `tests/unit/test_launcher.py`, operations manual |

## Recorded Verification Results

Verified on 2026-12-23 with Python 3.12.16 in `.venv`:

| Check | Result |
|-------|--------|
| Root suite `pytest tests/` | 634 passed, 10 skipped |
| `cubesat-sim` suite | 59 passed |
| `simulation` suite | 19 passed |
| `microservices` suite | 17 passed |
| `mypy .` | clean (87 files) |
| `black --check` on changed Python files | clean |
| `flake8 --select=E9,F63,F7,F82` on changed Python files | clean |
| Secret scan (history) | 1 reviewed false positive in submodule clang-tidy config; no secrets found |

The skipped root tests are optional-hardware or platform-dependent cases.

## Hardware Verification Pending

The following require physical hardware and are not covered by automated
tests in this repository:

- Pico 2W USB telemetry and command link (HIL terminal against real firmware).
- Ground-station serial adapter / HC-12 link reception and reconnect behavior.
- GPS fix on the OBC NEO-7M and end-to-end GPS fix propagation.
- Actuator emulator (planned; blocked until firmware/hardware exist).
- Reconnection after broker/serial loss in a physical setup.

Hardware evidence should record hardware revision, firmware commit, commands
run, observed output, and pass/fail criteria before being accepted as
verification evidence.

## Entry and Exit Criteria

- Entry: code builds/imports, dependencies install from `requirements*.txt`,
  and the relevant automated suite can run.
- Exit for a code change: relevant suite(s) pass, static checks pass on changed
  files, and any affected documentation is updated.
- Exit for a release: all automated suites pass, SRS traceability is reviewed,
  and unresolved hardware or legacy gaps are stated explicitly.

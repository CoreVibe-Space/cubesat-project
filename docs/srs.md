# Software Requirements Specification (SRS)

## 1. Purpose

This minimal SRS defines the baseline requirements for the CubeSat
ground-station, HIL, and simulation software in this repository. Verification
methods and evidence are tracked in `docs/verification_plan.md`.

## 2. Assumptions and Constraints

- Runtime is Python 3.12 on Linux or macOS; dependencies are declared in
  `requirements.txt` and `requirements-dev.txt`.
- Services run in a trusted local/lab network without authentication.
- The OBC firmware is maintained in the `flight-software/cubesat-obc` submodule
  with its own requirements and tests.
- Hardware-dependent behavior requires bench verification beyond automated
  tests.

## 3. Requirements

| ID | Priority | Requirement | Verification |
|----|----------|-------------|--------------|
| SRS-GS-001 | Must | The HIL terminal shall read telemetry from a Pico over serial or generate simulated telemetry, display it, and optionally log it. | `tests/unit/test_cubesat_hil.py`, `test_pico_comm.py`, `test_terminal_ui.py`, `tests/integration/test_protocol.py` |
| SRS-PROTO-001 | Must | The project shall implement the Pico text and binary serial protocols and the HC-12 JSON packet parser with CRC-8 validation. | `tests/unit/test_pico_comm.py`, `tests/integration/test_protocol.py`, `test_hc12_parser.py` |
| SRS-GPS-001 | Must | The realtime pipeline and HIL terminal shall use `GpsHybrid` as the GPS source; `realtime_hil` shall publish GPS positions to `orbital_state`, and `obc_sim` telemetry shall carry GPS fields from orbital state. | `tests/unit/test_gps_data_flow.py`, `test_gps_hybrid.py`, `test_realtime_hil_gps.py`, property tests |
| SRS-NET-001 | Must | The broker shall provide TCP pub/sub on port 5555 with registration, subscription, publish, heartbeat, ACK/NACK responses, and topic isolation. | `tests/unit/test_comms_broker.py`, `tests/integration/test_command_pipeline.py` |
| SRS-BRG-001 | Must | The telemetry bridge shall accept nested `real` and flat telemetry payloads, apply canonical transformation, emit HC-12 packets, and normalize `obc_battery_soc` to integer percent. | `tests/integration/test_telemetry_bridge.py`, `test_bridge_contract.py`, `microservices/tests/test_canonical_transformation.py` |
| SRS-SRV-001 | Must | The telemetry server shall store recent telemetry, parse HC-12 packets, expose the REST/health/metrics endpoints, and serve the dashboard. | `tests/integration/test_telemetry_server.py`, `test_dashboard_ui.py`, `tests/unit/test_telemetrium_commands.py`, `test_telemetrium_gps_fallback.py` |
| SRS-OBC-001 | Should | The OBC simulator shall simulate telemetry, orbital-state consumption, and command handling. | `tests/integration/test_command_pipeline.py`, `tests/unit/test_obc_sim_commands.py` |
| SRS-ORB-001 | Should | Orbital propagation shall share a single Keplerian engine (`KeplerianPropagator`) for `OrbitalSimulator` while preserving the SGP4 and simple propagator APIs. | `tests/unit/test_orbital_propagator.py`, `test_telemetrium_gps_fallback.py` |
| SRS-SIM-001 | Should | The simulator shall provide attitude, magnetic, power, thermal, sensor, interface, logging, and simulator-loop behavior with JSONL log output. | `ground-station/simulation/cubesat-sim/tests/` (59 tests) |
| SRS-OPS-001 | Should | The project shall provide launchers (`start_hil.py`, microservices launcher) and documented configuration/CLI options for starting the stack. | `tests/unit/test_start_hil.py`, `tests/unit/test_launcher.py`, operational check |

## 4. Non-Functional Requirements

- **NFR-001 (Reproducibility)**: a clean checkout shall bootstrap on Python 3.12
  using `scripts/bootstrap.sh` and the declared requirements.
- **NFR-002 (Quality gates)**: changed Python files shall pass black, flake8
  (E9,F63,F7,F82), and `mypy .` as configured.
- **NFR-003 (Safety)**: documentation and code shall not publish internal
  development artifacts, credentials, or private data.

## 5. Traceability Summary

Automated verification evidence for these requirements is summarized in
`docs/verification_plan.md` under "Recorded Verification Results". Hardware
items not covered by automated tests are recorded under "Hardware Verification
Results" in that document and in `docs/verification_report.md`.

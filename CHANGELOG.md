# Changelog

All notable changes to this project are documented in this file. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this
project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-23

First public release under the CoreVibe Space organization.

### Added

- Ground-station stack: HIL terminal, broker, telemetry bridge, telemetry
  server and dashboard, OBC simulator, orbital simulator, ground-station
  server, and service launcher.
- Unified GPS data flow from `GpsHybrid` through the broker `orbital_state`
  topic into OBC telemetry packets.
- `scripts/bootstrap.sh` for reproducible Python 3.12 development setup, with
  complete runtime and development requirement declarations.
- MIT license, third-party notices, security policy, contribution guide, code of
  conduct, issue/PR templates, and module status documentation.
- Tests covering the HIL pipeline, broker, bridge, telemetry server, GPS flow,
  orbital propagators, and simulation models.

### Changed

- Consolidated orbital propagation on `KeplerianPropagator`; the orbital
  simulator reuses it while preserving the SGP4 and simple propagator APIs.
- Telemetry bridge accepts both nested `real` and flat telemetry payloads and
  normalizes `obc_battery_soc` to integer percent.
- Project metadata and repository identity aligned with CoreVibe Space;
  development history was cleaned before publication.

### Fixed

- HC-12 telemetry parsing when a valid CRC is received.
- Realtime HIL `sync` fusion initialization and interval argument handling.
- Launcher viewer registry and `--viewer3d` help text.
- Broker unsubscribe validation, bare exception handling, and orbital state
  locking.
- Ground-station server pass elevation calculation.
- `/dashboard` route now serves the dashboard HTML (previously returned 404).
- Sensor emulator magnetometer readings are scalar floats, fixing JSONL logging
  with `hil_simulator.py --enable-sensors`.
- Realtime HIL now buffers partial broker frames, queues burst commands,
  answers broker heartbeats, reconnects after a lost broker connection, and
  captures only `[CMD]` command responses instead of boot/diagnostic lines.
- Human-readable OBC telemetry now parses `GPS=OK` fix fields (`Lat`, `Lon`,
  `Alt`, `Sats`) plus battery/solar voltage values; the bridge forwards GPS
  satellite counts and battery/solar fields (`b`, `sp`) in HC-12 packets.
- Added an approximate 1S LiPo voltage-to-SoC estimator; the server publishes
  `obc_battery_soc` only for plausible cell readings (2.5–4.35 V) and the
  dashboard no longer falls back to bus voltage for battery voltage/SoC.
- Telemetry server coalesces bridge/broker duplicates for the same OBC
  timestamp; `start_hil.py` refuses to start a second instance sharing the
  broker/serial port.
- Type-checking debt in core modules; optional GUI viewers are explicitly
  excluded from strict scope.

### Removed

- Duplicate `SimulatedOrbit` class from the HIL terminal (replaced by
  `GpsHybrid`).
- Internal planning and agent-workflow artifacts from the published tree and
  history.

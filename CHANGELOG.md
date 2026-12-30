# Changelog

All notable changes to this project are documented in this file. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this
project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Secure Link v1 command console: `GroundStationLink` answers `HELP` locally
  (the OBC has no legacy text HELP when SL1 is ready; commands are CSP binary
  ids) and reports unsupported legacy text commands back to the dashboard as
  `[CMD] SL1 error: ... (send HELP)` instead of failing silently.
- `start_hil.py` SL1 launcher flags: `--sl1-keystore`/`--sl1-state` (required
  together, paths outside git) enable Secure Link v1 for the full
  ground-station stack; `--sl1-direct` targets a direct HC-12 USB-TTL adapter
  instead of the Arduino BRIDGE mode. README quick start updated.
- GroundStationLink SL1 wiring fix: `start()` waits for the Arduino GS MCU
  boot (serial open resets it) and flushes stale banner bytes before sending
  `BRIDGE`; without the delay the command was lost and the sketch stayed in
  legacy mode.
- GroundStationLink SL1 wiring in `realtime_hil.py` (#32/#34): optional
  `--sl1-keystore`/`--sl1-state` (outside git) enables Secure Link v1 over
  the HC-12 serial link. `start()` creates `SecureLinkSession` and sends the
  GS MCU `BRIDGE` command (`--sl1-direct` skips it for a direct USB-TTL
  HC-12 adapter); `send_command()` maps HIL commands (STATUS, MODE, ECHO,
  LOG, REBOOT, GPSS.../raw bytes) to SL1 command packets; `get_latest()`
  feeds raw serial bytes to the KISS/SL1 session and maps decoded telemetry
  into `RealtimeData` (battery_mv, obc_battery_soc, ...); SL1 command
  responses are surfaced as `[CMD] SL1_RESPONSE <hex>`; invalid keys fail
  closed with no legacy fallback. Tests `tests/unit/test_realtime_hil_sl1.py`.
- Ground-station Secure Link v1 over CSP/KISS (#32 in `LucasMed/cubesat-obc`):
  `secure_link.py` implements pure-Python RFC 8439 ChaCha20-Poly1305, CSP v2
  header + CRC-32C (libcsp-compatible, accepts header+payload and payload-only
  CRCs), KISS framing/stream decoder, SL1 envelope build/decrypt with
  HKDF-SHA-256 keys from `sl1_keystore`, persistent GS `boot_id` and per-key_id
  downlink replay state (0600 JSON outside git, fail-closed on save errors),
  command KISS encoder, and 64-byte telemetry payload decoding to dashboard
  fields (`battery_mv`, `vbat_voltage`, `obc_battery_soc`, ...). Tests in
  `tests/unit/test_sl1_secure_link.py` consume the pinned shared vector copy
  `tests/fixtures/secure_link_v1.json` (49 tests with keystore suite).
- SL1 provisioning keystore helper (`ground-station/hil/cubesat-hil/sl1_keystore.py`)
  for Security MVP v1 S1b (#94 in `LucasMed/cubesat-obc`): validates the shared
  provisioning bundle (`sat_id`, `protocol="sl1"`, `key_id`, 32-byte
  non-degenerate PSK), derives the directional SL1 keys with HKDF-SHA-256
  (cross-checked against `secure_link_v1.json`), and imports/exports a local
  keystore JSON (mode 0600, enforced outside any git work tree) supporting up
  to 2 active `key_id`s with explicit primary for rotation. Unit tests in
  `tests/unit/test_sl1_keystore.py`.
- Bench hardware verification report (`docs/verification_report.md`) covering
  HW-01..HW-10, with the verification plan, SRS traceability and README links
  updated (HW-01..HW-07 and HW-10 pass; HW-08 partial; HW-09 planned).
- OBC battery voltage now read from the GPIO26/ADC0 resistor divider (field
  calibrated factor 2.12, accepted inside the 2.5–4.35 V 1S window) with
  INA219 system-bus fallback; `battery_mv`, `vbat_voltage` and
  `obc_battery_soc` were validated with a charged 1S cell (3.96 V, 76 %).
- GS MCU binary-frame resync timeout (20 ms quiet line) so a reset or byte
  loss mid-frame realigns on the next sync word instead of looping on CRC
  failures.

### Fixed

- Telemetry server broker receiver thread reconnects automatically after an
  empty `recv` or socket error, releases broken sockets under a lock, and keeps
  heartbeats alive; dashboard commands and `/api/responses` work after broker
  interruptions.
- Realtime HIL expires cached serial telemetry after 5 s without new data and
  reopens the serial port on device disappearance/identity change or read
  error, without resetting a live port on brief silence.
- GS MCU keeps the `[CMD]` prefix on `POWER_TEST` and `SOLAR_TEST` responses so
  the HIL capture and dashboard display the V/I/P values.
- Test fixture stops the telemetry-server broker receiver thread before
  installing mocks, removing a flaky `send_command` test when no broker runs.

### Changed

- Documentation refreshed for the current hardware/firmware state (README,
  architecture, ICD, operations manual, SDD, testing, verification report and
  plan).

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
- Project metadata and repository identity aligned with CoreVibe Space.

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

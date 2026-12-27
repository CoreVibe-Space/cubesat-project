# Software Design Description (SDD)

## 1. Purpose and Scope

This SDD describes the architecture of the CubeSat ground-station, HIL, and
simulation software in this repository. The OBC firmware lives in the
`flight-software/cubesat-obc` submodule and is designed in its own repository.
The actuator emulator is planned and has no code yet.

## 2. Architectural Overview

The system is a set of Python 3.12 desktop/HIL processes communicating over a
local TCP broker, HTTP, and serial links:

- **HIL terminal** (`ground-station/hil/cubesat-hil/cubesat_hil.py`): reads
  Pico telemetry, drives `GpsHybrid`, terminal UI, optional visualizer, logging.
- **Telemetry server/dashboard** (`telemetrium_server.py` + `dashboard/`):
  Flask REST/Socket.IO server storing the latest 1000 telemetry packets and
  serving the browser dashboard.
- **Broker** (`comms_broker.py`): TCP pub/sub on port 5555 with topics,
  client liveness, and topic subscription tracking.
- **Telemetry bridge** (`telemetry_bridge.py`): subscribes to `telemetry`/`hil`
  topics, applies the single canonical transformation, converts to HC-12 JSON,
  and POSTs to the dashboard server.
- **Simulators** (`obc_sim.py`, `orbital_sim.py`, `gs_server.py`): OBC
  telemetry/commands, orbital state, and ground-station link statistics.
- **Simulation models** (`ground-station/simulation/cubesat-sim`): attitude,
  magnetic, power, thermal, sensor emulation, HIL interface, `hil_simulator`,
  and the `realtime_hil` pipeline merging real/mock telemetry and publishing to
  the broker.
- **Launchers**: `start_hil.py` orchestrates the full stack; `launcher.py`
  manages individual microservices and optional viewers.

Module implementation status (supported, partial, legacy, planned) is kept in
`docs/architecture.md#module-status`.

## 3. Data Flows

### 3.1 Telemetry to dashboard

1. HIL terminal, `realtime_hil.py`, or `obc_sim.py` publishes telemetry to the
   broker on topic `telemetry`.
2. `telemetry_bridge.py` transforms nested `real` or flat payloads through
   `transform_to_canonical()` (single path; renames fields, converts radians
   to degrees, flattens OBC `sensors`, maps `battery_soc`).
3. The bridge builds an HC-12 packet (`_convert_to_hc12_standalone`) and
   POSTs `{"packet": "[JSON]...", "obc_battery_soc": <int>, "is_real_hardware": ...}`
   to `/api/telemetry`.
4. `telemetrium_server.py` parses the HC-12 packet (CRC-8), stores it, and the
   dashboard polls `/api/latest`. If the OBC GPS is invalid, the server can add
   propagator GPS coordinates without modifying the stored OBC packet.

### 3.2 Unified GPS pipeline

`GpsHybrid` is the sole GPS source in `realtime_hil` and the HIL terminal. Its
`GpsHybrid.get_position(t)` returns `GpsData(lat, lon, alt_m, utc_time, valid,
source)`, using real GPS updates when fresh and `CircularOrbit` otherwise.
`realtime_hil.BrokerPublisher.publish()` receives `gps_lat`/`gps_lon` and
publishes an `orbital_state` message; `obc_sim` consumes `orbital_state` and
maps `latitude`/`longitude`/`altitude` into `TelemetryPacket` GPS fields.

### 3.3 Commands

`/api/command` → server → broker topic `commands` → OBC/HIL consumer; responses
return on `command_responses` and are exposed via `/api/responses` and
Socket.IO `command_response` events.

## 4. Design Decisions

- **Canonical telemetry transform**: a single function in
  `telemetry_bridge.py` normalizes all sources; producers should emit canonical
  field names.
- **GPS single source**: `GpsHybrid` replaces the removed duplicate
  `SimulatedOrbit`; `CircularOrbit` is the only orbit model for GPS.
- **Consolidated orbital propagation**: `KeplerianPropagator` in
  `orbital_propagator.py` is shared by `OrbitalSimulator`. The SGP4
  `OrbitalPropagator` and `SimpleOrbitalPropagator` remain available with
  stable APIs; SGP4 is not wired into the default simulator.
- **Legacy modules kept**: viewers, `cubesat_full_sim.py`, `comms_hil.py`,
  `rf_simulator.py`, and legacy viewers are retained for reference and
  documented as legacy rather than deleted.
- **Local trust model**: broker, REST API, and dashboard have no
  authentication and are intended for a trusted lab network.
- **Battery normalization**: `obc_battery_soc` from telemetry is normalized
  into integer percent (accepting `0-1` fractions or `0-100` values) before
  being sent to the dashboard server.
- **Battery sensing**: the OBC firmware reads the 1S cell through the
  GPIO26/ADC0 divider (field-calibrated factor 2.12, accepted in the
  2.5–4.35 V window) and falls back to the INA219 0x40 system-bus voltage
  when the divider reading is absent, floating, or outside that window.

## 5. Concurrency and Error Handling

- Broker uses per-client threads, a receive loop, an `RLock`, TTL-based stale
  client cleanup, and periodic heartbeats.
- Telemetry server uses locks around its store and orbital state; its broker
  receiver thread reconnects with backoff, drops broken sockets under a lock,
  and keeps sending heartbeats; it falls back to polling if Socket.IO is
  unavailable.
- `realtime_hil` expires stale serial telemetry after 5 s without new bytes
  and reopens the serial port when the device node disappears/changes identity
  or the handle raises a read error (without resetting a live port on brief
  silence).
- Bridge reconnects on connection loss and logs invalid JSON/parse errors
  without crashing the loop.
- Simulators signal handling shuts down loops gracefully. Hardware-dependent
  paths must be validated separately (see `docs/verification_plan.md`).

## 6. Known Limitations

- Hardware bench verification (2026-12-27) passed HW-01..HW-07 and HW-10;
  HW-08 live NEO-7M NMEA reception is partial (cached fix; module stops
  streaming) and HW-09 (actuator emulator) is planned. See
  `docs/verification_report.md`.
- Optional viewers and legacy modules lack dedicated integration tests.
- The GUI viewer modules carry explicit mypy-ignore typing debt.
- No authentication/TLS on local services; not intended for untrusted networks.

## 7. Traceability

Requirements are listed in `docs/srs.md`; verification methods and evidence are
in `docs/verification_plan.md`; interfaces are in `docs/icd.md`.

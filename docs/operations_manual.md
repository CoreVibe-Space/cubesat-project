# Operations Manual

Operational procedures for running and maintaining the CubeSat ground-station
and simulation stack.

## 1. Prerequisites

- Python 3.12 (`.venv` created by `scripts/bootstrap.sh`)
- Git with submodule support (for `flight-software/cubesat-obc`)
- Optional: Pico 2W, USB serial adapter, HC-12 radio link, display/GUI libraries

```bash
git clone --recurse-submodules https://github.com/CoreVibe-Space/cubesat-project.git
cd cubesat-project
./scripts/bootstrap.sh
```

## 2. Processes and Ports

| Component | Entry point | Default port |
|-----------|-------------|--------------|
| Message broker | `comms_broker.py` (via launcher/start_hil) | TCP 5555 |
| Telemetry server/dashboard | `ground-station/hil/cubesat-hil/telemetrium_server.py` | HTTP 5000 |
| 3D viewer (Plotly/Dash) | `launcher.py --viewer3d` | 8050 |
| HIL terminal | `ground-station/hil/cubesat-hil/cubesat_hil.py` | serial device |
| HIL simulator | `ground-station/simulation/cubesat-sim/hil_simulator.py` | serial or stub |
| Realtime HIL pipeline | `ground-station/simulation/cubesat-sim/realtime_hil.py` | serial or mock |

The broker and dashboard bind to localhost/default interfaces and have no
authentication; run them only in a trusted lab network.

## 3. Starting the Stack

### Full environment with `start_hil.py`

```bash
.venv/bin/python start_hil.py --hil-mock
```

`start_hil.py` starts the broker, telemetry server, bridge, and realtime HIL in
mock mode, writing per-service logs to the `--log-dir` directory (default
`logs/`). Options: `--port`, `--orbital`, `--viewer3d`, `--viewer3d-port`,
`--server-port`, `--hil-mock`, `--log-dir`.

Without `--hil-mock`, it uses `--port` for the ground-station serial link.
The dashboard URL is printed on startup (default
`http://localhost:5000/dashboard`); if the preferred port is busy, the next
free port is selected.

### Microservices launcher

```bash
cd ground-station
../.venv/bin/python -m microservices.launcher --all
```

Flags: `--all`, `--broker`, `--obc`, `--orbital`, `--gs`, `--viewer`,
`--viewer3d`, `--viewer3d-port`, `--broker-host`, `--broker-port`, `-v`.
The launcher starts the selected services and waits in the foreground; use
Ctrl+C to stop them.

### Standalone components

```bash
# Dashboard/telemetry server only
cd ground-station/hil/cubesat-hil
../../../.venv/bin/python telemetrium_server.py --port 5000

# HIL terminal (simulation)
python cubesat_hil.py --sim

# HIL simulator with JSONL log
cd ../../simulation/cubesat-sim
../../../.venv/bin/python hil_simulator.py --scenario detumble --duration 60 --log run.jsonl

# Realtime pipeline publishing to the broker
../../../.venv/bin/python realtime_hil.py --mock --publish --duration 30
```

The telemetry bridge runs with `ground-station/microservices/telemetry_bridge.py`
(flags: `--broker`, `--broker-port`, `--dashboard`).

## 4. Health Checks and Observability

With the server running:

```bash
curl http://localhost:5000/api/health
curl http://localhost:5000/api/metrics
curl http://localhost:5000/api/latest
```

- `/api/health` returns `{"status":"healthy"}`.
- `/api/latest` returns the newest telemetry packet (or an error when no
  telemetry has arrived).
- The dashboard polls `/api/latest` once per second; its console shows link
  state and command responses.
- Service logs: `start_hil.py` writes `logs/<service>_<timestamp>.log`; the
  HIL terminal writes `cubesat_hil_<timestamp>.log` when `--log` is used;
  telemetry JSONL logs are written where `--log` points.

## 5. Routine Operations

- **Start** services in dependency order: broker → telemetry server → bridge
  → HIL/realtime source → optional viewers. `start_hil.py` with `--orbital`
  enables the orbital propagator for GPS fallback.
- **Stop** with Ctrl+C; the broker, bridge, server, and launcher install signal
  handlers for graceful shutdown. If a process does not exit, terminate the
  child processes shown in the launcher output.
- **Logs** are local artifacts (ignored by git). Remove or archive old
  `.jsonl` and `.log` files as needed; they can grow during long simulations.
- **Port conflicts**: change `--server-port`, `--viewer3d-port`, or
  `--broker-port`; `start_hil.py` selects the next free dashboard port
  automatically. On macOS, AirPlay Receiver occupies port 5000 by default: use
  `--server-port` (or the port printed by `start_hil.py`) and open
  `http://localhost:<port>/dashboard`.
- **Serial link resets or CRC diagnostics**: keep a single owner of the serial
  port. Running a second stack or opening the port in another monitor toggles
  DTR/reset on the ground-station MCU and can produce `[CRC FAIL]` diagnostics
  and brief telemetry/command interruptions. `start_hil.py` takes a local
  single-instance lock and refuses to start a second stack. The GS MCU sketch
  has a 20 ms frame-resync timeout, and `realtime_hil` expires stale telemetry
  after 5 s and reopens the port after a device replug/read error; still close
  external monitors (Arduino IDE serial monitor, `minicom`) while the stack is
  running.
- **Battery voltage / EPS (2026-12-27)**: the OBC reads the 1S cell through the
  GPIO26/ADC0 divider (field-calibrated factor 2.12; accepted inside the
  2.5–4.35 V window) and falls back to the INA219 0x40 system-bus voltage when
  the divider reading is absent or outside that window. A 1S cell below 3.0 V
  reports energy EMERGENCY and forces SAFE; charge it above 3.6 V and power
  cycle to clear the critical fault. Recalibrate the factor with a simultaneous
  DMM reading at the cell and GP26 if the divider changes. A `battery_mv` of
  7600 mV right after boot is the startup placeholder until the first EPS tick.
- **Firmware flashing**: build the submodule (`cubesat-obc` README) and flash
  the Pico 2W in BOOTSEL mode with
  `picotool load build_pico/src/cubesat_obc_pico.uf2` followed by
  `picotool reboot` (the plain firmware UF2 at slot A works with the existing
  bootloader; `cubesat_obc_combined.uf2` is the drag-and-drop alternative).
  Flash the GS MCU (Arduino Nano/CH340, old bootloader) with
  `arduino-cli upload -p /dev/cu.usbserial-1120 \
  --fqbn arduino:avr:nano:cpu=atmega328old \
  examples/arduino_ground_station/ground_station`
  from `flight-software/cubesat-obc` with the stack stopped.

## 6. Troubleshooting

| Symptom | Checks |
|---------|--------|
| Dashboard page does not load | Confirm `telemetrium_server.py` is running and the port is free; check `/api/health`. |
| No telemetry on dashboard | Verify broker is listening on 5555, bridge connected (`--dashboard` points at the right server), and `realtime_hil.py --publish` is running. |
| Serial port cannot open | Check cable/driver/permissions; use `--sim`/`--mock` or `--list-ports`. |
| `--viz` fails | Optional GUI dependencies are missing; run without `--viz`. |
| Viewer 3D port busy | Pass `--viewer3d-port <port>` or let `start_hil.py` choose a free port. |
| GPS values missing/invalid | Ensure the broker/orbital path is running (or use `--orbital` / `--mock`); simulated fallback uses `GpsHybrid`. On the bench, NEO-7M NMEA may stop streaming (check antenna/power; OBC logs `[gps_task] GPS no data timeout`). |
| Dashboard commands show no responses | Check server log for `Command published: <cmd>`, HIL log for `[GS] Command sent: <cmd>`, and that telemetry is fresh (OBC online). `/api/responses` lists captured `[CMD] ...` lines; the server broker receiver reconnects automatically (stack restart after broker restart). `POWER_TEST`/`SOLAR_TEST` require the GS sketch with `[CMD]` prefixes. |
| GS MCU prints `[CRC FAIL]` continuously after a reset | Flash the GS sketch with the 20 ms frame-resync timeout (submodule `e348039` or later); keep the port single-owner. |
| Telemetry stale after USB replug | Wait ~5 s; `realtime_hil` logs `[GS] Link stale` then `[GS] Serial port reopened` and resumes. If another program owns the port, close it. |
| `battery_mv` = 7600 mV at boot | Startup placeholder until the first EPS tick; if it persists, check the ADC/I2C init and firmware build (`adc_init` fix in submodule `5c488f7`). |

## 7. Backup, Updates, and Recovery

- Track the repository with git; use feature branches and pull requests for
  changes. Re-run `./scripts/bootstrap.sh` after dependency updates.
- Configuration lives in code/CLI flags (`config.py` holds defaults); there is
  no database. Telemetry logs are the only runtime state and can be deleted.
- On a failed update, revert the commit and re-run the test suites in
  `docs/testing.md`.
- Docker: `docker build -t cubesat-project .` produces a Python 3.12 image whose
  default command runs the root test suite; use it for CI-style checks rather
  than as a long-running service image.

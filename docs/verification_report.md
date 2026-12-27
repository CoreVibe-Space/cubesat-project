# Hardware Verification Report

Date: 2026-12-27
Scope: bench hardware-in-the-loop verification of the ground station and OBC
serial/radio interface (items HW-01 to HW-10 of
[verification_plan.md](verification_plan.md)).

## Environment

| Component | Detail |
|-----------|--------|
| Host | macOS, Python 3.12.16 in `.venv` |
| Parent repository | `CoreVibe-Space/cubesat-project` `b969acc` (includes realtime HIL fixes #10, #11 and #14) |
| OBC | Raspberry Pi Pico 2W on native USB `/dev/cu.usbmodem111401` at 115200 8N1 |
| OBC firmware | `cubesat-obc` firmware running on the Pico 2W; exact build commit was not read back from the device |
| Ground station MCU | Arduino Nano (CH340) on `/dev/cu.usbserial-1120` at 9600 8N1 |
| GS MCU sketch | `flight-software/cubesat-obc/examples/arduino_ground_station/ground_station` at submodule `e348039` (flashed 2026-12-27, old bootloader), including the frame-resync fix |
| Radio link | HC-12 modules on OBC UART1 and GS MCU; binary telemetry frames `[0xAA][0x55][64-byte packet]` |

Raw session logs were captured locally under `logs/` (not committed). Commands
below are excerpted for reproducibility; hardware revision, firmware identity,
commands, observed output and pass/fail criteria follow the evidence rules of
the verification plan.

## Results

| ID | Result | Evidence |
|----|--------|----------|
| HW-01 | PASS | 60 s capture on `/dev/cu.usbmodem111401` (115200 8N1): 321 lines total, 60 `[telemetry]` lines, 60/60 parsed by `protocol.TelemetryPacket.from_text`, 0 parse errors. First/last sample span 59.2 s (1 Hz). OBC reports `mode=3`, `flags=0x1F`, temp 30.6 -> 30.9 C, `batt=4464mV`, `bus=4464..4472mV`. Log: `logs/hw01_pico_usb_20261227.log`. |
| HW-02 | PASS | Command through the full stack: `POST /api/command {"command":"STATUS"}` -> `/api/responses` within 1 s returned `[CMD] SYSTEM: mode=NOMINAL energy=NOMINAL imu=OK temp=OK mag=OK`, `[CMD] GPS: v=1 lat=-34.78072 lon=-58.28851 alt=20.9 s=4 hdop=2.3`, `[CMD] POST: boot=2 reason=POWER_ON pass=8/10`. GS MCU echoed `-> Enviado: STATUS`. Flight mode stayed NOMINAL (no mode change attempted). Text commands use the OBC UART1 interface, not the Pico USB debug port. |
| HW-03 | PASS | GS MCU boots with `=== Ground Station Ready (Binary Protocol) ===` and command list; sending `STATUS` returns `-> Enviado: STATUS`. |
| HW-04 | PASS | OBC binary frames decoded by the GS MCU into valid text lines (e.g. `>Mode=3 Roll=0.0 Pitch=0.0 Yaw=-1.5 IMU=OK Temp=30.2C Hum=34.4% ...`). Stack parser metrics: `parser_crc_errors=0`, `parser_errors=0`, `success_rate=100.0` over 5681 parsed samples (11362 packets received/stored). Frame-resync validation after flashing `e348039`: resets 10/30/50 ms into a frame each recovered to 5/5 valid frames with 0 CRC FAIL; a DTR pulse 30 ms into a frame produced banner + 3 valid frames in 5 s with 0 CRC FAIL. |
| HW-05 | PASS | `start_hil.py --port /dev/cu.usbserial-1120 --server-port 5001`: `/api/latest` returned `is_real_hardware=true`, `gps_source=obc`, sats 4, `gps_fix=2` (at 4+ sats), lat/lon -34.78072/-58.28851, alt 20.9 m, temp 30.9 C, humidity 31.3 %, voltage/battery 4468 mV, solar voltage 3396 mV, sun 0.64/0.57, `mission_phase=3`, `flags=18`; values updated continuously and `/api/telemetry` stored them. |
| HW-06 | PASS (HTTP/API) | `/dashboard` 200, `/static/css/dashboard.css` 200, `/static/js/dashboard.js` 200; command console path (`/api/command` + `/api/responses`) returned real OBC responses (see HW-02). Visual layout/browser rendering was not manually inspected. |
| HW-07 | PASS | Physical unplug/replug of the GS USB adapter while the stack was running: HIL logged `[GS] Link stale: no telemetry for >5s` and then `[GS] Serial port reopened on /dev/cu.usbserial-1120` + `[GS] Init complete (TLMFMT=JSON)`; telemetry resumed automatically (`recv_age` < 0.1 s) with parser success 100% (`parser_crc_errors=0`, `parser_errors=0`) and stored timestamps increasing with no duplicates across the outage gap. Covered by `realtime_hil` port-identity/read-error reopen detection (`b969acc`) and stale-expiry tests (#10, #11). Broker/bridge reconnect paths remain covered by automated tests. Single-owner note: when another process (e.g. the Arduino IDE serial monitor) took the port, the stack stopped publishing fresh telemetry and logged one stale warning; it recovered after the port was freed. |
| HW-08 | PARTIAL | GPS data reaches the pipeline: `gps_valid=1`, `gps_source=obc`, sats 4, lat/lon/alt in telemetry and `[CMD] GPS: v=1 ... s=4 hdop=2.3`. `[CMD] GPS stats: rx=184, chksum_err=122, parse_err=0, fix_valid=21, fix_invalid=6, overflow=0`: NMEA sentences arrive but ~66% fail checksum, and the OBC debug port repeatedly logs `[gps_task] GPS no data timeout (N)`; no live `$GPRMC ... A` capture was obtained, so the valid fix appears to be cached. |
| HW-09 | BLOCKED | Actuator emulator is declared planned with no firmware/hardware in the repository. |
| HW-10 | PARTIAL | 3D viewer: `python -m microservices.launcher --viewer3d --viewer3d-port 8050 --broker-port 5555` (from `ground-station/`) listens on 8050, returns HTTP 200 and logs `Connected to broker at 127.0.0.1:5555`. 2D viewer (`--viewer`, arcade window) was not exercised in a non-interactive session. |

## Power / battery observation

With the real hardware stack, `battery_mv` matches the bus voltage
(4452..4468 mV) and `vbat_voltage` is ~4.44..4.47 V, above the 1S LiPo range;
`obc_battery_soc` is therefore `None` by design. This matches the audited
finding that the divider input still senses the boost rail instead of the
1S cell. Physical rewiring of the divider to the cell side and a DMM-based
recalibration remain pending.

## Automated checks

| Check | Result |
|-------|--------|
| Root suite (`python -m pytest tests/ -q --no-cov`) | 641 passed, 10 skipped |
| `mypy .` | clean (88 source files) |
| `black --check`, `flake8 --select=E9,F63,F7,F82` | clean on changed files |
| CI `main` runs `52138269862` (`0a8aa43`) and `52143948161` (`b969acc`) | success: lint, test-ground-station, test-microservices, test-simulation, test-cubesat-sim, actuator-emulator-doc-check, submodule-check, build-docker |

## Pending items

- HW-08: confirm live NEO-7M NMEA reception (fix the high checksum-error rate /
  antenna/sky) and the `[gps_task] GPS active after ...` transition.
- HW-10: smoke-check the 2D arcade viewer (`--viewer`) on a desktop session.
- Battery divider: move the sense input to the 1S LiPo cell before the boost
  converter, recalibrate `eps_hal.c`, and repeat the battery telemetry check.
- Read and record the exact `cubesat-obc` firmware build from the Pico boot
  banner during the next flash.

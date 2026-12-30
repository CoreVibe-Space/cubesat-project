# CubeSat HIL Terminal

Hardware-in-the-loop terminal for the CubeSat OBC. It reads telemetry from the
Pico 2W over USB serial (or generates simulated telemetry), displays a terminal
UI, optionally opens a 3D visualizer, and can write a timestamped log file.

## Files

- `cubesat_hil.py` — entry point and main loop
- `pico_comm.py` — serial communication with the Pico
- `protocol.py` — text/binary telemetry and command protocol
- `protocol_binary.py` — binary framing (`0xEB` sync, CRC-16/CCITT)
- `protocol_hc12.py` — HC-12 JSON packet schema and CRC-8
- `sl1_keystore.py` — SL1 provisioning bundle validation, HKDF key
  derivation, and local keystore import/export (up to 2 active `key_id`s)
- `secure_link.py` — Secure Link v1 protocol over CSP/KISS (ChaCha20-Poly1305,
  CSP v2 + CRC-32C, KISS framing/stream decoder, persistent GS state and
  telemetry payload decoding)
- `gps_hybrid.py` — `GpsHybrid` real/simulated GPS source (`CircularOrbit`)
- `terminal_ui.py` — terminal rendering and input
- `visualizer.py` — optional `--viz` visualizer (matplotlib recording /
  optional PyVista window)
- `telemetrium_server.py` — REST/WebSocket dashboard server
- `dashboard/` — browser dashboard assets

## Requirements

Python 3.12 and the repository requirements (see the root `README.md`):

```bash
./scripts/bootstrap.sh
```

## Usage

Run from this directory:

```bash
python cubesat_hil.py [options]
```

### Options

| Flag | Description |
|------|-------------|
| `--port PORT` | Serial port for the Pico (auto-detected when omitted) |
| `--sim` | Run in simulation mode without a Pico |
| `--viz` | Enable the optional 3D visualizer |
| `--log` | Enable logging to a timestamped file |
| `--no-gps` | Force simulated GPS |
| `--time-accel FLOAT` | Time acceleration factor for simulation (default `600`) |

Examples:

```bash
# Simulation, no hardware
python cubesat_hil.py --sim

# Real Pico on macOS or Linux
python cubesat_hil.py --port /dev/cu.usbmodem111401
python cubesat_hil.py --port /dev/ttyACM0 --viz

# Simulation with logging and faster time
python cubesat_hil.py --sim --log --time-accel 100
```

If the Pico cannot be opened, the terminal logs a warning and falls back to
simulation mode.

## GPS

`GpsHybrid` provides the satellite position. In simulation or with `--no-gps`
it generates a circular orbit around the configured ground-station location;
with real hardware it can use GPS updates reported by the Pico and falls back
to simulated positions when no fresh fix is available.

## Dashboard server

The telemetry server and browser dashboard are started separately:

```bash
python telemetrium_server.py --port 5000
```

Open `http://localhost:5000/dashboard`. The server exposes the REST API
documented in `docs/icd.md`.

## Logs

The terminal writes log output to a timestamped `cubesat_hil_*.log` file in the
current directory. Generated logs are local artifacts and should not be
committed.

## Tests

From the repository root:

```bash
.venv/bin/python -m pytest tests/unit/test_cubesat_hil.py \
  tests/unit/test_pico_comm.py tests/unit/test_terminal_ui.py \
  tests/unit/test_gps_hybrid.py tests/integration/test_protocol.py
```

## Troubleshooting

- **No serial port found**: check the USB cable, driver, and permissions
  (on Linux, add your user to the `dialout` group), or use `--sim`.
- **Visualizer does not open**: `--viz` depends on optional GUI packages; the
  terminal still runs without it.
- **Serial fallback**: if the Pico disconnects during startup, the terminal
  enters simulation mode and reports it in the log.


## Secure Link v1 over HC-12 (bench HIL)

1. Provision the OBC with the bundle (`LucasMed/cubesat-obc/scripts/provision.py`).
2. Import the same bundle into a GS keystore outside the repo
   (`sl1_keystore.py`) and choose a state file path outside the repo.
3. Put the Arduino GS sketch into raw passthrough mode by sending `BRIDGE`
   over USB serial (reset/power-cycle to exit), or connect the HC-12 directly
   with a 3.3 V USB-TTL adapter (`--sl1-direct`).
4. Run:
   `python ground-station/simulation/cubesat-sim/realtime_hil.py --gs --port <serial> --sl1-keystore <ks.json> --sl1-state <state.json>`
   (add `--sl1-direct` for direct HC-12). `send_command()` accepts HIL command
   names or raw command packet bytes; decoded telemetry feeds the dashboard
   fields (`battery_mv`, `vbat_voltage`, `obc_battery_soc`, ...).

### SL1 command set (dashboard / `send_command`)

When SL1 is ready the OBC ignores legacy text commands (`HELP`, `POWER_TEST`,
`SETTIME`, `TLMFMT=JSON`, ...); commands are CSP binary ids (`CMD_*` in the
OBC `include/command_task.h`) inside encrypted envelopes. The GS maps these
text names:

| Text command | CSP id | Notes |
| --- | --- | --- |
| `STATUS` | 6 | system status |
| `FAULTS` | 7 | highest fault level |
| `GPS` / `GPSSTATS` | 5 | GPS fix + stats |
| `TELEMETRY_REQ` / `TELEMETRY` | 8 | request immediate telemetry |
| `ECHO <text>` | 1 | echo payload |
| `MODE=<0-5\|NAME>` | 3 | BOOT/SAFE/DETUMBLE/NOMINAL/DIAGNOSTIC/PAYLOAD |
| `LOG [n]` | 9 | 1..16 (default 8) |
| `DEPLOY` | 13 | deploy sequence |
| `RESETGPS` | 11 | reset GPS stats |
| `REBOOT` | 2 | reboot OBC |

`HELP` is answered locally by the GS (lists the table); unsupported text
commands return `[CMD] SL1 error: ... (send HELP)`. Other CSP commands
(`PAYLOAD_CAPTURE` 4, `SENSOR_RESET` 10, `TELEMETRY_DUMP` 12, `FW_*` 20..25)
require raw packet bytes via `send_command(bytes([id, ...]))`. Responses
surface as `[CMD] SL1_RESPONSE <hex>`.

# CubeSat Project

[![CI](https://github.com/CoreVibe-Space/cubesat-project/actions/workflows/ci.yml/badge.svg)](https://github.com/CoreVibe-Space/cubesat-project/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/Python-3.12-blue)

Ground-station software, hardware-in-the-loop (HIL) testing, and simulation
tooling for CubeSat missions, maintained by **CoreVibe Space**
([github.com/CoreVibe-Space](https://github.com/CoreVibe-Space)).

> **Status:** early public release (`v0.1.0`). The ground-station stack and
> simulation models are usable in a lab environment. Bench hardware
> verification on 2026-12-27 passed HW-01..HW-07 and HW-10 (Pico 2W USB,
> Arduino Nano GS MCU + HC-12, full stack, command responses and viewers);
> HW-08 (live GPS NMEA) is partial and HW-09 (actuator emulator) is planned.
> See the [hardware verification report](docs/verification_report.md) and the
> [module status](docs/architecture.md#module-status) table for the real
> state of each component.

## Scope

- **Flight software (`flight-software/cubesat-obc`)** — FreeRTOS-based OBC
  firmware for the Raspberry Pi Pico 2W, maintained in its own repository and
  included as a git submodule.
- **Ground station (`ground-station/`)** — HIL terminal, TCP broker, telemetry
  bridge and dashboard server, OBC/orbital/ground-station simulators, and
  visualization tools.
- **Simulation (`ground-station/simulation/`)** — attitude, power, thermal and
  magnetic models, the HIL simulator, and realtime HIL fusion pipeline.
- **Actuator emulator (`flight-software/actuator-emulator/`)** — planned; no
  code yet (see its README).

Legacy modules are kept and documented as legacy; they are not removed from the
repository. See [docs/architecture.md](docs/architecture.md#module-status).

## Repository Structure

```text
cubesat-project/
├── flight-software/
│   ├── cubesat-obc/           # Submodule: OBC firmware (separate repo)
│   └── actuator-emulator/     # Planned (README only)
├── ground-station/
│   ├── hil/cubesat-hil/       # HIL terminal, dashboard server, protocols
│   ├── microservices/         # Broker, bridge, OBC/orbital/GS sims, viewers
│   └── simulation/
│       ├── cubesat-sim/       # HIL simulator and models
│       └── ...                # RF/comms/ground-station legacy modules
├── tests/                     # Unit, integration and property tests
├── docs/                      # Architecture, ICD, SRS, SDD, ops, testing, V&V
├── scripts/                   # Bootstrap, build, deploy, test helpers
├── start_hil.py               # Full HIL environment launcher
├── pyproject.toml
└── requirements*.txt
```

## Quick Start

Requirements: Python 3.12, a C toolchain only if you build the firmware
submodule, and optional hardware (Pico 2W, serial adapter). Linux and macOS are
supported.

```bash
git clone --recurse-submodules https://github.com/CoreVibe-Space/cubesat-project.git
cd cubesat-project
./scripts/bootstrap.sh          # creates .venv and installs requirements
```

### HIL terminal (simulation mode, no hardware)

```bash
cd ground-station/hil/cubesat-hil
../../../.venv/bin/python cubesat_hil.py --sim
```

Real hardware: `python cubesat_hil.py --port /dev/ttyACM0` (use `--no-gps` to
force simulated GPS, `--viz` for the optional visualizer, `--time-accel` for
simulation speed).

### HIL simulator

```bash
cd ground-station/simulation/cubesat-sim
../../../.venv/bin/python hil_simulator.py --scenario detumble --duration 60 --log run.jsonl
```

### Full ground-station stack

```bash
# Starts broker, telemetry server, bridge, and realtime_hil (mock mode)
.venv/bin/python start_hil.py --hil-mock
```

Real hardware with Secure Link v1 (provisioned OBC + local keystore/state
outside the repo, mode 0600):

```bash
# Arduino GS sketch in BRIDGE mode (launcher sends BRIDGE automatically):
.venv/bin/python start_hil.py --port /dev/cu.usbserial-1120 \
  --sl1-keystore ~/secure/gs_keystore.json \
  --sl1-state ~/secure/gs_state.json

# Direct USB-TTL adapter on the HC-12 (no Arduino sketch): add --sl1-direct
```

The dashboard is served at `http://localhost:5000/dashboard` by default
(`--server-port` selects another port; if the port is busy — for example macOS
AirPlay Receiver on 5000 — `start_hil.py` picks the next free port and prints
the URL). The microservices launcher can also be run directly from
`ground-station/`:

```bash
cd ground-station
../.venv/bin/python -m microservices.launcher --all
```

### Dashboard server only

```bash
cd ground-station/hil/cubesat-hil
../../../.venv/bin/python telemetrium_server.py --port 5000
```

See [docs/operations_manual.md](docs/operations_manual.md) for service
orchestration, logs, and troubleshooting, and [docs/icd.md](docs/icd.md) for
the broker, REST, HC-12, and serial interfaces.

## Testing

```bash
.venv/bin/python -m pytest tests/                                  # root suite
(cd ground-station/simulation/cubesat-sim && ../../../.venv/bin/python -m pytest tests)
(cd ground-station/simulation && ../../.venv/bin/python -m pytest tests)
(cd ground-station/microservices && ../../.venv/bin/python -m pytest tests)
```

Static checks:

```bash
.venv/bin/black --check <files>
.venv/bin/flake8 . --select=E9,F63,F7,F82
.venv/bin/mypy .
```

See [docs/testing.md](docs/testing.md) for test layout and
[docs/verification_plan.md](docs/verification_plan.md) for V&V evidence.

## Documentation

- [Architecture and module status](docs/architecture.md)
- [Operations manual](docs/operations_manual.md)
- [Interface Control Document (ICD)](docs/icd.md)
- [Software Design Description (SDD)](docs/sdd.md)
- [Software Requirements Specification (SRS)](docs/srs.md)
- [Testing strategy](docs/testing.md)
- [Verification and validation plan](docs/verification_plan.md)
- [Hardware verification report](docs/verification_report.md)
- [Reaction wheel bench wiring (3× L298N + N20)](docs/reaction-wheel-l298n-wiring.md)
- [Security policy](SECURITY.md)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)
- [Third-party notices](THIRD_PARTY_NOTICES.md)

## License

MIT License — see [LICENSE](LICENSE) and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

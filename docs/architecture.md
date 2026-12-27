# CubeSat Project Architecture

## Overview

The CubeSat project implements a complete mission simulation and testing framework for a CubeSat satellite. The system is divided into three main components:

1. **Flight Software (OBC)**: FreeRTOS-based firmware running on Raspberry Pi Pico 2W
2. **HIL Interface**: Ground station software for hardware-in-the-loop testing
3. **Simulation**: Orbit and attitude dynamics simulator

## System Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     Ground Station                              │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌─────────────────┐    ┌─────────────────────────────────┐     │
│  │  HIL Terminal   │    │     Simulation Engine           │     │
│  │  (Python/GTK)   │    │  (Attitude + Orbit Dynamics)    │     │
│  └────────┬────────┘    └────────────────┬────────────────┘     │
│           │                              │                      │
│           └───────────┬──────────────────┘                      │
│                       │                                         │
│              ┌────────▼────────┐                                │
│              │  Protocol Layer │                                │
│              │  (Serial/UDP)   │                                │
│              └────────┬────────┘                                │
└───────────────────────┼─────────────────────────────────────────┘
                        │
                        ▼
┌───────────────────────────────────────────────────────────────────┐
│                    Flight Software (OBC)                          │
├───────────────────────────────────────────────────────────────────┤
│  ┌───────────┐  ┌─────────┐  ┌─────────┐   ┌─────────────────┐    │
│  │   ADCS    │  │  Power  │  │  Comms  │   │    GPS          │    │
│  │ (Attitude)│  │(Battery)│  │ (Radio) │   │   (NMEA)        │    │
│  └───────────┘  └─────────┘  └─────────┘   └─────────────────┘    │
│                                                                   │
│  ┌───────────────────────────────────────────────────────────┐    │
│  │                    FreeRTOS Kernel                        │    │
│  └───────────────────────────────────────────────────────────┘    │
└───────────────────────────────────────────────────────────────────┘
```

## Components

### Flight Software (`flight-software/cubesat-obc`)

The on-board computer runs on a Raspberry Pi Pico 2W with the following modules:

- **ADCS**: Attitude Determination and Control System
- **Power**: Battery monitoring and power management. Battery voltage is read
  from the GPIO26/ADC0 resistor divider (field-calibrated factor 2.12, accepted
  inside the 2.5–4.35 V 1S LiPo window) with fallback to the INA219 0x40
  system-bus voltage in `src/drivers/eps_hal.c`; `battery_mv`/`vbat_voltage`
  and `obc_battery_soc` follow the 1S cell when the divider reading is valid.
- **Comms**: Radio communication via CSP protocol
- **GPS**: NMEA-compatible GPS module

### HIL Interface (`ground-station/hil`)

Python-based terminal application providing:

- Real-time telemetry visualization
- 3D attitude visualization (PyVista)
- Command interface for flight mode control
- GPS hybrid mode (real + simulated)
- Data logging to CSV/JSON

### Simulation (`ground-station/simulation`)

Python-based simulator providing:

- Orbital mechanics (Keplerian elements)
- Attitude dynamics (quaternion-based)
- Magnetic field model (IGRF-13 or dipole approximation)
- Disturbance torques (gravity gradient, solar radiation pressure)

## Communication Protocol

### Packet Structure

```
[0xAA 0x55] [TYPE] [LENGTH] [PAYLOAD...] [CHECKSUM]
```

- **Header**: 0xAA 0x55 (2 bytes)
- **Type**: Message type (1 byte)
- **Length**: Payload length (1 byte)
- **Payload**: Data (0-255 bytes)
- **Checksum**: XOR of all previous bytes (1 byte)

### Message Types

| Type | Direction | Description |
|------|-----------|-------------|
| 0x01 | Pico → PC | Telemetry packet |
| 0x02 | PC → Pico | Command packet |
| 0x03 | Bidirectional | Ack/Nack response |
| 0x04 | Pico → PC | GPS data |
| 0x05 | PC → Pico | Mode change request |

## Data Flow

1. **Telemetry Flow**:
   - OBC sensors → Serial → HIL Parser → UI/Logger
   
2. **Command Flow**:
   - User → HIL CLI → Serial → OBC Command Handler

3. **Simulation Flow**:
   - Simulator → HIL Interface → OBC (in loopback mode)

## Technology Stack

| Component | Technology |
|-----------|------------|
| Flight Software | C, FreeRTOS, libCSP |
| HIL Terminal | Python, PyVista, GTK |
| Simulator | Python, NumPy, SciPy |
| Testing | pytest, pytest-cov |
| CI/CD | GitHub Actions |

## Module Status

Status reflects the current implementation in this repository. Legacy modules are
kept for reference and are documented as such.

| Module | Location | Status | Notes |
|--------|----------|--------|-------|
| HIL terminal | `ground-station/hil/cubesat-hil/cubesat_hil.py` | Partial | Serial Pico link, simulation mode, `GpsHybrid`, terminal UI. Serial Pico telemetry parsed on Pico 2W (HW-01); interactive TUI not re-verified on hardware. |
| Telemetry server | `ground-station/hil/cubesat-hil/telemetrium_server.py` | Supported | REST/WebSocket server, 1000-entry store, HC-12 parsing, orbital GPS fallback. Broker receiver thread auto-reconnects after empty recv/socket errors and releases broken sockets. |
| Dashboard UI | `ground-station/hil/cubesat-hil/dashboard/` | Supported | Polls `/api/latest` every second; WebSocket events are emitted but not used by the UI. |
| Broker | `ground-station/microservices/comms_broker.py` | Supported | TCP pub/sub on port 5555; in-memory state. |
| Telemetry bridge | `ground-station/microservices/telemetry_bridge.py` | Supported | Accepts nested `real` and flat telemetry payloads, canonical transform, HC-12 JSON, HTTP POST. |
| OBC simulator | `ground-station/microservices/obc_sim.py` | Supported | Simulated sensors/state machine/commands; telemetry carries GPS fields from orbital state. |
| Orbital simulator | `ground-station/microservices/orbital_sim.py` | Partial | Publishes Keplerian orbital state; uses `KeplerianPropagator` from `orbital_propagator.py`. |
| Orbital propagators | `ground-station/microservices/orbital_propagator.py` | Partial | `KeplerianPropagator` is the shared engine used by `OrbitalSimulator`; `OrbitalPropagator` (SGP4) and `SimpleOrbitalPropagator` keep their public APIs, SGP4 is not wired into the simulator. |
| Ground station server | `ground-station/microservices/gs_server.py` | Partial | Link statistics and pass elevation; no integration tests. |
| Launcher | `ground-station/microservices/launcher.py`, `start_hil.py` | Partial | Starts broker/OBC/orbital/GS and 2D/3D viewers; viewer wiring covered by tests for argument parsing only. |
| 2D orbital viewer (Arcade) | `ground-station/microservices/orbital_viewer.py` | Optional | Started with `launcher --viewer`; requires `arcade`. |
| 3D orbital viewer (Plotly/Dash) | `ground-station/microservices/orbital_visualizer_3d.py` | Optional | Started with `launcher --viewer3d`; requires `dash`/`plotly`. |
| Pyglet orbital visualizer | `ground-station/microservices/orbital_visualizer.py` | Legacy | Not wired to the launcher; kept for reference. |
| PyVista 3D viewer | `ground-station/microservices/visualizer_3d.py` | Legacy | Exported but not wired to the launcher; kept for reference. |
| HIL visualizer | `ground-station/hil/cubesat-hil/visualizer.py` | Partial | Optional `--viz` visualizer; video recording on matplotlib backend, other backends not implemented. |
| HIL simulator core | `ground-station/simulation/cubesat-sim/hil_simulator.py` + models | Supported | Attitude/orbit/power/thermal/magnetic models; kinematics simulation (simplified models). |
| Realtime HIL pipeline | `ground-station/simulation/cubesat-sim/realtime_hil.py` | Partial | Mock/ground-station telemetry to broker/JSONL; GPS wired through `GpsHybrid`; stale serial telemetry expires after 5 s and the serial port reopens after a device replug/read error (HW-04/05/07 verified on hardware). |
| Full mission simulator | `ground-station/simulation/cubesat-sim/cubesat_full_sim.py` | Legacy | Standalone lifecycle simulation; not started by the launcher; kept for reference. |
| RF simulator | `ground-station/simulation/rf_simulator.py` | Legacy | Simplified AX.25 encoder/decoder with optional Direwolf stub; not integrated with the launcher. |
| Comms HIL | `ground-station/simulation/comms_hil.py` | Legacy | RF/HIL integration layer around `ground_station.py` and `rf_simulator.py`; not wired to the launcher. |
| Ground station models | `ground-station/simulation/ground_station.py` | Partial | Link/pass model library covered by `test_ground_station.py`. |
| Actuator emulator | `flight-software/actuator-emulator/` | Planned | No code yet; directory contains only the README describing planned scope. |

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
│                                                                  │
│  ┌─────────────────┐    ┌─────────────────────────────────┐    │
│  │  HIL Terminal   │    │     Simulation Engine           │    │
│  │  (Python/GTK)   │    │  (Attitude + Orbit Dynamics)    │    │
│  └────────┬────────┘    └────────────────┬────────────────┘    │
│           │                               │                      │
│           └───────────┬───────────────────┘                      │
│                       │                                          │
│              ┌────────▼────────┐                                 │
│              │  Protocol Layer │                                 │
│              │  (Serial/UDP)   │                                 │
│              └────────┬────────┘                                 │
└───────────────────────┼─────────────────────────────────────────┘
                        │
                        ▼
┌───────────────────────────────────────────────────────────────────┐
│                    Flight Software (OBC)                           │
├───────────────────────────────────────────────────────────────────┤
│  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌───────────────────────┐  │
│  │   ADCS  │ │  Power  │ │ Comms   │ │      GPS              │  │
│  │ (Attitude)│(Battery)│ │(Radio)  │ │    (NMEA)            │  │
│  └─────────┘ └─────────┘ └─────────┘ └───────────────────────┘  │
│                                                                 │
│  ┌───────────────────────────────────────────────────────────┐   │
│  │                    FreeRTOS Kernel                       │   │
│  └───────────────────────────────────────────────────────────┘   │
└───────────────────────────────────────────────────────────────────┘
```

## Components

### Flight Software (`flight-software/cubesat-obc`)

The on-board computer runs on a Raspberry Pi Pico 2W with the following modules:

- **ADCS**: Attitude Determination and Control System
- **Power**: Battery monitoring and power management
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

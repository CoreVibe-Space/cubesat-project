# CubeSat Project

Unified flight software, hardware-in-the-loop (HIL) testing, and simulation framework for CubeSat missions.

## Project Structure

```
cubesat-project/
├── flight-software/           # On-board computer (OBC) software
│   ├── cubesat-obc/          # FreeRTOS-based flight software
│   └── actuator-emulator/    # Actuator HIL emulator
├── ground-station/            # Ground station software
│   ├── hil/                  # Hardware-in-the-loop interface
│   └── simulation/           # Orbit/attitude simulator
├── tests/                    # Integration tests
│   └── integration/          # HIL and simulation integration tests
├── scripts/                  # Build and deployment scripts
├── docs/                    # Documentation
└── .github/workflows/         # CI/CD pipelines
```

## Components

### Flight Software (`flight-software/`)

- **cubesat-obc**: FreeRTOS-based on-board computer firmware for Raspberry Pi Pico 2W
- **actuator-emulator**: HIL emulator for reaction wheels and magnetorquers

### Ground Station (`ground-station/`)

- **hil**: Hardware-in-the-loop terminal for real-time telemetry and command
- **simulation**: Orbit and attitude dynamics simulator

## Quick Start

### Installation

```bash
# Install dependencies
pip install -r requirements.txt

# Install development dependencies
pip install -r requirements-dev.txt
```

### Running HIL

```bash
cd ground-station/hil/cubesat-hil
python cubesat_hil.py --port /dev/ttyACM0 --viz
```

### Running Simulation

```bash
cd ground-station/simulation/cubesat-sim
python hil_simulator.py
```

## Testing

```bash
# Run all tests
pytest tests/

# Run integration tests
pytest tests/integration/
```

## Documentation

- [Architecture](docs/architecture.md)
- [Verification Plan](docs/verification_plan.md)

## License

MIT License - See individual repositories for specific licensing terms.

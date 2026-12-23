# CubeSat Project

Unified flight software, hardware-in-the-loop (HIL) testing, and simulation framework for CubeSat missions.

## Project Structure

```
cubesat-project/
├── flight-software/           # On-board computer (OBC) software
│   ├── cubesat-obc/          # FreeRTOS-based flight software
│   └── actuator-emulator/    # Planned (no code yet)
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
- **actuator-emulator**: Planned HIL emulator for reaction wheels and magnetorquers (no code yet)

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

The project includes comprehensive test coverage with **461 passing tests**:

- **215 Unit Tests** - Testing individual components in isolation
- **238 Integration Tests** - Testing component interactions
- **31 Property-Based Tests** - Testing mathematical invariants

### Run Tests

```bash
# Run all tests
pytest tests/

# Run with coverage report
pytest tests/ --cov=. --cov-report=html

# Run specific test categories
pytest tests/unit/          # Unit tests only
pytest tests/integration/   # Integration tests only
pytest tests/property/      # Property-based tests

# Run with verbose output
pytest tests/ -v
```

### Code Coverage

Current coverage by module:

| Module | Coverage | Status |
|--------|----------|--------|
| `gps_hybrid.py` | **100%** | ✅ Complete |
| `sensor_emulator.py` | **98%** | ✅ Complete |
| `protocol.py` | **90%** | ✅ Good |
| `protocol_binary.py` | **82%** | ✅ Good |
| `pico_comm.py` | **67%** | 🟡 Moderate |
| `terminal_ui.py` | **33%** | 🟡 Moderate |
| `cubesat_hil.py` | **32%** | 🟡 Moderate |
| `visualizer.py` | **11%** | 🔴 Low |

**Overall Coverage: 56%** (up from 40%)

### Test Structure

```
tests/
├── unit/                          # Unit tests (TDD)
│   ├── test_pico_comm.py         # Serial communication
│   ├── test_gps_hybrid.py        # Orbital mechanics (100%)
│   ├── test_terminal_ui.py       # UI dataclasses
│   ├── test_cubesat_hil.py       # HIL logic
│   └── test_sensor_emulator.py   # Sensor emulation (98%)
├── integration/                   # Integration tests
│   ├── test_hil_end_to_end.py    # E2E workflows
│   └── ...                       # Existing tests
└── property/                      # Property-based tests
    ├── test_gps_hybrid_properties.py
    └── test_sensor_emulator_properties.py
```

See [Testing Documentation](docs/testing.md) for detailed strategy.

## Documentation

- [Architecture](docs/architecture.md)
- [Verification Plan](docs/verification_plan.md)

## License

MIT License - See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

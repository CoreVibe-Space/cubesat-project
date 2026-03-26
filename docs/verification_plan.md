# CubeSat Verification Plan

## Overview

This document outlines the verification strategy for the CubeSat project, covering unit tests, integration tests, and system-level validation.

## Verification Levels

### 1. Unit Tests

Each component has its own unit tests:

| Component | Test Location | Framework |
|-----------|---------------|------------|
| Flight Software | `flight-software/cubesat-obc/tests/` | Unity/CMock |
| HIL Interface | `ground-station/hil/cubesat-hil/` | pytest |
| Simulator | `ground-station/simulation/cubesat-sim/tests/` | pytest |

### 2. Integration Tests

Located in `tests/integration/`:

- `test_hil_integration.py`: Tests HIL ↔ OBC communication
- `test_sim_integration.py`: Tests simulator dynamics
- `conftest.py`: Shared fixtures for integration testing

### 3. System Tests

End-to-end validation:

- **HIL Mode**: Real OBC connected via serial
- **Simulation Mode**: Full software-in-the-loop
- **Hybrid Mode**: Combined real + simulated components

## Test Categories

### Functional Tests

- [ ] Telemetry packet parsing
- [ ] Command encoding/decoding
- [ ] Flight mode state machine
- [ ] GPS hybrid mode switching

### Performance Tests

- [ ] Serial communication latency < 100ms
- [ ] Telemetry refresh rate ≥ 10 Hz
- [ ] 3D visualization frame rate ≥ 30 fps

### Robustness Tests

- [ ] Connection loss recovery
- [ ] Invalid packet handling
- [ ] Buffer overflow protection
- [ ] GPS signal loss fallback

## Simulator Validation

### Attitude Dynamics

- [ ] Quaternion normalization
- [ ] Euler angle conversion
- [ ] Angular velocity integration
- [ ] Reaction wheel dynamics

### Orbit Propagation

- [ ] Keplerian orbital elements
- [ ] Mean motion calculation
- [ ] Ground track prediction

### Environmental Models

- [ ] IGRF magnetic field model
- [ ] Dipole approximation validation
- [ ] Gravity gradient torque

## HIL Validation

### Serial Communication

- [ ] Port auto-detection
- [ ] Baud rate configuration
- [ ] Packet checksum verification
- [ ] Timeout handling

### Visualization

- [ ] 3D attitude display
- [ ] Orbit visualization
- [ ] Ground station position
- [ ] Video recording

## Acceptance Criteria

1. All unit tests pass with ≥ 80% coverage
2. Integration tests pass in simulation mode
3. HIL communication establishes within 5 seconds
4. Telemetry data accurately reflects simulator/OBC state
5. 3D visualization renders correctly at ≥ 30 fps

## Running Tests

```bash
# All tests
pytest tests/ -v

# Unit tests only
pytest tests/unit/ -v

# Integration tests only
pytest tests/integration/ -v

# With coverage
pytest tests/ --cov=. --cov-report=html
```

## Continuous Integration

GitHub Actions workflow (`.github/workflows/ci.yml`) runs:

1. Lint (flake8)
2. Format check (black)
3. Type check (mypy)
4. Unit tests
5. Integration tests

## Test Reporting

- Coverage reports: `htmlcov/index.html`
- Test results: GitHub Actions artifacts
- Performance metrics: Logs dashboard

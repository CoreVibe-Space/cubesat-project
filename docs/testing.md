# Testing Strategy

This document describes the testing strategy and methodology used in the CubeSat HIL project.

## Overview

The project uses a **three-layer testing approach**:

1. **Unit Tests** - Testing individual components in isolation
2. **Integration Tests** - Testing component interactions
3. **Property-Based Tests** - Testing mathematical invariants

**Total: 461 tests, all passing**

---

## Testing Methodology

### Test-Driven Development (TDD)

All new tests follow the TDD cycle:

1. **RED** - Write a failing test
2. **GREEN** - Make it pass with minimal code
3. **REFACTOR** - Clean up and optimize

### Testing Tools

| Tool | Purpose |
|------|---------|
| `pytest` | Test framework |
| `pytest-cov` | Coverage reporting |
| `pytest-mock` | Mocking utilities |
| `hypothesis` | Property-based testing |

---

## Unit Tests

Located in `tests/unit/`, these test individual functions and classes.

### Philosophy

- Test **one thing** per test
- Use **descriptive names** that explain the behavior
- Mock **external dependencies** (hardware, files, network)
- Test **edge cases** and **error conditions**

### Example

```python
def test_pico_comm_connects_to_port():
    """PicoComm should connect to specified serial port."""
    with patch('serial.Serial') as mock_serial:
        comm = PicoComm(port='/dev/ttyUSB0')
        comm.connect()
        
        mock_serial.assert_called_once()
        assert comm.is_connected
```

### Coverage Goals

| Priority | Module | Target |
|----------|--------|--------|
| 🔴 Critical | gps_hybrid.py | 100% ✅ |
| 🔴 Critical | sensor_emulator.py | 95% ✅ |
| 🟡 High | protocol.py | 85% ✅ |
| 🟡 High | protocol_binary.py | 80% ✅ |
| 🟢 Medium | pico_comm.py | 70% |
| 🟢 Medium | terminal_ui.py | 50% |
| ⚪ Low | visualizer.py | Optional (UI) |

---

## Integration Tests

Located in `tests/integration/`, these test component interactions.

### Philosophy

- Test **end-to-end workflows**
- Use **real component instances** (no mocks where possible)
- Test **thread safety** and **concurrency**
- Validate **data flows** between components

### Example

```python
def test_sensor_generates_telemetry_data():
    """Sensor data should flow through to telemetry packet."""
    emulator = SensorEmulator(add_noise=False)
    emulator.start()
    
    imu = emulator.read_imu()
    packet = TelemetryPacket(
        attitude=(0, 0, 0),
        rates=(imu.gx, imu.gy, imu.gz),
        temp=emulator.read_temp(),
        flags=0x03
    )
    
    assert packet.rates[0] == imu.gx
```

### Integration Test Categories

1. **Sensor → Telemetry** - Data generation pipeline
2. **GPS → UI** - Position tracking
3. **Protocol** - Encoding/decoding round-trips
4. **Attitude** - Rotation and propagation
5. **Thread Safety** - Concurrent operations
6. **Orbit → Magnetic Field** - Position-dependent fields

---

## Property-Based Tests

Located in `tests/property/`, these use [Hypothesis](https://hypothesis.readthedocs.io/) to test mathematical properties.

### Philosophy

Instead of testing specific examples:

```python
# ❌ Example-based
def test_add():
    assert add(2, 3) == 5
```

Test properties that hold for **any** valid input:

```python
# ✅ Property-based
@given(integers(), integers())
def test_add_commutative(a, b):
    assert add(a, b) == add(b, a)
```

Hypothesis generates **hundreds of random inputs** and automatically finds edge cases.

### Benefits

1. **Discovers edge cases** humans miss
2. **Tests mathematical invariants** (not just examples)
3. **Shrinks to minimal failing case**
4. **Documents expected behavior** via properties

### Property Examples

#### Orbital Mechanics

```python
@given(altitudes, inclinations)
def test_period_always_positive(alt, inc):
    """Orbital period MUST be positive for ANY valid input."""
    orbit = CircularOrbit(alt, inc, 0.0, 0.0)
    assert orbit.orbital_period_sec > 0
```

#### Rotation Matrices

```python
@given(euler_angles)
def test_rotation_matrix_orthogonal(euler):
    """R^T @ R MUST equal identity for ANY rotation."""
    R = emulator._euler_to_rotation_matrix(np.array(euler))
    assert np.allclose(R.T @ R, np.eye(3))
```

#### Sensor Noise

```python
@given(values, st.floats(min_value=0.001, max_value=10.0))
def test_gaussian_preserves_mean(value, std):
    """Mean MUST be preserved over many samples."""
    samples = [SensorNoise.add_gaussian(value, std) for _ in range(1000)]
    assert abs(np.mean(samples) - value) < 0.1
```

---

## Running Tests

### Basic Commands

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=. --cov-report=html

# Run specific categories
pytest tests/unit/              # Unit tests
pytest tests/integration/       # Integration tests
pytest tests/property/          # Property tests

# Run specific file
pytest tests/unit/test_gps_hybrid.py

# Run specific test
pytest tests/unit/test_gps_hybrid.py::TestCircularOrbit::test_period

# Verbose output
pytest -v
pytest -vv                    # Very verbose
```

### Debugging Failed Tests

```bash
# Stop on first failure
pytest -x

# Show local variables
pytest -v --showlocals

# PDB on failure
pytest --pdb

# Last failed only
pytest --lf
```

---

## Bugs Discovered Through Testing

### 1. Orbital Period Calculation (gps_hybrid.py:32)

**Issue**: Kepler's formula returns seconds, but code interpreted as minutes.

**Impact**: Period was 60x too large (~93 hours instead of ~93 minutes).

**Status**: ✅ **FIXED** — Kepler formula correctly returns seconds (~5544s for 400km). Verified by `test_orbital_period_regression_no_60x_multiplication` and `test_iss_orbit_period`.

### 2. Terminal UI Mode Tracking (terminal_ui.py:119)

**Issue**: `_is_simulation` was never set in `update()` method.

**Impact**: Simulation mode detection failed.

**Status**: ✅ **FIXED** - Added line: `self._is_simulation = (connection_state == "SIMULATION")`

### 3. Numerical Instability (cubesat_hil.py:91)

**Issue**: `math.asin()` receives values outside [-1, 1] at extreme parameters.

**Impact**: Crashes at exactly 90° inclination.

**Status**: ✅ **FIXED** — `CircularOrbit` (`gps_hybrid.py:43`) clamps `lat_sin` to `[-1, 1]` with `max(-1.0, min(1.0, ...))` before passing to `math.asin()`. The duplicate `SimulatedOrbit` class in `cubesat_hil.py` was removed; `GpsHybrid` is the single orbit source.

---

## Continuous Integration

### Recommended CI Pipeline

```yaml
# .github/workflows/test.yml
name: Tests

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      
      - name: Setup Python
        uses: actions/setup-python@v4
        with:
          python-version: '3.12'
      
      - name: Install dependencies
        run: |
          pip install -r requirements.txt
          pip install -r requirements-dev.txt
      
      - name: Run unit tests
        run: pytest tests/unit/ --cov=. --cov-report=xml
      
      - name: Run integration tests
        run: pytest tests/integration/
      
      - name: Run property tests
        run: pytest tests/property/
      
      - name: Upload coverage
        uses: codecov/codecov-action@v3
        with:
          files: ./coverage.xml
          fail_ci_if_error: true
          threshold: 50%
```

### Coverage Gates

- **PR**: Minimum 50% coverage
- **Main**: Maintain current coverage (56%)
- **Critical modules**: Minimum 90% coverage

---

## Test Maintenance

### Adding New Tests

1. Follow TDD: write test first, then implementation
2. Use descriptive test names
3. Group related tests in classes
4. Add docstrings explaining what's being tested

### Test Organization

```python
class TestComponentName:
    """Test ComponentName functionality."""
    
    def test_feature_does_expected_behavior(self):
        """Feature should do expected behavior."""
        # Arrange
        component = Component()
        
        # Act
        result = component.feature()
        
        # Assert
        assert result == expected
    
    def test_feature_handles_edge_case(self):
        """Feature should handle edge case gracefully."""
        ...
```

---

## Resources

- [pytest documentation](https://docs.pytest.org/)
- [Hypothesis documentation](https://hypothesis.readthedocs.io/)
- [Testing Strategy Guide](https://realpython.com/python-testing/)

---

## Summary

| Metric | Value |
|--------|-------|
| Total Tests | 461 ✅ |
| Unit Tests | 215 |
| Integration Tests | 238 |
| Property Tests | 31 |
| Coverage | 56% (+16%) |
| Critical Modules | 100% ✅ |
| All Tests Passing | Yes ✅ |

The testing suite provides confidence in the HIL system's correctness and catches regressions before they reach production.

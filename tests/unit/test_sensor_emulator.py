"""
Unit tests for sensor_emulator.py - Sensor emulation for HIL testing.

TDD Approach:
1. Write failing tests (RED)
2. Make them pass (GREEN)
3. Refactor if needed

Critical paths:
- IMU data generation
- Magnetometer data generation
- Temperature sensor emulation
- Coordinate transformations
- Noise models
"""

import pytest
import time
import math
import numpy as np
from unittest.mock import MagicMock, patch

# Add simulation path
import sys
import os

SIM_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "ground-station",
    "simulation",
    "cubesat-sim",
)
sys.path.insert(0, SIM_PATH)

from sensor_emulator import (
    IMUData,
    MagData,
    SensorState,
    SensorNoise,
    OrbitalPosition,
    SensorEmulator,
)


class TestIMUData:
    """Test IMUData dataclass."""

    def test_default_creation(self):
        """IMUData should be creatable."""
        data = IMUData(ax=1.0, ay=2.0, az=3.0, gx=0.1, gy=0.2, gz=0.3, timestamp_us=1234567890)

        assert data.ax == 1.0
        assert data.ay == 2.0
        assert data.az == 3.0
        assert data.gx == 0.1
        assert data.gy == 0.2
        assert data.gz == 0.3
        assert data.timestamp_us == 1234567890

    def test_imu_values_can_be_negative(self):
        """IMU values should accept negative values."""
        data = IMUData(ax=-1.0, ay=-2.0, az=-9.81, gx=-0.1, gy=-0.2, gz=-0.3, timestamp_us=0)

        assert data.ax == -1.0
        assert data.az == -9.81


class TestMagData:
    """Test MagData dataclass."""

    def test_default_creation(self):
        """MagData should be creatable."""
        data = MagData(mx=25.0, my=-12.0, mz=40.0, timestamp_us=1234567890)

        assert data.mx == 25.0
        assert data.my == -12.0
        assert data.mz == 40.0
        assert data.timestamp_us == 1234567890

    def test_mag_values_typical_range(self):
        """Mag values should be in typical range for Earth."""
        data = MagData(mx=25.0, my=-12.0, mz=45.0, timestamp_us=0)

        # Earth's field is roughly 25-65 µT
        assert 10 < abs(data.mx) < 100
        assert 10 < abs(data.my) < 100
        assert 10 < abs(data.mz) < 100


class TestSensorState:
    """Test SensorState dataclass."""

    def test_sensor_state_creation(self):
        """SensorState should hold all sensor data."""
        imu = IMUData(0.0, 0.0, 9.81, 0.0, 0.0, 0.0, 1234)
        mag = MagData(25.0, 0.0, 45.0, 1234)

        state = SensorState(
            imu=imu, mag=mag, temp=25.0, gps_lat=-34.6, gps_lon=-58.4, gps_alt=400.0
        )

        assert state.imu.ax == 0.0
        assert state.mag.mx == 25.0
        assert state.temp == 25.0
        assert state.gps_lat == -34.6


class TestSensorNoise:
    """Test sensor noise models."""

    def test_noise_constants_defined(self):
        """Noise constants should be defined."""
        assert SensorNoise.IMU_ACCEL_NOISE_M_S2 > 0
        assert SensorNoise.IMU_GYRO_NOISE_RAD_S > 0
        assert SensorNoise.MAG_NOISE_UT > 0
        assert SensorNoise.TEMP_NOISE_C > 0

    def test_add_gaussian_returns_float(self):
        """add_gaussian should return a float."""
        result = SensorNoise.add_gaussian(10.0, 0.1)
        assert isinstance(result, (float, np.floating))

    def test_add_gaussian_adds_noise(self):
        """add_gaussian should add noise to value."""
        values = [SensorNoise.add_gaussian(10.0, 0.1) for _ in range(100)]
        mean = np.mean(values)
        std = np.std(values)

        assert 9.5 < mean < 10.5
        assert std > 0.01

    def test_quantize_reduces_precision(self):
        """quantize should reduce precision."""
        result = SensorNoise.quantize(3.14159, 12, 16.0)
        assert result != 3.14159
        assert abs(result - 3.14159) < 0.01

    def test_quantize_with_12_bits(self):
        """quantize with 12 bits should have limited steps."""
        values = [SensorNoise.quantize(v, 12, 16.0) for v in np.linspace(-8, 8, 100)]
        unique_values = len(set(values))
        assert unique_values <= 4096


class TestOrbitalPositionInit:
    """Test OrbitalPosition initialization."""

    def test_default_initialization(self):
        """OrbitalPosition should initialize with defaults."""
        orbital = OrbitalPosition()
        assert orbital.alt_km == 400.0
        assert orbital.period_s > 5000
        assert orbital.mean_motion > 0

    def test_custom_initialization(self):
        """OrbitalPosition should accept custom parameters."""
        orbital = OrbitalPosition(alt_km=500.0, inclination_deg=45.0, raan_deg=30.0)
        assert orbital.alt_km == 500.0

    def test_period_increases_with_altitude(self):
        """Higher orbit should have longer period."""
        low_orbit = OrbitalPosition(alt_km=200.0)
        high_orbit = OrbitalPosition(alt_km=800.0)
        assert high_orbit.period_s > low_orbit.period_s


class TestOrbitalPositionGetPosition:
    """Test orbital position calculation."""

    def test_get_position_returns_tuple(self):
        """get_position should return (lat, lon, alt)."""
        orbital = OrbitalPosition()
        lat, lon, alt = orbital.get_position(0.0)
        assert isinstance(lat, (float, np.floating))
        assert isinstance(lon, (float, np.floating))
        assert isinstance(alt, (float, np.floating))

    def test_get_position_at_time_zero(self):
        """Position at t=0 should be valid."""
        orbital = OrbitalPosition()
        lat, lon, alt = orbital.get_position(0.0)
        assert -90 <= lat <= 90
        assert -180 <= lon <= 180
        assert alt == 400.0

    def test_get_position_changes_over_time(self):
        """Position should change over time."""
        orbital = OrbitalPosition()
        lat1, lon1, _ = orbital.get_position(0)
        lat2, lon2, _ = orbital.get_position(1000)
        assert lat1 != lat2 or lon1 != lon2

    def test_altitude_constant(self):
        """Altitude should remain constant for circular orbit."""
        orbital = OrbitalPosition(alt_km=500.0)
        for t in [0, 100, 1000]:
            _, _, alt = orbital.get_position(t)
            assert alt == 500.0


class TestOrbitalPositionMagneticField:
    """Test magnetic field calculation."""

    def test_get_magnetic_field_returns_array(self):
        """get_magnetic_field_ned should return numpy array."""
        orbital = OrbitalPosition(use_igrf=False)
        B = orbital.get_magnetic_field_ned(0.0, 0.0, 400.0)
        assert isinstance(B, np.ndarray)
        assert len(B) == 3

    def test_magnetic_field_has_three_components(self):
        """Magnetic field should have N, E, D components."""
        orbital = OrbitalPosition(use_igrf=False)
        B = orbital.get_magnetic_field_ned(-34.6, -58.4, 400.0)
        assert len(B) == 3
        assert not np.isnan(B).any()

    def test_magnetic_field_magnitude_reasonable(self):
        """Magnetic field magnitude should be reasonable."""
        orbital = OrbitalPosition(use_igrf=False)
        B = orbital.get_magnetic_field_ned(0.0, 0.0, 400.0)
        magnitude = np.linalg.norm(B)
        assert 1e-6 < magnitude < 1e-4

    def test_dipole_field_equator(self):
        """Dipole field at equator should be horizontal."""
        orbital = OrbitalPosition(use_igrf=False)
        B = orbital._dipole_field(0.0, 0.0, 400.0)
        assert abs(B[0]) > abs(B[2])


class TestSensorEmulatorInit:
    """Test SensorEmulator initialization."""

    def test_default_initialization(self):
        """SensorEmulator should initialize with defaults."""
        emulator = SensorEmulator()
        assert emulator.add_noise is True
        assert emulator._running is False
        assert emulator._thread is None
        assert hasattr(emulator, "orbit")

    def test_custom_initialization(self):
        """SensorEmulator should accept custom parameters."""
        emulator = SensorEmulator(
            use_igrf=False, add_noise=False, orbit_alt_km=500.0, orbit_inc_deg=45.0
        )
        assert emulator.add_noise is False
        assert emulator.orbit.alt_km == 500.0

    def test_internal_state_created(self):
        """SensorEmulator should create internal state."""
        emulator = SensorEmulator()
        assert hasattr(emulator, "_euler_rad")
        assert hasattr(emulator, "_angular_rates")
        assert hasattr(emulator, "_lock")
        assert len(emulator._euler_rad) == 3
        assert len(emulator._angular_rates) == 3


class TestSensorEmulatorStartStop:
    """Test SensorEmulator start/stop functionality."""

    def test_start_creates_thread(self):
        """start should create and start a thread."""
        emulator = SensorEmulator()
        emulator.start()
        assert emulator._running is True
        assert emulator._thread is not None
        assert emulator._thread.is_alive()
        emulator.stop()

    def test_start_when_already_running(self):
        """start should not fail when already running."""
        emulator = SensorEmulator()
        emulator.start()
        emulator.start()
        assert emulator._running is True
        emulator.stop()

    def test_stop_sets_running_false(self):
        """stop should set running to False."""
        emulator = SensorEmulator()
        emulator.start()
        time.sleep(0.1)
        emulator.stop()
        assert emulator._running is False


class TestSensorEmulatorReadIMU:
    """Test IMU reading functionality."""

    def test_read_imu_returns_imu_data(self):
        """read_imu should return IMUData."""
        emulator = SensorEmulator(add_noise=False)
        data = emulator.read_imu()
        assert isinstance(data, IMUData)

    def test_read_imu_has_reasonable_values(self):
        """read_imu should have reasonable values."""
        emulator = SensorEmulator(add_noise=False)
        data = emulator.read_imu()
        assert 9.0 < data.az < 10.0
        assert abs(data.ax) < 0.1
        assert abs(data.ay) < 0.1

    def test_read_imu_includes_timestamp(self):
        """read_imu should include timestamp."""
        emulator = SensorEmulator(add_noise=False)
        data = emulator.read_imu()
        assert data.timestamp_us > 0


class TestSensorEmulatorReadMag:
    """Test magnetometer reading functionality."""

    def test_read_mag_returns_mag_data(self):
        """read_mag should return MagData."""
        emulator = SensorEmulator(add_noise=False)
        data = emulator.read_mag()
        assert isinstance(data, MagData)

    def test_read_mag_has_reasonable_values(self):
        """read_mag should have reasonable values."""
        emulator = SensorEmulator(add_noise=False)
        data = emulator.read_mag()
        magnitude = np.sqrt(data.mx**2 + data.my**2 + data.mz**2)
        assert 15 < magnitude < 100

    def test_read_mag_includes_timestamp(self):
        """read_mag should include timestamp."""
        emulator = SensorEmulator(add_noise=False)
        data = emulator.read_mag()
        assert data.timestamp_us > 0

    def test_read_mag_fields_are_scalars(self):
        """Magnetometer components must be scalar floats (JSON-loggable)."""
        emulator = SensorEmulator(add_noise=False)
        data = emulator.read_mag()
        for value in (data.mx, data.my, data.mz):
            assert np.isscalar(value) or isinstance(value, (float, np.floating))
            round(float(value), 3)


class TestSensorEmulatorReadTemp:
    """Test temperature reading functionality."""

    def test_read_temp_returns_float(self):
        """read_temp should return a float."""
        emulator = SensorEmulator(add_noise=False)
        temp = emulator.read_temp()
        assert isinstance(temp, (float, np.floating))

    def test_read_temp_reasonable_value(self):
        """read_temp should return reasonable value."""
        emulator = SensorEmulator(add_noise=False)
        temp = emulator.read_temp()
        assert -50 < temp < 100


class TestSensorEmulatorGPS:
    """Test GPS functionality."""

    def test_get_gps_returns_tuple(self):
        """get_gps should return (lat, lon, alt, valid)."""
        emulator = SensorEmulator()
        lat, lon, alt, valid = emulator.get_gps()
        assert isinstance(lat, (float, np.floating))
        assert isinstance(lon, (float, np.floating))
        assert isinstance(alt, (float, np.floating))
        assert isinstance(valid, bool)

    def test_get_gps_returns_valid_coordinates(self):
        """get_gps should return valid coordinates."""
        emulator = SensorEmulator()
        lat, lon, alt, valid = emulator.get_gps()
        assert -90 <= lat <= 90
        assert -180 <= lon <= 180
        assert alt > 0


class TestSensorEmulatorRotationMatrix:
    """Test rotation matrix calculation."""

    def test_euler_to_rotation_matrix_returns_3x3(self):
        """_euler_to_rotation_matrix should return 3x3 matrix."""
        emulator = SensorEmulator()
        euler = np.array([0.0, 0.0, 0.0])
        R = emulator._euler_to_rotation_matrix(euler)
        assert R.shape == (3, 3)

    def test_euler_to_rotation_matrix_identity(self):
        """At zero Euler angles, should be identity matrix."""
        emulator = SensorEmulator()
        euler = np.array([0.0, 0.0, 0.0])
        R = emulator._euler_to_rotation_matrix(euler)
        np.testing.assert_allclose(R, np.eye(3), atol=1e-10)

    def test_euler_to_rotation_matrix_orthogonal(self):
        """Rotation matrix should be orthogonal (R^T @ R = I)."""
        emulator = SensorEmulator()
        euler = np.array([0.5, 0.3, 0.2])
        R = emulator._euler_to_rotation_matrix(euler)
        identity_check = R.T @ R
        np.testing.assert_allclose(identity_check, np.eye(3), atol=1e-10)


class TestSensorEmulatorSetAttitude:
    """Test attitude setting."""

    def test_set_attitude_updates_internal(self):
        """set_attitude should update internal state."""
        emulator = SensorEmulator()
        emulator.set_attitude(np.array([0.1, 0.2, 0.3]))
        np.testing.assert_allclose(emulator._euler_rad, [0.1, 0.2, 0.3])

    def test_set_angular_rates_updates_internal(self):
        """set_angular_rates should update internal state."""
        emulator = SensorEmulator()
        emulator.set_angular_rates(np.array([0.01, 0.02, 0.03]))
        np.testing.assert_allclose(emulator._angular_rates, [0.01, 0.02, 0.03])

    def test_update_from_dynamics_updates_both(self):
        """update_from_dynamics should update both attitude and rates."""
        emulator = SensorEmulator()
        emulator.update_from_dynamics(np.array([0.5, 0.3, 0.2]), np.array([0.1, 0.1, 0.1]))
        np.testing.assert_allclose(emulator._euler_rad, [0.5, 0.3, 0.2])
        np.testing.assert_allclose(emulator._angular_rates, [0.1, 0.1, 0.1])


class TestEdgeCases:
    """Test edge cases."""

    def test_magnetic_field_at_poles(self):
        """Magnetic field at poles should be vertical."""
        orbital = OrbitalPosition(use_igrf=False)
        B = orbital._dipole_field(90.0, 0.0, 400.0)
        assert abs(B[2]) > abs(B[0])

    def test_emulator_with_zero_attitude(self):
        """Zero attitude should work."""
        emulator = SensorEmulator()
        emulator.set_attitude(np.array([0.0, 0.0, 0.0]))
        data = emulator.read_imu()
        assert isinstance(data, IMUData)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

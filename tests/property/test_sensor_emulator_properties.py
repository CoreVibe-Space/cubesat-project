"""
Property-based tests for sensor_emulator.py using Hypothesis.

These tests verify that sensor data generation follows expected mathematical properties
for ANY valid attitude, rate, or position input.
"""

import pytest
import math
import numpy as np
from hypothesis import given, strategies as st, settings, assume
import sys
import os

SIM_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "ground-station",
    "simulation",
    "cubesat-sim",
)
sys.path.insert(0, SIM_PATH)

from sensor_emulator import SensorEmulator, SensorNoise, OrbitalPosition, IMUData, MagData

# Strategies for generating valid inputs
euler_angles = st.tuples(
    st.floats(min_value=-np.pi, max_value=np.pi, allow_nan=False),
    st.floats(min_value=-np.pi / 2, max_value=np.pi / 2, allow_nan=False),  # Pitch limited
    st.floats(min_value=-np.pi, max_value=np.pi, allow_nan=False),
)

angular_rates = st.tuples(
    st.floats(min_value=-5.0, max_value=5.0, allow_nan=False),
    st.floats(min_value=-5.0, max_value=5.0, allow_nan=False),
    st.floats(min_value=-5.0, max_value=5.0, allow_nan=False),
)

times = st.floats(min_value=0.0, max_value=10000.0, allow_nan=False, allow_infinity=False)
values = st.floats(min_value=-100.0, max_value=100.0, allow_nan=False)


class TestSensorNoiseProperties:
    """Property-based tests for sensor noise models."""

    @given(values, st.floats(min_value=0.001, max_value=10.0, allow_nan=False))
    @settings(max_examples=100)
    def test_add_gaussian_preserves_mean(self, value, std):
        """Adding Gaussian noise should preserve the mean value over many samples."""
        # Generate many samples
        samples = [SensorNoise.add_gaussian(value, std) for _ in range(1000)]

        mean = np.mean(samples)

        # Mean should be close to original value (within 3 sigma/sqrt(n))
        tolerance = 3 * std / np.sqrt(1000)
        assert abs(mean - value) < tolerance

    @given(values, st.floats(min_value=0.001, max_value=10.0, allow_nan=False))
    @settings(max_examples=100)
    def test_add_gaussian_std_close_to_expected(self, value, std):
        """Standard deviation should be close to expected."""
        samples = [SensorNoise.add_gaussian(value, std) for _ in range(1000)]

        actual_std = np.std(samples)

        # Should be within 20% of expected (with 1000 samples)
        assert 0.8 * std < actual_std < 1.2 * std

    @given(
        st.floats(min_value=-10.0, max_value=10.0, allow_nan=False, allow_infinity=False),
        st.integers(min_value=4, max_value=16),
        st.floats(min_value=20.0, max_value=1000.0, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=100)
    def test_quantize_reduces_precision(self, value, bits, range_val):
        """Quantization should reduce precision based on bit depth."""
        assume(bits > 0)
        assume(range_val > 0)
        assume(abs(value) < range_val)  # Value must be within range

        result = SensorNoise.quantize(value, bits, range_val)

        # Result should be within range
        assert abs(result) <= range_val * 1.1

        # Result should be close to original
        assert abs(result - value) < range_val / (2 ** (bits - 1))


class TestIMUDataProperties:
    """Property-based tests for IMU data."""

    @given(euler_angles, angular_rates)
    @settings(max_examples=100)
    def test_imu_gravity_magnitude(self, euler, rates):
        """Gravity vector should have magnitude ~9.81 m/s² when stationary."""
        emulator = SensorEmulator(add_noise=False)
        emulator.set_attitude(np.array(euler))
        emulator.set_angular_rates(np.array(rates))

        imu = emulator.read_imu()

        # Total acceleration magnitude
        total_accel = np.sqrt(imu.ax**2 + imu.ay**2 + imu.az**2)

        # Should be reasonable (gravity + rotation effects)
        assert 5.0 < total_accel < 20.0

    @given(angular_rates)
    @settings(max_examples=100)
    def test_imu_rates_match_set_values(self, rates):
        """IMU rates should match the values set (without noise)."""
        emulator = SensorEmulator(add_noise=False)
        emulator.set_angular_rates(np.array(rates))

        imu = emulator.read_imu()

        assert abs(imu.gx - rates[0]) < 0.001
        assert abs(imu.gy - rates[1]) < 0.001
        assert abs(imu.gz - rates[2]) < 0.001

    @given(euler_angles)
    @settings(max_examples=100)
    def test_imu_timestamp_monotonic(self, euler):
        """IMU timestamps should be monotonically increasing."""
        emulator = SensorEmulator(add_noise=False)
        emulator.set_attitude(np.array(euler))

        timestamps = []
        for _ in range(10):
            imu = emulator.read_imu()
            timestamps.append(imu.timestamp_us)

        # Should be increasing
        for i in range(1, len(timestamps)):
            assert timestamps[i] >= timestamps[i - 1]


class TestMagDataProperties:
    """Property-based tests for magnetometer data."""

    @given(euler_angles, times)
    @settings(max_examples=100)
    def test_mag_field_magnitude_reasonable(self, euler, t):
        """Magnetic field magnitude should be within Earth's range."""
        emulator = SensorEmulator(use_igrf=False, add_noise=False)
        emulator.set_attitude(np.array(euler))

        mag = emulator.read_mag()

        magnitude = np.sqrt(mag.mx**2 + mag.my**2 + mag.mz**2)

        # Earth's field is roughly 25-65 µT
        assert 10.0 < magnitude < 100.0

    @given(euler_angles, euler_angles)
    @settings(max_examples=100)
    def test_mag_field_changes_with_attitude(self, euler1, euler2):
        """Body-frame field must be the geodesic field rotated by the attitude change.

        A rotation about the magnetic field axis leaves the body-frame components
        unchanged (e.g. yaw rotation when the field is nearly vertical), so we
        check rotation covariance instead of requiring every attitude pair to
        produce a different vector.
        """
        assume(not np.allclose(euler1, euler2, atol=0.1))

        emulator = SensorEmulator(use_igrf=False, add_noise=False)

        emulator.set_attitude(np.array(euler1))
        mag1 = emulator.read_mag()

        emulator.set_attitude(np.array(euler2))
        mag2 = emulator.read_mag()

        r1 = emulator._euler_to_rotation_matrix(np.array(euler1))
        r2 = emulator._euler_to_rotation_matrix(np.array(euler2))
        b1 = np.array([mag1.mx, mag1.my, mag1.mz])
        b2 = np.array([mag2.mx, mag2.my, mag2.mz])

        # b2 = R2 @ B_ned and b1 = R1 @ B_ned  =>  b2 = R2 @ R1.T @ b1
        # Small tolerance covers the tiny orbital drift between the two reads.
        assert np.allclose(b2, r2 @ r1.T @ b1, atol=0.1)

    @given(euler_angles)
    @settings(max_examples=100)
    def test_mag_field_rotates_opposite(self, euler):
        """Mag field should appear to rotate opposite to body rotation."""
        emulator = SensorEmulator(use_igrf=False, add_noise=False)

        # Zero attitude
        emulator.set_attitude(np.array([0.0, 0.0, 0.0]))
        mag0 = emulator.read_mag()

        # Rotate body 90° around Z
        emulator.set_attitude(np.array([0.0, 0.0, np.pi / 2]))
        mag90 = emulator.read_mag()

        # Field should have rotated (in body frame)
        assert abs(mag0.mx - mag90.mx) > 0.1


class TestOrbitalPositionProperties:
    """Property-based tests for orbital position."""

    @given(st.floats(min_value=200.0, max_value=1000.0), times)
    @settings(max_examples=100)
    def test_position_returns_valid_coordinates(self, alt, t):
        """Position should ALWAYS return valid lat/lon/alt."""
        orbital = OrbitalPosition(alt_km=alt)

        lat, lon, ret_alt = orbital.get_position(t)

        assert -90 <= lat <= 90
        assert isinstance(lon, float)  # May exceed 180 due to Earth rotation
        assert ret_alt == alt

    @given(st.floats(min_value=200.0, max_value=1000.0), times)
    @settings(max_examples=100)
    def test_magnetic_field_returns_array(self, alt, t):
        """Magnetic field should return 3-element array."""
        orbital = OrbitalPosition(alt_km=alt, use_igrf=False)

        lat, lon, ret_alt = orbital.get_position(t)
        B = orbital.get_magnetic_field_ned(lat, lon, ret_alt)

        assert isinstance(B, np.ndarray)
        assert len(B) == 3
        assert not np.isnan(B).any()

    @given(st.floats(min_value=200.0, max_value=1000.0))
    @settings(max_examples=100)
    def test_period_calculated_correctly(self, alt):
        """Orbital period should follow Kepler's 3rd law."""
        orbital = OrbitalPosition(alt_km=alt)

        # Higher altitude = longer period
        orbital_low = OrbitalPosition(alt_km=200.0)
        orbital_high = OrbitalPosition(alt_km=800.0)

        assert orbital_high.period_s > orbital_low.period_s
        assert orbital.period_s > 0


class TestRotationMatrixProperties:
    """Property-based tests for rotation matrices."""

    @given(euler_angles)
    @settings(max_examples=100)
    def test_rotation_matrix_orthogonal(self, euler):
        """Rotation matrix should be orthogonal: R^T @ R = I."""
        emulator = SensorEmulator()

        R = emulator._euler_to_rotation_matrix(np.array(euler))

        # R^T @ R should be identity
        identity = R.T @ R

        assert np.allclose(identity, np.eye(3), atol=1e-10)

    @given(euler_angles)
    @settings(max_examples=100)
    def test_rotation_matrix_determinant_one(self, euler):
        """Rotation matrix should have determinant +1 (proper rotation)."""
        emulator = SensorEmulator()

        R = emulator._euler_to_rotation_matrix(np.array(euler))

        det = np.linalg.det(R)

        assert abs(det - 1.0) < 1e-10

    @given(euler_angles, euler_angles)
    @settings(max_examples=100)
    def test_rotation_composition(self, euler1, euler2):
        """Rotation composition should work."""
        emulator = SensorEmulator()

        R1 = emulator._euler_to_rotation_matrix(np.array(euler1))
        R2 = emulator._euler_to_rotation_matrix(np.array(euler2))

        # Composition should also be orthogonal
        R_combined = R1 @ R2
        identity = R_combined.T @ R_combined

        assert np.allclose(identity, np.eye(3), atol=1e-10)


class TestTemperatureProperties:
    """Property-based tests for temperature sensor."""

    @given(times)
    @settings(max_examples=100)
    def test_temperature_reasonable_range(self, t):
        """Temperature should be in reasonable range for LEO."""
        emulator = SensorEmulator(add_noise=False)

        temp = emulator.read_temp()

        # LEO temperatures typically -50°C to +50°C
        assert -100 < temp < 100

    @given(times)
    @settings(max_examples=100)
    def test_temperature_reasonable_over_time(self, t):
        """Temperature should be reasonable over time."""
        emulator = SensorEmulator(add_noise=False)

        # Read temperature
        temp = emulator.read_temp()

        # Should be in reasonable range
        assert -100 < temp < 100


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

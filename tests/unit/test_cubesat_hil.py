"""
Unit tests for cubesat_hil.py - Main HIL application module.

TDD Approach:
1. Write failing tests (RED)
2. Make them pass (GREEN)
3. Refactor if needed

Critical paths:
- Simulated telemetry generation
- Packet conversion to UI telemetry
- Quaternion conversion
"""

import pytest
import time
import math
from unittest.mock import MagicMock, patch, Mock
from dataclasses import dataclass

# Add ground-station path
import sys
import os

CUBESAT_HIL_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "ground-station",
    "hil",
    "cubesat-hil",
)
sys.path.insert(0, CUBESAT_HIL_PATH)

from cubesat_hil import generate_simulated_telemetry, packet_to_ui_telemetry
from protocol import TelemetryPacket
from terminal_ui import TelemetryData


class TestSimulatedOrbitRemoved:
    """The duplicate SimulatedOrbit class must not exist in cubesat_hil."""

    def test_simulated_orbit_removed(self):
        """SimulatedOrbit class is absent; GpsHybrid is the sole orbit model."""
        import cubesat_hil

        assert not hasattr(cubesat_hil, "SimulatedOrbit")

    def test_generate_simulated_telemetry_signature(self):
        """generate_simulated_telemetry accepts only sim_time."""
        import inspect

        params = list(inspect.signature(generate_simulated_telemetry).parameters)
        assert params == ["sim_time"]


class TestGenerateSimulatedTelemetry:
    """Test simulated telemetry generation."""

    def test_generate_returns_telemetry_packet(self):
        """Should return TelemetryPacket."""
        packet = generate_simulated_telemetry(0.0)

        assert isinstance(packet, TelemetryPacket)

    def test_timestamp_increases_with_time(self):
        """Timestamp should increase with sim_time."""
        packet1 = generate_simulated_telemetry(0.0)
        packet2 = generate_simulated_telemetry(1.0)

        assert packet2.timestamp_ms > packet1.timestamp_ms

    def test_attitude_values_in_range(self):
        """Attitude angles should be reasonable."""
        packet = generate_simulated_telemetry(0.0)
        roll, pitch, yaw = packet.attitude

        # All in radians
        assert -math.pi <= roll <= math.pi
        assert -math.pi <= pitch <= math.pi
        assert -math.pi <= yaw <= math.pi

    def test_rates_values_in_range(self):
        """Rate values should be reasonable."""
        packet = generate_simulated_telemetry(0.0)
        p, q, r = packet.rates

        # Should be small values (rad/s)
        assert abs(p) < 1.0
        assert abs(q) < 1.0
        assert abs(r) < 1.0

    def test_temperature_reasonable(self):
        """Temperature should be in reasonable range."""
        packet = generate_simulated_telemetry(0.0)

        # Should be around 20-30°C
        assert 15.0 <= packet.temp <= 35.0

    def test_flags_set(self):
        """Flags should be set."""
        packet = generate_simulated_telemetry(0.0)

        assert packet.flags == 0x03

    def test_packet_at_different_times(self):
        """Should generate different packets at different times."""
        packet1 = generate_simulated_telemetry(0.0)
        packet2 = generate_simulated_telemetry(10.0)

        # Should be different
        assert packet1.attitude != packet2.attitude


class TestPacketToUITelemetry:
    """Test conversion from TelemetryPacket to TelemetryData."""

    def test_conversion_returns_telemetry_data(self):
        """Should return TelemetryData."""
        packet = TelemetryPacket(
            timestamp_ms=1000,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03,
        )

        data = packet_to_ui_telemetry(packet)

        assert isinstance(data, TelemetryData)

    def test_battery_voltage_set(self):
        """Battery voltage should be set to default."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        assert data.battery_voltage == 7.4

    def test_temperature_preserved(self):
        """Temperature should be preserved from packet."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=30.5, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        assert data.temperature == 30.5

    def test_flight_mode_set(self):
        """Flight mode should be set to NOMINAL."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        assert data.flight_mode == "NOMINAL"

    def test_euler_deg_conversion(self):
        """Euler angles should be converted from radians to degrees."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(math.radians(45.0), math.radians(30.0), math.radians(60.0)),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03,
        )

        data = packet_to_ui_telemetry(packet)

        assert abs(data.euler_deg[0] - 45.0) < 0.1
        assert abs(data.euler_deg[1] - 30.0) < 0.1
        assert abs(data.euler_deg[2] - 60.0) < 0.1

    def test_quaternion_calculation(self):
        """Quaternion should be calculated from Euler angles."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        # At zero attitude, quaternion should be [1, 0, 0, 0]
        assert len(data.quaternion) == 4
        assert abs(data.quaternion[0] - 1.0) < 0.01  # w
        assert abs(data.quaternion[1]) < 0.01  # x
        assert abs(data.quaternion[2]) < 0.01  # y
        assert abs(data.quaternion[3]) < 0.01  # z

    def test_mag_field_set(self):
        """Magnetic field should be set to default values."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        assert data.mag_field == [24.5, -12.3, 45.1]

    def test_mtq_moment_set(self):
        """MTQ moment should be set to default values."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        assert data.mtq_moment == [0.050, -0.020, 0.000]

    def test_rw_speed_set(self):
        """RW speed should be set to default values."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        assert data.rw_speed == [0.000, 0.000, 0.000]

    def test_quaternion_valid(self):
        """Quaternion valid flag should be set from flags."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        # 0x03 has IMU valid bit set
        assert data.quaternion_valid is True


class TestQuaternionConversion:
    """Test quaternion conversion from Euler angles."""

    def test_zero_angles(self):
        """Zero Euler angles should give identity quaternion."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        # Identity quaternion: [1, 0, 0, 0]
        assert abs(data.quaternion[0] - 1.0) < 0.001
        assert abs(data.quaternion[1]) < 0.001
        assert abs(data.quaternion[2]) < 0.001
        assert abs(data.quaternion[3]) < 0.001

    def test_quaternion_normalization(self):
        """Quaternion should be roughly normalized."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.5, 0.3, 0.2), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        w, x, y, z = data.quaternion
        norm = math.sqrt(w * w + x * x + y * y + z * z)

        assert abs(norm - 1.0) < 0.1

    def test_quaternion_has_four_components(self):
        """Quaternion should always have 4 components."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(1.0, 2.0, 3.0), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        assert len(data.quaternion) == 4


class TestEdgeCases:
    """Test edge cases."""

    def test_telemetry_with_extreme_angles(self):
        """Telemetry with extreme angles should work."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(math.radians(180), math.radians(90), math.radians(-180)),
            rates=(1.0, 1.0, 1.0),
            temp=50.0,
            flags=0x03,
        )

        data = packet_to_ui_telemetry(packet)

        assert isinstance(data, TelemetryData)
        assert len(data.euler_deg) == 3

    def test_telemetry_with_negative_temperature(self):
        """Negative temperature should be handled."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=-20.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        assert data.temperature == -20.0


class TestRatesConversion:
    """Test rates conversion from rad/s to deg/s."""

    def test_zero_rates(self):
        """Zero rates should give zero deg/s."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(0.0, 0.0, 0.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        assert data.rates_deg_s == [0.0, 0.0, 0.0]

    def test_one_rad_per_sec(self):
        """1 rad/s should convert to ~57.3 deg/s."""
        packet = TelemetryPacket(
            timestamp_ms=0, attitude=(0.0, 0.0, 0.0), rates=(1.0, 1.0, 1.0), temp=25.0, flags=0x03
        )

        data = packet_to_ui_telemetry(packet)

        expected = math.degrees(1.0)
        assert abs(data.rates_deg_s[0] - expected) < 0.1
        assert abs(data.rates_deg_s[1] - expected) < 0.1
        assert abs(data.rates_deg_s[2] - expected) < 0.1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

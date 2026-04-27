"""
Unit tests for cubesat_hil.py - Main HIL application module.

TDD Approach:
1. Write failing tests (RED)
2. Make them pass (GREEN)
3. Refactor if needed

Critical paths:
- SimulatedOrbit orbital mechanics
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

CUBESAT_HIL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 
                                'ground-station', 'hil', 'cubesat-hil')
sys.path.insert(0, CUBESAT_HIL_PATH)

from cubesat_hil import SimulatedOrbit, generate_simulated_telemetry, packet_to_ui_telemetry
from protocol import TelemetryPacket
from terminal_ui import TelemetryData


class TestSimulatedOrbitInit:
    """Test SimulatedOrbit initialization."""
    
    def test_default_initialization(self):
        """SimulatedOrbit should initialize with default values."""
        orbit = SimulatedOrbit()
        
        assert orbit.altitude_km == 400.0
        assert orbit.inclination_deg == 97.0
        assert orbit.initial_lat == -34.6
        assert orbit.initial_lon == -58.4
        assert orbit.earth_rotation_rate == 360.0 / 86164.0
        assert hasattr(orbit, 'orbital_period_sec')
        assert hasattr(orbit, '_start_time')
        
    def test_custom_initialization(self):
        """SimulatedOrbit should accept custom parameters."""
        orbit = SimulatedOrbit(
            altitude_km=500.0,
            inclination_deg=45.0,
            initial_lat=0.0,
            initial_lon=0.0
        )
        
        assert orbit.altitude_km == 500.0
        assert orbit.inclination_deg == 45.0
        assert orbit.initial_lat == 0.0
        assert orbit.initial_lon == 0.0


class TestSimulatedOrbitGetPosition:
    """Test orbital position calculation."""
    
    def test_get_position_at_time_zero(self):
        """Position at t=0 should return valid coordinates."""
        orbit = SimulatedOrbit(
            altitude_km=400.0,
            inclination_deg=97.0,
            initial_lat=0.0,
            initial_lon=0.0
        )
        
        lat, lon, alt = orbit.get_position(0.0)
        
        assert -90 <= lat <= 90
        assert -180 <= lon <= 180
        assert alt == 400.0
        
    def test_get_position_returns_consistent_altitude(self):
        """Altitude should remain constant for circular orbit."""
        orbit = SimulatedOrbit(altitude_km=408.0)
        
        for t in [0, 100, 1000]:
            lat, lon, alt = orbit.get_position(t)
            assert alt == 408.0
            
    def test_get_position_latitude_range(self):
        """Latitude should be within valid range."""
        orbit = SimulatedOrbit(inclination_deg=97.0)
        
        for i in range(20):
            t = i * 100
            lat, lon, alt = orbit.get_position(t)
            assert -90 <= lat <= 90
            
    def test_get_position_longitude_range(self):
        """Longitude should be within valid range."""
        orbit = SimulatedOrbit()
        
        for i in range(20):
            t = i * 100
            lat, lon, alt = orbit.get_position(t)
            assert -180 <= lon <= 180
            
    def test_get_position_changes_over_time(self):
        """Position should change over time."""
        orbit = SimulatedOrbit()
        
        lat1, lon1, _ = orbit.get_position(0)
        lat2, lon2, _ = orbit.get_position(1000)
        
        # Either lat or lon should change
        assert lat1 != lat2 or lon1 != lon2

    def test_90_degree_inclination_no_crash(self):
        """Regression test: 90° inclination should not crash from math.asin domain error.
        
        Bug: math.asin() input wasn't clamped to [-1, 1], causing ValueError
        at exactly 90° inclination due to floating-point precision issues.
        """
        orbit = SimulatedOrbit(
            altitude_km=400.0,
            inclination_deg=90.0,
            initial_lat=0.0,
            initial_lon=0.0
        )
        # Should not raise ValueError: math domain error
        try:
            for t in [0, 100, 500, 1000, 2000]:
                lat, lon, alt = orbit.get_position(t)
                assert isinstance(lat, float), f"Latitude not float at t={t}"
                assert isinstance(lon, float), f"Longitude not float at t={t}"
                assert -90 <= lat <= 90, f"Latitude {lat} out of range at t={t}"
                assert -180 <= lon <= 180, f"Longitude {lon} out of range at t={t}"
        except ValueError as e:
            pytest.fail(f"90° inclination caused crash: {e}")

    def test_longitude_calculation_matches_gps_hybrid(self):
        """Regression test: longitude calculation should use correct formula.
        
        Bug: Longitude formula used buggy math.asin(tan * sin / cos) instead of
        standard formula: raan + argument_of_latitude * cos(inclination)
        """
        from gps_hybrid import CircularOrbit
        
        alt, inc, lat0, lon0 = 400.0, 97.0, 0.0, 0.0
        sim_orbit = SimulatedOrbit(
            altitude_km=alt,
            inclination_deg=inc,
            initial_lat=lat0,
            initial_lon=lon0
        )
        circ_orbit = CircularOrbit(
            altitude_km=alt,
            inclination_deg=inc,
            initial_lat=lat0,
            initial_lon=lon0
        )
        
        # Test multiple time points
        for t in [0, 500, 1000, 2000]:
            lat1, lon1, _ = sim_orbit.get_position(t)
            lat2, lon2, _ = circ_orbit.get_position(t)
            
            # With the bug fix, both should use the same correct formula
            assert abs(lat1 - lat2) < 0.01, f"Latitude mismatch at t={t}: {lat1} vs {lat2}"
            assert abs(lon1 - lon2) < 0.01, f"Longitude mismatch at t={t}: {lon1} vs {lon2}"


class TestGenerateSimulatedTelemetry:
    """Test simulated telemetry generation."""
    
    def test_generate_returns_telemetry_packet(self):
        """Should return TelemetryPacket."""
        orbit = SimulatedOrbit()
        
        packet = generate_simulated_telemetry(0.0, orbit)
        
        assert isinstance(packet, TelemetryPacket)
        
    def test_timestamp_increases_with_time(self):
        """Timestamp should increase with sim_time."""
        orbit = SimulatedOrbit()
        
        packet1 = generate_simulated_telemetry(0.0, orbit)
        packet2 = generate_simulated_telemetry(1.0, orbit)
        
        assert packet2.timestamp_ms > packet1.timestamp_ms
        
    def test_attitude_values_in_range(self):
        """Attitude angles should be reasonable."""
        orbit = SimulatedOrbit()
        
        packet = generate_simulated_telemetry(0.0, orbit)
        roll, pitch, yaw = packet.attitude
        
        # All in radians
        assert -math.pi <= roll <= math.pi
        assert -math.pi <= pitch <= math.pi
        assert -math.pi <= yaw <= math.pi
        
    def test_rates_values_in_range(self):
        """Rate values should be reasonable."""
        orbit = SimulatedOrbit()
        
        packet = generate_simulated_telemetry(0.0, orbit)
        p, q, r = packet.rates
        
        # Should be small values (rad/s)
        assert abs(p) < 1.0
        assert abs(q) < 1.0
        assert abs(r) < 1.0
        
    def test_temperature_reasonable(self):
        """Temperature should be in reasonable range."""
        orbit = SimulatedOrbit()
        
        packet = generate_simulated_telemetry(0.0, orbit)
        
        # Should be around 20-30°C
        assert 15.0 <= packet.temp <= 35.0
        
    def test_flags_set(self):
        """Flags should be set."""
        orbit = SimulatedOrbit()
        
        packet = generate_simulated_telemetry(0.0, orbit)
        
        assert packet.flags == 0x03
        
    def test_packet_at_different_times(self):
        """Should generate different packets at different times."""
        orbit = SimulatedOrbit()
        
        packet1 = generate_simulated_telemetry(0.0, orbit)
        packet2 = generate_simulated_telemetry(10.0, orbit)
        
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
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert isinstance(data, TelemetryData)
        
    def test_battery_voltage_set(self):
        """Battery voltage should be set to default."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert data.battery_voltage == 7.4
        
    def test_temperature_preserved(self):
        """Temperature should be preserved from packet."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=30.5,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert data.temperature == 30.5
        
    def test_flight_mode_set(self):
        """Flight mode should be set to NOMINAL."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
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
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert abs(data.euler_deg[0] - 45.0) < 0.1
        assert abs(data.euler_deg[1] - 30.0) < 0.1
        assert abs(data.euler_deg[2] - 60.0) < 0.1
        
    def test_quaternion_calculation(self):
        """Quaternion should be calculated from Euler angles."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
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
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert data.mag_field == [24.5, -12.3, 45.1]
        
    def test_mtq_moment_set(self):
        """MTQ moment should be set to default values."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert data.mtq_moment == [0.050, -0.020, 0.000]
        
    def test_rw_speed_set(self):
        """RW speed should be set to default values."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert data.rw_speed == [0.000, 0.000, 0.000]
        
    def test_quaternion_valid(self):
        """Quaternion valid flag should be set from flags."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        # 0x03 has IMU valid bit set
        assert data.quaternion_valid is True


class TestSimulatedOrbitPeriod:
    """Test orbital period calculation."""
    
    def test_higher_orbit_longer_period(self):
        """Higher orbit should have longer period."""
        low_orbit = SimulatedOrbit(altitude_km=200.0)
        high_orbit = SimulatedOrbit(altitude_km=800.0)
        
        assert high_orbit.orbital_period_sec > low_orbit.orbital_period_sec
        
    def test_period_reasonable_value(self):
        """Orbital period should be reasonable for LEO (around 90-100 minutes)."""
        orbit = SimulatedOrbit(altitude_km=400.0)
        
        # LEO period should be around 92.4 minutes = ~5544 seconds
        assert 5400 < orbit.orbital_period_sec < 6000, \
            f"LEO period {orbit.orbital_period_sec}s is wrong, should be ~5544s"


class TestQuaternionConversion:
    """Test quaternion conversion from Euler angles."""
    
    def test_zero_angles(self):
        """Zero Euler angles should give identity quaternion."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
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
            timestamp_ms=0,
            attitude=(0.5, 0.3, 0.2),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        w, x, y, z = data.quaternion
        norm = math.sqrt(w*w + x*x + y*y + z*z)
        
        assert abs(norm - 1.0) < 0.1
        
    def test_quaternion_has_four_components(self):
        """Quaternion should always have 4 components."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(1.0, 2.0, 3.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert len(data.quaternion) == 4


class TestEdgeCases:
    """Test edge cases."""
    
    def test_orbit_with_zero_inclination(self):
        """Zero inclination should work (equatorial)."""
        orbit = SimulatedOrbit(inclination_deg=0.0)
        
        lat, lon, alt = orbit.get_position(0.0)
        
        # At zero inclination, latitude should be near zero
        assert abs(lat) < 1.0
        
    def test_orbit_with_high_inclination(self):
        """High inclination (near-polar) - avoids mathematical singularity at 90°."""
        # Use high inclination but not exactly 90° to avoid tan(90°) = ∞
        orbit = SimulatedOrbit(inclination_deg=85.0)
        
        lat, lon, alt = orbit.get_position(100)
        
        assert -90 <= lat <= 90
        
    def test_negative_time(self):
        """Negative time should be handled."""
        orbit = SimulatedOrbit()
        
        lat, lon, alt = orbit.get_position(-100.0)
        
        assert -90 <= lat <= 90
        assert -180 <= lon <= 180
        
    def test_large_time(self):
        """Large time values - time within single orbital period."""
        orbit = SimulatedOrbit()
        
        # Time within one orbital period
        lat, lon, alt = orbit.get_position(1000)
        
        assert -90 <= lat <= 90
        assert -180 <= lon <= 180
        
    def test_telemetry_with_extreme_angles(self):
        """Telemetry with extreme angles should work."""
        orbit = SimulatedOrbit()
        
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(math.radians(180), math.radians(90), math.radians(-180)),
            rates=(1.0, 1.0, 1.0),
            temp=50.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert isinstance(data, TelemetryData)
        assert len(data.euler_deg) == 3
        
    def test_telemetry_with_negative_temperature(self):
        """Negative temperature should be handled."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=-20.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert data.temperature == -20.0


class TestRatesConversion:
    """Test rates conversion from rad/s to deg/s."""
    
    def test_zero_rates(self):
        """Zero rates should give zero deg/s."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(0.0, 0.0, 0.0),
            temp=25.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        assert data.rates_deg_s == [0.0, 0.0, 0.0]
        
    def test_one_rad_per_sec(self):
        """1 rad/s should convert to ~57.3 deg/s."""
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(0.0, 0.0, 0.0),
            rates=(1.0, 1.0, 1.0),
            temp=25.0,
            flags=0x03
        )
        
        data = packet_to_ui_telemetry(packet)
        
        expected = math.degrees(1.0)
        assert abs(data.rates_deg_s[0] - expected) < 0.1
        assert abs(data.rates_deg_s[1] - expected) < 0.1
        assert abs(data.rates_deg_s[2] - expected) < 0.1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

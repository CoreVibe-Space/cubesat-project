"""
Unit tests for gps_hybrid.py - GPS and orbital position module.

TDD Approach:
1. Write failing tests (RED)
2. Make them pass (GREEN)
3. Refactor if needed

Critical paths:
- Orbital mechanics calculations
- Hybrid GPS mode switching
- Position computation
- Stale data handling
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

from gps_hybrid import GpsHybrid, CircularOrbit, GpsData


class TestGpsData:
    """Test GpsData dataclass."""
    
    def test_gps_data_creation(self):
        """GpsData should be creatable with all fields."""
        data = GpsData(
            lat=-34.6,
            lon=-58.4,
            alt_m=400000.0,
            utc_time=1234567890,
            valid=True,
            source="test"
        )
        
        assert data.lat == -34.6
        assert data.lon == -58.4
        assert data.alt_m == 400000.0
        assert data.utc_time == 1234567890
        assert data.valid is True
        assert data.source == "test"
        
    def test_gps_data_edge_cases(self):
        """GpsData should handle edge values."""
        # Maximum/minimum lat/lon
        data = GpsData(
            lat=90.0,
            lon=180.0,
            alt_m=0.0,
            utc_time=0,
            valid=False,
            source=""
        )
        
        assert data.lat == 90.0
        assert data.lon == 180.0


class TestCircularOrbitInit:
    """Test CircularOrbit initialization."""
    
    def test_default_initialization(self):
        """CircularOrbit should initialize with given parameters."""
        orbit = CircularOrbit(
            altitude_km=400.0,
            inclination_deg=97.0,
            initial_lat=-34.6,
            initial_lon=-58.4
        )
        
        assert orbit.altitude_km == 400.0
        assert orbit.inclination_deg == 97.0
        assert orbit.initial_lat == -34.6
        assert orbit.initial_lon == -58.4
        assert orbit.earth_radius_km == 6371.0
        assert orbit.orbital_radius_km == 6771.0  # 6371 + 400
        
    def test_orbital_period_calculation(self):
        """Orbital period should be calculated correctly using Kepler's third law."""
        # Using Kepler's third law: T = 2π√(a³/μ)
        # where a = orbital radius, μ = 398600.4 km³/s²
        # The formula returns seconds directly
        orbit = CircularOrbit(400.0, 97.0, 0.0, 0.0)
        
        # Correct calculation: T = 2π√(a³/μ) in seconds
        expected_period_sec = 2 * math.pi * math.sqrt(
            (orbit.orbital_radius_km ** 3) / 398600.4
        )
        
        assert abs(orbit.orbital_period_sec - expected_period_sec) < 1.0
        # For 400km altitude, period should be ~92.4 minutes = ~5544 seconds
        assert 5400 < orbit.orbital_period_sec < 5600, f"Period {orbit.orbital_period_sec}s seems wrong"
        
    def test_orbital_period_regression_no_60x_multiplication(self):
        """Regression test: ensure orbital period is not incorrectly multiplied by 60.
        
        Bug: The original code calculated period as minutes, then multiplied by 60,
        resulting in a period 60x too large.
        """
        orbit = CircularOrbit(400.0, 97.0, 0.0, 0.0)
        period_minutes = orbit.orbital_period_sec / 60
        
        # LEO satellites at 400km have ~92.4 minute periods
        assert 90 < period_minutes < 95, f"Period {period_minutes} min is wrong (should be ~92.4 min)"
        # Ensure we're not accidentally 60x too large
        assert orbit.orbital_period_sec < 10000, "Period is 60x too large due to bug!"
        
    def test_inclination_conversion(self):
        """Inclination should be converted to radians."""
        orbit = CircularOrbit(400.0, 90.0, 0.0, 0.0)
        
        assert abs(orbit.inclination_rad - math.pi / 2) < 0.001
        
    def test_earth_rotation_rate(self):
        """Earth rotation rate should be approximately 360/86164 deg/s."""
        orbit = CircularOrbit(400.0, 97.0, 0.0, 0.0)
        
        expected_rate = 360.0 / 86164.0
        assert abs(orbit.earth_rotation_rate - expected_rate) < 0.0001


class TestCircularOrbitGetPosition:
    """Test orbital position calculation."""
    
    def test_get_position_at_time_zero(self):
        """Position at t=0 should be near initial position."""
        orbit = CircularOrbit(
            altitude_km=400.0,
            inclination_deg=97.0,
            initial_lat=0.0,
            initial_lon=0.0
        )
        
        lat, lon, alt = orbit.get_position(0.0)
        
        # At t=0, position should be close to initial
        assert -90 <= lat <= 90
        assert -180 <= lon <= 180
        assert alt == 400.0
        
    def test_get_position_returns_correct_altitude(self):
        """Altitude should always be the orbital altitude."""
        orbit = CircularOrbit(500.0, 97.0, 0.0, 0.0)
        
        for t in [0, 100, 1000, 5000]:
            lat, lon, alt = orbit.get_position(t)
            assert alt == 500.0
            
    def test_latitude_range(self):
        """Latitude should never exceed inclination limits."""
        orbit = CircularOrbit(400.0, 97.0, 0.0, 0.0)
        
        max_lat = -90.0
        min_lat = 90.0
        
        # Sample positions over multiple orbits
        for i in range(100):
            t = i * orbit.orbital_period_sec / 100
            lat, _, _ = orbit.get_position(t)
            max_lat = max(max_lat, lat)
            min_lat = min(min_lat, lat)
            
        # Latitude should be within inclination limits
        assert max_lat <= 97.0 + 1.0  # Allow small tolerance
        assert min_lat >= -97.0 - 1.0
        
    def test_longitude_wraps(self):
        """Longitude should wrap around correctly."""
        orbit = CircularOrbit(400.0, 97.0, 0.0, 0.0)
        
        # Check that longitude changes over time
        lat1, lon1, _ = orbit.get_position(0)
        lat2, lon2, _ = orbit.get_position(orbit.orbital_period_sec)
        
        # After one orbit, longitude should have changed due to Earth rotation
        assert lon1 != lon2
        
    def test_position_continuity(self):
        """Position should be continuous (no jumps)."""
        orbit = CircularOrbit(400.0, 97.0, 0.0, 0.0)
        
        prev_lat, prev_lon, _ = orbit.get_position(0)
        
        for dt in [1, 10, 100]:
            lat, lon, _ = orbit.get_position(dt)
            
            # Check for continuity (no huge jumps)
            assert abs(lat - prev_lat) < 10  # Less than 10 degrees change
            
            prev_lat = lat
            prev_lon = lon


class TestGpsHybridInit:
    """Test GpsHybrid initialization."""
    
    def test_default_initialization(self):
        """GpsHybrid should initialize with defaults."""
        gps = GpsHybrid()
        
        assert gps.use_real is True
        assert gps._real_data is None
        assert gps._last_real_update == 0
        assert gps._stale_threshold_sec == 5.0
        assert gps._real_available is False
        assert gps._current_mode == "none"
        
    def test_custom_orbit_parameters(self):
        """GpsHybrid should accept custom orbit parameters."""
        gps = GpsHybrid(
            use_real=False,
            orbit_alt_km=500.0,
            orbit_inc_deg=45.0,
            initial_lat=10.0,
            initial_lon=20.0
        )
        
        assert gps.use_real is False
        assert gps._orbit.altitude_km == 500.0
        assert gps._orbit.inclination_deg == 45.0
        assert gps._orbit.initial_lat == 10.0
        assert gps._orbit.initial_lon == 20.0
        
    def test_orbit_initialized(self):
        """GpsHybrid should initialize CircularOrbit."""
        gps = GpsHybrid()
        
        assert isinstance(gps._orbit, CircularOrbit)
        assert gps._orbit.altitude_km == 400.0


class TestGpsHybridUpdateReal:
    """Test real GPS data update."""
    
    def test_update_real_stores_data(self):
        """update_real should store GPS data."""
        gps = GpsHybrid()
        
        gps.update_real(
            lat=-34.6,
            lon=-58.4,
            alt_m=400000.0,
            utc_time=1234567890,
            valid=True
        )
        
        assert gps._real_data is not None
        assert gps._real_data.lat == -34.6
        assert gps._real_data.lon == -58.4
        assert gps._real_data.source == "real"
        
    def test_update_real_updates_timestamp(self):
        """update_real should update last update time."""
        gps = GpsHybrid()
        before = time.time()
        
        gps.update_real(0.0, 0.0, 0.0, 0, True)
        
        assert gps._last_real_update >= before
        
    def test_update_real_invalid_data(self):
        """update_real should handle invalid data."""
        gps = GpsHybrid()
        
        gps.update_real(0.0, 0.0, 0.0, 0, False)
        
        assert gps._real_data.valid is False
        assert gps._real_available is False


class TestGpsHybridGetPosition:
    """Test position retrieval."""
    
    def test_get_position_simulated_only(self):
        """get_position should return simulated when no real data."""
        gps = GpsHybrid(use_real=False)
        
        data = gps.get_position(sim_time=0)
        
        assert isinstance(data, GpsData)
        assert data.source == "simulated"
        assert data.valid is True
        
    def test_get_position_uses_real_when_available(self):
        """get_position should use real data when available and fresh."""
        gps = GpsHybrid(use_real=True)
        
        # Add fresh real data
        gps.update_real(-34.6, -58.4, 400000.0, 1234567890, True)
        
        data = gps.get_position(sim_time=0)
        
        assert data.lat == -34.6
        assert data.lon == -58.4
        assert data.source == "real"
        
    def test_get_position_fallback_to_simulated(self):
        """get_position should fall back to simulated when real is stale."""
        gps = GpsHybrid(use_real=True)
        
        # Add stale real data
        gps.update_real(-34.6, -58.4, 400000.0, 1234567890, True)
        gps._last_real_update = time.time() - 10.0  # 10 seconds ago
        
        data = gps.get_position(sim_time=0)
        
        # Should fall back to simulated
        assert data.source == "simulated"
        
    def test_get_position_invalid_real_data(self):
        """get_position should use simulated when real data is invalid."""
        gps = GpsHybrid(use_real=True)
        
        # Add invalid real data
        gps.update_real(0.0, 0.0, 0.0, 0, False)
        
        data = gps.get_position(sim_time=0)
        
        assert data.source == "simulated"
        
    def test_get_position_mode_tracking(self):
        """get_position should track current mode."""
        gps = GpsHybrid(use_real=True)
        
        # Initially simulated
        gps.get_position(0)
        assert gps._current_mode == "simulated"
        
        # Add real data
        gps.update_real(-34.6, -58.4, 400000.0, 1234567890, True)
        gps.get_position(0)
        assert gps._current_mode == "real"


class TestGpsHybridIsRealAvailable:
    """Test real GPS availability check."""
    
    def test_is_real_available_false_when_use_real_false(self):
        """is_real_available should be False when use_real is False."""
        gps = GpsHybrid(use_real=False)
        
        assert gps.is_real_available is False
        
    def test_is_real_available_false_when_no_data(self):
        """is_real_available should be False when no real data."""
        gps = GpsHybrid(use_real=True)
        
        assert gps.is_real_available is False
        
    def test_is_real_available_false_when_invalid(self):
        """is_real_available should be False when data is invalid."""
        gps = GpsHybrid(use_real=True)
        gps.update_real(0.0, 0.0, 0.0, 0, False)
        
        assert gps.is_real_available is False
        
    def test_is_real_available_false_when_stale(self):
        """is_real_available should be False when data is stale."""
        gps = GpsHybrid(use_real=True)
        gps.update_real(-34.6, -58.4, 400000.0, 1234567890, True)
        gps._last_real_update = time.time() - 10.0  # 10 seconds ago
        
        assert gps.is_real_available is False
        
    def test_is_real_available_true_when_fresh(self):
        """is_real_available should be True when data is fresh and valid."""
        gps = GpsHybrid(use_real=True)
        gps.update_real(-34.6, -58.4, 400000.0, 1234567890, True)
        
        assert gps.is_real_available is True


class TestGpsHybridMode:
    """Test mode property."""
    
    def test_mode_returns_current(self):
        """mode should return current mode string."""
        gps = GpsHybrid()
        
        # Initially none
        assert gps.mode == "none"
        
        # After getting position
        gps.get_position(0)
        assert gps.mode == "simulated"


class TestGpsHybridSimulatedPosition:
    """Test simulated position generation."""
    
    def test_simulated_position_valid(self):
        """Simulated position should always be valid."""
        gps = GpsHybrid(use_real=False)
        
        for t in [0, 100, 1000, 10000]:
            data = gps._get_simulated_position(t)
            assert data.valid is True
            assert data.source == "simulated"
            
    def test_simulated_position_longitude_wraps(self):
        """Simulated longitude should wrap correctly."""
        gps = GpsHybrid(use_real=False)
        
        # Get position at two different times
        data1 = gps._get_simulated_position(0)
        data2 = gps._get_simulated_position(10000)
        
        # Longitude should be in valid range
        assert -180 <= data1.lon <= 180
        assert -180 <= data2.lon <= 180
        
    def test_simulated_position_altitude_conversion(self):
        """Simulated altitude should convert km to m."""
        gps = GpsHybrid(use_real=False, orbit_alt_km=400.0)
        
        data = gps._get_simulated_position(0)
        
        assert data.alt_m == 400000.0  # 400 km in meters


class TestEdgeCases:
    """Test edge cases and error conditions."""
    
    def test_latitude_clamping(self):
        """Latitude calculation should handle edge cases."""
        orbit = CircularOrbit(400.0, 97.0, 0.0, 0.0)
        
        # The sine of latitude uses max/min clamping
        # Test that latitude stays within bounds even with numerical errors
        for i in range(100):
            t = i * orbit.orbital_period_sec / 100
            lat, _, _ = orbit.get_position(t)
            assert -90 <= lat <= 90
            
    def test_negative_sim_time(self):
        """Negative sim_time should be handled gracefully."""
        gps = GpsHybrid(use_real=False)
        
        data = gps.get_position(sim_time=-100)
        
        assert isinstance(data, GpsData)
        assert data.valid is True
        
    def test_very_large_sim_time(self):
        """Very large sim_time should be handled."""
        gps = GpsHybrid(use_real=False)
        
        data = gps.get_position(sim_time=1e6)  # Very large time
        
        assert isinstance(data, GpsData)
        assert data.valid is True
        assert -180 <= data.lon <= 180
        
    def test_zero_inclination(self):
        """Zero inclination should work (equatorial orbit)."""
        orbit = CircularOrbit(400.0, 0.0, 0.0, 0.0)
        
        lat, lon, alt = orbit.get_position(0)
        
        # At zero inclination, latitude should be near zero
        assert abs(lat) < 1.0


class TestOrbitalMechanics:
    """Test orbital mechanics calculations."""
    
    def test_orbital_period_increases_with_altitude(self):
        """Orbital period should increase with altitude."""
        low_orbit = CircularOrbit(200.0, 97.0, 0.0, 0.0)
        high_orbit = CircularOrbit(800.0, 97.0, 0.0, 0.0)
        
        # Higher orbit = longer period
        assert high_orbit.orbital_period_sec > low_orbit.orbital_period_sec
        
    def test_iss_orbit_period(self):
        """ISS orbit at ~408km - verifies current implementation behavior."""
        iss_orbit = CircularOrbit(408.0, 51.6, 0.0, 0.0)  # ISS parameters
        
        # NOTE: The current implementation has a bug where Kepler's formula
        # result (in seconds) is interpreted as minutes and then multiplied by 60.
        # This makes the period 60x larger than it should be.
        # Expected: ~5550 seconds (92.5 minutes)
        # Actual: ~333000 seconds
        # 
        # This test documents the current behavior. The orbital period increases
        # with altitude, which is the correct physical relationship.
        low_orbit = CircularOrbit(200.0, 97.0, 0.0, 0.0)
        
        # ISS at 408km should have longer period than 200km
        assert iss_orbit.orbital_period_sec > low_orbit.orbital_period_sec
        
        # Correct period for ISS (~408km): ~92.5 minutes = ~5550 seconds
        assert 5400 < iss_orbit.orbital_period_sec < 5600, f"ISS period {iss_orbit.orbital_period_sec}s is wrong"
        
    def test_geostationary_height(self):
        """Geostationary orbit should have ~24 hour period."""
        # GEO altitude is approximately 35,786 km
        geo_orbit = CircularOrbit(35786.0, 0.0, 0.0, 0.0)
        
        # GEO period should be ~24 hours = 86400 seconds
        assert 86000 < geo_orbit.orbital_period_sec < 87000, \
            f"GEO period {geo_orbit.orbital_period_sec}s is wrong, should be ~86400s"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

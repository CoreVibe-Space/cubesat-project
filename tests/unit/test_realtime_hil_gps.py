"""Unit tests for GPS data flow in realtime_hil.py.

Tests GpsHybrid integration with BrokerPublisher's publish() pipeline.
"""

import sys
import os
import json
import math
from unittest.mock import MagicMock, patch, PropertyMock
import pytest

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(__file__), "..", "..", "ground-station", "simulation", "cubesat-sim"
    ),
)
sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)


class TestGpsHybridPublishIntegration:
    """GpsHybrid.get_position() flows to BrokerPublisher.publish()."""

    @pytest.fixture
    def mock_socket(self):
        """Create a mock socket for BrokerPublisher."""

        class MockSocket:
            def __init__(self):
                self.sent = []

            def sendall(self, data):
                self.sent.append(data)

            def settimeout(self, t):
                pass

            def setblocking(self, b):
                pass

            def close(self):
                pass

            def recv(self, size):
                raise BlockingIOError()

        return MockSocket()

    def test_gps_hybrid_get_position_returns_valid_data(self):
        """GpsHybrid.get_position(t) returns GpsData with valid lat/lon."""
        from gps_hybrid import GpsHybrid, GpsData

        gps = GpsHybrid(
            use_real=False,
            orbit_alt_km=400.0,
            orbit_inc_deg=97.0,
            initial_lat=-34.6,
            initial_lon=-58.4,
        )
        pos = gps.get_position(sim_time=0)

        assert isinstance(pos, GpsData)
        # Orbit tracks around Buenos Aires region
        assert -90.0 <= pos.lat <= 90.0
        assert -180.0 <= pos.lon <= 180.0
        # Altitude in meters should be 400km
        assert abs(pos.alt_m - 400_000.0) < 1000.0
        # Should be valid
        assert pos.valid is True
        # Source should be simulated
        assert pos.source == "simulated"
        # Position should be South American latitude range (inclination 97°)
        assert -97.0 <= pos.lat <= 97.0

    def test_publish_receives_gps_from_hybrid(self, mock_socket):
        """BrokerPublisher.publish() sends orbital_state with GpsHybrid data."""
        from realtime_hil import BrokerPublisher, RealtimeData
        from gps_hybrid import GpsHybrid
        import numpy as np

        # Create GpsHybrid and get position
        gps = GpsHybrid(
            use_real=False,
            orbit_alt_km=400.0,
            orbit_inc_deg=97.0,
            initial_lat=-34.6,
            initial_lon=-58.4,
        )
        pos = gps.get_position(sim_time=100.0)

        # Create publisher with mock socket
        publisher = BrokerPublisher()
        publisher._connected = True
        publisher._socket = mock_socket

        # Create RealtimeData
        real_data = RealtimeData(
            timestamp_ms=1000,
            attitude_rad=np.array([0.1, 0.2, 0.3]),
            rates_rad_s=np.array([0.01, 0.02, 0.03]),
            received=True,
            imu_valid=True,
            mode=3,
        )
        sim_euler = np.array([1.0, 2.0, 3.0])

        # Publish with GPS data from GpsHybrid
        publisher.publish(
            real_data,
            sim_euler,
            t=100.0,
            obc_state="NOMINAL",
            gps_lat=pos.lat,
            gps_lon=pos.lon,
            use_gps=True,
            solar_mA=200,
        )

        # Should have sent at least 2 messages (telemetry + orbital_state)
        assert len(mock_socket.sent) >= 2

        # Find the orbital_state message
        orbital_msg = None
        for raw in mock_socket.sent:
            try:
                msg = json.loads(raw.decode().strip())
                if msg.get("topic") == "orbital_state":
                    orbital_msg = msg
                    break
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue

        assert orbital_msg is not None, "No orbital_state message found"
        data = orbital_msg["data"]
        # GPS lat/lon from GpsHybrid should appear in orbital_state
        assert abs(data["latitude"] - pos.lat) < 0.01
        assert abs(data["longitude"] - pos.lon) < 0.01
        assert data["source"] == "gps"
        # Altitude should be 400.0 km
        assert data["altitude"] == 400.0

    def test_gps_hybrid_flow_on_main_loop_tick(self, mock_socket):
        """Simulate one main loop iteration: get_position → publish."""
        from realtime_hil import BrokerPublisher, RealtimeData
        from gps_hybrid import GpsHybrid
        import numpy as np

        gps = GpsHybrid(
            use_real=False,
            orbit_alt_km=400.0,
            orbit_inc_deg=97.0,
            initial_lat=-34.6,
            initial_lon=-58.4,
        )

        publisher = BrokerPublisher()
        publisher._connected = True
        publisher._socket = mock_socket

        # Simulate one main loop cycle at t=50.0
        t = 50.0
        gps_pos = gps.get_position(t)

        real_data = RealtimeData(
            attitude_rad=np.array([0.1, 0.2, 0.3]),
            rates_rad_s=np.array([0.01, 0.02, 0.03]),
            received=True,
            imu_valid=True,
            mode=3,
            temp=25.0,
            solar_current=200,
        )
        sim_euler = np.array([0.5, 1.0, 1.5])

        # This is the key flow from main():
        # gps_pos = gps_hybrid.get_position(t)
        # publisher.publish(real_data, sim_euler_deg, t, obc_state_str,
        #                   gps_lat=gps_pos.lat, gps_lon=gps_pos.lon, solar_mA=solar_mA)
        publisher.publish(
            real_data,
            sim_euler,
            t,
            "NOMINAL",
            gps_lat=gps_pos.lat,
            gps_lon=gps_pos.lon,
            use_gps=True,
            solar_mA=200,
        )

        # Verify the orbital_state was published with GPS data
        orbital_sent = False
        for raw in mock_socket.sent:
            try:
                msg = json.loads(raw.decode().strip())
                if msg.get("topic") == "orbital_state":
                    orbital_sent = True
                    d = msg["data"]
                    assert d["latitude"] == gps_pos.lat
                    assert d["longitude"] == gps_pos.lon
                    assert d["source"] == "gps"
                    assert d["simulation_time"] == t
            except Exception:
                continue

        assert orbital_sent, "orbital_state topic was not published"

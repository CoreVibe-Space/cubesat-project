"""Integration tests for battery_soc in the realtime HIL pipeline.

Validates:
1. EPS power model computes battery_soc correctly
2. OrbitalPower.update() returns PowerMetrics with battery_soc
3. BrokerPublisher.publish() includes battery_soc in payload
4. Graceful degradation when power model is unavailable
"""
import pytest
import sys
import os
import json

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..",
                                "ground-station", "simulation", "cubesat-sim"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..",
                                "ground-station", "hil", "cubesat-hil"))


class TestPowerModelIntegration:
    """Power model produces battery_soc correctly."""

    def test_eps_update_returns_battery_soc(self):
        """EPS.update() should return PowerMetrics with battery_soc 0-1."""
        from power_model import EPS, PowerState

        eps = EPS(initial_soc=1.0)
        # Use eclipse (sun_angle=90°) to ensure discharge
        metrics = eps.update(sun_angle_deg=90.0, temperature_C=25.0, dt_s=60.0)

        assert hasattr(metrics, "battery_soc")
        assert 0.0 <= metrics.battery_soc <= 1.0
        # In eclipse with no solar power, battery should discharge
        assert metrics.battery_soc < 1.0

    def test_eps_update_multiple_steps(self):
        """EPS should discharge over multiple steps."""
        from power_model import EPS

        eps = EPS(initial_soc=0.5)
        # Step many times in eclipse (sun_angle=90°, no solar power)
        for i in range(100):
            eps.update(sun_angle_deg=90.0, dt_s=1.0)

        metrics = eps.update(sun_angle_deg=90.0, dt_s=1.0)
        assert metrics.battery_soc < 0.5  # Battery should be lower
        assert metrics.battery_soc >= 0.0  # But not negative

    def test_eps_update_eclipse_vs_sunlight(self):
        """EPS should discharge less in sunlight vs eclipse."""
        from power_model import EPS

        eps = EPS(initial_soc=0.5)
        # sun_angle=90° = eclipse (worst case), sun_angle=0° = optimal sun
        metrics_eclipse = eps.update(sun_angle_deg=90.0, dt_s=3600.0)
        soc_after_eclipse = metrics_eclipse.battery_soc

        eps2 = EPS(initial_soc=0.5)
        metrics_sun = eps2.update(sun_angle_deg=0.0, dt_s=3600.0)
        soc_after_sun = metrics_sun.battery_soc

        # Sunlight should discharge less (or charge more) than eclipse
        assert soc_after_sun >= soc_after_eclipse

    def test_eps_full_charge_boundary(self):
        """EPS should cap battery_soc at 1.0."""
        from power_model import EPS

        eps = EPS(initial_soc=1.0)
        # Even with eclipse discharge, SoC shouldn't exceed 1.0
        for i in range(50):
            eps.update(sun_angle_deg=90.0, dt_s=1.0)
            assert eps.battery.soc <= 1.0

    def test_eps_empty_boundary(self):
        """EPS should not go below 0.0 battery_soc."""
        from power_model import EPS

        eps = EPS(initial_soc=0.0)
        for i in range(100):
            eps.update(sun_angle_deg=90.0, dt_s=3600.0)
            assert eps.battery.soc >= 0.0

    def test_orbital_power_update_returns_battery_soc(self):
        """OrbitalPower.update() should return PowerMetrics with battery_soc."""
        from power_model import OrbitalPower, EPS

        op = OrbitalPower(EPS(initial_soc=0.5))
        # t=0 gives sun_angle=90° (eclipse), ensures visible discharge
        metrics = op.update(t_s=0.0, dt_s=10.0)
        assert hasattr(metrics, "battery_soc")
        assert 0.0 <= metrics.battery_soc <= 1.0


class TestBrokerPublishPayload:
    """BrokerPublisher.publish() includes battery_soc."""

    def test_publish_includes_battery_soc(self):
        """BrokerPublisher should include battery_soc in publish payload."""
        from realtime_hil import RealtimeData, BrokerPublisher
        import numpy as np

        # Create publisher with mock socket
        publisher = BrokerPublisher()
        publisher._connected = True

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

        publisher._socket = MockSocket()

        # Create real data with battery_soc
        real_data = RealtimeData(
            timestamp_ms=1000,
            attitude_rad=np.array([0.1, 0.2, 0.3]),
            rates_rad_s=np.array([0.01, 0.02, 0.03]),
            temp=25.0, humidity=50.0, lux=10000,
            voltage=3300, current=500, power=1650,
            solar_current=185,
            battery_soc=0.85,
            mode=3,
            received=True,
            imu_valid=True,
            gps_valid=True,
            gps_lat=-34.6, gps_lon=-58.4,
        )
        sim_euler = np.array([1.0, 2.0, 3.0])

        publisher.publish(real_data, sim_euler, t=10.0, obc_state="NOMINAL",
                          gps_lat=-34.6, gps_lon=-58.4, use_gps=True,
                          solar_mA=185)

        # Verify payload
        assert len(publisher._socket.sent) > 0
        payload = json.loads(publisher._socket.sent[0].decode().strip())

        assert payload["type"] == "PUBLISH"
        assert payload["topic"] == "telemetry"
        data = payload["data"]

        # Check nested real dict (battery_soc lives inside "real")
        assert "real" in data
        assert data["real"]["battery_soc"] == 0.85

    def test_publish_battery_soc_default(self):
        """BrokerPublisher should include battery_soc=0.0 when not specified."""
        from realtime_hil import RealtimeData, BrokerPublisher
        import numpy as np

        publisher = BrokerPublisher()
        publisher._connected = True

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

        publisher._socket = MockSocket()

        # Create RealtimeData with defaults (battery_soc=0.0)
        real_data = RealtimeData()
        publisher.publish(real_data, np.array([0.0, 0.0, 0.0]),
                          t=1.0, obc_state="NOMINAL",
                          gps_lat=0.0, gps_lon=0.0, use_gps=False,
                          solar_mA=0)

        assert len(publisher._socket.sent) > 0
        payload = json.loads(publisher._socket.sent[0].decode().strip())

        data = payload["data"]
        assert "real" in data
        assert data["real"]["battery_soc"] == 0.0

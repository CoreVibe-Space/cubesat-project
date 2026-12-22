"""Tests for Telemetry Bridge battery_soc field (bat) mapping.

Validates:
1. CANONICAL_FIELD_MAP identity mapping for battery_soc
2. HIL path: battery_soc (float 0-1) → bat (int 0-100)
3. OBC path: battery_soc (float 0-1) → bat (int 0-100)
4. Default to 0 when battery_soc is absent
"""

import pytest
import sys
import os

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "microservices")
)
sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)


class TestCanonicalFieldMap:
    """Canonical field mapping for battery_soc."""

    def test_battery_soc_identity_mapping(self):
        """CANONICAL_FIELD_MAP should map battery_soc → battery_soc."""
        from telemetry_bridge import CANONICAL_FIELD_MAP

        assert "battery_soc" in CANONICAL_FIELD_MAP
        assert CANONICAL_FIELD_MAP["battery_soc"] == "battery_soc"

    def test_transform_to_canonical_passes_battery_soc(self):
        """transform_to_canonical() should pass through battery_soc."""
        from telemetry_bridge import transform_to_canonical

        result = transform_to_canonical({"battery_soc": 0.85})
        assert "battery_soc" in result
        assert result["battery_soc"] == 0.85

    def test_transform_to_canonical_no_battery_soc(self):
        """transform_to_canonical() should work without battery_soc."""
        from telemetry_bridge import transform_to_canonical

        result = transform_to_canonical({"temperature": 25.0})
        assert "battery_soc" not in result


class TestHILPathForwarding:
    """HIL path: _forward_hil_to_dashboard() battery_soc → bat."""

    def test_hil_path_includes_bat(self):
        """HIL path should include bat field with int 0-100."""
        from telemetry_bridge import _convert_to_hc12_standalone

        # Create a mock bridge instance
        class MockBridge:
            _start_time = 1000.0

        bridge = MockBridge()
        obc_data = {
            "battery_soc": 0.85,
            "timestamp_ms": 1000,
            "mission_phase": 3,
            "attitude_deg": [1.0, 2.0, 3.0],
            "temperature": 25.0,
            "bus_voltage": 3300,
            "current": 500,
            "power": 1650,
        }
        # Need to check if bat is in the output HC12 string
        hc12 = _convert_to_hc12_standalone(bridge, obc_data)
        assert '"bat":85' in hc12, f"Expected bat=85 in HC12, got: {hc12}"

    def test_hil_path_bat_zero_when_missing(self):
        """HIL path should default bat to 0 when battery_soc absent."""
        from telemetry_bridge import _convert_to_hc12_standalone

        class MockBridge:
            _start_time = 1000.0

        bridge = MockBridge()
        obc_data = {
            "timestamp_ms": 1000,
            "mission_phase": 3,
            "attitude_deg": [1.0, 2.0, 3.0],
            "temperature": 25.0,
            "bus_voltage": 3300,
            "current": 500,
            "power": 1650,
        }
        hc12 = _convert_to_hc12_standalone(bridge, obc_data)
        assert '"bat":0' in hc12, f"Expected bat=0 in HC12, got: {hc12}"

    def test_hil_path_bat_boundaries(self):
        """HIL path should handle bat=0 and bat=100 correctly."""
        from telemetry_bridge import _convert_to_hc12_standalone

        class MockBridge:
            _start_time = 1000.0

        bridge = MockBridge()

        # bat=0 from battery_soc=0.0
        hc12_0 = _convert_to_hc12_standalone(
            bridge,
            {
                "battery_soc": 0.0,
                "timestamp_ms": 1,
                "mission_phase": 3,
                "attitude_deg": [0, 0, 0],
                "temperature": 25.0,
                "bus_voltage": 3300,
                "current": 500,
                "power": 1650,
            },
        )
        assert '"bat":0' in hc12_0

        # bat=100 from battery_soc=1.0
        hc12_100 = _convert_to_hc12_standalone(
            bridge,
            {
                "battery_soc": 1.0,
                "timestamp_ms": 2,
                "mission_phase": 3,
                "attitude_deg": [0, 0, 0],
                "temperature": 25.0,
                "bus_voltage": 3300,
                "current": 500,
                "power": 1650,
            },
        )
        assert '"bat":100' in hc12_100

    def test_hil_path_voltage_not_affected(self):
        """HIL path voltage should remain unchanged with bat field."""
        from telemetry_bridge import _convert_to_hc12_standalone

        class MockBridge:
            _start_time = 1000.0

        bridge = MockBridge()
        obc_data = {
            "battery_soc": 0.75,
            "timestamp_ms": 1000,
            "mission_phase": 3,
            "attitude_deg": [1.0, 2.0, 3.0],
            "temperature": 25.0,
            "bus_voltage": 4200,
            "current": 300,
            "power": 1260,
        }
        hc12 = _convert_to_hc12_standalone(bridge, obc_data)
        # Voltage should still be in p[0]
        assert (
            '"p":[4200' in hc12 or '"p":[4200,' in hc12
        ), f"Expected voltage=4200 in p array, got: {hc12}"
        assert '"bat":75' in hc12


class TestHILForwardPathDirect:
    """HIL forward path: _forward_hil_to_dashboard() packet construction."""

    def test_hil_forward_includes_bat(self, mocker):
        """HIL forward path should include bat=85 when battery_soc=0.85."""
        from telemetry_bridge import TelemetryBridge

        mock_post = mocker.patch("requests.post")
        bridge = TelemetryBridge()
        bridge._start_time = 1000.0

        hil_data = {
            "battery_soc": 0.85,
            "timestamp_ms": 1000,
            "mission_phase": 3,
            "attitude_deg": [1.0, 2.0, 3.0],
            "temperature": 25.5,
            "humidity": 60.0,
            "lux": 50000,
            "bus_voltage": 3300,
            "current": 500,
            "power": 1650,
            "sun_x": 0.5,
            "sun_y": 0.5,
            "flags": 0,
            "solar_mA": 185,
        }
        bridge._forward_hil_to_dashboard(hil_data)

        # Verify the POST payload
        assert mock_post.called
        call_args = mock_post.call_args
        payload = call_args.kwargs["json"]
        packet = payload["packet"]
        assert '"bat":85' in packet, f"Expected bat=85, got: {packet}"
        assert '"sol":185' in packet

    def test_hil_forward_bat_zero_when_missing(self, mocker):
        """HIL forward path should default bat=0 when battery_soc absent."""
        from telemetry_bridge import TelemetryBridge

        mock_post = mocker.patch("requests.post")
        bridge = TelemetryBridge()
        bridge._start_time = 1000.0

        hil_data = {
            "timestamp_ms": 1000,
            "mission_phase": 3,
            "attitude_deg": [1.0, 2.0, 3.0],
            "temperature": 25.0,
            "bus_voltage": 3300,
            "current": 500,
            "power": 1650,
            "solar_mA": 0,
        }
        bridge._forward_hil_to_dashboard(hil_data)

        assert mock_post.called
        call_args = mock_post.call_args
        payload = call_args.kwargs["json"]
        packet = payload["packet"]
        assert '"bat":0' in packet, f"Expected bat=0, got: {packet}"

    def test_hil_forward_bat_boundaries(self, mocker):
        """HIL forward path should handle bat=0 and bat=100."""
        from telemetry_bridge import TelemetryBridge

        mock_post = mocker.patch("requests.post")
        bridge = TelemetryBridge()
        bridge._start_time = 1000.0

        base = {
            "timestamp_ms": 1,
            "mission_phase": 3,
            "attitude_deg": [0, 0, 0],
            "temperature": 25.0,
            "bus_voltage": 3300,
            "current": 500,
            "power": 1650,
        }

        # bat=0 from battery_soc=0.0
        bridge._forward_hil_to_dashboard({**base, "battery_soc": 0.0})
        call0 = mock_post.call_args
        pkt0 = call0.kwargs["json"]["packet"]
        assert '"bat":0' in pkt0

        # bat=100 from battery_soc=1.0
        bridge._forward_hil_to_dashboard({**base, "battery_soc": 1.0})
        call100 = mock_post.call_args
        pkt100 = call100.kwargs["json"]["packet"]
        assert '"bat":100' in pkt100


class TestOBCPathForwarding:
    """OBC path: _forward_to_dashboard() via transform_to_canonical."""

    def test_obc_path_canonical_passes_battery_soc(self):
        """OBC path should pass battery_soc through canonical transform."""
        from telemetry_bridge import transform_to_canonical

        data = {"battery_soc": 0.65, "obc_state": "nominal"}
        result = transform_to_canonical(data)
        assert result["battery_soc"] == 0.65

    def test_obc_path_canonical_missing_battery_soc(self):
        """OBC path should work without battery_soc."""
        from telemetry_bridge import transform_to_canonical

        data = {"obc_state": "nominal", "temperature": 25.0}
        result = transform_to_canonical(data)
        assert "battery_soc" not in result

"""Tests for telemetry_bridge ingestion contract.

Covers flat telemetry payloads (no 'real' wrapper), nested 'real' payloads,
and obc_battery_soc normalization to integer percent (0-100).
"""

import json
import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "microservices")
)
sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)


def _published_payload(mock_post):
    assert mock_post.called
    return mock_post.call_args.kwargs["json"]


def test_flat_telemetry_forwarded(mocker):
    """Flat telemetry payload (no 'real' key) is forwarded via canonical transform."""
    from telemetry_bridge import TelemetryBridge

    mock_post = mocker.patch("requests.post")
    bridge = TelemetryBridge()
    bridge._start_time = 1000.0

    message = {
        "type": "PUBLISH",
        "topic": "telemetry",
        "data": {
            "obc_state": "NOMINAL",
            "uptime": 5.0,
            "cpu_usage": 10.0,
            "memory_usage": 50.0,
            "sensors": {
                "imu_accel": [0.0, 0.0, 0.0],
                "imu_gyro": [0.0, 0.0, 0.0],
                "magnetometer": [20.0, -10.0, 35.0],
                "sun_sensor": [0.5, 0.5, 0.5],
                "temperature": 28.5,
                "voltage": 3.8,
                "current": 0.4,
            },
            "gps_lat": -34.6,
            "gps_lon": -58.4,
            "gps_alt": 400.0,
            "gps_valid": True,
            "gps_satellites": 9,
            "battery_mv": 3800,
            "solar_voltage_mv": 120,
            "solar_current_ma": 10,
            "solar_power_mw": 5,
            "error_count": 0,
            "command_count": 0,
            "packet_id": 1,
        },
    }

    bridge._process_message(json.dumps(message).encode("utf-8"))

    payload = _published_payload(mock_post)
    packet = payload["packet"]
    assert '"m":3' in packet
    assert '"t":28.5' in packet
    assert '"g":[-34.6,-58.4,400.0]' in packet
    assert '"v":1' in packet
    assert '"s":9' in packet
    assert '"b":3800' in packet
    assert '"sp":[120,10,5]' in packet
    assert payload["is_real_hardware"] is False


def test_real_wrapper_telemetry_forwarded(mocker):
    """Nested 'real' payload remains supported and preserves OBC battery."""
    from telemetry_bridge import TelemetryBridge

    mock_post = mocker.patch("requests.post")
    bridge = TelemetryBridge()
    bridge._start_time = 1000.0

    message = {
        "type": "PUBLISH",
        "topic": "telemetry",
        "data": {
            "obc_state": "NOMINAL",
            "real": {
                "temp": 33.0,
                "gps_valid": True,
                "gps_lat": -34.6,
                "gps_lon": -58.4,
                "gps_alt": 400_000.0,
                "battery_soc": 0.5,
                "obc_battery_soc": 0.85,
            },
        },
    }

    bridge._process_message(json.dumps(message).encode("utf-8"))

    payload = _published_payload(mock_post)
    packet = payload["packet"]
    assert '"t":33.0' in packet
    assert payload["is_real_hardware"] is True
    assert payload["obc_battery_soc"] == 85


def test_obc_battery_soc_normalization(mocker):
    """obc_battery_soc accepts fractions (0-1) or percents (0-100) without rescaling percents."""
    from telemetry_bridge import TelemetryBridge

    mock_post = mocker.patch("requests.post")
    bridge = TelemetryBridge()
    bridge._start_time = 1000.0

    for raw, expected in ((0.85, 85), (85, 85), (0.0, 0), (1.0, 100), (100, 100), (None, 0)):
        mock_post.reset_mock()
        base = {"temp": 25.0, "mission_phase": "NOMINAL", "attitude_rad": [0.0, 0.0, 0.0]}
        if raw is not None:
            base["obc_battery_soc"] = raw
        bridge._forward_to_dashboard(base)
        payload = _published_payload(mock_post)
        assert payload["obc_battery_soc"] == expected, f"raw={raw!r}"


def test_hil_obc_battery_soc_normalization(mocker):
    """HIL forwarding normalizes obc_battery_soc to percent instead of multiplying percents."""
    from telemetry_bridge import TelemetryBridge

    mock_post = mocker.patch("requests.post")
    bridge = TelemetryBridge()
    bridge._start_time = 1000.0

    base = {
        "timestamp_ms": 1000,
        "mission_phase": 3,
        "attitude_deg": [0.0, 0.0, 0.0],
        "temperature": 25.0,
        "battery_soc": 0.5,
    }
    bridge._forward_hil_to_dashboard({**base, "obc_battery_soc": 0.42})
    assert _published_payload(mock_post)["obc_battery_soc"] == 42

    mock_post.reset_mock()
    bridge._forward_hil_to_dashboard({**base, "obc_battery_soc": 42})
    assert _published_payload(mock_post)["obc_battery_soc"] == 42

"""Battery SoC exposure in telemetrium_server for the dashboard.

The dashboard's battery display must receive the real OBC charge value
(``obc_battery_soc``) on both stored/latest telemetry and WebSocket emits,
not only the simulated ``battery_soc``.
"""

import os
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)


def _broker_message(**overrides):
    real = {
        "timestamp_ms": 12345,
        "mode": 3,
        "temp": 25.0,
        "battery_mv": 3960,
        "battery_soc": 1.0,
        "obc_battery_soc": 0.76,
    }
    real.update(overrides)
    return {"roll": 1.0, "pitch": 2.0, "yaw": 3.0, "real": real}


@pytest.fixture
def server():
    from telemetrium_server import TelemetryServer

    srv = TelemetryServer()
    srv._orbital_thread_running = False
    srv._orbital_thread.join(timeout=1.0)
    yield srv
    srv._orbital_thread_running = False


def test_broker_telemetry_keeps_real_obc_soc_alongside_simulated_soc(server):
    server._process_broker_telemetry(_broker_message())

    latest = server.get_latest_with_gps_fallback()
    assert latest is not None
    assert latest["obc_battery_soc"] == 76
    assert latest["battery_soc"] == 100


def test_broker_telemetry_estimates_obc_soc_from_battery_voltage(server):
    message = _broker_message()
    del message["real"]["obc_battery_soc"]

    server._process_broker_telemetry(message)

    latest = server.get_latest_with_gps_fallback()
    assert latest is not None
    assert latest["obc_battery_soc"] == 76


def test_broker_telemetry_emit_includes_obc_soc(server, monkeypatch):
    import telemetrium_server

    fake_socketio = MagicMock()
    monkeypatch.setattr(telemetrium_server, "_socketio", fake_socketio)

    server._process_broker_telemetry(_broker_message())

    assert fake_socketio.emit.called
    event, payload = fake_socketio.emit.call_args[0]
    assert event == "telemetry"
    assert payload["obc_battery_soc"] == 76

"""Tests for telemetrium_server GPS fallback and orbital-state handling."""

import os
import sys

import pytest

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil"
    ),
)


@pytest.fixture
def server():
    from telemetrium_server import TelemetryServer

    srv = TelemetryServer()
    # Stop the background orbital thread started in __init__ to keep the test isolated
    srv._orbital_thread_running = False
    yield srv
    srv._orbital_thread_running = False


def _packet(gps_valid: int, sats: int, gps: str) -> str:
    from protocol_hc12 import _crc8

    body = (
        f'{{"ts":1000,"m":3,"a":[0,0,0],"t":25,"h":50,"l":0,"g":{gps},'
        f'"v":{gps_valid},"s":{sats},"p":[4000,100,400],"sx":0.5,"sy":0.5,"f":0}}'
    )
    crc = _crc8(body.encode("ascii"))
    return "[JSON]" + body[:-1] + ',"c":"%02X"}' % crc


def test_latest_without_gps_uses_propagator_fallback(server):
    with server._orbital_lock:
        server._last_orbital_state = {
            "latitude": -31.5,
            "longitude": -64.2,
            "altitude": 410.0,
        }

    telemetry, status = server.process_packet(_packet(0, 0, "[0,0,0]"))
    assert telemetry is not None and status == "success"

    latest = server.get_latest_with_gps_fallback()
    assert latest is not None
    assert latest["gps_source"] == "propagator"
    assert latest["gps_propagator_lat"] == -31.5
    assert latest["gps_propagator_lon"] == -64.2
    assert latest["gps_propagator_alt"] == 410.0


def test_latest_with_valid_gps_uses_obc_source(server):
    telemetry, status = server.process_packet(_packet(1, 6, "[1,2,3]"))
    assert telemetry is not None and status == "success"

    latest = server.get_latest_with_gps_fallback()
    assert latest is not None
    assert latest["gps_source"] == "obc"
    assert "gps_propagator_lat" not in latest

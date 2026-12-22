"""Tests for the unified GPS data flow across realtime_hil and obc_sim."""

import json
import os
import sys
from unittest.mock import MagicMock

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for rel_path in (
    ("ground-station", "simulation", "cubesat-sim"),
    ("ground-station", "hil", "cubesat-hil"),
    ("ground-station", "microservices"),
):
    path = os.path.join(REPO_ROOT, *rel_path)
    if path not in sys.path:
        sys.path.insert(0, path)


class _MockSocket:
    """Capture bytes sent by BrokerPublisher."""

    def __init__(self):
        self.sent = []

    def sendall(self, data):
        self.sent.append(data)

    def settimeout(self, timeout):
        pass

    def setblocking(self, flag):
        pass

    def close(self):
        pass

    def recv(self, size):
        raise BlockingIOError()


class _RecordingPublisher:
    """Fake BrokerPublisher that records publish() calls."""

    instances: list = []

    def __init__(self, host="127.0.0.1", port=5555):
        self.host = host
        self.port = port
        self.calls = []
        self.closed = False
        _RecordingPublisher.instances.append(self)

    def connect(self):
        return True

    def publish(
        self,
        real_data,
        sim_euler_deg,
        t,
        obc_state="NOMINAL",
        gps_lat=None,
        gps_lon=None,
        use_gps=True,
        solar_mA=0,
    ):
        self.calls.append(
            {
                "gps_lat": gps_lat,
                "gps_lon": gps_lon,
                "use_gps": use_gps,
                "t": t,
            }
        )

    def get_command(self):
        return None

    def publish_response(self, response):
        pass

    def close(self):
        self.closed = True


def _run_main(monkeypatch, argv):
    import realtime_hil

    monkeypatch.setattr(realtime_hil.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(sys, "argv", ["realtime_hil.py", *argv])
    realtime_hil.main()


def test_gps_hybrid_publish_called(monkeypatch):
    """main() instantiates GpsHybrid and passes its position to publish()."""
    import realtime_hil
    from gps_hybrid import GpsData

    gps_instance = MagicMock()
    gps_instance.get_position.return_value = GpsData(
        lat=-12.5,
        lon=-45.25,
        alt_m=400000.0,
        utc_time=0,
        valid=True,
        source="simulated",
    )
    gps_cls = MagicMock(return_value=gps_instance)

    _RecordingPublisher.instances = []
    monkeypatch.setattr(realtime_hil, "GpsHybrid", gps_cls)
    monkeypatch.setattr(realtime_hil, "BrokerPublisher", _RecordingPublisher)

    _run_main(monkeypatch, ["--mock", "--publish", "--duration", "0.1", "--no-log"])

    assert gps_cls.called
    assert gps_cls.call_args.kwargs["use_real"] is False
    assert gps_instance.get_position.called

    publisher = _RecordingPublisher.instances[0]
    assert publisher.calls
    for call in publisher.calls:
        assert call["gps_lat"] == -12.5
        assert call["gps_lon"] == -45.25


def test_obc_telemetry_gps_fields(monkeypatch):
    """obc_sim telemetry packet contains GPS values from orbital state."""
    from obc_sim import OBCSimulator

    sim = OBCSimulator()
    sim._orbital_state = {
        "latitude": -34.6,
        "longitude": -58.4,
        "altitude": 400.0,
        "b_field": {"x": 20.0, "y": -10.0, "z": 35.0},
    }

    sent_messages = []

    def capture(message):
        sent_messages.append(message)
        return True

    monkeypatch.setattr(sim, "_send_message", capture)
    sim._publish_telemetry()

    assert sent_messages
    data = sent_messages[-1]["data"]
    assert data["gps_lat"] == -34.6
    assert data["gps_lon"] == -58.4
    assert data["gps_alt"] == 400.0
    assert data["gps_valid"] is True


def test_obc_telemetry_gps_defaults(monkeypatch):
    """obc_sim telemetry GPS fields default to zero/False without orbital state."""
    from obc_sim import OBCSimulator

    sim = OBCSimulator()
    assert sim._orbital_state == {}

    sent_messages = []

    def capture(message):
        sent_messages.append(message)
        return True

    monkeypatch.setattr(sim, "_send_message", capture)
    sim._publish_telemetry()

    data = sent_messages[-1]["data"]
    assert data["gps_lat"] == 0.0
    assert data["gps_lon"] == 0.0
    assert data["gps_alt"] == 0.0
    assert data["gps_valid"] is False


def test_end_to_end_gps_pipeline(monkeypatch):
    """realtime_hil --mock --publish sends GPS data to the orbital_state topic."""
    import realtime_hil

    mock_socket = _MockSocket()

    def fake_connect(self):
        self._connected = True
        self._socket = mock_socket
        return True

    monkeypatch.setattr(realtime_hil.BrokerPublisher, "connect", fake_connect)
    monkeypatch.setattr(realtime_hil.BrokerPublisher, "close", lambda self: None)

    _run_main(monkeypatch, ["--mock", "--publish", "--duration", "0.1", "--no-log"])

    orbital_messages = []
    for raw in mock_socket.sent:
        try:
            message = json.loads(raw.decode().strip())
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if message.get("topic") == "orbital_state":
            orbital_messages.append(message)

    assert orbital_messages, "No orbital_state message published"
    data = orbital_messages[-1]["data"]
    assert -90.0 <= data["latitude"] <= 90.0
    assert -180.0 <= data["longitude"] <= 180.0
    assert data["altitude"] == 400.0
    assert data["source"] == "gps"


@pytest.mark.parametrize(
    "latitude,longitude",
    [(-34.6, -58.4), (0.0, 0.0), (45.0, 120.0)],
)
def test_gps_publish_passes_coordinates(latitude, longitude):
    """BrokerPublisher.publish emits orbital_state with the supplied GPS fix."""
    from realtime_hil import BrokerPublisher, RealtimeData
    import numpy as np

    publisher = BrokerPublisher()
    publisher._connected = True
    publisher._socket = _MockSocket()

    publisher.publish(
        RealtimeData(received=True, imu_valid=True, mode=3),
        np.array([0.0, 0.0, 0.0]),
        1.0,
        "NOMINAL",
        gps_lat=latitude,
        gps_lon=longitude,
    )

    messages = [json.loads(raw.decode().strip()) for raw in publisher._socket.sent]
    orbital = [message for message in messages if message.get("topic") == "orbital_state"]
    assert orbital
    assert orbital[-1]["data"]["latitude"] == latitude
    assert orbital[-1]["data"]["longitude"] == longitude

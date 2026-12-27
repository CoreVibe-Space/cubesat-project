"""Unit tests for command handling in realtime_hil.py.

Tests MockSatelliteLink command send/receive cycle and BrokerClient.get_command().
"""

import sys
import os
import json
from unittest.mock import MagicMock, PropertyMock, patch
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


# ============================================================================ #
#  MockSatelliteLink tests                                                       #
# ============================================================================ #


class TestMockSatelliteLink:
    """Tests for MockSatelliteLink.send_command() and get_responses()."""

    @pytest.fixture
    def link(self):
        from realtime_hil import MockSatelliteLink

        return MockSatelliteLink()

    def test_send_command_returns_true(self, link):
        """send_command should return True on success."""
        assert link.send_command("STATUS") is True

    def test_send_command_echoes_to_responses(self, link):
        """send_command should append echo to _responses list."""
        link.send_command("STATUS")
        assert len(link._responses) == 1
        assert "STATUS" in link._responses[0]

    def test_send_command_multiple(self, link):
        """Multiple send_command calls accumulate responses."""
        link.send_command("STATUS")
        link.send_command("get_status")
        link.send_command("reset_errors")
        assert len(link._responses) == 3
        assert "STATUS" in link._responses[0]
        assert "get_status" in link._responses[1]
        assert "reset_errors" in link._responses[2]

    def test_get_responses_returns_all(self, link):
        """get_responses should return all accumulated responses."""
        link.send_command("CMD_1")
        link.send_command("CMD_2")
        responses = link.get_responses()
        assert len(responses) == 2

    def test_get_responses_clears_list(self, link):
        """get_responses should clear the internal list after reading."""
        link.send_command("TEST_CMD")
        link.get_responses()
        # Second call should return empty
        assert link.get_responses() == []
        assert len(link._responses) == 0

    def test_get_responses_empty_when_no_commands(self, link):
        """get_responses returns empty list when no commands sent."""
        assert link.get_responses() == []

    def test_echo_format(self, link):
        """Echo response should follow expected format."""
        link.send_command("get_status")
        resp = link.get_responses()[0]
        assert resp == "MOCK ECHO: get_status"

    def test_initial_connected(self, link):
        """MockSatelliteLink should be connected by default."""
        assert link.is_connected is True

    def test_initial_responses_empty(self, link):
        """No responses initially."""
        assert link._responses == []

    def test_send_command_empty_string(self, link):
        """Empty string command should still be echoed."""
        link.send_command("")
        resp = link.get_responses()[0]
        assert "MOCK ECHO:" in resp

    def test_mock_satellite_gps_populated(self, link):
        """get_latest() returns GPS data around Buenos Aires."""
        data = link.get_latest()
        # GPS lat around -34.6° with small oscillation
        assert abs(data.gps_lat - (-34.6)) < 0.2
        # GPS lon around -58.4° with small oscillation
        assert abs(data.gps_lon - (-58.4)) < 0.2
        # Altitude should be 400km in meters
        assert data.gps_alt == 400_000.0
        # GPS should be valid
        assert data.gps_valid is True
        # Number of satellites in view
        assert data.gps_satellites == 8

    def test_mock_satellite_gps_changes_over_time(self, link):
        """GPS values change over multiple get_latest() calls."""
        data1 = link.get_latest()
        data2 = link.get_latest()
        data3 = link.get_latest()
        # Position should change over time (orbital motion)
        values = [data1.gps_lat, data2.gps_lat, data3.gps_lat]
        assert len(set(values)) > 1, "GPS latitude should change over time"
        # All values should be near Buenos Aires
        for v in values:
            assert abs(v - (-34.6)) < 0.2


# ============================================================================ #
#  BrokerClient.get_command() tests                                             #
# ============================================================================ #


class TestGroundStationLinkBattery:
    """GroundStationLink estimates 1S LiPo SoC from human-line battery voltage."""

    @staticmethod
    def _line_with_battery(battery_mv):
        return (
            ">Mode=3 Roll=-0.1 Pitch=0.0 Yaw=-1.5 IMU=OK Temp=25.1C Hum=50.2% "
            f"Lux=8 RTC=1798056404 Sun=[0.30,0.27] Energy=0 GPS=OK Sats=9 "
            "Lat=-34.78053 Lon=-58.28802 Alt=22 V=4892mV I=136mA P=665mW "
            f"Bat={battery_mv}mV SolarV=32mV SolarI=0mA SolarP=0mW ts=1722128 CRC=D"
        )

    def _parse(self, line):
        from realtime_hil import GroundStationLink

        link = GroundStationLink("/dev/ttyUSB0")
        mock_ser = MagicMock()
        mock_ser.is_open = True
        data = (line + "\r\n").encode()
        mock_ser.in_waiting = len(data)

        def _read_available(_n):
            mock_ser.in_waiting = 0
            return data

        mock_ser.read.side_effect = _read_available
        link._ser = mock_ser
        return link.get_latest()

    def test_valid_1s_voltage_sets_battery_soc(self):
        latest = self._parse(self._line_with_battery(3800))
        assert latest.battery_mv == 3800
        assert latest.battery_soc == pytest.approx(0.60)
        assert latest.obc_battery_soc == pytest.approx(0.60)

    def test_out_of_range_voltage_leaves_soc_unknown(self):
        latest = self._parse(self._line_with_battery(4892))
        assert latest.battery_mv == 4892
        assert latest.battery_soc == 0.0
        assert latest.obc_battery_soc == 0.0


class TestGroundStationLinkHumanGps:
    """GroundStationLink parses GPS fix fields from the human-readable OBC line."""

    def test_parses_human_line_gps_fix(self):
        from realtime_hil import GroundStationLink

        link = GroundStationLink("/dev/ttyUSB0")
        mock_ser = MagicMock()
        mock_ser.is_open = True
        line = (
            ">Mode=3 Roll=-0.1 Pitch=0.0 Yaw=-1.5 IMU=OK Temp=25.1C Hum=50.2% "
            "Lux=8 RTC=1798056404 Sun=[0.30,0.27] Energy=0 GPS=OK Sats=9 "
            "Lat=-34.78053 Lon=-58.28802 Alt=22 V=4892mV I=136mA P=665mW "
            "Bat=4892mV SolarV=32mV SolarI=0mA SolarP=0mW ts=1722128 CRC=D"
        )
        data = (line + "\r\n").encode()
        mock_ser.in_waiting = len(data)

        def _read_available(_n):
            mock_ser.in_waiting = 0
            return data

        mock_ser.read.side_effect = _read_available
        link._ser = mock_ser

        latest = link.get_latest()
        assert latest is not None
        assert latest.gps_valid is True
        assert latest.gps_lat == pytest.approx(-34.78053)
        assert latest.gps_lon == pytest.approx(-58.28802)
        assert latest.gps_satellites == 9
        assert latest.humidity == pytest.approx(50.2)
        assert latest.lux == pytest.approx(8)


class TestGroundStationLinkResponses:
    """GroundStationLink response capture filters non-command diagnostics."""

    def test_get_latest_captures_only_cmd_responses(self):
        from realtime_hil import GroundStationLink

        link = GroundStationLink("/dev/ttyUSB0")
        mock_ser = MagicMock()
        mock_ser.is_open = True
        lines = [
            "=== Ground Station Ready (Binary Protocol) ===",
            ">Mode=3 Roll=0.0 Pitch=0.0 Yaw=-1.5 IMU=OK Temp=24.4C V=4880mV I=140mA P=680mW",
            "[CRC FAIL] expected=0x9A got=0x0 len=11 frame=173F",
            "[CMD] SYSTEM: mode=NOMINAL energy=NOMINAL imu=OK",
        ]
        data = ("\r\n".join(lines) + "\r\n").encode()
        mock_ser.in_waiting = len(data)

        def _read_available(_n):
            mock_ser.in_waiting = 0
            return data

        mock_ser.read.side_effect = _read_available
        link._ser = mock_ser

        latest = link.get_latest()
        assert latest is not None
        assert latest.mode == 3
        assert link.get_responses() == ["[CMD] SYSTEM: mode=NOMINAL energy=NOMINAL imu=OK"]


class TestBrokerPublisherGetCommand:
    """Tests for BrokerPublisher.get_command() with mocked socket."""

    @pytest.fixture
    def broker(self):
        from realtime_hil import BrokerPublisher

        b = BrokerPublisher("localhost", 5555)
        # Set connected flag and provide a mock socket
        b._connected = True
        b._socket = MagicMock()
        return b

    def test_get_command_no_data(self, broker):
        """get_command returns None when no data available (select timeout)."""
        with patch("select.select", return_value=([], [], [])):
            result = broker.get_command()
            assert result is None

    def test_get_command_not_connected(self, broker):
        """get_command returns None when not connected."""
        broker._connected = False
        broker._socket = None
        result = broker.get_command()
        assert result is None

    def test_get_command_parses_broker_message(self, broker):
        """get_command parses PUBLISH/commands message and returns data."""
        msg = {"type": "PUBLISH", "topic": "commands", "data": "get_status"}
        broker._socket.recv.return_value = (json.dumps(msg) + "\n").encode()

        with patch("select.select", return_value=([broker._socket], [], [])):
            result = broker.get_command()
            assert result == "get_status"

    def test_get_command_ignores_non_command_messages(self, broker):
        """get_command returns None for non-commands topic messages."""
        msg = {"type": "PUBLISH", "topic": "telemetry", "data": "some data"}
        broker._socket.recv.return_value = (json.dumps(msg) + "\n").encode()

        with patch("select.select", return_value=([broker._socket], [], [])):
            result = broker.get_command()
            assert result is None

    def test_get_command_multiline(self, broker):
        """get_command handles multiple messages in one recv."""
        msgs = [
            {"type": "PUBLISH", "topic": "telemetry", "data": "ignore"},
            {"type": "PUBLISH", "topic": "commands", "data": "get_status"},
        ]
        data = "\n".join(json.dumps(m) for m in msgs) + "\n"
        broker._socket.recv.return_value = data.encode()

        with patch("select.select", return_value=([broker._socket], [], [])):
            result = broker.get_command()
            assert result == "get_status"

    def test_get_command_ignores_invalid_json(self, broker):
        """get_command skips invalid JSON lines gracefully."""
        broker._socket.recv.return_value = b"not json\n"
        broker._socket.recv.side_effect = [b"not json\n", b""]

        with patch("select.select", return_value=([broker._socket], [], [])):
            result = broker.get_command()
            assert result is None

    def test_get_command_sets_disconnected_on_empty_data(self, broker):
        """get_command sets _connected=False when recv returns empty bytes."""
        broker._socket.recv.return_value = b""

        with patch("select.select", return_value=([broker._socket], [], [])):
            result = broker.get_command()
            assert result is None
            assert broker._connected is False

    def test_get_command_buffers_partial_frames(self, broker):
        """Split TCP frames are buffered until a complete JSON line arrives."""
        msg = {"type": "PUBLISH", "topic": "commands", "data": "STATUS"}
        payload = (json.dumps(msg) + "\n").encode()
        broker._socket.recv.side_effect = [payload[:10], payload[10:]]

        with patch("select.select", return_value=([broker._socket], [], [])):
            assert broker.get_command() is None
            assert broker.get_command() == "STATUS"

    def test_get_command_queues_multiple_commands(self, broker):
        """Multiple commands in one recv are queued and returned in order."""
        msgs = [
            {"type": "PUBLISH", "topic": "commands", "data": "STATUS"},
            {"type": "PUBLISH", "topic": "commands", "data": "GPS"},
        ]
        broker._socket.recv.return_value = ("\n".join(json.dumps(m) for m in msgs) + "\n").encode()

        with patch("select.select", return_value=([broker._socket], [], [])):
            assert broker.get_command() == "STATUS"
            assert broker.get_command() == "GPS"

    def test_get_command_answers_broker_heartbeat(self, broker):
        """Broker heartbeat messages are answered to keep the client alive."""
        heartbeat = {"type": "HEARTBEAT", "timestamp": "2026-12-23T00:00:00"}
        broker._socket.recv.return_value = (json.dumps(heartbeat) + "\n").encode()

        with patch("select.select", return_value=([broker._socket], [], [])):
            assert broker.get_command() is None

        broker._socket.sendall.assert_called()
        sent = json.loads(broker._socket.sendall.call_args[0][0].decode().strip())
        assert sent["type"] == "HEARTBEAT"

    def test_get_command_handles_recv_exception(self, broker):
        """get_command handles socket exceptions gracefully."""
        broker._socket.recv.side_effect = OSError("Connection reset")

        with patch("select.select", return_value=([broker._socket], [], [])):
            result = broker.get_command()
            assert result is None


# ============================================================================ #
#  GroundStationLink.send_command() tests                                       #
# ============================================================================ #


class TestGroundStationLinkSendCommand:
    """Tests for GroundStationLink.send_command() with mocked serial."""

    @pytest.fixture
    def link(self):
        from realtime_hil import GroundStationLink

        l = GroundStationLink("/dev/ttyUSB0")
        mock_ser = MagicMock()
        mock_ser.is_open = True
        l._ser = mock_ser
        return l

    def test_send_command_writes_to_serial(self, link):
        """send_command writes command + newline to serial port."""
        link.send_command("STATUS")
        link._ser.write.assert_called_once_with(b"STATUS\n")

    def test_send_command_strips_whitespace(self, link):
        """send_command strips whitespace before adding newline."""
        link.send_command("  STATUS  ")
        link._ser.write.assert_called_once_with(b"STATUS\n")

    def test_send_command_returns_true(self, link):
        """send_command returns True on success."""
        assert link.send_command("STATUS") is True

    def test_send_command_returns_false_when_closed(self, link):
        """send_command returns False when serial is closed."""
        link._ser.is_open = False
        assert link.send_command("STATUS") is False

    def test_send_command_handles_write_exception(self, link):
        """send_command handles serial write exception gracefully."""
        link._ser.write.side_effect = Exception("Write timeout")
        assert link.send_command("STATUS") is False


class TestGroundStationLinkStale:
    """GroundStationLink never republishes cached telemetry after link loss."""

    @staticmethod
    def _line(humidity=50.2):
        return (
            ">Mode=3 Roll=-0.1 Pitch=0.0 Yaw=-1.5 IMU=OK Temp=25.1C "
            f"Hum={humidity}% Lux=8 RTC=1798056404 Sun=[0.30,0.27] Energy=0 "
            "GPS=OK Sats=9 Lat=-34.78053 Lon=-58.28802 Alt=22 V=4892mV I=136mA "
            "P=665mW Bat=3800mV SolarV=32mV SolarI=0mA SolarP=0mW ts=1722128 CRC=D"
        )

    @staticmethod
    def _serial_for(line):
        mock_ser = MagicMock()
        mock_ser.is_open = True
        data = (line + "\r\n").encode()
        mock_ser.in_waiting = len(data)

        def _read_available(_n):
            mock_ser.in_waiting = 0
            return data

        mock_ser.read.side_effect = _read_available
        return mock_ser

    def test_cached_telemetry_returned_within_timeout(self, monkeypatch):
        from realtime_hil import GroundStationLink

        link = GroundStationLink("/dev/ttyUSB0")
        link._ser = self._serial_for(self._line())
        clock = [100.0]
        monkeypatch.setattr("realtime_hil.time.monotonic", lambda: clock[0])

        assert link.get_latest() is not None
        clock[0] = 104.0
        latest = link.get_latest()
        assert latest is not None
        assert latest.humidity == pytest.approx(50.2)

    def _link_with_data(self, monkeypatch, clock):
        from realtime_hil import GroundStationLink

        link = GroundStationLink("/dev/ttyUSB0")
        link._ser = self._serial_for(self._line())
        link._port_identity = 1
        link._read_port_identity = lambda: 1
        link._handle_alive = lambda: True
        monkeypatch.setattr("realtime_hil.time.monotonic", lambda: clock[0])
        assert link.get_latest() is not None
        return link

    def test_stale_telemetry_returns_none_without_touching_live_port(self, monkeypatch, capsys):
        clock = [100.0]
        link = self._link_with_data(monkeypatch, clock)
        attempts = []
        link.connect = lambda: attempts.append(1) or False
        link.start = MagicMock()

        clock[0] = 106.0
        assert link.get_latest() is None
        assert attempts == []
        assert "Link stale" in capsys.readouterr().err

        clock[0] = 120.0
        assert link.get_latest() is None
        assert attempts == []

    def test_missing_device_waits_for_port_and_throttles_reconnect(self, monkeypatch):
        clock = [100.0]
        link = self._link_with_data(monkeypatch, clock)
        identity = [None]
        link._read_port_identity = lambda: identity[0]
        attempts = []
        link.connect = lambda: attempts.append(1) or False
        link.start = MagicMock()

        clock[0] = 106.0
        assert link.get_latest() is None
        assert attempts == []

        clock[0] = 108.0
        assert link.get_latest() is None
        assert attempts == []

        identity[0] = 1
        assert link.get_latest() is None
        assert attempts == [1]

        clock[0] = 110.0
        assert link.get_latest() is None
        assert attempts == [1]

        clock[0] = 113.0
        assert link.get_latest() is None
        assert attempts == [1, 1]

    def test_changed_port_identity_triggers_reopen_without_missing_window(self, monkeypatch):
        clock = [100.0]
        link = self._link_with_data(monkeypatch, clock)
        identity = [1]
        link._read_port_identity = lambda: identity[0]
        attempts = []
        link.connect = lambda: attempts.append(1) or False
        link.start = MagicMock()

        identity[0] = 2
        clock[0] = 106.0
        assert link.get_latest() is None
        assert attempts == [1]

    def test_dead_handle_triggers_reopen_when_port_exists(self, monkeypatch):
        clock = [100.0]
        link = self._link_with_data(monkeypatch, clock)
        link._handle_alive = lambda: False
        attempts = []
        link.connect = lambda: attempts.append(1) or False
        link.start = MagicMock()

        clock[0] = 106.0
        assert link.get_latest() is None
        assert attempts == [1]

    def test_reopens_after_replug_and_requires_fresh_data(self, monkeypatch):
        clock = [100.0]
        link = self._link_with_data(monkeypatch, clock)
        identity = [None]
        link._read_port_identity = lambda: identity[0]

        def fake_connect():
            link._ser = self._serial_for(self._line(humidity=61.5))
            link._port_identity = 2
            return True

        link.connect = fake_connect
        link.start = MagicMock()

        clock[0] = 106.0
        assert link.get_latest() is None
        identity[0] = 2
        assert link.get_latest() is None
        assert link.start.called

        latest = link.get_latest()
        assert latest is not None
        assert latest.humidity == pytest.approx(61.5)

    def test_reopen_without_data_does_not_republish_cache(self, monkeypatch):
        clock = [100.0]
        link = self._link_with_data(monkeypatch, clock)
        identity = [None]
        link._read_port_identity = lambda: identity[0]
        empty_serial = MagicMock()
        empty_serial.is_open = True
        empty_serial.in_waiting = 0
        empty_serial.read.return_value = b""

        def fake_connect():
            link._ser = empty_serial
            link._port_identity = 2
            return True

        link.connect = fake_connect
        link.start = MagicMock()

        clock[0] = 106.0
        assert link.get_latest() is None
        identity[0] = 2
        clock[0] = 107.0
        assert link.get_latest() is None
        clock[0] = 108.0
        assert link.get_latest() is None

    def test_read_error_marks_handle_for_reopen(self, monkeypatch):
        clock = [100.0]
        link = self._link_with_data(monkeypatch, clock)
        identity = [1]
        link._read_port_identity = lambda: identity[0]
        broken = MagicMock()
        broken.is_open = True
        type(broken).in_waiting = PropertyMock(side_effect=OSError("device gone"))
        link._ser = broken
        attempts = []
        link.connect = lambda: attempts.append(1) or False
        link.start = MagicMock()

        clock[0] = 101.0
        assert link.get_latest() is None
        assert link._needs_reopen is True
        assert attempts == []

        clock[0] = 106.0
        assert link.get_latest() is None
        assert attempts == [1]

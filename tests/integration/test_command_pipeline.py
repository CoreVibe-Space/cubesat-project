"""Integration tests for the command pipeline (Dashboard → Broker → OBC → Response).

Tests the logical flow end-to-end without requiring a running broker:
1. Raw broker message → OBCSimulator command processing
2. MockSatelliteLink → response cycle
3. BrokerClient → GroundStationLink serial flow
4. Full round-trip: broker message → OBC → response → broker format
"""
import sys
import os
import json
from unittest.mock import MagicMock, patch
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..",
                                "ground-station", "simulation", "cubesat-sim"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..",
                                "ground-station", "hil", "cubesat-hil"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..",
                                "ground-station", "microservices"))

import logging
logging.disable(logging.CRITICAL)


# ============================================================================ #
#  OBC Simulation Command Pipeline                                              #
# ============================================================================ #


class TestOBCSimCommandPipeline:
    """OBCSimulator full pipeline: broker message → command → response."""

    @pytest.fixture
    def sim(self):
        from obc_sim import OBCSimulator
        s = OBCSimulator()
        # Capture messages that would go to broker
        s._sent_messages = []
        original_send = s._send_message
        s._send_message = lambda msg: s._sent_messages.append(msg) or True
        return s

    def _broker_message(self, data):
        """Simulate a raw broker message as received from socket."""
        msg = {"type": "PUBLISH", "topic": "commands", "data": data}
        return (json.dumps(msg) + "\n").encode()

    def test_full_round_trip_string_command(self, sim):
        """Raw broker message with string command → OBC → response."""
        raw = self._broker_message("get_status")
        sim._process_message(raw)

        assert len(sim._sent_messages) == 1
        response_msg = sim._sent_messages[0]
        assert response_msg["type"] == "PUBLISH"
        assert response_msg["topic"] == "telemetry"
        resp = response_msg["data"]["response"]
        assert resp["command"] == "get_status"
        assert resp["status"] == "success"

    def test_full_round_trip_dict_command(self, sim):
        """Raw broker message with dict command → OBC → response."""
        raw = self._broker_message({"command": "set_state", "params": {"state": "critical"}})
        sim._process_message(raw)

        assert len(sim._sent_messages) == 1
        response_msg = sim._sent_messages[0]
        resp = response_msg["data"]["response"]
        assert resp["command"] == "set_state"
        assert resp["data"]["new_state"] == "critical"

    def test_full_round_trip_tracks_state(self, sim):
        """Multiple commands preserve OBC state."""
        raw1 = self._broker_message({"command": "set_state", "params": {"state": "nominal"}})
        raw2 = self._broker_message("get_status")
        sim._process_message(raw1)
        sim._process_message(raw2)

        assert len(sim._sent_messages) == 2
        status_resp = sim._sent_messages[1]["data"]["response"]
        assert status_resp["data"]["state"] == "nominal"

    def test_round_trip_unknown_command(self, sim):
        """Unknown command produces error response."""
        raw = self._broker_message("FLY_TO_MOON")
        sim._process_message(raw)

        assert len(sim._sent_messages) == 1
        resp = sim._sent_messages[0]["data"]["response"]
        assert resp["status"] == "error"

    def test_round_trip_reset_errors(self, sim):
        """Reset errors command clears counter and reports it."""
        # Simulate prior errors
        raw1 = self._broker_message("FLY_TO_MOON")
        sim._process_message(raw1)
        assert sim._error_counter == 1

        raw2 = self._broker_message("reset_errors")
        sim._process_message(raw2)
        assert sim._error_counter == 0
        resp = sim._sent_messages[-1]["data"]["response"]
        assert resp["data"]["error_count"] == 0

    def test_response_has_timestamp(self, sim):
        """Response message should include ISO timestamp."""
        raw = self._broker_message("get_status")
        sim._process_message(raw)

        ts = sim._sent_messages[0]["data"].get("timestamp")
        assert ts is not None
        # Basic ISO format check
        assert "T" in ts


# ============================================================================ #
#  MockSatelliteLink Pipeline (realtime_hil flow)                               #
# ============================================================================ #


class TestMockSatellitePipeline:
    """MockSatelliteLink: send_command → get_responses → publish_response."""

    @pytest.fixture
    def link(self):
        from realtime_hil import MockSatelliteLink
        return MockSatelliteLink()

    def test_command_to_response_cycle(self, link):
        """Full cycle: send command → collect → clear."""
        link.send_command("STATUS")
        link.send_command("get_status")

        responses = link.get_responses()
        assert len(responses) == 2
        assert responses[0] == "MOCK ECHO: STATUS"

        # After reading, should be empty
        assert link.get_responses() == []

    def test_mock_echo_format(self, link):
        """MockSatelliteLink echoes back command strings."""
        link.send_command("get_status")
        responses = link.get_responses()
        assert responses[0] == "MOCK ECHO: get_status"


# ============================================================================ #
#  BrokerClient Pipeline (realtime_hil broker integration)                      #
# ============================================================================ #


class TestBrokerPublisherPipeline:
    """BrokerPublisher: get_command → send_command over serial → response."""

    @pytest.fixture
    def broker(self):
        from realtime_hil import BrokerPublisher
        b = BrokerPublisher("localhost", 5555)
        b._connected = True
        b._socket = MagicMock()
        return b

    @pytest.fixture
    def gs_link(self):
        from realtime_hil import GroundStationLink
        l = GroundStationLink("/dev/ttyUSB0")
        mock_ser = MagicMock()
        mock_ser.is_open = True
        l._ser = mock_ser
        return l

    def test_broker_to_gs_serial(self, broker, gs_link):
        """Full pipeline: broker message → get_command → serial write."""
        msg = {"type": "PUBLISH", "topic": "commands", "data": "STATUS"}
        broker._socket.recv.return_value = (json.dumps(msg) + "\n").encode()

        with patch("select.select", return_value=([broker._socket], [], [])):
            cmd = broker.get_command()
            assert cmd == "STATUS"

            gs_link.send_command(cmd)
            gs_link._ser.write.assert_called_once_with(b"STATUS\n")

    def test_broker_to_mock_link(self, broker):
        """Full pipeline: broker message → get_command → mock send_command."""
        from realtime_hil import MockSatelliteLink
        link = MockSatelliteLink()

        msg = {"type": "PUBLISH", "topic": "commands", "data": "get_status"}
        broker._socket.recv.return_value = (json.dumps(msg) + "\n").encode()

        with patch("select.select", return_value=([broker._socket], [], [])):
            cmd = broker.get_command()
            assert cmd == "get_status"

            link.send_command(cmd)
            responses = link.get_responses()
            assert responses[0] == "MOCK ECHO: get_status"

    def test_publish_response_format(self, broker):
        """publish_response sends correct format to broker."""
        broker.publish_response("MOCK ECHO: STATUS")

        sent_data = broker._socket.sendall.call_args[0][0]
        msg = json.loads(sent_data.decode())
        assert msg["type"] == "PUBLISH"
        assert msg["topic"] == "command_responses"
        assert msg["data"] == "MOCK ECHO: STATUS"

    def test_broker_to_mock_to_publish(self, broker):
        """Full round-trip: broker cmd → mock → response → broker."""
        from realtime_hil import MockSatelliteLink
        link = MockSatelliteLink()

        # Simulate incoming command from broker
        msg = {"type": "PUBLISH", "topic": "commands", "data": "get_status"}
        broker._socket.recv.return_value = (json.dumps(msg) + "\n").encode()

        with patch("select.select", return_value=([broker._socket], [], [])):
            cmd = broker.get_command()

        # This is what the realtime_hil main loop does:
        link.send_command(cmd)
        responses = link.get_responses()
        for resp in responses:
            broker.publish_response(resp)

        # Verify response was published to broker
        sent_data = broker._socket.sendall.call_args[0][0]
        published = json.loads(sent_data.decode())
        assert published["topic"] == "command_responses"
        assert published["data"] == "MOCK ECHO: get_status"

    def test_no_command_available(self, broker, gs_link):
        """When no command, get_command returns None and nothing is sent."""
        with patch("select.select", return_value=([], [], [])):
            cmd = broker.get_command()
            assert cmd is None

        # No serial write should happen
        gs_link._ser.write.assert_not_called()

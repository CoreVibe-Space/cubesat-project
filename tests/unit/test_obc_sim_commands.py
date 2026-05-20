"""Unit tests for OBCSimulator command handling (string + dict formats).

Tests _handle_command() and _execute_command() in isolation — no broker needed.
"""
import sys
import os
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..",
                                "ground-station", "microservices"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..",
                                "ground-station", "hil", "cubesat-hil"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..",
                                "ground-station", "simulation", "cubesat-sim"))

from obc_sim import OBCSimulator, OBCState, OBCConfig


@pytest.fixture
def sim():
    """Fresh OBCSimulator with no broker connection (logic-only tests)."""
    return OBCSimulator()


class TestExecuteCommand:
    """Tests for _execute_command() — pure logic, no broker."""

    def test_get_status(self, sim):
        """get_status returns state, uptime, packet_count, error_count."""
        result = sim._execute_command("get_status", {})
        assert result["status"] == "success"
        assert result["command"] == "get_status"
        assert "state" in result["data"]
        assert "uptime" in result["data"]
        assert "packet_count" in result["data"]
        assert "error_count" in result["data"]

    def test_get_status_initially_boot(self, sim):
        """Initial OBC state should be BOOT."""
        result = sim._execute_command("get_status", {})
        assert result["data"]["state"] == "boot"

    def test_set_state_valid(self, sim):
        """set_state with valid state transitions correctly."""
        result = sim._execute_command("set_state", {"state": "nominal"})
        assert result["status"] == "success"
        assert result["data"]["new_state"] == "nominal"
        # Verify internal state changed
        assert sim._state == OBCState.NOMINAL

    def test_set_state_transitions(self, sim):
        """Multiple state transitions work."""
        sim._execute_command("set_state", {"state": "safe"})
        assert sim._state == OBCState.SAFE
        sim._execute_command("set_state", {"state": "detumble"})
        assert sim._state == OBCState.DETUMBLE
        sim._execute_command("set_state", {"state": "nominal"})
        assert sim._state == OBCState.NOMINAL

    def test_set_state_invalid(self, sim):
        """set_state with invalid state returns error."""
        result = sim._execute_command("set_state", {"state": "invalid_state"})
        assert result["status"] == "error"
        assert "Invalid state" in result["error"]

    def test_set_state_missing_param(self, sim):
        """set_state without state param defaults to nominal."""
        result = sim._execute_command("set_state", {})
        assert result["status"] == "success"
        assert result["data"]["new_state"] == "nominal"

    def test_reset_errors(self, sim):
        """reset_errors clears the error counter."""
        # Simulate some errors
        sim._error_counter = 5
        result = sim._execute_command("reset_errors", {})
        assert result["status"] == "success"
        assert result["data"]["error_count"] == 0
        assert sim._error_counter == 0

    def test_unknown_command(self, sim):
        """Unknown command returns error and increments error counter."""
        prev_errors = sim._error_counter
        result = sim._execute_command("UNKNOWN_CMD", {})
        assert result["status"] == "error"
        assert "Unknown command" in result["error"]
        assert sim._error_counter == prev_errors + 1

    def test_get_status_after_set_state(self, sim):
        """get_status reflects state changes after set_state."""
        sim._execute_command("set_state", {"state": "nominal"})
        result = sim._execute_command("get_status", {})
        assert result["data"]["state"] == "nominal"

    def test_packet_counter_tracks(self, sim):
        """get_status returns current packet counter."""
        sim._packet_counter = 42
        result = sim._execute_command("get_status", {})
        assert result["data"]["packet_count"] == 42


class TestHandleCommand:
    """Tests for _handle_command() — string vs dict format dispatch."""

    def test_string_format(self, sim):
        """String data format 'STATUS' should be treated as command name."""
        # _handle_command publishes response, mock _send_message to capture it
        sent = []
        sim._send_message = lambda msg: sent.append(msg) or True

        sim._handle_command({"data": "get_status"})

        assert len(sent) == 1
        response = sent[0]["data"]["response"]
        assert response["command"] == "get_status"
        assert response["status"] == "success"

    def test_string_format_set_state(self, sim):
        """String command set_state should work (uses default params)."""
        sent = []
        sim._send_message = lambda msg: sent.append(msg) or True

        sim._handle_command({"data": "set_state"})

        assert len(sent) == 1
        response = sent[0]["data"]["response"]
        assert response["command"] == "set_state"
        # set_state without params defaults to nominal
        assert response["data"]["new_state"] == "nominal"

    def test_dict_format(self, sim):
        """Dict data format {'command': 'get_status'} should work."""
        sent = []
        sim._send_message = lambda msg: sent.append(msg) or True

        sim._handle_command({"data": {"command": "get_status", "params": {}}})

        assert len(sent) == 1
        response = sent[0]["data"]["response"]
        assert response["command"] == "get_status"
        assert response["status"] == "success"

    def test_dict_format_with_params(self, sim):
        """Dict with params should be passed to _execute_command."""
        sent = []
        sim._send_message = lambda msg: sent.append(msg) or True

        sim._handle_command({"data": {"command": "set_state", "params": {"state": "critical"}}})

        assert len(sent) == 1
        response = sent[0]["data"]["response"]
        assert response["command"] == "set_state"
        assert response["data"]["new_state"] == "critical"

    def test_unknown_string_command(self, sim):
        """Unknown string command returns error."""
        sent = []
        sim._send_message = lambda msg: sent.append(msg) or True

        sim._handle_command({"data": "FLY_TO_MOON"})

        assert len(sent) == 1
        response = sent[0]["data"]["response"]
        assert response["status"] == "error"

    def test_command_counter_increments(self, sim):
        """_command_counter increases with each command."""
        sent = []
        sim._send_message = lambda msg: sent.append(msg) or True

        assert sim._command_counter == 0
        sim._handle_command({"data": "get_status"})
        assert sim._command_counter == 1
        sim._handle_command({"data": "get_status"})
        assert sim._command_counter == 2

    def test_empty_data_dict(self, sim):
        """Empty data dict should produce empty command string."""
        sent = []
        sim._send_message = lambda msg: sent.append(msg) or True

        sim._handle_command({"data": {}})

        assert len(sent) == 1
        response = sent[0]["data"]["response"]
        assert response["status"] == "error"
        assert "Unknown command" in response["error"]

    def test_missing_data_key(self, sim):
        """Missing data key should be treated as empty dict."""
        sent = []
        sim._send_message = lambda msg: sent.append(msg) or True

        sim._handle_command({"topic": "commands"})

        assert len(sent) == 1
        response = sent[0]["data"]["response"]
        assert response["status"] == "error"

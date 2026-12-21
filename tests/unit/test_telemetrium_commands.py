"""Unit tests for telemetrium_server.py command publishing.

Tests send_command() with mocked broker socket.
"""
import sys
import os
import json
from unittest.mock import MagicMock
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..",
                                "ground-station", "hil", "cubesat-hil"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..",
                                "ground-station", "microservices"))

# The telemetrium_server has optional Flask imports — suppress logging noise
import logging
logging.disable(logging.CRITICAL)


class TestSendCommand:
    """Tests for TelemetryServer.send_command()."""

    @pytest.fixture
    def server(self):
        """Create a TelemetryServer with mocked broker socket."""
        from telemetrium_server import TelemetryServer
        srv = TelemetryServer()
        srv._broker_socket = MagicMock()
        srv._broker_connected = True
        return srv

    def test_send_command_publishes_correct_format(self, server):
        """send_command publishes with correct type, topic, and data."""
        server.send_command("STATUS")

        sent_data = server._broker_socket.send.call_args[0][0]
        msg = json.loads(sent_data.decode())
        assert msg["type"] == "PUBLISH"
        assert msg["topic"] == "commands"
        assert msg["data"] == "STATUS"

    def test_send_command_various_commands(self, server):
        """send_command works with different command strings."""
        for cmd in ["get_status", "set_state", "reset_errors"]:
            server.send_command(cmd)
            sent_data = server._broker_socket.send.call_args[0][0]
            msg = json.loads(sent_data.decode())
            assert msg["data"] == cmd

    def test_send_command_returns_true_on_success(self, server):
        """send_command returns True when broker is connected."""
        assert server.send_command("STATUS") is True

    def test_send_command_returns_false_on_error(self, server):
        """send_command returns False on socket exception."""
        server._broker_socket.send.side_effect = Exception("Broker down")
        assert server.send_command("STATUS") is False

    def test_send_command_sets_disconnected_on_error(self, server):
        """send_command sets _broker_connected to False on error."""
        server._broker_socket.send.side_effect = Exception("Error")
        server.send_command("STATUS")
        assert server._broker_connected is False

    def test_send_command_empty_string(self, server):
        """send_command with empty string should still publish."""
        result = server.send_command("")
        assert result is True
        sent_data = server._broker_socket.send.call_args[0][0]
        msg = json.loads(sent_data.decode())
        assert msg["data"] == ""


class TestParseArgs:
    """Tests for telemetrium_server CLI argument parsing."""

    def test_default_port_is_5000(self):
        from telemetrium_server import parse_args
        args = parse_args([])
        assert args.port == 5000

    def test_custom_port(self):
        from telemetrium_server import parse_args
        args = parse_args(["--port", "5123"])
        assert args.port == 5123


class TestFastGetfqdn:
    """Tests for the non-blocking socket.getfqdn replacement."""

    def test_local_hosts_map_to_localhost(self):
        from telemetrium_server import fast_getfqdn
        assert fast_getfqdn("") == "localhost"
        assert fast_getfqdn("0.0.0.0") == "localhost"
        assert fast_getfqdn("127.0.0.1") == "localhost"
        assert fast_getfqdn("::") == "localhost"

    def test_other_hostnames_are_preserved(self):
        from telemetrium_server import fast_getfqdn
        assert fast_getfqdn("myhost.local") == "myhost.local"

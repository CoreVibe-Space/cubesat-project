"""Unit tests for telemetrium_server.py command publishing.

Tests send_command() with mocked broker socket.
"""

import sys
import os
import json
from unittest.mock import MagicMock
import pytest

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)
sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "microservices")
)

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
        srv._orbital_thread_running = False
        srv._orbital_thread.join(timeout=1.0)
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


class TestBrokerReconnect:
    """Broker receiver thread must recover without leaving unread sockets."""

    @staticmethod
    def _server():
        import threading
        from telemetrium_server import TelemetryServer

        srv = TelemetryServer.__new__(TelemetryServer)
        srv._orbital_thread_running = True
        srv._broker_socket = None
        srv._broker_connected = False
        srv._broker_lock = threading.Lock()
        srv._orbital_lock = threading.Lock()
        srv._last_orbital_state = {"latitude": 0.0, "longitude": 0.0, "altitude": 400.0}
        srv._responses = []
        srv._responses_lock = threading.Lock()
        srv._process_broker_telemetry = MagicMock()
        return srv

    def test_receive_loop_reconnects_after_closed_socket(self):
        import socket
        import threading
        import time

        srv = self._server()
        events = []

        class ClosedSocket:
            def settimeout(self, timeout):
                pass

            def recv(self, size):
                events.append("recv")
                return b""

            def close(self):
                events.append("close")

        class GoodSocket:
            def __init__(self):
                self.recv_calls = 0
                self.sent = []

            def settimeout(self, timeout):
                pass

            def recv(self, size):
                self.recv_calls += 1
                if self.recv_calls == 1:
                    payload = {"topic": "command_responses", "data": "[CMD] OK"}
                    return json.dumps(payload).encode() + b"\n"
                raise socket.timeout()

            def send(self, data):
                self.sent.append(data)
                return len(data)

            def close(self):
                pass

        good = GoodSocket()
        connects = []

        def fake_connect():
            connects.append(1)
            srv._broker_socket = good
            srv._broker_connected = True
            return True

        srv._connect_to_broker = fake_connect
        srv._broker_socket = ClosedSocket()
        srv._broker_connected = True

        thread = threading.Thread(target=srv._receive_orbital_state, daemon=True)
        thread.start()
        time.sleep(0.3)
        srv._orbital_thread_running = False
        thread.join(timeout=2.0)

        assert not thread.is_alive()
        assert "close" in events
        assert len(connects) >= 1
        assert good.recv_calls >= 2
        assert srv.get_command_responses() == ["[CMD] OK"]

    def test_receive_loop_reconnects_after_recv_error(self):
        import socket
        import threading
        import time

        srv = self._server()

        class ErrorSocket:
            def settimeout(self, timeout):
                pass

            def recv(self, size):
                raise OSError("boom")

            def close(self):
                pass

        class IdleSocket:
            def __init__(self):
                self.recv_calls = 0

            def settimeout(self, timeout):
                pass

            def recv(self, size):
                self.recv_calls += 1
                raise socket.timeout()

            def send(self, data):
                return len(data)

            def close(self):
                pass

        idle = IdleSocket()
        connects = []

        def fake_connect():
            connects.append(1)
            srv._broker_socket = idle
            srv._broker_connected = True
            return True

        srv._connect_to_broker = fake_connect
        srv._broker_socket = ErrorSocket()
        srv._broker_connected = True

        thread = threading.Thread(target=srv._receive_orbital_state, daemon=True)
        thread.start()
        time.sleep(0.2)
        srv._orbital_thread_running = False
        thread.join(timeout=2.0)

        assert not thread.is_alive()
        assert len(connects) >= 1
        assert idle.recv_calls > 0

    def test_send_command_reconnects_when_disconnected(self):
        srv = self._server()
        sock = MagicMock()

        def fake_connect():
            srv._broker_socket = sock
            srv._broker_connected = True
            return True

        srv._connect_to_broker = fake_connect
        assert srv.send_command("STATUS") is True
        msg = json.loads(sock.send.call_args[0][0].decode())
        assert msg["data"] == "STATUS"

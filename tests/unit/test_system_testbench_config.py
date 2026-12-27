"""Unit tests for service configurability used by the system testbench.

Covers the backwards-compatible CLI additions that let the system harness run
each service on isolated ports / without fixed startup delays:

- ``telemetrium_server`` ``--broker-host`` / ``--broker-port`` plumbing
- ``realtime_hil`` ``--startup-wait`` parser default and override
"""

import os
import socket
import sys

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(__file__), "..", "..", "ground-station", "simulation", "cubesat-sim"
    ),
)
sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class TestTelemetriumBrokerArgs:
    """telemetrium_server broker host/port configuration."""

    def test_parse_args_defaults_match_previous_hardcoded_values(self):
        from telemetrium_server import parse_args

        args = parse_args([])
        assert args.port == 5000
        assert args.broker_host == "127.0.0.1"
        assert args.broker_port == 5555

    def test_parse_args_accepts_broker_overrides(self):
        from telemetrium_server import parse_args

        args = parse_args(["--port", "5001", "--broker-host", "10.0.0.5", "--broker-port", "6000"])
        assert args.port == 5001
        assert args.broker_host == "10.0.0.5"
        assert args.broker_port == 6000

    def test_telemetry_server_uses_configured_broker_endpoint(self):
        from telemetrium_server import TelemetryServer

        broker_port = _free_port()
        server = TelemetryServer(broker_host="127.0.0.1", broker_port=broker_port)
        try:
            assert server._broker_host == "127.0.0.1"
            assert server._broker_port == broker_port
        finally:
            server._orbital_thread_running = False
            server._orbital_thread.join(timeout=2)
            sock = server._broker_socket
            if sock is not None:
                sock.close()


class TestRealtimeHilStartupWait:
    """realtime_hil --startup-wait configuration."""

    def test_startup_wait_defaults_to_three_seconds(self):
        from realtime_hil import build_parser

        args = build_parser().parse_args(["--mock"])
        assert args.startup_wait == 3.0

    def test_startup_wait_accepts_override(self):
        from realtime_hil import build_parser

        args = build_parser().parse_args(["--mock", "--publish", "--startup-wait", "0"])
        assert args.startup_wait == 0.0

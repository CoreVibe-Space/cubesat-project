"""Telemetry Dashboard Server (Tier 2).

Flask-SocketIO server for real-time telemetry dashboard.
Receives HC12 telemetry packets, serves via REST and WebSocket.
Includes Tier 3 Dashboard UI served at / or /dashboard.

This module provides:
1. Flask-SocketIO app setup
2. POST/GET /api/telemetry endpoints
3. WebSocket event handling for real-time updates
4. Integration with HC12Parser
5. Dashboard static file serving

Usage:
    python telemetrium_server.py  # Run server on port 5000
    python telemetrium_server.py --port 5001  # Run server on a custom port

Dependencies:
    flask>=2.0
    flask-socketio>=5.0 (optional for WebSocket)
"""

import argparse
import logging
import threading
from dataclasses import dataclass, field
from typing import Optional, Any
from collections import deque

# Import HC12 Parser
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hil", "cubesat-hil"))
from protocol_hc12 import HC12Parser, HC12Telemetry, lipo_1s_soc_percent

import socket
import json
import time

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(levelname)s] telemetrium: %(message)s"
)
logger = logging.getLogger("telemetrium")


# Try to import Flask and optional SocketIO
FLASK_AVAILABLE = False
FLASK_SOCKETIO_AVAILABLE = False

try:
    from flask import Flask, request, jsonify

    FLASK_AVAILABLE = True
except ImportError:
    Flask = None  # type: ignore[assignment,misc]
    request = None  # type: ignore[assignment]
    jsonify = None  # type: ignore[assignment]

try:
    from flask_socketio import SocketIO

    FLASK_SOCKETIO_AVAILABLE = True
except ImportError:
    SocketIO = None


@dataclass
class TelemetryStore:
    """In-memory telemetry storage with circular buffer."""

    max_size: int = 1000
    _buffer: deque = field(default_factory=lambda: deque(maxlen=1000))

    def add(self, telemetry: HC12Telemetry) -> None:
        """Add telemetry to buffer, coalescing duplicate samples.

        The server receives telemetry both from the HTTP bridge and directly
        from the broker topic; both paths describe the same OBC timestamp.
        Keep one buffered record per timestamp and preserve route metadata
        (``is_real_hardware``, ``obc_battery_soc``) from the previous entry.
        """
        record = telemetry.to_dict()
        if self._buffer and self._buffer[-1].get("timestamp") == record.get("timestamp"):
            previous = self._buffer[-1]
            for key in ("is_real_hardware", "obc_battery_soc"):
                if key in previous and previous[key] is not None:
                    record.setdefault(key, previous[key])
            self._buffer[-1] = record
            return
        self._buffer.append(record)

    def get_all(self) -> list:
        """Get all telemetry as list."""
        return list(self._buffer)

    def clear(self) -> None:
        """Clear buffer."""
        self._buffer.clear()

    def __len__(self) -> int:
        return len(self._buffer)


class TelemetryServer:
    """Telemetry server with Flask-SocketIO integration.

    Handles:
    - HC12 packet parsing via HC12Parser
    - In-memory storage of telemetry
    - Real-time WebSocket broadcast
    - Parser metrics tracking
    - GPS fallback from orbital propagator (when OBC GPS invalid)
    """

    def __init__(
        self, max_telemetry: int = 1000, broker_host: str = "127.0.0.1", broker_port: int = 5555
    ):
        """Initialize server.

        Args:
            max_telemetry: Maximum telemetry entries to store
            broker_host: Broker host to connect to
            broker_port: Broker port to connect to
        """
        self._parser = HC12Parser()
        self._store = TelemetryStore(max_size=max_telemetry)
        self._lock = threading.Lock()

        # Metrics
        self._packets_received: int = 0
        self._packets_stored: int = 0

        # Broker connection
        self._broker_socket: Optional[socket.socket] = None
        self._broker_connected = False
        self._broker_lock = threading.Lock()
        self._broker_host = broker_host
        self._broker_port = broker_port

        # GPS Fallback: Store last orbital state from propagator
        self._last_orbital_state = {"latitude": 0.0, "longitude": 0.0, "altitude": 400.0}
        self._orbital_lock = threading.Lock()
        self._orbital_thread_running = True

        # Last GPS response from OBC command
        self._last_gps_response = {
            "lat": 0.0,
            "lon": 0.0,
            "alt": 0.0,
            "valid": 0,
            "sats": 0,
            "hdop": 0.0,
            "timestamp": 0,
        }
        self._gps_response_lock = threading.Lock()

        # Command responses storage (for polling fallback)
        self._responses: list = []
        self._responses_lock = threading.Lock()

        logger.info("TelemetryServer initialized")

        # Connect to broker FIRST, then start orbital thread
        self._connect_to_broker()

        # Start thread to receive orbital_state from broker (AFTER connecting)
        self._orbital_thread = threading.Thread(target=self._receive_orbital_state, daemon=True)
        self._orbital_thread.start()

    def _receive_orbital_state(self):
        """Background thread to receive broker messages and keep the link alive.

        Reconnects on its own whenever the broker drops the connection (empty
        recv, socket error, or failed heartbeat), so the server never leaves a
        subscribed-but-unread socket behind.
        """
        import time

        buffer = b""
        last_hb = time.monotonic()
        last_connect_attempt = 0.0
        hb_interval = 30.0
        reconnect_interval = 2.0
        while self._orbital_thread_running:
            now = time.monotonic()
            sock = self._broker_socket
            if not self._broker_connected or sock is None:
                if now - last_connect_attempt >= reconnect_interval:
                    last_connect_attempt = now
                    if self._connect_to_broker():
                        buffer = b""
                        last_hb = time.monotonic()
                        sock = self._broker_socket
                if not self._broker_connected or sock is None:
                    time.sleep(0.2)
                    continue

            try:
                sock.settimeout(0.1)
                data = sock.recv(4096)
                if not data:
                    logger.warning("Broker connection closed (empty recv)")
                    self._drop_broker_socket(sock)
                    continue
                buffer += data
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    try:
                        msg = json.loads(line.decode())
                        topic = msg.get("topic", "")
                        topic_str = topic.decode() if isinstance(topic, bytes) else topic
                        if topic_str == "orbital_state":
                            odata = msg.get("data", {})
                            with self._orbital_lock:
                                self._last_orbital_state = {
                                    "latitude": odata.get("latitude", 0.0),
                                    "longitude": odata.get("longitude", 0.0),
                                    "altitude": odata.get("altitude", 400.0),
                                }
                        elif topic_str == "orbital_propagator":
                            # Orbital propagator publishes orbital_state to this topic
                            odata = msg.get("data", {})
                            with self._orbital_lock:
                                self._last_orbital_state = {
                                    "latitude": odata.get("latitude", 0.0),
                                    "longitude": odata.get("longitude", 0.0),
                                    "altitude": odata.get("altitude", 400.0),
                                }
                        elif topic_str == "command_responses":
                            response = msg.get("data", "")
                            if response:
                                response_str = (
                                    response.decode() if isinstance(response, bytes) else response
                                )
                                logger.info(f"Response from broker: {response_str[:50]}")
                                self.add_command_response(response_str)
                        elif topic_str == "telemetry":
                            self._process_broker_telemetry(msg.get("data", {}))
                    except Exception as exc:
                        logger.warning(f"Failed to process broker message: {exc}")
            except socket.timeout:
                pass
            except Exception:
                logger.warning("Broker connection lost (recv error)")
                self._drop_broker_socket(sock)
                continue

            now = time.monotonic()
            if now - last_hb >= hb_interval:
                try:
                    hb = {"type": "HEARTBEAT"}
                    sock.send(json.dumps(hb).encode() + b"\n")
                    last_hb = now
                except Exception:
                    logger.warning("Broker heartbeat failed")
                    self._drop_broker_socket(sock)
            time.sleep(0.01)

    def _drop_broker_socket(self, sock) -> None:
        """Close a broken broker socket and clear the connection state."""
        with self._broker_lock:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
            if sock is self._broker_socket:
                self._broker_socket = None
                self._broker_connected = False

    def _process_broker_telemetry(self, data: dict) -> None:
        """Process telemetry data received from the broker and store it.

        Broker publishes format (from realtime_hil.py BrokerPublisher.publish()):
        {
            "obc_state": "...",
            "roll": float, "pitch": float, "yaw": float,
            "real": {
                "timestamp_ms": int,
                "flags": int,
                "gps_valid": bool, "gps_lat": float, "gps_lon": float,
                "temp": float, "humidity": float, "lux": float,
                "sun_x": float, "sun_y": float,
                "voltage": int, "current": int, "power": int,
                "solar_mA": int, "battery_soc": float,  # battery_soc is 0.0-1.0
                "mode": int
            }
        }

        Converts to HC12Telemetry.to_dict() format for dashboard compatibility.
        """
        if not data:
            return

        real = data.get("real")
        if not real:
            return

        try:
            # Map broker telemetry format to HC12Telemetry-compatible dict
            telemetry = HC12Telemetry(
                timestamp=real.get("timestamp_ms", 0),
                mission_phase=real.get("mode", 0),
                attitude_roll=data.get("roll", 0.0),
                attitude_pitch=data.get("pitch", 0.0),
                attitude_yaw=data.get("yaw", 0.0),
                temperature=real.get("temp", 0.0),
                humidity=real.get("humidity", 0.0),
                lux=real.get("lux", 0.0),
                gps_lat=real.get("gps_lat", 0.0),
                gps_lon=real.get("gps_lon", 0.0),
                gps_alt=real.get("gps_alt", 0.0),
                gps_valid=1 if real.get("gps_valid", False) else 0,
                satellites=real.get("gps_satellites", 0),
                voltage=real.get("voltage", 0),
                current=real.get("current", 0),
                power=real.get("power", 0),
                sun_sensor_x=real.get("sun_x", 0.0),
                sun_sensor_y=real.get("sun_y", 0.0),
                flags=real.get("flags", 0),
                solar_current=real.get("solar_current_ma", real.get("solar_mA", 0)),
                battery_soc=int(real.get("battery_soc", 0) * 100),
                # New OBC fields
                battery_mv=real.get("battery_mv", 0),
                solar_voltage_mv=real.get("solar_voltage_mv", 0),
                solar_power_mw=real.get("solar_power_mw", 0),
                energy_state=real.get("energy_state", (real.get("flags", 0) >> 5) & 0x07),
                received_at=time.time(),
                _crc_matched=True,
            )

            with self._lock:
                self._store.add(telemetry)
                # Ensure OBC battery is set if provided; otherwise estimate from
                # a plausible 1S LiPo cell voltage reading.
                if real.get("obc_battery_soc", 0) > 0:
                    self._store._buffer[-1]["obc_battery_soc"] = int(
                        round(real.get("obc_battery_soc") * 100)
                    )
                else:
                    soc = lipo_1s_soc_percent(telemetry.battery_mv)
                    if soc is not None:
                        self._store._buffer[-1]["obc_battery_soc"] = int(round(soc))
                self._packets_stored += 1
                record = dict(self._store._buffer[-1])
            self._packets_received += 1

            if _socketio is not None:
                _socketio.emit("telemetry", record)

            logger.debug(
                f"Broker telemetry stored and emitted: mode={telemetry.mission_phase}, "
                f"temp={telemetry.temperature}, "
                f"v={telemetry.voltage}mV, "
                f"bat={telemetry.battery_soc}%"
            )
        except Exception as e:
            logger.warning(f"Failed to process broker telemetry: {e}")

    def _connect_to_broker(self) -> bool:
        """Establish connection to the message broker."""
        with self._broker_lock:
            old = self._broker_socket
            self._broker_socket = None
            self._broker_connected = False
            if old is not None:
                try:
                    old.close()
                except Exception:
                    pass
            sock: Optional[socket.socket] = None
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(5.0)
                sock.connect((self._broker_host, self._broker_port))

                # Register with broker
                reg_msg = {"type": "REGISTER", "component_type": "dashboard_server"}
                sock.send(json.dumps(reg_msg).encode() + b"\n")

                # Subscribe to topics we want to receive
                # orbital_propagator is the topic used by the orbital propagator microservice
                for topic in [
                    "telemetry",
                    "orbital_state",
                    "orbital_propagator",
                    "command_responses",
                ]:
                    sub_msg = {"type": "SUBSCRIBE", "topic": topic}
                    sock.send(json.dumps(sub_msg).encode() + b"\n")

                sock.settimeout(0.1)
                self._broker_socket = sock
                self._broker_connected = True
                logger.info(f"Connected to broker at {self._broker_host}:{self._broker_port}")
                return True
            except Exception as e:
                logger.warning(f"Could not connect to broker: {e}")
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass
                self._broker_connected = False
                return False

    def send_command(self, command: str) -> bool:
        """Publish a command to the broker."""
        if not self._broker_connected or self._broker_socket is None:
            self._connect_to_broker()

        sock = self._broker_socket
        if self._broker_connected and sock is not None:
            try:
                msg = {"type": "PUBLISH", "topic": "commands", "data": command}
                sock.send(json.dumps(msg).encode() + b"\n")
                logger.info(f"Command published: {command}")
                return True
            except Exception as e:
                logger.error(f"Failed to publish command: {e}")
                self._drop_broker_socket(sock)
        return False

    @property
    def parser(self) -> HC12Parser:
        """Get the HC12 parser instance."""
        return self._parser

    def process_packet(
        self, packet: str, obc_battery_soc: int = 0
    ) -> tuple[Optional[HC12Telemetry], str]:
        """Process a telemetry packet.

        Args:
            packet: Raw HC12 packet string
            obc_battery_soc: Optional OBC battery SoC (0-100) from real hardware,
                            for separate display alongside simulated value.

        Returns:
            Tuple of (telemetry or None, status message)
        """
        self._packets_received += 1

        # Parse with HC12Parser
        telemetry = self._parser.parse(packet)

        if telemetry is None:
            return None, "parse_error"

        # Store telemetry
        with self._lock:
            self._store.add(telemetry)
            # Add OBC battery to stored dict if present; otherwise estimate from
            # a plausible 1S LiPo cell voltage reading.
            if obc_battery_soc > 0:
                self._store._buffer[-1]["obc_battery_soc"] = obc_battery_soc
            else:
                soc = lipo_1s_soc_percent(telemetry.battery_mv)
                if soc is not None:
                    self._store._buffer[-1]["obc_battery_soc"] = int(round(soc))
            self._packets_stored += 1

        # Return appropriate status based on CRC
        if telemetry.is_valid:
            return telemetry, "success"
        else:
            return telemetry, "crc_invalid"

    def get_telemetry(self) -> list:
        """Get all stored telemetry."""
        with self._lock:
            return self._store.get_all()

    def get_latest_with_gps_fallback(self) -> Optional[dict]:
        """Get latest telemetry with GPS fallback from propagator.

        If OBC GPS is invalid (gps_valid=0), adds propagator GPS coordinates
        for display purposes. Original OBC telemetry is NOT modified.

        Returns:
            Latest telemetry dict with additional gps_source and gps_propagator_* fields
        """
        with self._lock:
            all_telemetry = self._store.get_all()
            if not all_telemetry:
                return None
            telemetry = all_telemetry[-1]

        # Make a copy to avoid modifying stored data
        result = dict(telemetry)

        # Check GPS sources in order: OBC telemetry > GPS command response > propagator
        gps_valid = telemetry.get("gps_valid", 0)

        # Try GPS response from OBC command (most recent)
        with self._gps_response_lock:
            gps_resp = dict(self._last_gps_response)

        if gps_resp.get("valid", 0) > 0:
            result["gps_source"] = "obc"
            result["gps_lat"] = gps_resp.get("lat", 0)
            result["gps_lon"] = gps_resp.get("lon", 0)
            result["gps_alt"] = gps_resp.get("alt", 0)
            result["gps_valid"] = gps_resp.get("valid", 0)
            sats = gps_resp.get("sats", 0)
            result["gps_fix"] = 2 if sats >= 4 else 1 if sats >= 1 else 0
            result["satellites"] = sats
            result["hdop"] = gps_resp.get("hdop", 0)
        elif gps_valid > 0:
            result["gps_source"] = "obc"
        else:
            result["gps_source"] = "propagator"
            with self._orbital_lock:
                orbital_state = dict(self._last_orbital_state)
            result["gps_propagator_lat"] = orbital_state.get("latitude", -34.6)
            result["gps_propagator_lon"] = orbital_state.get("longitude", -58.4)
            result["gps_propagator_alt"] = orbital_state.get("altitude", 400.0)

        return result

    def get_metrics(self) -> dict:
        """Get server metrics."""
        parser_metrics = self._parser.get_metrics()
        return {
            "packets_received": self._packets_received,
            "packets_stored": self._packets_stored,
            "parser_total": parser_metrics.get("total_packets", 0),
            "parser_errors": parser_metrics.get("parse_errors", 0),
            "parser_crc_errors": parser_metrics.get("crc_errors", 0),
            "success_rate": parser_metrics.get("success_rate", 0),
        }

    def add_command_response(self, response: str):
        """Add a command response to the storage (skip duplicates)."""
        with self._responses_lock:
            # Skip if same as last response (avoid duplicates)
            if len(self._responses) > 0 and self._responses[-1] == response:
                return
            self._responses.append(response)
            # Keep only last 50 responses (increased from 10)
            if len(self._responses) > 50:
                self._responses = self._responses[-50:]

        # Parse GPS response: "[CMD] GPS: v=1 lat=-34.78049 lon=-58.28809 alt=15.9 s=7 hdop=1.4"
        # or "CMD GPS: v=1 lat=..."
        response_clean = response.replace("[CMD] ", "").replace("[GPS] ", "")
        if response_clean.startswith("CMD GPS:") or response_clean.startswith("GPS:"):
            try:
                parts = response_clean.split()
                gps_data = {"valid": 0, "sats": 0, "hdop": 0.0, "timestamp": 0}
                for i, part in enumerate(parts):
                    if part.startswith("v="):
                        gps_data["valid"] = int(part[2:])
                    elif part.startswith("lat="):
                        gps_data["lat"] = float(part[4:])
                    elif part.startswith("lon="):
                        gps_data["lon"] = float(part[4:])
                    elif part.startswith("alt="):
                        gps_data["alt"] = float(part[4:])
                    elif part.startswith("s="):
                        gps_data["sats"] = int(part[2:])
                    elif part.startswith("hdop="):
                        gps_data["hdop"] = float(part[5:])
                import time

                gps_data["timestamp"] = time.time()
                with self._gps_response_lock:
                    self._last_gps_response = gps_data
                logger.info(
                    f"GPS response stored: v={gps_data['valid']} lat={gps_data['lat']} lon={gps_data['lon']}"
                )
            except Exception as e:
                logger.warning(f"Failed to parse GPS response: {e}")

    def get_command_responses(self) -> list:
        """Get all stored command responses."""
        with self._responses_lock:
            return list(self._responses)

    def clear_command_responses(self):
        """Clear all stored command responses."""
        with self._responses_lock:
            self._responses.clear()


# Global server instance
_server: Optional["TelemetryServer"] = None
_flask_app: Any = None
_socketio: Any = None


def create_app(broker_host: str = "127.0.0.1", broker_port: int = 5555):
    """Create and configure Flask application.

    Args:
        broker_host: Broker host to connect to
        broker_port: Broker port to connect to

    Returns:
        Configured Flask app (with SocketIO if available)
    """
    global _server, _flask_app, _socketio

    if not FLASK_AVAILABLE:
        raise ImportError("Flask not available. Install: pip install flask")

    _flask_app = Flask(__name__, static_folder="dashboard/static")
    _flask_app.config["SECRET_KEY"] = "telemetry-secret-key"
    _flask_app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # 16KB max

    # Initialize socketio if available
    if FLASK_SOCKETIO_AVAILABLE:
        _socketio = SocketIO(_flask_app, cors_allowed_origins="*")
    else:
        _socketio = None
        logger.warning("Flask-SocketIO not available - WebSocket disabled")

    # Initialize server
    _server = TelemetryServer(broker_host=broker_host, broker_port=broker_port)

    # Register routes
    _register_routes(_flask_app)

    logger.info("Flask app created (socketio=" + str(FLASK_SOCKETIO_AVAILABLE) + ")")
    return _flask_app


def _register_routes(app: Any) -> None:
    """Register Flask routes."""

    # Dashboard static serving
    @app.route("/dashboard")
    @app.route("/dashboard/")
    @app.route("/index.html")
    def dashboard():
        """Serve dashboard HTML."""
        import os
        from flask import send_from_directory

        dashboard_dir = os.path.join(os.path.dirname(__file__), "dashboard")
        return send_from_directory(dashboard_dir, "index.html")

    @app.route("/")
    def index():
        """Root - serve dashboard or redirect."""
        import os

        dashboard_dir = os.path.join(os.path.dirname(__file__), "dashboard")
        index_path = os.path.join(dashboard_dir, "index.html")

        if os.path.exists(index_path):
            with open(index_path, "r") as f:
                return f.read(), 200, {"Content-Type": "text/html"}
        else:
            return """
            <html>
            <head><title>CubeSat Telemetry</title></head>
            <body>
            <h1>CubeSat Telemetry Dashboard</h1>
            <p>Server running. API at <a href="/api/telemetry">/api/telemetry</a></p>
            </body>
            </html>
            """

    @app.route("/static/<path:filename>")
    def static_files(filename):
        """Serve dashboard static files."""
        import os

        dashboard_dir = os.path.join(os.path.dirname(__file__), "dashboard")
        static_dir = os.path.join(dashboard_dir, "static")
        file_path = os.path.join(static_dir, filename)

        if os.path.exists(file_path):
            # Determine content type
            from flask import send_file

            ext = os.path.splitext(file_path)[1].lower()
            mimetypes = {
                ".css": "text/css",
                ".js": "application/javascript",
                ".html": "text/html",
            }
            return send_file(file_path, mimetype=mimetypes.get(ext, "text/plain"))
        return "Not Found", 404

    @app.route("/api/telemetry", methods=["GET"])
    def get_telemetry():
        """GET - Return stored telemetry as JSON list."""
        if _server is None:
            return jsonify({"error": "Server not initialized"}), 500

        telemetry = _server.get_telemetry()
        return jsonify(telemetry)

    @app.route("/api/telemetry", methods=["POST"])
    def post_telemetry():
        """POST - Receive telemetry packet.

        Accepts HC12 packet as JSON: {"packet": "[JSON] {ts:...,m:...,...}"}
        Optionally accepts obc_battery_soc: OBC battery percentage (0-100)
        for separate display alongside simulated value.
        Also accepts raw text (text/plain) for backward compatibility.
        Returns JSON with status.
        """
        if _server is None:
            return jsonify({"error": "Server not initialized"}), 500

        # Try to parse as JSON (spec format) or raw text (fallback)
        raw_body = request.get_data(as_text=True)

        # Try JSON first
        packet = ""
        obc_battery_soc = 0
        is_real_hardware = False
        try:
            import json

            data = json.loads(raw_body)
            if isinstance(data, dict):
                packet = data.get("packet", "")
                obc_battery_soc = int(data.get("obc_battery_soc", 0))
                is_real_hardware = bool(data.get("is_real_hardware", False))
        except (json.JSONDecodeError, UnicodeDecodeError):
            # Fallback: raw text body
            packet = raw_body

        if not packet:
            return jsonify({"error": "Empty packet"}), 400

        # Parse and store
        telemetry, status = _server.process_packet(packet, obc_battery_soc=obc_battery_soc)

        if telemetry is None:
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": "Failed to parse packet",
                    }
                ),
                400,
            )

        # Update the stored packet with receive time and real hardware flag
        with _server._lock:
            _server._store._buffer[-1]["is_real_hardware"] = is_real_hardware
            _server._store._buffer[-1]["received_at"] = time.time()

        # Broadcast via WebSocket if available
        if _socketio is not None:
            _socketio.emit("telemetry", _server._store._buffer[-1])

        # Return status
        response = {
            "status": "ok",
            "message": status,
            "timestamp": telemetry.timestamp,
        }

        if status == "crc_invalid":
            return jsonify(response), 400

        return jsonify(response)

    @app.route("/api/command", methods=["POST"])
    def send_cmd():
        data = request.get_json()
        if not data or "command" not in data:
            return jsonify({"status": "error", "message": "No command provided"}), 400

        command = data["command"]

        if _server is None:
            return jsonify({"status": "error", "message": "Server not initialized"}), 503

        success = _server.send_command(command)

        if success:
            return jsonify({"status": "success", "command": command})
        else:
            return jsonify({"status": "error", "message": "Failed to send command to broker"}), 500

    @app.route("/api/responses", methods=["GET", "DELETE"])
    def handle_responses():
        """GET - Return stored command responses (for polling fallback).

        Optional query param: ?since=INDEX to get only responses from that index onward.
        Returns empty array if since >= len(responses).

        DELETE - Clear all stored responses.
        """
        if _server is None:
            return jsonify({"error": "Server not initialized"}), 503

        if request.method == "DELETE":
            _server.clear_command_responses()
            return jsonify({"status": "cleared"})

        # GET method continues here
        responses = _server.get_command_responses()

        # Support ?since=INDEX to return only new responses
        since = request.args.get("since", default=None, type=int)
        if since is not None and since >= 0:
            if since < len(responses):
                responses = responses[since:]
            else:
                responses = []  # Index out of range, nothing new

        return jsonify(responses)

    @app.route("/api/response", methods=["POST"])
    def receive_response():
        data = request.get_json()
        if not data or "response" not in data:
            return jsonify({"status": "error", "message": "No response text provided"}), 400

        text = data["response"]
        logger.info(f"OBC Response: {text}")

        # Store response for polling fallback
        if _server:
            _server.add_command_response(text)

        # Broadcast to all web clients
        if _socketio is not None:
            logger.info(f"Emitting command_response via SocketIO: {text[:30]}...")
            _socketio.emit("command_response", {"text": text})
        else:
            logger.warning("Cannot emit command_response: _socketio is None at runtime")

        return jsonify({"status": "success"})

    @app.route("/api/metrics", methods=["GET"])
    def get_metrics():
        """GET - Return server metrics."""
        if _server is None:
            return jsonify({"error": "Server not initialized"}), 500

        metrics = _server.get_metrics()
        return jsonify(metrics)

    @app.route("/api/health", methods=["GET"])
    def health_check():
        """GET - Health check endpoint."""
        return jsonify({"status": "healthy"})

    @app.route("/api/latest", methods=["GET"])
    def get_latest():
        """GET - Return latest telemetry packet with GPS fallback.

        If OBC GPS is invalid, adds propagator GPS coordinates for display.
        Original OBC telemetry is NOT modified.
        """
        if _server is None:
            return jsonify({"error": "Server not initialized"}), 500

        # Get latest with GPS fallback from propagator
        telemetry = _server.get_latest_with_gps_fallback()
        if telemetry:
            return jsonify(telemetry)
        return jsonify({"error": "No telemetry"})

    # WebSocket event handlers (if SocketIO available)
    if _socketio is not None:

        @_socketio.on("connect")
        def handle_connect():
            """Handle client connection."""
            logger.info("Client connected via WebSocket")

        @_socketio.on("disconnect")
        def handle_disconnect():
            """Handle client disconnection."""
            logger.info("Client disconnected via WebSocket")

        @_socketio.on("request_telemetry")
        def handle_request_telemetry():
            """Handle client requesting current telemetry with GPS fallback."""
            if _server:
                telemetry = _server.get_telemetry()

                # Limit to last 10 packets only
                telemetry = telemetry[-10:] if len(telemetry) > 10 else telemetry

                # Add GPS fallback to each packet in the batch
                last_orbital = None
                with _server._orbital_lock:
                    last_orbital = dict(_server._last_orbital_state)

                for packet in telemetry:
                    if packet.get("gps_valid", 0) == 0 and last_orbital:
                        packet["gps_source"] = "propagator"
                        packet["gps_propagator_lat"] = last_orbital["latitude"]
                        packet["gps_propagator_lon"] = last_orbital["longitude"]
                        packet["gps_propagator_alt"] = last_orbital["altitude"]
                    else:
                        packet["gps_source"] = "obc"

                _socketio.emit("telemetry_batch", telemetry)


DEFAULT_PORT = 5000


def parse_args(argv=None):
    """Parse CLI arguments for the telemetry server."""
    parser = argparse.ArgumentParser(description="CubeSat Telemetry Dashboard Server")
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Port to listen on (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--broker-host",
        type=str,
        default="127.0.0.1",
        help="Broker host (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--broker-port",
        type=int,
        default=5555,
        help="Broker port (default: 5555)",
    )
    return parser.parse_args(argv)


def fast_getfqdn(host: str = "") -> str:
    """Return a hostname without a reverse DNS lookup.

    Werkzeug's HTTP server calls socket.getfqdn() while binding, which can
    block server startup for a long time on networks with slow reverse DNS
    for addresses such as 0.0.0.0 (observed on macOS).
    """
    return "localhost" if host in ("", "0.0.0.0", "127.0.0.1", "::") else host


def main(argv=None):
    """Run the telemetry server."""
    args = parse_args(argv)
    port = args.port
    # Avoid a blocking reverse DNS lookup during Werkzeug server bind.
    socket.getfqdn = fast_getfqdn
    logger.info(f"Starting Telemetry Server on http://0.0.0.0:{port}")
    app = create_app(broker_host=args.broker_host, broker_port=args.broker_port)

    import signal
    import sys

    def signal_handler(sig, frame):
        logger.info("Interrupt received, shutting down gracefully...")
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        if _socketio and FLASK_SOCKETIO_AVAILABLE:
            # debug=False prevents Flask restart loop that loses telemetry data
            _socketio.run(
                app,
                host="0.0.0.0",
                port=port,
                debug=False,
                use_reloader=False,
                allow_unsafe_werkzeug=True,
            )
        else:
            logger.warning("Running without WebSocket support")
            app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

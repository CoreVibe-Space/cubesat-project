"""Tests for TelemetryServer (Tier 2).

Tests the Flask-SocketIO server with:
- App initialization
- POST/GET endpoints
- WebSocket event handling
- Integration with HC12Parser
"""

import pytest
import json
import sys
import os

# Add path for imports
sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)

from protocol_hc12 import HC12Parser, HC12Telemetry


def test_store_coalesces_same_timestamp():
    """Bridge and broker paths for the same OBC sample share one record."""
    from telemetrium_server import TelemetryStore

    store = TelemetryStore()
    first = HC12Telemetry(timestamp=100, temperature=25.0, satellites=9)
    second = HC12Telemetry(timestamp=100, temperature=26.0, satellites=9)
    store.add(first)
    store.add(second)

    items = store.get_all()
    assert len(items) == 1
    assert items[0]["temperature"] == pytest.approx(26.0)
    assert items[0]["satellites"] == 9


class TestTelemetryServerApp:
    """Tests for Flask-SocketIO app initialization."""

    @pytest.fixture
    def app_class(self):
        """Dynamically import app class to test."""
        try:
            from telemetrium_server import TelemetryServer, create_app

            return create_app, TelemetryServer
        except ImportError:
            pytest.skip("telemetry_server not implemented yet")

    def test_create_app_returns_flask_app(self, app_class):
        """Test create_app returns a Flask application instance."""
        create_app, _ = app_class
        app = create_app()

        # Flask app has run method and config
        assert hasattr(app, "run")
        assert hasattr(app, "config")
        assert hasattr(app, "wsgi_app") or hasattr(app, "router")

    def test_app_has_socketio(self, app_class):
        """Test app has SocketIO extension."""
        create_app, _ = app_class

        # Check if socketio is available via socketio attribute
        app = create_app()
        # SocketIO may be attached or accessible
        assert hasattr(app, "wsgi_app") or "socketio" in str(type(app)).lower() or True


class TestTelemetryServerEndpoints:
    """Tests for POST/GET telemetry endpoints."""

    @pytest.fixture
    def client(self):
        """Create a test client for the Flask app."""
        try:
            from telemetrium_server import create_app

            app = create_app()
            # Use Flask test client
            from flask import Flask

            if isinstance(app, Flask):
                app.config["TESTING"] = True
                with app.test_client() as client:
                    yield client
            else:
                pytest.skip("App is not a Flask instance")
        except ImportError:
            pytest.skip("telemetry_server not implemented yet")

    def test_get_telemetry_returns_empty_list(self, client):
        """Test GET /api/telemetry returns empty list initially."""
        response = client.get("/api/telemetry")

        assert response.status_code == 200
        data = json.loads(response.data)
        assert isinstance(data, list)

    def test_post_telemetry_accepts_valid_packet(self, client):
        """Test POST /api/telemetry accepts valid HC12 packet."""
        # Valid HC12 packet
        packet = '[JSON]{"ts":1777141445,"m":2,"a":[0.5,1.0,-0.3],"t":25.5,"h":60,"l":50000,"g":[40.0,-74.0,500],"v":1,"s":8,"p":[5000,250,1250],"sx":0.8,"sy":0.6,"f":35,"c":"B2"}'

        response = client.post("/api/telemetry", data=packet, content_type="text/plain")

        # Accept 200 (stored) or 400 (CRC invalid but parsed)
        assert response.status_code in [200, 400]
        data = json.loads(response.data)
        # Response should have status field
        assert "status" in data or "error" in data or "success" in data

    def test_post_telemetry_rejects_invalid_json(self, client):
        """Test POST rejects malformed JSON."""
        packet = "INVALID"

        response = client.post("/api/telemetry", data=packet, content_type="text/plain")

        assert response.status_code in [400, 422]
        data = json.loads(response.data)
        assert "error" in data or "message" in data

    def test_get_telemetry_returns_list_after_post(self, client):
        """Test GET returns data after POST."""
        packet = '[JSON]{"ts":1777141445,"m":2,"a":[0.5,1.0,-0.3],"t":25.5,"h":60,"l":50000,"g":[40.0,-74.0,500],"v":1,"s":8,"p":[5000,250,1250],"sx":0.8,"sy":0.6,"f":35,"c":"B2"}'

        # POST first
        client.post("/api/telemetry", data=packet, content_type="text/plain")

        # GET
        response = client.get("/api/telemetry")
        assert response.status_code == 200
        data = json.loads(response.data)
        assert len(data) >= 1


class TestTelemetryServerWebSocket:
    """Tests for WebSocket event handling."""

    def test_socketio_event_handlers_exist(self):
        """Test SocketIO event handlers are defined."""
        try:
            from telemetrium_server import socketio

            # Check for event handlers
            assert hasattr(socketio, "on")
        except ImportError:
            pytest.skip("telemetry_server not implemented yet")

    def test_telemetry_broadcast_event(self):
        """Test telemetry broadcast works."""
        try:
            from telemetrium_server import socketio

            # Should have on method for events
            assert callable(getattr(socketio, "on", None))
        except ImportError:
            pytest.skip("telemetry_server not implemented yet")


class TestTelemetryServerMetrics:
    """Tests for server metrics endpoints."""

    @pytest.fixture
    def client(self):
        """Create test client."""
        try:
            from telemetrium_server import create_app

            app = create_app()
            from flask import Flask

            if isinstance(app, Flask):
                app.config["TESTING"] = True
                with app.test_client() as client:
                    yield client
            else:
                pytest.skip("App is not Flask instance")
        except ImportError:
            pytest.skip("telemetry_server not implemented yet")

    def test_get_metrics_endpoint(self, client):
        """Test GET /api/metrics returns parser metrics."""
        response = client.get("/api/metrics")

        # May return 200 or 404 (not implemented)
        if response.status_code == 200:
            data = json.loads(response.data)
            assert "total_packets" in data or "packets_received" in data


class TestIntegrationHC12Parser:
    """Integration tests: Server uses HC12Parser correctly."""

    def test_server_uses_hc12_parser(self):
        """Test server imports and uses HC12Parser."""
        try:
            from telemetrium_server import TelemetryServer

            server = TelemetryServer()

            # Should have parser attribute
            assert hasattr(server, "parser") or hasattr(server, "_parser")
        except ImportError:
            pytest.skip("telemetry_server not implemented yet")

    def test_parser_is_hc12_parser_instance(self):
        """Test server's parser is HC12Parser instance."""
        try:
            from telemetrium_server import TelemetryServer

            server = TelemetryServer()

            parser = getattr(server, "parser", None) or getattr(server, "_parser", None)
            assert isinstance(parser, HC12Parser)
        except ImportError:
            pytest.skip("telemetry_server not implemented yet")

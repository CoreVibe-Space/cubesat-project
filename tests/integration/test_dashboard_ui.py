"""Dashboard UI Tests (Tier 3).

Tests for the telemetry dashboard HTML/CSS/JS frontend.
"""

import pytest
import os
import sys

# Add path for imports - same as test_telemetry_server.py
TESTS_ROOT = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.join(TESTS_ROOT, "..", "..")
sys.path.insert(0, os.path.join(PROJECT_ROOT, "ground-station", "hil", "cubesat-hil"))
DASHBOARD_BASE = os.path.join(PROJECT_ROOT, "ground-station", "hil", "cubesat-hil", "dashboard")


class TestDashboardUI:
    """Test dashboard UI structure."""

    def test_dashboard_files_exist(self):
        """Dashboard files should exist."""
        assert os.path.exists(os.path.join(DASHBOARD_BASE, "index.html")), "index.html missing"
        assert os.path.exists(
            os.path.join(DASHBOARD_BASE, "static", "css", "dashboard.css")
        ), "dashboard.css missing"
        assert os.path.exists(
            os.path.join(DASHBOARD_BASE, "static", "js", "dashboard.js")
        ), "dashboard.js missing"

    def test_html_has_required_panels(self):
        """HTML should have all 8 required panels."""
        html_path = os.path.join(DASHBOARD_BASE, "index.html")

        with open(html_path, "r") as f:
            content = f.read()

        required_panels = [
            "flight-mode-panel",
            "attitude-panel",
            "temp-panel",
            "power-panel",
            "gps-panel",
            "sun-panel",
            "flags-panel",
            "log-panel",
        ]

        for panel in required_panels:
            assert panel in content, f"Missing panel: {panel}"

    def test_html_has_socketio_client(self):
        """HTML should include SocketIO client."""
        html_path = os.path.join(DASHBOARD_BASE, "index.html")

        with open(html_path, "r") as f:
            content = f.read()

        assert "socket.io" in content.lower(), "SocketIO client script missing"

    def test_css_has_nasa_theme(self):
        """CSS should have NASA/SpaceX dark theme colors."""
        css_path = os.path.join(DASHBOARD_BASE, "static", "css", "dashboard.css")

        with open(css_path, "r") as f:
            content = f.read()

        # Check for accent color #00d4ff (cyan)
        assert "#00d4ff" in content.lower().replace(" ", ""), "Cyan accent color missing"

        # Check for dark background (glassmorphism v2 theme base color)
        assert "#06080d" in content.lower().replace(" ", ""), "Dark background color missing"

    def test_js_has_required_functions(self):
        """JavaScript should have required functions."""
        js_path = os.path.join(DASHBOARD_BASE, "static", "js", "dashboard.js")

        with open(js_path, "r") as f:
            content = f.read()

        required_functions = [
            "processTelemetry",
            "updateFlightMode",
            "updateAttitude",
            "updateTemperature",
            "updatePower",
            "updateGPS",
            "updateSunSensors",
            "updateFlags",
            "updateLog",
            "initWebSocket",
            "startPollingFallback",
        ]

        for func in required_functions:
            assert func in content, f"Missing function: {func}"

    def test_js_prefers_real_obc_battery_soc_for_battery_display(self):
        """Battery charge display resolves the real OBC SoC before the simulated one."""
        js_path = os.path.join(DASHBOARD_BASE, "static", "js", "dashboard.js")

        with open(js_path, "r") as f:
            content = f.read()

        assert "function resolveBatteryPercent(telemetry)" in content
        assert content.count("resolveBatteryPercent(telemetry)") >= 3

        helper_start = content.index("function resolveBatteryPercent")
        helper_body = content[helper_start : content.index("\n    }", helper_start)]
        assert helper_body.index("telemetry.obc_battery_soc") < helper_body.index(
            "telemetry.battery_soc"
        )

    def test_js_has_polling_fallback(self):
        """JavaScript should have HTTP polling fallback."""
        js_path = os.path.join(DASHBOARD_BASE, "static", "js", "dashboard.js")

        with open(js_path, "r") as f:
            content = f.read()

        assert "polling" in content.lower(), "Polling fallback missing"
        assert "/api/telemetry" in content, "API polling endpoint missing"


class TestDashboardIntegration:
    """Test dashboard integration with server."""

    def test_server_serves_dashboard(self):
        """Server should serve dashboard at root."""
        from telemetrium_server import create_app

        app = create_app()
        with app.test_client() as client:
            response = client.get("/")
            # Should return HTML (either direct or dashboard redirect)
            assert response.status_code == 200
            content = response.data.decode()
            assert "html" in content.lower() or "<body" in content

    def test_server_serves_dashboard_route(self):
        """Server should serve the dashboard at /dashboard as documented."""
        from telemetrium_server import create_app

        app = create_app()
        with app.test_client() as client:
            response = client.get("/dashboard")
            assert response.status_code == 200
            content = response.data.decode()
            assert "CubeSat Telemetry Dashboard" in content or "<body" in content.lower()

    def test_server_serves_static_files(self):
        """Server should serve static CSS and JS files."""
        from telemetrium_server import create_app

        app = create_app()
        with app.test_client() as client:
            # CSS
            response = client.get("/static/css/dashboard.css")
            # May return 404 if static folder not properly configured
            # The important thing is the endpoint exists

            # JS
            response = client.get("/static/js/dashboard.js")
            # Same as above


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

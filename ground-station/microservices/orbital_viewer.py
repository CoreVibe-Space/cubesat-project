"""
2D Orbital Visualizer using Arcade.
Shows Earth, orbit, and satellite in a clean 2D view.
"""

import math
import threading
import socket
import logging
import time
from typing import Optional, Dict, Any

try:
    import arcade

    ARCADE_AVAILABLE = True
except ImportError:
    ARCADE_AVAILABLE = False


class OrbitalViewer(arcade.Window):
    """2D orbital viewer window."""

    EARTH_RADIUS = 0.25
    ORBIT_RADIUS = 0.40

    def __init__(self, vis_config):
        super().__init__(
            vis_config.window_width, vis_config.window_height, "CubeSat HIL - Orbital Viewer"
        )

        self.vis_config = vis_config
        self.logger = logging.getLogger("orbital_viewer")

        self._satellite_angle = 0.0
        self._satellite_euler = (0.0, 0.0, 0.0)
        self._obc_state = "BOOT"
        self._temperature = 20.0
        self._cpu_usage = 0.0
        self._latitude = 0.0
        self._longitude = 0.0
        self._altitude = 400.0
        self._sim_time = 0.0
        self._velocity = 7.6

        self._socket: Optional[socket.socket] = None
        self._running = True

        self._orbit_trail = []
        self._max_trail = 100

        self._connect_to_broker()

        arcade.set_background_color((10, 15, 30))

        self._title_text = arcade.Text(
            "CUBESAT HIL - ORBITAL TRACKER",
            20,
            0,
            arcade.color.WHITE,
            20,
            anchor_x="left",
            anchor_y="top",
        )
        self._state_text = arcade.Text(
            "State: BOOT", 20, 0, arcade.color.GREEN, 16, anchor_x="left", anchor_y="top"
        )
        self._lat_text = arcade.Text(
            "Latitude:    0.00 deg",
            20,
            0,
            arcade.color.ARCADE_YELLOW,
            14,
            anchor_x="left",
            anchor_y="top",
        )
        self._lon_text = arcade.Text(
            "Longitude:   0.00 deg",
            20,
            0,
            arcade.color.ARCADE_YELLOW,
            14,
            anchor_x="left",
            anchor_y="top",
        )
        self._alt_text = arcade.Text(
            "Altitude:    0.0 km",
            20,
            0,
            arcade.color.ARCADE_YELLOW,
            14,
            anchor_x="left",
            anchor_y="top",
        )
        self._vel_text = arcade.Text(
            "Velocity:    0.0 km/s", 20, 0, arcade.color.ORANGE, 14, anchor_x="left", anchor_y="top"
        )
        self._temp_text = arcade.Text(
            "Temp:  0.0 C", 20, 0, arcade.color.LIGHT_BLUE, 14, anchor_x="left", anchor_y="top"
        )
        self._cpu_text = arcade.Text(
            "CPU:   0.0%", 20, 0, arcade.color.LIGHT_BLUE, 14, anchor_x="left", anchor_y="top"
        )
        self._time_text = arcade.Text(
            "Time:    0.0s", 20, 0, arcade.color.GRAY, 12, anchor_x="left", anchor_y="bottom"
        )
        self._legend_text = arcade.Text(
            "GREEN: Orbit | YELLOW: Satellite | BLUE: Earth",
            20,
            0,
            arcade.color.DARK_GRAY,
            10,
            anchor_x="left",
            anchor_y="bottom",
        )

    def _connect_to_broker(self) -> None:
        """Connect to the message broker."""
        try:
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._socket.connect((self.vis_config.broker_host, self.vis_config.broker_port))
            self._socket.settimeout(0.1)

            self._send_message({"type": "REGISTER", "component_type": "orbital_viewer"})
            self._subscribe("telemetry")
            self._subscribe("orbital_state")

            self.logger.info(
                f"Connected to broker at {self.vis_config.broker_host}:{self.vis_config.broker_port}"
            )
        except Exception as e:
            self.logger.warning(f"Could not connect to broker: {e}")

    def _send_message(self, msg: Dict[str, Any]) -> None:
        if self._socket:
            try:
                import json

                data = json.dumps(msg).encode() + b"\n"
                self._socket.sendall(data)
            except Exception:
                pass

    def _subscribe(self, topic: str) -> None:
        self._send_message({"type": "SUBSCRIBE", "topic": topic})

    def _receive_messages(self) -> None:
        buffer = b""
        while self._running:
            try:
                if self._socket is None:
                    break
                data = self._socket.recv(4096)
                if not data:
                    break
                buffer += data

                while b"\n" in buffer:
                    msg, buffer = buffer.split(b"\n", 1)
                    try:
                        import json

                        parsed = json.loads(msg.decode())
                        self._process_message(parsed)
                    except Exception:
                        pass
            except socket.timeout:
                continue
            except Exception:
                time.sleep(0.1)

    def _process_message(self, msg: Dict[str, Any]) -> None:
        topic = msg.get("topic", "")

        if topic == "telemetry":
            payload = msg.get("data", msg)
            self._obc_state = payload.get("obc_state", "UNKNOWN")
            self._temperature = payload.get("sensors", {}).get("temperature", 20.0)
            self._cpu_usage = payload.get("cpu_usage", 0.0)

        elif topic == "orbital_state":
            data = msg.get("data", msg)
            self._latitude = data.get("latitude", 0.0)
            self._longitude = data.get("longitude", 0.0)
            self._altitude = data.get("altitude", 400.0)
            vel = data.get("velocity", 7.6)
            self._velocity = vel if isinstance(vel, (int, float)) else 7.6
            self._sim_time = data.get("simulation_time", 0.0)

            lon_rad = math.radians(self._longitude)
            self._satellite_angle = lon_rad

            self._orbit_trail.append((self._latitude, self._longitude))
            if len(self._orbit_trail) > self._max_trail:
                self._orbit_trail.pop(0)

    def on_draw(self) -> None:
        self.clear()

        width = self.width
        height = self.height
        center_x = width // 2
        center_y = height // 2
        scale = min(width, height) * 0.85

        earth_radius = int(self.EARTH_RADIUS * scale)
        orbit_radius = int(self.ORBIT_RADIUS * scale)

        arcade.draw_circle_filled(center_x, center_y, earth_radius, (20, 60, 140))

        for i in range(36):
            angle = math.radians(i * 10)
            lat_x = center_x + earth_radius * 0.9 * math.cos(angle)
            lat_y = center_y + earth_radius * 0.9 * math.sin(angle)
            arcade.draw_point(lat_x, lat_y, (40, 80, 160), 2)

        for i in range(18):
            angle = math.radians(i * 20)
            line_x = center_x + earth_radius * math.cos(angle)
            line_y = center_y + earth_radius * math.sin(angle)
            arcade.draw_line(center_x, center_y, line_x, line_y, (60, 80, 100), 1)

        for lat, lon in self._orbit_trail:
            lon_rad = math.radians(lon)
            lat_rad = math.radians(lat)

            orbit_r = (
                orbit_radius * math.sqrt(max(0, 1 - lat_rad**2 / (math.pi / 2) ** 2))
                if abs(lat) < 90
                else 0
            )

            x = center_x + orbit_r * math.cos(lon_rad)
            y = center_y + orbit_r * math.sin(lon_rad) * 0.5

            alpha = len(self._orbit_trail) - self._orbit_trail.index((lat, lon))
            color_val = min(255, alpha * 10)
            arcade.draw_circle_filled(x, y, 2, (0, color_val, 0))

        arcade.draw_circle_outline(center_x, center_y, orbit_radius, arcade.color.ARCADE_GREEN, 2)

        for angle_deg in range(0, 360, 15):
            rad = math.radians(angle_deg)
            x = center_x + orbit_radius * math.cos(rad)
            y = center_y + orbit_radius * math.sin(rad) * 0.5
            arcade.draw_point(x, y, arcade.color.ARCADE_GREEN, 3)

        sat_x = center_x + orbit_radius * math.cos(self._satellite_angle)
        sat_y = center_y + orbit_radius * math.sin(self._satellite_angle) * 0.5

        arcade.draw_circle_filled(sat_x, sat_y, 14, arcade.color.ARCADE_YELLOW)
        arcade.draw_circle_outline(sat_x, sat_y, 14, arcade.color.WHITE, 2)

        yaw = self._satellite_euler[2]
        arrow_len = 30
        arrow_x = sat_x + arrow_len * math.cos(yaw + self._satellite_angle)
        arrow_y = sat_y + arrow_len * math.sin(yaw + self._satellite_angle) * 0.5
        arcade.draw_line(sat_x, sat_y, arrow_x, arrow_y, arcade.color.RED, 3)

        self._draw_ui(width, height)

    def _draw_ui(self, width: int, height: int) -> None:
        self._title_text.y = height - 25
        self._title_text.draw()

        panel_y = height - 60
        if self._obc_state == "CRITICAL":
            self._state_text.color = arcade.color.RED
        elif self._obc_state == "SAFE":
            self._state_text.color = arcade.color.ARCADE_YELLOW
        elif self._obc_state == "NORMAL":
            self._state_text.color = arcade.color.GREEN
        else:
            self._state_text.color = arcade.color.GRAY
        self._state_text.text = f"State: {self._obc_state}"
        self._state_text.y = panel_y
        self._state_text.draw()

        panel_y -= 30
        self._lat_text.text = f"Latitude:  {self._latitude:8.2f}°"
        self._lat_text.y = panel_y
        self._lat_text.draw()

        panel_y -= 22
        self._lon_text.text = f"Longitude: {self._longitude:8.2f}°"
        self._lon_text.y = panel_y
        self._lon_text.draw()

        panel_y -= 22
        self._alt_text.text = f"Altitude:  {self._altitude:6.1f} km"
        self._alt_text.y = panel_y
        self._alt_text.draw()

        panel_y -= 22
        self._vel_text.text = f"Velocity:  {self._velocity:5.2f} km/s"
        self._vel_text.y = panel_y
        self._vel_text.draw()

        panel_y -= 30
        self._temp_text.text = f"Temperature: {self._temperature:5.1f}°C"
        self._temp_text.y = panel_y
        self._temp_text.draw()

        panel_y -= 22
        self._cpu_text.text = f"CPU: {self._cpu_usage:5.1f}%"
        self._cpu_text.y = panel_y
        self._cpu_text.draw()

        self._time_text.text = f"Sim Time: {self._sim_time:7.1f}s"
        self._time_text.y = 15
        self._time_text.draw()

        self._legend_text.y = 35
        self._legend_text.draw()


def main():
    import argparse

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )

    if not ARCADE_AVAILABLE:
        print("Arcade is not installed. Run: pip install arcade")
        return

    parser = argparse.ArgumentParser(description="CubeSat Orbital Viewer")
    parser.add_argument("--broker-host", default="127.0.0.1")
    parser.add_argument("--broker-port", type=int, default=5555)
    parser.add_argument("--width", type=int, default=1200)
    parser.add_argument("--height", type=int, default=800)
    args = parser.parse_args()

    class Config:
        window_width = args.width
        window_height = args.height
        broker_host = args.broker_host
        broker_port = args.broker_port

    config = Config()
    window = OrbitalViewer(config)

    receive_thread = threading.Thread(target=window._receive_messages, daemon=True)
    receive_thread.start()

    arcade.run()


if __name__ == "__main__":
    main()

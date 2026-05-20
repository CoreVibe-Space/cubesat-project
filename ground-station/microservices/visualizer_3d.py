"""
3D Visualizer for CubeSat HIL using PyVista.
Provides real-time visualization of the satellite in orbit around Earth.
"""

import math
import threading
import time
import json
import socket
import logging
from typing import Optional, Tuple, Dict, Any, List
from dataclasses import dataclass, field

import numpy as np

try:
    import pyvista as pv
    PYVISTA_AVAILABLE = True
except ImportError:
    PYVISTA_AVAILABLE = False


@dataclass
class VisualizerConfig:
    """Configuration for the 3D visualizer."""
    broker_host: str = "127.0.0.1"
    broker_port: int = 5555
    update_fps: int = 20
    earth_radius: float = 6371000.0
    orbit_altitude: float = 400000.0


@dataclass
class TelemetryData:
    """Telemetry data from the OBC."""
    obc_state: str = "BOOT"
    mode: str = "UNKNOWN"
    temperature: float = 0.0
    battery_voltage: float = 0.0
    battery_soc: float = 0.0
    solar_current: float = 0.0
    cpu_usage: float = 0.0
    memory_usage: float = 0.0


@dataclass
class OrbitalStateData:
    """Orbital state data."""
    latitude: float = 0.0
    longitude: float = 0.0
    altitude: float = 0.0
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0
    simulation_time: float = 0.0


class Visualizer3D:
    """
    3D CubeSat visualizer using PyVista.
    Connects to the broker and displays real-time telemetry and orbital state.
    """

    EARTH_RADIUS = 6371000.0

    def __init__(self, config: Optional[VisualizerConfig] = None):
        if not PYVISTA_AVAILABLE:
            raise RuntimeError("PyVista is not installed")

        self.config = config or VisualizerConfig()
        self.logger = logging.getLogger("visualizer_3d")

        self._plotter: Optional[pv.Plotter] = None
        self._running = False
        self._update_thread: Optional[threading.Thread] = None
        self._socket: Optional[socket.socket] = None

        self._telemetry = TelemetryData()
        self._orbital_state = OrbitalStateData()

        self._satellite_position: Tuple[float, float, float] = (0, 0, 0)
        self._satellite_rotation: Tuple[float, float, float] = (0, 0, 0)
        self._satellite_euler: Tuple[float, float, float] = (0.0, 0.0, 0.0)

        self._earth_actor = None
        self._orbit_actor = None
        self._cubesat_actor = None
        self._attitude_vectors: List[Any] = []

        self._connect_to_broker()
        self._init_plotter()

    def _connect_to_broker(self) -> None:
        """Connect to the message broker."""
        try:
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._socket.connect((self.config.broker_host, self.config.broker_port))
            self._socket.settimeout(1.0)

            self._send_message({
                "type": "REGISTER",
                "component_type": "visualizer_3d"
            })

            self._subscribe_topic("telemetry")
            self._subscribe_topic("orbital_state")

            self.logger.info(f"Connected to broker at {self.config.broker_host}:{self.config.broker_port}")
        except Exception as e:
            self.logger.error(f"Failed to connect to broker: {e}")
            self._socket = None

    def _send_message(self, message: Dict[str, Any]) -> None:
        """Send a message to the broker."""
        if self._socket:
            try:
                self._socket.sendall(json.dumps(message).encode() + b"\n")
            except Exception as e:
                self.logger.error(f"Failed to send message: {e}")

    def _subscribe_topic(self, topic: str) -> None:
        """Subscribe to a topic."""
        self._send_message({
            "type": "SUBSCRIBE",
            "topic": topic
        })

    def _receive_messages(self) -> None:
        """Receive and process messages from the broker."""
        if not self._socket:
            return

        buffer = b""
        while self._running:
            try:
                data = self._socket.recv(4096)
                if not data:
                    break

                buffer += data

                while b"\n" in buffer:
                    message, buffer = buffer.split(b"\n", 1)
                    try:
                        msg = json.loads(message.decode())
                        self._process_message(msg)
                    except json.JSONDecodeError:
                        pass

            except socket.timeout:
                continue
            except Exception as e:
                self.logger.debug(f"Receive error: {e}")
                time.sleep(0.1)

    def _process_message(self, message: Dict[str, Any]) -> None:
        """Process received message."""
        msg_type = message.get("type", "")
        topic = message.get("topic", "")

        if topic == "telemetry" or msg_type == "telemetry":
            payload = message.get("payload", message)
            self._telemetry = TelemetryData(
                obc_state=payload.get("obc_state", "BOOT"),
                mode=payload.get("mode", "UNKNOWN"),
                temperature=payload.get("temperature", 0.0),
                battery_voltage=payload.get("battery_voltage", 0.0),
                battery_soc=payload.get("battery_soc", 0.0),
                solar_current=payload.get("solar_current", 0.0),
                cpu_usage=payload.get("cpu_usage", 0.0),
                memory_usage=payload.get("memory_usage", 0.0),
            )

        elif topic == "orbital_state" or msg_type == "orbital_state":
            payload = message.get("payload", message)
            self._orbital_state = OrbitalStateData(
                latitude=payload.get("latitude", 0.0),
                longitude=payload.get("longitude", 0.0),
                altitude=payload.get("altitude", 0.0),
                roll=payload.get("roll", 0.0),
                pitch=payload.get("pitch", 0.0),
                yaw=payload.get("yaw", 0.0),
                simulation_time=payload.get("simulation_time", 0.0),
            )

    def _init_plotter(self) -> None:
        """Initialize the PyVista plotter."""
        import os
        os.environ['PYVISTA_OFF_SCREEN'] = 'false'
        
        self._plotter = pv.Plotter(window_size=[1280, 720])
        self._plotter.set_background("#050510")

        self._plotter.add_axes(
            line_width=2,
            color="white",
            xlabel="X",
            ylabel="Y",
            zlabel="Z"
        )

        self._create_earth()
        self._create_orbit_path()
        self._create_cubesat()

        self._plotter.camera_position = "xy"
        self._plotter.camera.zoom(1.5)

    def _create_earth(self) -> None:
        """Create the Earth sphere with texture."""
        earth = pv.Sphere(radius=self.EARTH_RADIUS, theta_resolution=64, phi_resolution=32)
        
        self._plotter.add_mesh(earth, color="#1a4d7c", show_edges=False)

        atmosphere_inner = pv.Sphere(
            radius=self.EARTH_RADIUS * 1.02,
            theta_resolution=32,
            phi_resolution=16
        )
        self._plotter.add_mesh(
            atmosphere_inner,
            color="#5599ff",
            opacity=0.15,
            show_edges=False
        )

        atmosphere_outer = pv.Sphere(
            radius=self.EARTH_RADIUS * 1.08,
            theta_resolution=24,
            phi_resolution=12
        )
        self._plotter.add_mesh(
            atmosphere_outer,
            color="#88ccff",
            opacity=0.08,
            show_edges=False
        )

        self._plot_grid_lines()

    def _generate_earth_colors(self, n_theta: int, n_phi: int) -> np.ndarray:
        """Generate procedural Earth colors."""
        colors = np.zeros((n_theta * n_phi, 3))

        lat = np.linspace(np.pi / 2, -np.pi / 2, n_theta)
        lon = np.linspace(-np.pi, np.pi, n_phi)
        lon_grid, lat_grid = np.meshgrid(lon, lat)

        ocean_color = np.array([26.0, 82.0, 118.0]) / 255.0
        land_color = np.array([34.0, 139.0, 34.0]) / 255.0

        land_mask = np.zeros_like(lat_grid)
        land_mask += 0.5 * np.sin(lat_grid * 2 + lon_grid * 1.5)
        land_mask += 0.4 * np.sin(lat_grid * 3 + lon_grid * 2)
        land_mask += 0.3 * np.sin(lat_grid * 4 + lon_grid * 2.5)
        land_mask = (land_mask - land_mask.min()) / (land_mask.max() - land_mask.min() + 1e-6)
        land = (land_mask > 0.55).astype(float)

        light_dir = np.array([0.5, 0.3, 1.0])
        light_dir = light_dir / np.linalg.norm(light_dir)

        x_norm = np.cos(lat_grid) * np.cos(lon_grid)
        y_norm = np.cos(lat_grid) * np.sin(lon_grid)
        z_norm = np.sin(lat_grid)

        dot_product = x_norm * light_dir[0] + y_norm * light_dir[1] + z_norm * light_dir[2]
        shading = np.clip(dot_product * 0.5 + 0.5, 0.2, 1.0)

        base_colors = np.where(
            land[:, :, np.newaxis] > 0.5,
            land_color,
            ocean_color
        )

        colors = base_colors * shading[:, :, np.newaxis]
        colors = np.clip(colors, 0, 1)

        return colors

    def _plot_grid_lines(self) -> None:
        """Plot latitude/longitude grid lines on Earth."""
        for lat in range(-60, 90, 30):
            lat_rad = math.radians(lat)
            lon_range = np.linspace(-math.pi, math.pi, 100)
            x = []
            y = []
            z = []
            for lon in lon_range:
                r = self.EARTH_RADIUS * 1.001
                x.append(r * math.cos(lat_rad) * math.cos(lon))
                y.append(r * math.cos(lat_rad) * math.sin(lon))
                z.append(r * math.sin(lat_rad))

            self._plotter.add_mesh(
                np.column_stack([x, y, z]),
                color="gray",
                opacity=0.3,
                line_width=0.5
            )

        for lon in range(-150, 180, 30):
            lon_rad = math.radians(lon)
            lat_range = np.linspace(-math.pi / 2, math.pi / 2, 80)
            x = []
            y = []
            z = []
            for lat in lat_range:
                r = self.EARTH_RADIUS * 1.001
                x.append(r * math.cos(lat) * math.cos(lon_rad))
                y.append(r * math.cos(lat) * math.sin(lon_rad))
                z.append(r * math.sin(lat))

            self._plotter.add_mesh(
                np.column_stack([x, y, z]),
                color="gray",
                opacity=0.2,
                line_width=0.5
            )

    def _create_orbit_path(self) -> None:
        """Create the orbital path visualization."""
        altitude = self.config.orbit_altitude
        r = self.EARTH_RADIUS + altitude

        theta = np.linspace(0, 2 * np.pi, 180)
        orbit_points = np.column_stack([
            r * np.cos(theta),
            r * np.sin(theta),
            np.zeros_like(theta)
        ])

        self._orbit_actor = self._plotter.add_mesh(
            orbit_points,
            color="#00ff88",
            opacity=0.8,
            line_width=3,
            show_edges=False
        )

    def _create_cubesat(self) -> None:
        """Create the CubeSat 3D model."""
        size = 500000

        cubesat = pv.Box(
            bounds=(
                -size, size,
                -size, size,
                -size, size
            )
        )

        self._cubesat_actor = self._plotter.add_mesh(
            cubesat,
            color="#00ffff",
            opacity=1.0,
            show_edges=True,
            edge_color="#00ffff",
            line_width=2
        )

    def _update_visualization(self) -> None:
        """Update the visualization with current data."""
        lat = math.radians(self._orbital_state.latitude)
        lon = math.radians(self._orbital_state.longitude)
        alt = self._orbital_state.altitude

        r = self.EARTH_RADIUS + alt

        x = r * math.cos(lat) * math.cos(lon)
        y = r * math.cos(lat) * math.sin(lon)
        z = r * math.sin(lat)

        self._satellite_position = (x, y, z)

        roll = math.radians(self._orbital_state.roll)
        pitch = math.radians(self._orbital_state.pitch)
        yaw = math.radians(self._orbital_state.yaw)

        self._satellite_rotation = (roll, pitch, yaw)

        self._update_cubesat_position()
        self._update_attitude_vectors()

    def _update_cubesat_position(self) -> None:
        """Update the CubeSat position in the scene."""
        x, y, z = self._satellite_position

        if self._plotter.renderer:
            for actor in self._plotter.renderer.actors.values():
                if hasattr(actor, 'mapper') and actor.mapper:
                    if hasattr(actor.mapper, '_input') and actor.mapper._input:
                        bounds = actor.mapper._input.bounds
                        if bounds and len(bounds) >= 6:
                            center_x = (bounds[0] + bounds[1]) / 2
                            center_y = (bounds[2] + bounds[3]) / 2
                            center_z = (bounds[4] + bounds[5]) / 2

                            offset_x = x - center_x
                            offset_y = y - center_y
                            offset_z = z - center_z

                            actor.position = [offset_x, offset_y, offset_z]

    def _update_attitude_vectors(self) -> None:
        """Update the satellite attitude vectors."""
        if not hasattr(self, '_satellite_euler'):
            self._satellite_euler = (0.0, 0.0, 0.0)
            
        roll, pitch, yaw = self._satellite_euler
        px, py, pz = self._satellite_position
        axis_length = 2000000.0
        
        x_end = px + axis_length
        y_end = py + axis_length
        z_end = pz + axis_length
        
        self.logger.debug(f"Attitude: roll={roll:.2f}, pitch={pitch:.2f}, yaw={yaw:.2f}")

    def _render_loop(self) -> None:
        """Main render loop."""
        frame_time = 1.0 / self.config.update_fps

        while self._running:
            start_time = time.time()

            try:
                self._update_visualization()
            except Exception as e:
                self.logger.debug(f"Update error: {e}")

            if self._plotter:
                try:
                    self._plotter.render()
                except Exception:
                    pass

            elapsed = time.time() - start_time
            sleep_time = frame_time - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)

    def run(self) -> None:
        """Start the visualizer."""
        import platform
        is_macos = platform.system() == "Darwin"
        
        if is_macos:
            self._run_headless()
        else:
            self._run_with_display()

    def _run_with_display(self) -> None:
        """Run with 3D display."""
        if not self._plotter:
            self._init_plotter()

        self._running = True

        self._update_thread = threading.Thread(
            target=self._render_loop,
            daemon=True
        )
        self._update_thread.start()

        receive_thread = threading.Thread(
            target=self._receive_messages,
            daemon=True
        )
        receive_thread.start()

        try:
            self._plotter.show(
                title="CubeSat HIL - 3D Visualizer",
                auto_close=False,
                interactive=True
            )
        except Exception as e:
            self.logger.warning(f"Display error: {e}")
            self._run_headless()

    def _run_headless(self) -> None:
        """Run in headless mode (no 3D display)."""
        self.logger.info("Running in headless mode")
        self._running = True
        
        receive_thread = threading.Thread(
            target=self._receive_messages,
            daemon=True
        )
        receive_thread.start()

        frame_time = 1.0 / self.config.update_fps
        last_print = 0.0
        while self._running:
            try:
                self._update_visualization()
            except Exception as e:
                self.logger.debug(f"Update error: {e}")
            
            # Print status every second
            now = time.time()
            if now - last_print >= 1.0:
                bat_pct = int(self._telemetry.battery_soc * 100)
                self.logger.info(
                    f"State: {self._telemetry.obc_state:10} | "
                    f"Temp: {self._telemetry.temperature:5.1f}°C | "
                    f"Vbat: {self._telemetry.battery_voltage:.2f}V | "
                    f"Bat: {bat_pct:3d}% | "
                    f"Lat: {self._orbital_state.latitude:7.2f}° | "
                    f"Lon: {self._orbital_state.longitude:7.2f}°"
                )
                last_print = now
            
            time.sleep(frame_time)

    def stop(self) -> None:
        """Stop the visualizer."""
        self._running = False

        if self._socket:
            try:
                self._socket.close()
            except Exception:
                pass

        if self._plotter:
            self._plotter.close()

        self.logger.info("Visualizer stopped")

    def disconnect(self) -> None:
        """Disconnect from the broker."""
        self.stop()


class CubeSatVisualizer:
    """
    Simplified wrapper for the 3D visualizer.
    Works as a drop-in replacement for the matplotlib visualizer.
    """

    def __init__(self, config: Optional[VisualizerConfig] = None):
        if not PYVISTA_AVAILABLE:
            raise RuntimeError("PyVista is not required but not available")

        self._visualizer = Visualizer3D(config)
        self._running = False

    def run(self) -> None:
        """Start the visualization."""
        self._running = True
        self._visualizer.run()

    def stop(self) -> None:
        """Stop the visualization."""
        self._running = False
        self._visualizer.stop()

    def disconnect(self) -> None:
        """Disconnect from the broker."""
        self._visualizer.disconnect()

    @property
    def is_open(self) -> bool:
        """Check if visualizer is open."""
        return self._running

    @property
    def is_recording(self) -> bool:
        """Check if recording."""
        return False


def main():
    """Main entry point for the visualizer."""
    import argparse

    parser = argparse.ArgumentParser(description="CubeSat 3D Visualizer")
    parser.add_argument(
        "--broker-host",
        type=str,
        default="127.0.0.1",
        help="Broker host address"
    )
    parser.add_argument(
        "--broker-port",
        type=int,
        default=5555,
        help="Broker port"
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=20,
        help="Update frames per second"
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )

    config = VisualizerConfig(
        broker_host=args.broker_host,
        broker_port=args.broker_port,
        update_fps=args.fps
    )

    visualizer = Visualizer3D(config)

    try:
        visualizer.run()
    except KeyboardInterrupt:
        visualizer.stop()


if __name__ == "__main__":
    main()
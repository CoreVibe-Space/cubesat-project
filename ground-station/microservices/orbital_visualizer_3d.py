"""
3D Orbital Visualizer using PyVista.
Displays Earth, orbit path, and satellite position in real-time.
"""

import math
import threading
import socket
import logging
import time
from datetime import datetime, timezone
from typing import Optional, Dict, Any

try:
    import pyvista as pv
    PYVISTA_AVAILABLE = True
except ImportError:
    PYVISTA_AVAILABLE = False


class OrbitalVisualizer3D:
    """
    3D visualization of orbital trajectory using PyVista.
    Works on macOS with proper offscreen rendering.
    """
    
    EARTH_RADIUS = 6371.0
    ORBIT_ALTITUDE = 400.0
    SCALE = 1 / 6371.0
    
    def __init__(self, broker_host: str = "127.0.0.1", broker_port: int = 5555,
                 update_fps: int = 30):
        """
        Initialize 3D visualizer.
        
        Args:
            broker_host: Broker host address
            broker_port: Broker port
            update_fps: Target frame rate
        """
        self.logger = logging.getLogger("orbital_visualizer_3d")
        self.broker_host = broker_host
        self.broker_port = broker_port
        self.update_fps = update_fps
        
        self._socket: Optional[socket.socket] = None
        self._running = False
        self._plotter = None
        
        self._satellite_pos = (0, 0, 0)
        self._orbit_points = []
        self._max_orbit_points = 1000
        
        self._latitude = 0.0
        self._longitude = 0.0
        self._altitude = 400.0
        self._sim_time = 0.0
        self._obc_state = "BOOT"
        
        self.logger.info("Initializing 3D Orbital Visualizer")
    
    def connect(self) -> bool:
        """Connect to the message broker."""
        try:
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._socket.connect((self.broker_host, self.broker_port))
            self._socket.settimeout(0.1)
            
            self._send_message({
                "type": "REGISTER",
                "component_type": "orbital_visualizer_3d"
            })
            self._subscribe("orbital_state")
            self._subscribe("telemetry")
            
            self.logger.info(f"Connected to broker at {self.broker_host}:{self.broker_port}")
            return True
            
        except Exception as e:
            self.logger.warning(f"Could not connect to broker: {e}")
            return False
    
    def _send_message(self, msg: Dict[str, Any]) -> None:
        """Send message to broker."""
        if self._socket:
            try:
                import json
                data = json.dumps(msg).encode() + b"\n"
                self._socket.sendall(data)
            except Exception:
                pass
    
    def _subscribe(self, topic: str) -> None:
        """Subscribe to a topic."""
        self._send_message({
            "type": "SUBSCRIBE",
            "topic": topic
        })
    
    def _receive_messages(self) -> None:
        """Receive and process messages from broker."""
        buffer = b""
        while self._running:
            try:
                data = self._socket.recv(4096)
                if not data:
                    break
                buffer += data
                
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    try:
                        import json
                        msg = json.loads(line.decode())
                        self._process_message(msg)
                    except Exception:
                        pass
            except socket.timeout:
                continue
            except Exception:
                time.sleep(0.1)
    
    def _process_message(self, msg: Dict[str, Any]) -> None:
        """Process received message."""
        topic = msg.get("topic", "")
        
        if topic == "orbital_state":
            data = msg.get("data", msg)
            self._latitude = data.get("latitude", 0.0)
            self._longitude = data.get("longitude", 0.0)
            self._altitude = data.get("altitude", 400.0)
            self._sim_time = data.get("simulation_time", 0.0)
            
            self._satellite_pos = self._lat_lon_alt_to_3d(
                self._latitude, self._longitude, self._altitude
            )
            
            self._orbit_points.append(self._satellite_pos)
            if len(self._orbit_points) > self._max_orbit_points:
                self._orbit_points.pop(0)
        
        elif topic == "telemetry":
            data = msg.get("data", msg)
            self._obc_state = data.get("obc_state", "UNKNOWN")
    
    def _lat_lon_alt_to_3d(self, lat: float, lon: float, alt: float) -> tuple:
        """Convert geodetic to 3D coordinates."""
        lat_rad = math.radians(lat)
        lon_rad = math.radians(lon)
        
        r = self.EARTH_RADIUS + alt
        r *= self.SCALE
        
        x = r * math.cos(lat_rad) * math.cos(lon_rad)
        y = r * math.cos(lat_rad) * math.sin(lon_rad)
        z = r * math.sin(lat_rad)
        
        return (x, y, z)
    
    def _create_earth(self) -> pv.PolyData:
        """Create Earth sphere."""
        sphere = pv.Sphere(radius=1.0, theta_resolution=64, phi_resolution=64)
        return sphere
    
    def _create_orbit_path(self) -> pv.PolyData:
        """Create orbit path from collected points."""
        if len(self._orbit_points) < 2:
            return pv.PolyData()
        
        orbit_radius = (self.EARTH_RADIUS + self.ORBIT_ALTITUDE) * self.SCALE
        
        angles = [math.atan2(p[1], p[0]) for p in self._orbit_points]
        if not angles:
            return pv.PolyData()
        
        points = []
        for angle in range(0, 360, 2):
            rad = math.radians(angle)
            points.append([
                orbit_radius * math.cos(rad),
                orbit_radius * math.sin(rad),
                0
            ])
        
        return pv.PolyData(points)
    
    def _create_satellite(self) -> pv.PolyData:
        """Create satellite representation."""
        return pv.Sphere(radius=0.02, theta_resolution=16, phi_resolution=16)
    
    def _setup_plotter(self) -> pv.Plotter:
        """Setup PyVista plotter."""
        import platform
        is_macos = platform.system() == "Darwin"
        
        plotter = pv.Plotter(
            window_size=[1280, 720],
            off_screen=False,
            notebook=False
        )
        
        plotter.set_background("#050520")
        
        plotter.add_axes(
            interactive=True,
            line_width=2,
            color="white"
        )
        
        plotter.add_text(
            "CubeSat HIL - 3D Orbital Visualizer",
            position="upper_left",
            font_size=14,
            color="white"
        )
        
        return plotter
    
    def _update_visualization(self) -> None:
        """Update 3D visualization."""
        if self._plotter is None:
            return
        
        self._plotter.clear()
        
        earth = self._create_earth()
        self._plotter.add_mesh(
            earth,
            color="#1E90FF",
            opacity=1.0,
            show_edges=False
        )
        
        if len(self._orbit_points) > 1:
            orbit_mesh = self._create_orbit_path()
            self._plotter.add_mesh(
                orbit_mesh,
                color="#00FF00",
                line_width=2,
                opacity=0.5
            )
        
        satellite = self._create_satellite()
        satellite.translate(self._satellite_pos)
        self._plotter.add_mesh(
            satellite,
            color="#FFD700",
            show_edges=False
        )
        
        info_text = (
            f"Lat: {self._latitude:.2f}°  "
            f"Lon: {self._longitude:.2f}°  "
            f"Alt: {self._altitude:.1f} km\n"
            f"State: {self._obc_state}  "
            f"Time: {self._sim_time:.1f}s"
        )
        
        self._plotter.add_text(
            info_text,
            position="lower_left",
            font_size=10,
            color="#AAAAAA"
        )
        
        try:
            self._plotter.render()
        except Exception as e:
            self.logger.debug(f"Render error: {e}")
    
    def run(self) -> None:
        """Run the visualizer."""
        if not PYVISTA_AVAILABLE:
            self.logger.error("PyVista not available. Run: pip install pyvista")
            return
        
        if not self.connect():
            self.logger.error("Failed to connect to broker")
            return
        
        self._running = True
        self.logger.info("Starting 3D visualization")
        
        try:
            self._plotter = self._setup_plotter()
            
            receive_thread = threading.Thread(
                target=self._receive_messages,
                daemon=True
            )
            receive_thread.start()
            
            self._plotter.show(
                title="CubeSat HIL - 3D Orbital Visualizer",
                auto_close=False,
                interactive=True
            )
            
        except Exception as e:
            self.logger.warning(f"Display error (may be headless): {e}")
            self._run_headless()
    
    def _run_headless(self) -> None:
        """Run in headless mode (no display)."""
        self.logger.info("Running in headless mode")
        
        receive_thread = threading.Thread(
            target=self._receive_messages,
            daemon=True
        )
        receive_thread.start()
        
        frame_time = 1.0 / self.update_fps
        
        while self._running:
            try:
                self._update_visualization()
            except Exception as e:
                self.logger.debug(f"Update error: {e}")
            
            time.sleep(frame_time)
    
    def stop(self) -> None:
        """Stop the visualizer."""
        self._running = False
        if self._socket:
            try:
                self._socket.close()
            except Exception:
                pass
        self.logger.info("Visualizer stopped")


def main():
    """Main entry point."""
    import argparse
    
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    
    parser = argparse.ArgumentParser(description="CubeSat 3D Orbital Visualizer")
    parser.add_argument("--broker-host", default="127.0.0.1")
    parser.add_argument("--broker-port", type=int, default=5555)
    parser.add_argument("--fps", type=int, default=30)
    args = parser.parse_args()
    
    visualizer = OrbitalVisualizer3D(
        broker_host=args.broker_host,
        broker_port=args.broker_port,
        update_fps=args.fps
    )
    
    try:
        visualizer.run()
    except KeyboardInterrupt:
        visualizer.stop()


if __name__ == "__main__":
    main()

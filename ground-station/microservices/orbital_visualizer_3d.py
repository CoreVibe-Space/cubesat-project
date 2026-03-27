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

import numpy as np

try:
    import pyvista as pv
    PYVISTA_AVAILABLE = True
except ImportError:
    PYVISTA_AVAILABLE = False


class OrbitalVisualizer3D:
    """
    3D visualization of orbital trajectory using PyVista.
    """
    
    EARTH_RADIUS = 6371.0
    ORBIT_ALTITUDE = 400.0
    SCALE = 1 / 6371.0
    
    def __init__(self, broker_host: str = "127.0.0.1", broker_port: int = 5555,
                 update_fps: int = 30):
        """Initialize 3D visualizer."""
        self.logger = logging.getLogger("orbital_visualizer_3d")
        self.broker_host = broker_host
        self.broker_port = broker_port
        self.update_fps = update_fps
        
        self._socket: Optional[socket.socket] = None
        self._running = False
        self._plotter = None
        
        self._satellite_pos = (0, 0, 0)
        self._orbit_points = []
        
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
            self._plotter = pv.Plotter(
                window_size=[1280, 720],
                off_screen=False
            )
            self._plotter.set_background("#050520")
            
            self._plotter.add_axes(interactive=True)
            
            earth = pv.Sphere(radius=1.0, theta_resolution=64, phi_resolution=64)
            self._plotter.add_mesh(
                earth,
                color="#1E90FF",
                opacity=1.0,
                show_edges=False,
                name="earth"
            )
            
            orbit_radius = (self.EARTH_RADIUS + self.ORBIT_ALTITUDE) * self.SCALE
            theta = np.linspace(0, 2 * np.pi, 100)
            x = orbit_radius * np.cos(theta)
            y = orbit_radius * np.sin(theta)
            z = np.zeros_like(theta)
            points = np.column_stack([x, y, z])
            
            orbit = pv.PolyData(points)
            self._plotter.add_mesh(
                orbit,
                color="#00FF00",
                line_width=2,
                opacity=0.6,
                name="orbit"
            )
            
            satellite = pv.Sphere(radius=0.03, center=(0, 0, 0))
            self._plotter.add_mesh(
                satellite,
                color="#FFD700",
                show_edges=False,
                name="satellite"
            )
            
            self._plotter.add_text(
                "CubeSat HIL - 3D Orbital Visualizer",
                position="upper_left",
                font_size=14,
                color="white"
            )
            
            receive_thread = threading.Thread(
                target=self._receive_messages,
                daemon=True
            )
            receive_thread.start()
            
            update_thread = threading.Thread(
                target=self._update_loop,
                daemon=True
            )
            update_thread.start()
            
            self._plotter.update_scalars = False
            
            self._plotter.show(title="CubeSat HIL - 3D Orbital Visualizer", auto_close=False, interactive=True)
            
        except Exception as e:
            self.logger.warning(f"Display error: {e}")
            self._run_headless()
    
    def _update_loop(self) -> None:
        """Update loop for satellite position."""
        while self._running and self._plotter is not None:
            try:
                if hasattr(self._plotter, 'renderer') and self._plotter.renderer:
                    actor = self._plotter.actors.get("satellite")
                    if actor is not None:
                        actor.SetPosition(self._satellite_pos)
                    
                    info = f"Lat: {self._latitude:.2f}  Lon: {self._longitude:.2f}  Alt: {self._altitude:.1f} km | {self._obc_state}"
                    self._plotter.add_text(info, position="lower_left", font_size=10, color="#AAAAAA", name="info")
                    
                    self._plotter.render()
            except Exception as e:
                self.logger.debug(f"Update error: {e}")
            
            time.sleep(1.0 / self.update_fps)
    
    def _run_headless(self) -> None:
        """Run in headless mode."""
        self.logger.info("Running in headless mode")
        
        receive_thread = threading.Thread(
            target=self._receive_messages,
            daemon=True
        )
        receive_thread.start()
        
        while self._running:
            time.sleep(1.0 / self.update_fps)
    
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

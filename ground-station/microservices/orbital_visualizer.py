"""
2D Orbital Visualizer for CubeSat HIL using Pyglet.
Provides real-time visualization of the satellite orbit around Earth.
"""

import math
import threading
import time
import socket
import logging
from typing import Optional, Tuple, Dict, Any
from dataclasses import dataclass

try:
    import pyglet
    from pyglet import shapes
    from pyglet.text import Label
    PYGLET_AVAILABLE = True
except ImportError:
    PYGLET_AVAILABLE = False


@dataclass
class VisualizerConfig:
    """Configuration for the visualizer."""
    broker_host: str = "127.0.0.1"
    broker_port: int = 5555
    update_fps: int = 30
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


class OrbitalVisualizer:
    """
    2D Orbital visualizer using Pyglet.
    Shows top-down view of Earth with satellite orbit and position.
    """
    
    EARTH_RADIUS_NORM = 0.25
    ORBIT_RADIUS_NORM = 0.35
    
    def __init__(self, config: Optional[VisualizerConfig] = None):
        if not PYGLET_AVAILABLE:
            raise RuntimeError("Pyglet is not installed. Run: pip install pyglet")
        
        self.config = config or VisualizerConfig()
        self.logger = logging.getLogger("orbital_visualizer")
        
        self._window: Optional[pyglet.window.Window] = None
        self._running = False
        self._socket: Optional[socket.socket] = None
        
        self._telemetry = TelemetryData()
        self._orbital_state = OrbitalStateData()
        self._orbit_angle = 0.0
        
        self._satellite_x = 0.0
        self._satellite_y = 0.0
        self._satellite_angle = 0.0
        
        self._connect_to_broker()
    
    def _connect_to_broker(self) -> None:
        """Connect to the message broker."""
        try:
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._socket.connect((self.config.broker_host, self.config.broker_port))
            self._socket.settimeout(0.1)
            
            self._send_message({
                "type": "REGISTER",
                "component_type": "orbital_visualizer"
            })
            self._subscribe("telemetry")
            self._subscribe("orbital_state")
            
            self.logger.info(f"Connected to broker at {self.config.broker_host}:{self.config.broker_port}")
        except Exception as e:
            self.logger.warning(f"Could not connect to broker: {e}")
    
    def _send_message(self, msg: Dict[str, Any]) -> None:
        """Send message to broker."""
        if self._socket:
            try:
                import json
                data = json.dumps(msg).encode() + b"\n"
                self._socket.sendall(data)
            except Exception as e:
                self.logger.debug(f"Send error: {e}")
    
    def _subscribe(self, topic: str) -> None:
        """Subscribe to a topic."""
        self._send_message({
            "type": "SUBSCRIBE",
            "topic": topic
        })
    
    def _receive_messages(self) -> None:
        """Receive messages from broker in a loop."""
        buffer = b""
        
        while self._running:
            try:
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
        """Process received message."""
        msg_type = msg.get("type")
        topic = msg.get("topic", "")
        
        if topic == "telemetry" or msg_type == "PUBLISH":
            payload = msg.get("payload", msg)
            self._telemetry = TelemetryData(
                obc_state=payload.get("obc_state", "UNKNOWN"),
                mode=payload.get("mode", "UNKNOWN"),
                temperature=payload.get("sensors", {}).get("temperature", 20.0),
                battery_voltage=payload.get("sensors", {}).get("voltage", 3.3),
                battery_soc=payload.get("battery_soc", 0.0),
                solar_current=payload.get("sensors", {}).get("current", 0.0),
                cpu_usage=payload.get("cpu_usage", 0.0),
                memory_usage=payload.get("memory_usage", 0.0),
            )
        
        elif topic == "orbital_state" or msg_type == "PUBLISH":
            data = msg.get("data", msg)
            self._orbital_state = OrbitalStateData(
                latitude=data.get("latitude", 0.0),
                longitude=data.get("longitude", 0.0),
                altitude=data.get("altitude", 400000.0),
                roll=data.get("roll", 0.0),
                pitch=data.get("pitch", 0.0),
                yaw=data.get("yaw", 0.0),
                simulation_time=data.get("simulation_time", 0.0),
            )
            
            lat_rad = math.radians(self._orbital_state.latitude)
            self._satellite_angle = math.radians(self._orbital_state.longitude)
            self._satellite_x = self.ORBIT_RADIUS_NORM * math.cos(self._satellite_angle)
            self._satellite_y = self.ORBIT_RADIUS_NORM * math.sin(self._satellite_angle)
    
    def _setup_window(self) -> None:
        """Setup the Pyglet window."""
        self._window = pyglet.window.Window(
            width=1200,
            height=800,
            caption="CubeSat HIL - Orbital Visualizer",
            resizable=True
        )
        
        self._window.set_location(100, 100)
        
        @self._window.event
        def on_draw():
            self._draw()
        
        @self._window.event
        def on_close():
            self._running = False
    
    def _draw(self) -> None:
        """Draw the visualization."""
        self._window.clear()
        
        width = self._window.width
        height = self._window.height
        center_x = width // 2
        center_y = height // 2
        scale = min(width, height)
        
        earth_radius = int(self.EARTH_RADIUS_NORM * scale * 0.8)
        orbit_radius = int(self.ORBIT_RADIUS_NORM * scale * 0.8)
        
        bg_color = (15, 15, 30, 255)
        pyglet.gl.glClearColor(*bg_color)
        
        shapes.Circle(
            center_x, center_y, earth_radius,
            color=(26, 77, 124), batch=None
        ).draw()
        
        shapes.Circle(
            center_x, center_y, earth_radius,
            color=(46, 127, 184), batch=None
        ).draw()
        
        for i in range(12):
            angle = math.radians(i * 30)
            lat_x = center_x + earth_radius * 0.9 * math.cos(angle)
            lat_y = center_y + earth_radius * 0.9 * math.sin(angle)
            line = shapes.Line(
                center_x, center_y,
                int(lat_x), int(lat_y),
                width=1, color=(100, 150, 200, 100)
            )
            line.draw()
        
        orbit_circle = shapes.Circle(
            center_x, center_y, orbit_radius,
            color=(50, 205, 50, 100),
            num_points=128
        )
        orbit_circle.opacity = 50
        orbit_circle.draw()
        
        sat_x = center_x + int(self._satellite_x * scale * 0.8)
        sat_y = center_y + int(self._satellite_y * scale * 0.8)
        
        shapes.Circle(
            sat_x, sat_y, 15,
            color=(255, 200, 50), batch=None
        ).draw()
        
        shapes.Rectangle(
            sat_x - 8, sat_y - 3, 16, 6,
            color=(200, 200, 200)
        ).draw()
        
        roll = self._orbital_state.roll
        pitch = self._orbital_state.pitch
        yaw = self._orbital_state.yaw
        
        arrow_len = 40
        arrow_x = sat_x + int(arrow_len * math.cos(yaw))
        arrow_y = sat_y + int(arrow_len * math.sin(yaw))
        
        shapes.Line(
            sat_x, sat_y, arrow_x, arrow_y,
            width=3, color=(255, 50, 50)
        ).draw()
        
        label_y = height - 30
        Label(
            "CUBESAT HIL - ORBITAL VISUALIZER",
            font_name="Arial",
            font_size=18,
            x=20, y=label_y,
            color=(255, 255, 255, 255)
        ).draw()
        
        panel_x = width - 320
        panel_y = height - 40
        
        Label(
            f"State: {self._telemetry.obc_state}",
            font_name="Arial",
            font_size=14,
            x=panel_x, y=panel_y,
            color=(100, 255, 100, 255)
        ).draw()
        
        Label(
            f"Lat: {self._orbital_state.latitude:.2f}°",
            font_name="Arial",
            font_size=12,
            x=panel_x, y=panel_y - 30,
            color=(200, 200, 200, 255)
        ).draw()
        
        Label(
            f"Lon: {self._orbital_state.longitude:.2f}°",
            font_name="Arial",
            font_size=12,
            x=panel_x, y=panel_y - 50,
            color=(200, 200, 200, 255)
        ).draw()
        
        Label(
            f"Alt: {self._orbital_state.altitude/1000:.1f} km",
            font_name="Arial",
            font_size=12,
            x=panel_x, y=panel_y - 70,
            color=(200, 200, 200, 255)
        ).draw()
        
        Label(
            f"Temp: {self._telemetry.temperature:.1f}°C",
            font_name="Arial",
            font_size=12,
            x=panel_x, y=panel_y - 100,
            color=(255, 200, 100, 255)
        ).draw()
        
        Label(
            f"Voltage: {self._telemetry.battery_voltage:.2f}V",
            font_name="Arial",
            font_size=12,
            x=panel_x, y=panel_y - 120,
            color=(100, 200, 255, 255)
        ).draw()
        
        bat_color = (100, 255, 100, 255) if self._telemetry.battery_soc > 0.2 else (255, 80, 80, 255)
        Label(
            f"Bat: {self._telemetry.battery_soc*100:.0f}%",
            font_name="Arial",
            font_size=12,
            x=panel_x, y=panel_y - 140,
            color=bat_color
        ).draw()
        
        Label(
            f"CPU: {self._telemetry.cpu_usage:.1f}%",
            font_name="Arial",
            font_size=12,
            x=panel_x, y=panel_y - 150,
            color=(200, 200, 200, 255)
        ).draw()
        
        Label(
            f"Time: {self._orbital_state.simulation_time:.1f}s",
            font_name="Arial",
            font_size=12,
            x=20, y=20,
            color=(150, 150, 150, 255)
        ).draw()
        
        shapes.Rectangle(
            10, height - 220, 300, 200,
            color=(30, 30, 50, 200)
        ).draw()
        
        Label(
            "OBC TELEMETRY",
            font_name="Arial",
            font_size=14,
            x=20, y=height - 25,
            color=(255, 255, 100, 255)
        ).draw()
    
    def run(self) -> None:
        """Start the visualizer."""
        import platform
        
        self.logger.info("Starting Orbital Visualizer...")
        self._running = True
        
        receive_thread = threading.Thread(
            target=self._receive_messages,
            daemon=True
        )
        receive_thread.start()
        
        if platform.system() == "Darwin":
            self._run_text_mode()
        else:
            self._setup_window()
            pyglet.app.run()
    
    def _run_text_mode(self) -> None:
        """Run in text mode for macOS."""
        self.logger.info("Running in text mode (macOS detected)")
        frame_time = 1.0 / self.config.update_fps
        
        while self._running:
            self._print_status()
            time.sleep(frame_time)
    
    def _print_status(self) -> None:
        """Print orbital status to console."""
        bat_pct = int(self._telemetry.battery_soc * 100)
        print(f"\r🌍 Lat: {self._orbital_state.latitude:8.2f}° | "
              f"Lon: {self._orbital_state.longitude:8.2f}° | "
              f"Alt: {self._orbital_state.altitude/1000:6.1f}km | "
              f"State: {self._telemetry.obc_state:10} | "
              f"Temp: {self._telemetry.temperature:5.1f}°C | "
              f"Bat: {bat_pct:3d}% | "
              f"CPU: {self._telemetry.cpu_usage:5.1f}% | "
              f"Time: {self._orbital_state.simulation_time:7.1f}s", end="", flush=True)
    
    def stop(self) -> None:
        """Stop the visualizer."""
        self._running = False
        
        if self._socket:
            try:
                self._socket.close()
            except Exception:
                pass
        
        if self._window:
            pyglet.app.exit()
        
        self.logger.info("Visualizer stopped")
    
    def disconnect(self) -> None:
        """Disconnect from broker."""
        self.stop()


def main():
    """Main entry point."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    
    import argparse
    parser = argparse.ArgumentParser(description="CubeSat Orbital Visualizer")
    parser.add_argument("--broker-host", default="127.0.0.1")
    parser.add_argument("--broker-port", type=int, default=5555)
    args = parser.parse_args()
    
    config = VisualizerConfig(
        broker_host=args.broker_host,
        broker_port=args.broker_port
    )
    
    visualizer = OrbitalVisualizer(config)
    
    try:
        visualizer.run()
    except KeyboardInterrupt:
        visualizer.stop()


if __name__ == "__main__":
    main()

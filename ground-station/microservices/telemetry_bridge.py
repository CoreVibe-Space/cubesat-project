"""Telemetry Bridge - connects OBC Simulator to Dashboard.

This bridge subscribes to the broker and forwards OBC telemetry
to the HTTP dashboard server in HC-12 JSON format.

OBC Format → HC-12 Format mapping:
- obc_state → m (flight mode)
- imu_gyro → a (attitude)
- temperature → t
- humidity → h (simulated)
- sun_sensor → sx, sy
- voltage/current → p (power V,I,P)
- GPS → g (simulated or 0,0,0)
- sensors → f (flags)
"""

import socket
import json
import threading
import logging
import time
import requests
from datetime import datetime
from typing import Optional, Dict, Any
from dataclasses import dataclass, asdict
import signal
import sys

from .config import (
    ComponentConfig,
    Topics,
    MessageType,
    MESSAGE_DELIMITER,
)

# HC-12 dashboard server URL (default: localhost:5000)
DEFAULT_DASHBOARD_URL = "http://localhost:5000"


class OBCState:
    """OBC state to flight mode mapping."""
    BOOT = 0
    SAFE = 1
    DETUMBLE = 2
    NOMINAL = 3
    CRITICAL = 4
    OFF = 5


@dataclass
class TelemetryBridge:
    """Bridge that forwards OBC telemetry to dashboard server."""
    
    broker_host: str = "127.0.0.1"
    broker_port: int = 5555
    dashboard_url: str = DEFAULT_DASHBOARD_URL
    update_interval: float = 1.0
    
    _socket: Optional[socket.socket] = None
    _running: bool = False
    _connected: bool = False
    _last_telemetry: float = 0
    _start_time: float = 0
    
    def __post_init__(self):
        self._start_time = time.time()
        self.logger = logging.getLogger("telemetry_bridge")
    
    def connect(self) -> bool:
        """Connect to the message broker."""
        attempts = 0
        max_attempts = 10
        
        while attempts < max_attempts:
            try:
                self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self._socket.settimeout(30.0)
                self._socket.connect((self.broker_host, self.broker_port))
                
                self._connected = True
                self._running = True
                
                self._register()
                self._subscribe_topics()
                
                self.logger.info(f"Connected to broker at {self.broker_host}:{self.broker_port}")
                return True
                
            except Exception as e:
                self.logger.warning(f"Connection attempt {attempts + 1} failed: {e}")
                attempts += 1
                time.sleep(2.0)
        
        self.logger.error("Failed to connect to broker")
        return False
    
    def disconnect(self) -> None:
        """Disconnect from broker."""
        self._running = False
        self._connected = False
        
        if self._socket:
            try:
                self._deregister()
                self._socket.close()
            except Exception:
                pass
            self._socket = None
        
        self.logger.info("Disconnected from broker")
    
    def _register(self) -> None:
        """Register with the broker."""
        message = {
            "type": MessageType.REGISTER.value,
            "component_type": "telemetry_bridge",
            "component_name": "telemetry_bridge",
            "version": "1.0.0",
            "timestamp": datetime.now().isoformat(),
        }
        self._send_message(message)
    
    def _deregister(self) -> None:
        """Deregister from broker."""
        message = {
            "type": MessageType.DEREGISTER.value,
            "component_name": "telemetry_bridge",
        }
        self._send_message(message)
    
    def _subscribe_topics(self) -> None:
        """Subscribe to telemetry topics."""
        topics = [Topics.TELEMETRY.value]
        
        for topic in topics:
            message = {
                "type": MessageType.SUBSCRIBE.value,
                "topic": topic,
            }
            self._send_message(message)
            time.sleep(0.1)
    
    def _send_message(self, message: dict) -> bool:
        """Send message to broker."""
        if not self._socket or not self._connected:
            return False
        
        try:
            raw = json.dumps(message, default=str).encode("utf-8") + MESSAGE_DELIMITER
            self._socket.sendall(raw)
            return True
        except Exception as e:
            self.logger.error(f"Failed to send message: {e}")
            self._connected = False
            return False
    
    def run(self) -> None:
        """Main execution loop."""
        if not self.connect():
            self.logger.error("Failed to start Telemetry Bridge")
            return
        
        self.logger.info("Telemetry Bridge running")
        
        try:
            self._receive_loop()
        except KeyboardInterrupt:
            pass
        finally:
            self.disconnect()
    
    def _receive_loop(self) -> None:
        """Receive and forward telemetry."""
        buffer = b""
        
        while self._running and self._connected:
            try:
                data = self._socket.recv(4096)
                
                if not data:
                    break
                
                buffer += data
                
                while MESSAGE_DELIMITER in buffer:
                    message, buffer = buffer.split(MESSAGE_DELIMITER, 1)
                    self._process_message(message)
                    
            except socket.timeout:
                continue
            except Exception as e:
                self.logger.debug(f"Receive error: {e}")
                break
        
        self._connected = False
    
    def _process_message(self, raw_message: bytes) -> None:
        """Process broker message and forward to dashboard."""
        try:
            message = json.loads(raw_message.decode("utf-8"))
            msg_type = message.get("type")
            topic = message.get("topic", "")
            
            if msg_type == MessageType.PUBLISH.value and topic == Topics.TELEMETRY.value:
                data = message.get("data", {})
                self._forward_to_dashboard(data)
        
        except json.JSONDecodeError:
            self.logger.error("Invalid JSON from broker")
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
    
    def _forward_to_dashboard(self, obc_data: Dict[str, Any]) -> None:
        """Convert OBC telemetry to HC-12 format and forward."""
        # Convert OBC format to HC-12 JSON format
        hc12_packet = self._convert_to_hc12(obc_data)
        
        # POST to dashboard server
        try:
            response = requests.post(
                f"{self.dashboard_url}/api/telemetry",
                json={"packet": hc12_packet},
                timeout=5.0,
            )
            
            if response.status_code == 200:
                self.logger.debug(f"Forwarded: ts={obc_data.get('uptime', 0):.0f}")
            else:
                self.logger.warning(f"Dashboard error: {response.status_code}")
                
        except requests.exceptions.ConnectionError:
            self.logger.debug("Dashboard server not available")
        except Exception as e:
            self.logger.warning(f"Forward error: {e}")
    
    def _convert_to_hc12(self, obc_data: Dict[str, Any]) -> str:
        """Convert OBC telemetry to HC-12 JSON string format.
        
        Mapping:
        - ts: uptime (seconds) * 1000 → ms
        - m: flight mode (0-5)
        - a: [roll, pitch, yaw] from IMU gyro
        - t: temperature
        - h: humidity (simulated)
        - l: light/lux (simulated from sun sensor)
        - g: GPS [lat, lon, alt]
        - v: GPS fix (0 = no fix in sim)
        - s: satellites (0 in sim)
        - p: [V_mV, I_mA, P_mW]
        - sx, sy: sun sensors
        - f: flags
        - c: CRC8 (computed)
        """
        from .protocol_hc12 import _crc8
        
        timestamp_ms = int((time.time() - self._start_time) * 1000) % (86400 * 1000)
        
        # Map OBC state to flight mode
        state_map = {
            "boot": OBCState.BOOT,
            "safe": OBCState.SAFE,
            "detumble": OBCState.DETUMBLE,
            "nominal": OBCState.NOMINAL,
            "critical": OBCState.CRITICAL,
            "off": OBCState.OFF,
        }
        obc_state = obc_data.get("obc_state", "boot")
        flight_mode = state_map.get(obc_state, OBCState.BOOT)
        
        # Get sensor data
        sensors = obc_data.get("sensors", {})
        
        # Attitude from IMU gyro (convert rad/s to degrees)
        imu_gyro = sensors.get("imu_gyro", [0, 0, 0])
        attitude = [
            imu_gyro[0] * 57.2958,  # rad → deg
            imu_gyro[1] * 57.2958,
            imu_gyro[2] * 57.2958,
        ]
        
        # Temperature
        temperature = sensors.get("temperature", 20.0)
        
        # Humidity (simulated)
        humidity = 50.0 + 10.0 * (temperature - 20.0)
        
        # Sun sensor
        sun_sensor = sensors.get("sun_sensor", [0.5, 0.5, 0.5])
        sun_x = sun_sensor[0] if len(sun_sensor) > 0 else 0.5
        sun_y = sun_sensor[1] if len(sun_sensor) > 1 else 0.5
        
        # Lux (from sun sensor intensity)
        lux = sun_x * 100000
        
        # Power (voltage in mV, current in mA)
        voltage = sensors.get("voltage", 3.3) * 1000  # V → mV
        current = sensors.get("current", 500)  # already mA
        power = int(voltage * current / 1000)  # mW
        
        # Flags (bit mask)
        flags = 0
        if sensors.get("imu_accel"): flags |= 0x01  # IMU valid
        if temperature > 0: flags |= 0x02  # temp valid
        flags |= 0x10  # RTC valid (simulated)
        
        # GPS (not available in OBC sim, use 0)
        gps_lat = 0.0
        gps_lon = 0.0
        gps_alt = 0.0
        gps_fix = 0
        satellites = 0
        
        # Build packet without CRC
        packet_data = {
            "ts": timestamp_ms,
            "m": flight_mode,
            "a": attitude,
            "t": round(temperature, 1),
            "h": round(humidity, 1),
            "l": round(lux, 0),
            "g": [gps_lat, gps_lon, gps_alt],
            "v": gps_fix,
            "s": satellites,
            "p": [int(voltage), int(current), power],
            "sx": round(sun_x, 2),
            "sy": round(sun_y, 2),
            "f": flags,
        }
        
        # Serialize to JSON string
        json_str = json.dumps(packet_data)
        
        # Compute CRC8 over the JSON data
        crc = _crc8(json_str.encode('ascii'))
        
        # Add CRC to packet
        packet_data["c"] = format(crc, 'X')
        
        return f"[JSON]{json.dumps(packet_data)}"


def main():
    """Run the telemetry bridge."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Telemetry Bridge")
    parser.add_argument("--broker", default="127.0.0.1", help="Broker host")
    parser.add_argument("--broker-port", type=int, default=5555, help="Broker port")
    parser.add_argument("--dashboard", default=DEFAULT_DASHBOARD_URL, help="Dashboard URL")
    args = parser.parse_args()
    
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    
    bridge = TelemetryBridge(
        broker_host=args.broker,
        broker_port=args.broker_port,
        dashboard_url=args.dashboard,
    )
    
    signal.signal(signal.SIGINT, lambda s, f: bridge.disconnect())
    signal.signal(signal.SIGTERM, lambda s, f: bridge.disconnect())
    
    bridge.run()


if __name__ == "__main__":
    main()
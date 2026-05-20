"""Telemetry Bridge - connects OBC Simulator to Dashboard.

This bridge subscribes to the broker and forwards OBC telemetry
to the HTTP dashboard server in HC-12 JSON format.

CANONICAL FIELD MAPPING (telemetry-flow-fix spec):
- flight_mode → mission_phase (canonical)
- attitude_rad → attitude_deg (canonical, convert: deg = rad × 180/π)
- timestamp from source preserved (canonical)
- Single transformation path for ALL sources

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
from dataclasses import dataclass
import signal
import sys
import os

# Add parent and HIL paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'hil', 'cubesat-hil'))

try:
    from protocol_hc12 import _crc8
except ImportError:
    _crc8 = None

from config import (
    ComponentConfig,
    Topics,
    MessageType,
    MESSAGE_DELIMITER,
)

# HC-12 dashboard server URL (default: localhost:5000)
DEFAULT_DASHBOARD_URL = "http://localhost:5000"

# ========================================
# CANONICAL FIELD CONSTANTS (telemetry-flow-fix)
# ========================================

# Field name mapping: source → canonical
CANONICAL_FIELD_MAP = {
    # Flight mode mapping (OBC → canonical)
    "flight_mode": "mission_phase",
    # Flight mode mapping (HIL → canonical)
    "mode": "mission_phase",
    # Flight mode (realtime_hil → canonical)
    "obc_state": "mission_phase",
    # Attitude fields (rad → deg)
    "attitude_rad": "attitude_deg",
    "att_pitch_rad": "attitude_pitch",
    "att_roll_rad": "attitude_roll",
    "att_yaw_rad": "attitude_yaw",
    # Temperature
    "obc_temp": "temperature",
    "temp": "temperature",
    # Humidity
    "humidity": "humidity",
    # Lux
    "lux": "lux",
    # GPS
    "gps_lat": "latitude",
    "gps_lon": "longitude",
    "gps_alt": "altitude",
    "gps_valid": "gps_fix",
    # Power
    "voltage": "bus_voltage",
    "current": "current",
    "power": "power",
    # Sun sensors
    "sun_sensor_x": "sun_x",
    "sun_sensor_y": "sun_y",
    "sun_x": "sun_x",
    "sun_y": "sun_y",
    # Battery SoC
    "battery_soc": "battery_soc",
}

# Unit conversion factors
RAD_TO_DEG = 180.0 / 3.141592653589793  # π ≈ 3.14159

# Default values for missing fields
DEFAULTS = {
    "mission_phase": "UNKNOWN",
    "attitude_deg": [0.0, 0.0, 0.0],
    "timestamp_ms": None,  # Will use current time if None
}


# ========================================
# CANONICAL TRANSFORMATION (telemetry-flow-fix)
# ========================================

def transform_to_canonical(data: Dict[str, Any]) -> Dict[str, Any]:
    """Transform telemetry to canonical format.
    
    All telemetry passes through this single function (unified data path).
    
    Canonical fields:
    - mission_phase: flight mode (canonical name)
    - attitude_deg: attitude in degrees (converted from rad if needed)
    - timestamp_ms: preserved from source
    
    Args:
        data: Raw telemetry from OBC, Simulator, or HIL
        
    Returns:
        Canonical telemetry dictionary
    """
    result = {}
    
    # 1. Field name mapping (flight_mode → mission_phase, mode → mission_phase)
    for source_field, canonical_field in CANONICAL_FIELD_MAP.items():
        if source_field in data:
            value = data[source_field]
            
            # Special handling for attitude (rad → deg)
            if "attitude" in canonical_field and "deg" not in canonical_field:
                # Convert attitude_rad arrays
                if isinstance(value, list):
                    value = [v * RAD_TO_DEG for v in value]
                else:
                    value = value * RAD_TO_DEG if value else 0.0
            
            result[canonical_field] = value
    
    # 2. Handle flight_mode specially (string → canonical)
    if "flight_mode" in data:
        result["mission_phase"] = data["flight_mode"]
    
    # 2b. Handle obc_state (realtime_hil format) → mission_phase
    if "obc_state" in data:
        result["mission_phase"] = data["obc_state"]
    
    # 3. Handle mode (HIL) specially - map to mission_phase
    if "mode" in data:
        result["mission_phase"] = data["mode"]
    
    # 3b. Handle attitude_deg - already in degrees, copy directly
    if "attitude_deg" in data:
        result["attitude_deg"] = data["attitude_deg"]
    
    # 4. Handle attitude_rad specially (convert full array)
    if "attitude_rad" in data:
        att_rad = data["attitude_rad"]
        if isinstance(att_rad, list) and len(att_rad) >= 3:
            result["attitude_deg"] = [
                att_rad[0] * RAD_TO_DEG,
                att_rad[1] * RAD_TO_DEG,
                att_rad[2] * RAD_TO_DEG,
            ]
        elif att_rad:
            result["attitude_deg"] = [att_rad * RAD_TO_DEG, 0, 0]
    
    # 5. Timestamp: preserve from source if available
    if "timestamp_ms" in data:
        result["timestamp_ms"] = data["timestamp_ms"]
    
    # 6. Preserve canonical mission_phase if already in data
    if "mission_phase" in data:
        result["mission_phase"] = data["mission_phase"]
    
    # 7. Apply defaults for missing critical fields (only if NOT already set)
    if "mission_phase" not in result:
        # Neither flight_mode, mode, nor canonical in data
        if "flight_mode" not in data and "mode" not in data:
            result["mission_phase"] = DEFAULTS.get("mission_phase", "UNKNOWN")
    
    # 8. Copy remaining fields directly
    for key, value in data.items():
        if key not in CANONICAL_FIELD_MAP and key not in result and key != "flight_mode" and key != "mode":
            result[key] = value
    
    return result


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
                # Enable TCP keepalive to detect dead connections
                self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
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
        topics = [
            Topics.TELEMETRY.value, 
            b"hil" if isinstance(Topics.TELEMETRY.value, bytes) else "hil",
            Topics.COMMAND_RESPONSES.value
        ]
        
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
        """Main execution loop with auto-reconnect."""
        self._running = True
        self.logger.info("Telemetry Bridge starting...")
        
        while self._running:
            try:
                if not self._connected:
                    if not self.connect():
                        self.logger.warning("Retrying connection in 5s...")
                        time.sleep(5)
                        continue
                
                self._receive_loop()
                
            except KeyboardInterrupt:
                self._running = False
            except Exception as e:
                self.logger.error(f"Main loop error: {e}")
                self._connected = False
                time.sleep(2)
        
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
        """Process broker message and forward to dashboard.
        
        IMPORTANT: All telemetry now uses single unified transformation path.
        Uses transform_to_canonical() for consistent field naming and units.
        """
        try:
            message = json.loads(raw_message.decode("utf-8"))
            msg_type = message.get("type")
            topic = message.get("topic", "")
            
            # Respond to heartbeats from broker to stay connected
            if msg_type == MessageType.HEARTBEAT.value:
                self._send_message({"type": MessageType.HEARTBEAT.value})
                return
            
            if msg_type == MessageType.PUBLISH.value and topic == Topics.TELEMETRY.value:
                data = message.get("data", {})
                
                # Check for real data (from realtime_hil) or direct data
                real_data = data.get("real")
                if real_data:
                    # realtime_hil format: use the "real" nested data
                    source_data = real_data
                else:
                    # Direct data format
                    source_data = data
                
                # Use unified canonical transformation
                canonical_data = transform_to_canonical(source_data)
                self._forward_to_dashboard(canonical_data)
                
            elif msg_type == MessageType.PUBLISH.value and topic in ["hil", b"hil"]:
                data = message.get("data", {})
                real_data = data.get("real")
                if real_data:
                    # Use unified canonical transformation for HIL too
                    canonical_data = transform_to_canonical(real_data)
                    self._forward_hil_to_dashboard(canonical_data)
            
            elif msg_type == MessageType.PUBLISH.value:
                # Handle command responses
                target_topic = Topics.COMMAND_RESPONSES.value
                current_topic = topic.decode('utf-8') if isinstance(topic, bytes) else topic
                
                if current_topic == target_topic:
                    response_text = message.get("data", "")
                    if response_text:
                        self.logger.info(f"Forwarding response to dashboard: {response_text[:50]}...")
                        self._forward_response_to_dashboard(response_text)
        
        except json.JSONDecodeError:
            self.logger.error("Invalid JSON from broker")
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
    
    def _forward_to_dashboard(self, obc_data: Dict[str, Any]) -> None:
        """Convert OBC telemetry to HC-12 format and forward."""
        # Convert OBC format to HC-12 JSON format
        hc12_packet = _convert_to_hc12_standalone(self, obc_data)
        
        # Build POST payload: HC12 packet + optional OBC battery for separate display
        post_payload = {"packet": hc12_packet}
        obc_bat = obc_data.get("obc_battery_soc", 0)
        if obc_bat > 0:
            post_payload["obc_battery_soc"] = round(obc_bat * 100)  # float 0-1 → int 0-100
        
        # POST to dashboard server
        try:
            response = requests.post(
                f"{self.dashboard_url}/api/telemetry",
                json=post_payload,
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
    
    def _forward_hil_to_dashboard(self, hil_data: Dict[str, Any]) -> None:
        """Convert HIL telemetry to HC-12 format and forward.
        
        Now supports canonical fields (priority) and legacy fields (fallback).
        """
        if _crc8 is None:
            self.logger.error("CRC8 function not available, cannot forward HIL")
            return
        
        # Read CANONICAL fields if available (from transform_to_canonical)
        # Otherwise fallback to legacy field names
        if "attitude_deg" in hil_data:
            attitude = hil_data["attitude_deg"]
        else:
            # Legacy: convert rad to deg
            att_rad = hil_data.get("attitude_rad", [0, 0, 0])
            attitude = [
                att_rad[0] * RAD_TO_DEG,
                att_rad[1] * RAD_TO_DEG,
                att_rad[2] * RAD_TO_DEG,
            ]
        
        # Timestamp: use canonical source timestamp
        timestamp = hil_data.get("timestamp_ms", hil_data.get("timestamp", 0))
        
        # Mission phase: canonical field (priority) or legacy mode
        mission_phase = hil_data.get("mission_phase", hil_data.get("mode", 0))
        
        packet_data = {
            "ts": timestamp,
            "m": mission_phase,
            "a": attitude,
            "t": round(hil_data.get("temperature", hil_data.get("temp", 25.0)), 1),
            "h": round(hil_data.get("humidity", 50.0), 1),
            "l": round(hil_data.get("lux", 0.0), 0),
            "g": [
                hil_data.get("latitude", hil_data.get("gps_lat", 0.0)),
                hil_data.get("longitude", hil_data.get("gps_lon", 0.0)),
                hil_data.get("altitude", 0.0)
            ],
            "v": 1 if hil_data.get("gps_fix", hil_data.get("gps_valid", 0)) else 0,
            "s": 0,
            "p": [
                hil_data.get("bus_voltage", hil_data.get("voltage", 3300)),
                hil_data.get("current", 500),
                hil_data.get("power", 1650)
            ],
            "sx": round(hil_data.get("sun_x", 0.5), 2),
            "sy": round(hil_data.get("sun_y", 0.5), 2),
            "f": hil_data.get("flags", 0),
            "sol": hil_data.get("solar_mA", 0),
            "bat": int(hil_data.get("battery_soc", 0) * 100),
        }
        
        json_str = json.dumps(packet_data, separators=(',', ':'))
        crc = _crc8(json_str.encode('ascii'))
        packet_data["c"] = format(crc, '02X')
        hc12_packet = f"[JSON]{json.dumps(packet_data, separators=(',', ':'))}"
        
        # Include OBC battery if available (for separate display alongside sim value)
        post_payload = {"packet": hc12_packet}
        obc_bat = hil_data.get("obc_battery_soc", 0)
        if obc_bat > 0:
            post_payload["obc_battery_soc"] = round(obc_bat * 100)  # float 0-1 → int 0-100
        
        try:
            response = requests.post(
                f"{self.dashboard_url}/api/telemetry",
                json=post_payload,
                timeout=5.0,
            )
            if response.status_code == 200:
                self.logger.debug(f"Forwarded HIL: ts={packet_data['ts']}")
            else:
                self.logger.warning(f"Dashboard error: {response.status_code}")
        except requests.exceptions.ConnectionError:
            self.logger.debug("Dashboard server not available")
        except Exception as e:
            self.logger.warning(f"Forward error: {e}")

    def _forward_response_to_dashboard(self, response_text: str) -> None:
        """Forward raw OBC response text to dashboard server."""
        try:
            response = requests.post(
                f"{self.dashboard_url}/api/response",
                json={"response": response_text},
                timeout=2.0,
            )
            if response.status_code != 200:
                self.logger.warning(f"Response forward error: {response.status_code}")
        except Exception as e:
            self.logger.debug(f"Failed to forward response: {e}")

# Standalone function for OBC → HC12 conversion
def _convert_to_hc12_standalone(self, obc_data: Dict[str, Any]) -> str:
        """Convert OBC telemetry to HC-12 JSON string format.
        
        Now supports CANONICAL fields (priority) and legacy fields (fallback).
        Per telemetry-flow-fix spec: single transformation path.
        """
        # Import CRC8 from HIL protocol module
        import sys
        import os
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'hil', 'cubesat-hil'))
        from protocol_hc12 import _crc8
        
        # Timestamp: canonical field (priority) or compute from source
        if "timestamp_ms" in obc_data:
            timestamp_ms = obc_data["timestamp_ms"]
        else:
            timestamp_ms = int((time.time() - self._start_time) * 1000) % (86400 * 1000)
        
        # Mission phase: canonical field (priority) or legacy obc_state
        if "mission_phase" in obc_data:
            # Already canonical - use directly
            mission_phase = obc_data["mission_phase"]
        else:
            # Legacy: Map OBC state to flight mode
            state_map = {
                "boot": OBCState.BOOT,
                "safe": OBCState.SAFE,
                "detumble": OBCState.DETUMBLE,
                "nominal": OBCState.NOMINAL,
                "critical": OBCState.CRITICAL,
                "off": OBCState.OFF,
            }
            obc_state = obc_data.get("obc_state", "boot")
            mission_phase = state_map.get(obc_state, OBCState.BOOT)
        
        # Attitude: canonical field (priority, already deg) or legacy rad
        if "attitude_deg" in obc_data:
            attitude = obc_data["attitude_deg"]
        else:
            # Legacy: convert rad/s to degrees
            sensors = obc_data.get("sensors", {})
            imu_gyro = sensors.get("imu_gyro", [0, 0, 0])
            attitude = [
                imu_gyro[0] * RAD_TO_DEG,
                imu_gyro[1] * RAD_TO_DEG,
                imu_gyro[2] * RAD_TO_DEG,
            ]
        
        # Get sensor data for legacy fields
        sensors = obc_data.get("sensors", {})
        
        # Temperature: canonical or legacy
        temperature = obc_data.get("temperature", sensors.get("temperature", 20.0))
        
        # Humidity: canonical or legacy (simulated)
        humidity = obc_data.get("humidity", 50.0 + 10.0 * (temperature - 20.0))
        
        # Sun sensor: canonical fields (priority) or legacy sensors
        sun_x = obc_data.get("sun_x", sensors.get("sun_sensor", [0.5, 0.5, 0.5])[0])
        sun_y = obc_data.get("sun_y", sensors.get("sun_sensor", [0.5, 0.5, 0.5])[1])
        
        # Lux (from sun sensor intensity)
        lux = sun_x * 100000
        
        # Power (voltage in mV, current in mA)
        # Try canonical fields first, then legacy sensors
        if "bus_voltage" in obc_data:
            voltage = int(obc_data["bus_voltage"])
        else:
            voltage = int(sensors.get("voltage", 3.3) * 1000)  # V → mV
        
        if "current" in obc_data:
            current = int(obc_data["current"])
        else:
            current = int(sensors.get("current", 500))  # already mA
        
        if "power" in obc_data:
            power = int(obc_data["power"])
        else:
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
            "m": mission_phase,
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
            "sol": obc_data.get("solar_mA", 0),
            "bat": int(obc_data.get("battery_soc", 0) * 100),
        }
        
        # Serialize to JSON string (no spaces, matches protocol parser)
        json_str = json.dumps(packet_data, separators=(',', ':'))
        
        # Compute CRC8 over the JSON data
        crc = _crc8(json_str.encode('ascii'))
        
        # Add CRC to packet
        packet_data["c"] = format(crc, '02X')
        
        return f"[JSON]{json.dumps(packet_data, separators=(',', ':'))}"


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
    
    def signal_handler(sig, frame):
        bridge.logger.info("Interrupt received, shutting down gracefully...")
        bridge._running = False

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    try:
        bridge.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
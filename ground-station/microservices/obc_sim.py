"""
On-Board Computer (OBC) Simulator for CubeSat HIL.
Simulates spacecraft flight software and hardware interfaces.
"""

import json
import socket
import threading
import logging
import time
import random
import math
from datetime import datetime
from enum import Enum
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, asdict
import signal
import sys
import os

# Fix imports for direct execution
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import (
    OBCConfig,
    Topics,
    MessageType,
    NetworkConstants,
    SimulationConstants,
    MESSAGE_DELIMITER,
)


class OBCState(Enum):
    """OBC operational states."""
    BOOT = "boot"
    SAFE = "safe"
    DETUMBLE = "detumble"
    NOMINAL = "nominal"
    CRITICAL = "critical"
    OFF = "off"


@dataclass
class SensorData:
    """Simulated sensor readings."""
    imu_accel: List[float]
    imu_gyro: List[float]
    magnetometer: List[float]
    sun_sensor: List[float]
    temperature: float
    voltage: float
    current: float


@dataclass
class TelemetryPacket:
    """Telemetry data packet structure."""
    obc_state: str
    uptime: float
    cpu_usage: float
    memory_usage: float
    sensors: Dict[str, Any]
    error_count: int
    command_count: int
    packet_id: int


class OBCSimulator:
    """
    Simulates On-Board Computer behavior for CubeSat HIL testing.
    Handles state machine transitions, sensor data generation, and
    command processing.
    """
    
    def __init__(self, config: Optional[OBCConfig] = None):
        self.config = config or OBCConfig()
        self.logger = logging.getLogger("obc_sim")
        
        self._socket: Optional[socket.socket] = None
        self._running = False
        self._connected = False
        
        self._state = OBCState.BOOT
        self._uptime = 0.0
        self._packet_counter = 0
        self._command_counter = 0
        self._error_counter = 0
        
        self._orbital_state: Dict[str, Any] = {}
        self._pending_commands: List[Dict[str, Any]] = []
        
        self._start_time = time.time()
        self._last_telemetry = 0.0
        self._last_sensor_update = 0.0
        self._current_sensors: Optional[SensorData] = None
        
        self._setup_signal_handlers()
    
    def _setup_signal_handlers(self) -> None:
        """Setup graceful shutdown handlers."""
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
    
    def _signal_handler(self, signum: int, frame: Any) -> None:
        """Handle shutdown signals."""
        self.logger.info("Interrupt received, shutting down gracefully...")
        self._running = False
    
    def connect(self) -> bool:
        """Connect to the message broker."""
        attempts = 0
        
        while attempts < self.config.max_reconnect_attempts:
            try:
                self._socket = socket.socket(
                    socket.AF_INET,
                    socket.SOCK_STREAM
                )
                
                self._socket.connect(
                    (self.config.broker_host, self.config.broker_port)
                )
                
                self._connected = True
                self._running = True
                
                self._register()
                self._subscribe_topics()
                
                self.logger.info(
                    f"Connected to broker at "
                    f"{self.config.broker_host}:{self.config.broker_port}"
                )
                
                receive_thread = threading.Thread(
                    target=self._receive_loop,
                    daemon=True
                )
                receive_thread.start()
                
                return True
                
            except Exception as e:
                self.logger.warning(
                    f"Connection attempt {attempts + 1} failed: {e}"
                )
                attempts += 1
                time.sleep(self.config.reconnect_delay)
        
        self.logger.error("Failed to connect to broker")
        return False
    
    def disconnect(self) -> None:
        """Disconnect from the message broker."""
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
        """Register with the message broker."""
        message = {
            "type": MessageType.REGISTER.value,
            "component_type": "obc_sim",
            "component_name": self.config.component_name,
            "version": "1.0.0",
            "timestamp": datetime.now().isoformat(),
        }
        self._send_message(message)
    
    def _deregister(self) -> None:
        """Deregister from the message broker."""
        message = {
            "type": MessageType.DEREGISTER.value,
            "component_name": self.config.component_name,
        }
        self._send_message(message)
    
    def _subscribe_topics(self) -> None:
        """Subscribe to required topics."""
        topics = [
            Topics.COMMANDS.value,
            Topics.ORBITAL_STATE.value,
            Topics.GROUND_STATION.value,
        ]
        
        for topic in topics:
            message = {
                "type": MessageType.SUBSCRIBE.value,
                "topic": topic,
            }
            self._send_message(message)
            time.sleep(0.1)
    
    def _send_message(self, message: dict) -> bool:
        """Send a message to the broker."""
        if not self._socket or not self._connected:
            return False
        
        try:
            raw_message = (
                json.dumps(message, default=str).encode("utf-8")
                + MESSAGE_DELIMITER
            )
            self._socket.sendall(raw_message)
            return True
        except Exception as e:
            self.logger.error(f"Failed to send message: {e}")
            self._connected = False
            return False
    
    def _receive_loop(self) -> None:
        """Receive and process messages from the broker."""
        buffer = b""
        
        while self._running and self._connected:
            try:
                data = self._socket.recv(self.config.recv_buffer_size)
                
                if not data:
                    break
                
                buffer += data
                
                while MESSAGE_DELIMITER in buffer:
                    message, buffer = buffer.split(
                        MESSAGE_DELIMITER, 1
                    )
                    self._process_message(message)
                    
            except socket.timeout:
                continue
            except Exception as e:
                self.logger.debug(f"Receive error: {e}")
                break
        
        self._connected = False
    
    def _process_message(self, raw_message: bytes) -> None:
        """Process a received message."""
        try:
            message = json.loads(raw_message.decode("utf-8"))
            msg_type = message.get("type")
            topic = message.get("topic", "")
            
            if msg_type == MessageType.PUBLISH.value:
                if topic == Topics.ORBITAL_STATE.value:
                    self._handle_orbital_state(message)
                elif topic == Topics.COMMANDS.value:
                    self._handle_command(message)
                elif topic == Topics.GROUND_STATION.value:
                    self._handle_ground_station(message)
                    
            elif msg_type == MessageType.HEARTBEAT.value:
                self._send_heartbeat()
                
            elif msg_type == MessageType.ACK.value:
                self.logger.debug(f"ACK: {message.get('message')}")
                
        except json.JSONDecodeError:
            self.logger.error("Invalid JSON received")
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
    
    def _handle_orbital_state(self, message: dict) -> None:
        """Handle orbital state updates."""
        data = message.get("data", {})
        self._orbital_state = data
        
        self.logger.debug(
            f"Orbital state update: lat={data.get('latitude', 0):.2f}, "
            f"lon={data.get('longitude', 0):.2f}, "
            f"alt={data.get('altitude', 0):.2f}"
        )
    
    def _handle_command(self, message: dict) -> None:
        """Handle incoming commands."""
        data = message.get("data", {})
        
        # Support both string format ("STATUS") and dict format ({"command": "STATUS", "params": {}})
        if isinstance(data, str):
            cmd = data
            params = {}
        else:
            cmd = data.get("command", "")
            params = data.get("params", {})
        
        self.logger.info(f"Received command: {cmd} with params: {params}")
        
        response = self._execute_command(cmd, params)
        
        self._command_counter += 1
        
        self._publish_response(response)
    
    def _handle_ground_station(self, message: dict) -> None:
        """Handle ground station messages."""
        self.logger.debug(f"Ground station message: {message.get('content', '')}")
    
    def _execute_command(self, command: str, params: dict) -> dict:
        """Execute a command and return the result."""
        result = {"command": command, "status": "success", "data": {}}
        
        try:
            if command == "set_state":
                new_state = params.get("state", "nominal")
                if new_state in [s.value for s in OBCState]:
                    self._state = OBCState(new_state)
                    result["data"]["new_state"] = self._state.value
                    self.logger.info(f"State transition: {self._state.value}")
                else:
                    result["status"] = "error"
                    result["error"] = f"Invalid state: {new_state}"
                    
            elif command == "get_status":
                result["data"] = {
                    "state": self._state.value,
                    "uptime": self._uptime,
                    "packet_count": self._packet_counter,
                    "error_count": self._error_counter,
                }
                
            elif command == "reset_errors":
                self._error_counter = 0
                result["data"]["error_count"] = 0
                
            else:
                result["status"] = "error"
                result["error"] = f"Unknown command: {command}"
                self._error_counter += 1
                
        except Exception as e:
            result["status"] = "error"
            result["error"] = str(e)
            self._error_counter += 1
        
        return result
    
    def _publish_response(self, response: dict) -> None:
        """Publish command response to telemetry topic."""
        message = {
            "type": MessageType.PUBLISH.value,
            "topic": Topics.TELEMETRY.value,
            "data": {
                "response": response,
                "timestamp": datetime.now().isoformat(),
            },
        }
        self._send_message(message)
    
    def _send_heartbeat(self) -> None:
        """Send heartbeat to broker."""
        message = {
            "type": MessageType.HEARTBEAT.value,
            "component": self.config.component_name,
            "state": self._state.value,
            "timestamp": datetime.now().isoformat(),
        }
        self._send_message(message)
    
    def run(self) -> None:
        """Main execution loop."""
        if not self.connect():
            self.logger.error("Failed to start OBC Simulator")
            return
        
        self.logger.info(
            f"OBC Simulator running in {self._state.value} state"
        )
        
        while self._running and self._connected:
            current_time = time.time()
            self._uptime = current_time - self._start_time
            
            self._update_state_machine()
            
            if current_time - self._last_telemetry >= self.config.telemetry_interval:
                self._publish_telemetry()
                self._last_telemetry = current_time
            
            if current_time - self._last_sensor_update >= self.config.sensor_interval:
                self._update_sensors()
                self._last_sensor_update = current_time
            
            time.sleep(0.1)
        
        self.disconnect()
    
    def _update_state_machine(self) -> None:
        """Update OBC state based on conditions."""
        if self._state == OBCState.BOOT:
            if self._uptime > 5.0:
                self._state = OBCState.SAFE
                self.logger.info("Boot complete, entering SAFE mode")
        
        elif self._state == OBCState.SAFE:
            if self._uptime > 10.0:
                self._state = OBCState.DETUMBLE
                self.logger.info("Entering DETUMBLE mode")
        
        elif self._state == OBCState.DETUMBLE:
            angular_rate = self._get_angular_rate()
            if angular_rate < 0.01:
                self._state = OBCState.NOMINAL
                self.logger.info("Detumble complete, entering NOMINAL mode")
        
        elif self._state == OBCState.CRITICAL:
            if self._error_counter == 0:
                self._state = OBCState.SAFE
    
    def _get_angular_rate(self) -> float:
        """Get current angular rate from sensors."""
        gyro = self._get_sensor_reading("imu_gyro")
        if gyro:
            return math.sqrt(sum(x**2 for x in gyro) / 3)
        return 0.1
    
    def _get_sensor_reading(self, sensor: str) -> Optional[List[float]]:
        """Get the latest sensor reading."""
        sensors = getattr(self, "_current_sensors", None)
        if sensors:
            return getattr(sensors, sensor, None)
        return None
    
    def _update_sensors(self) -> None:
        """Update simulated sensor readings."""
        orbit_phase = self._calculate_orbit_phase()
        
        self._current_sensors = SensorData(
            imu_accel=self._simulate_imu_accel(orbit_phase),
            imu_gyro=self._simulate_imu_gyro(),
            magnetometer=self._simulate_magnetometer(orbit_phase),
            sun_sensor=self._simulate_sun_sensor(orbit_phase),
            temperature=self._simulate_temperature(),
            voltage=self._simulate_voltage(),
            current=self._simulate_current(),
        )
    
    def _calculate_orbit_phase(self) -> float:
        """Calculate orbital phase based on position."""
        if self._orbital_state:
            lon = self._orbital_state.get("longitude", 0)
            return lon / 360.0 * 2 * math.pi
        return time.time() * 0.001
    
    def _simulate_imu_accel(self, phase: float) -> List[float]:
        """Simulate IMU accelerometer readings."""
        noise = 0.001
        return [
            0.01 * math.sin(phase) + random.gauss(0, noise),
            0.01 * math.cos(phase) + random.gauss(0, noise),
            -0.002 + random.gauss(0, noise),
        ]
    
    def _simulate_imu_gyro(self) -> List[float]:
        """Simulate IMU gyroscope readings."""
        state_factor = 0.5 if self._state == OBCState.DETUMBLE else 0.05
        return [
            random.gauss(0, state_factor * 0.01)
            for _ in range(3)
        ]
    
    def _simulate_magnetometer(self, phase: float) -> List[float]:
        """Simulate magnetometer readings."""
        b_field = self._orbital_state.get("b_field", {})
        base = [
            b_field.get("x", 20),
            b_field.get("y", -10),
            b_field.get("z", 35),
        ]
        noise = 0.5
        return [x + random.gauss(0, noise) for x in base]
    
    def _simulate_sun_sensor(self, phase: float) -> List[float]:
        """Simulate sun sensor readings."""
        sun_intensity = max(0, math.sin(phase))
        return [
            sun_intensity * random.uniform(0.9, 1.1),
            sun_intensity * random.uniform(0.9, 1.1),
            sun_intensity * random.uniform(0.9, 1.1),
        ]
    
    def _simulate_temperature(self) -> float:
        """Simulate temperature sensor."""
        base_temp = 20.0
        variation = 5.0 * math.sin(self._uptime / 100)
        return base_temp + variation + random.gauss(0, 0.5)
    
    def _simulate_voltage(self) -> float:
        """Simulate voltage sensor."""
        base_voltage = 3.3
        drain = min(self._uptime * 0.0001, 0.2)
        return base_voltage - drain + random.gauss(0, 0.01)
    
    def _simulate_current(self) -> float:
        """Simulate current sensor."""
        base_current = 0.5
        if self._state == OBCState.DETUMBLE:
            base_current = 1.2
        return base_current + random.gauss(0, 0.05)
    
    def _publish_telemetry(self) -> None:
        """Publish telemetry data to broker."""
        sensors = getattr(self, "_current_sensors", None)
        
        telemetry = TelemetryPacket(
            obc_state=self._state.value,
            uptime=self._uptime,
            cpu_usage=self._calculate_cpu_usage(),
            memory_usage=self._calculate_memory_usage(),
            sensors={
                "imu_accel": sensors.imu_accel if sensors else [0, 0, 0],
                "imu_gyro": sensors.imu_gyro if sensors else [0, 0, 0],
                "magnetometer": sensors.magnetometer if sensors else [0, 0, 0],
                "sun_sensor": sensors.sun_sensor if sensors else [0, 0, 0],
                "temperature": sensors.temperature if sensors else 20.0,
                "voltage": sensors.voltage if sensors else 3.3,
                "current": sensors.current if sensors else 0.5,
            },
            error_count=self._error_counter,
            command_count=self._command_counter,
            packet_id=self._packet_counter,
        )
        
        message = {
            "type": MessageType.PUBLISH.value,
            "topic": Topics.TELEMETRY.value,
            "data": asdict(telemetry),
        }
        
        if self._send_message(message):
            self._packet_counter += 1
    
    def _calculate_cpu_usage(self) -> float:
        """Calculate simulated CPU usage."""
        base = 10.0
        if self._state == OBCState.DETUMBLE:
            base = 30.0
        return min(100, base + random.uniform(0, 10))
    
    def _calculate_memory_usage(self) -> float:
        """Calculate simulated memory usage."""
        return 45.0 + random.uniform(-5, 5)
    
    def get_status(self) -> dict:
        """Get current OBC status."""
        return {
            "state": self._state.value,
            "uptime": self._uptime,
            "packet_count": self._packet_counter,
            "command_count": self._command_counter,
            "error_count": self._error_counter,
            "connected": self._connected,
        }


def main():
    """Main entry point for running the OBC simulator directly."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    
    obc = OBCSimulator()
    try:
        obc.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

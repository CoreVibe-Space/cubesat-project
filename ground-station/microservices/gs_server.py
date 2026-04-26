"""
Ground Station Server for CubeSat HIL.
Receives and processes telemetry, calculates link statistics.
"""

import json
import socket
import threading
import logging
import time
import statistics
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Deque
from dataclasses import dataclass, field, asdict
from collections import deque
import signal
import sys
import math

from .config import (
    GroundStationConfig,
    Topics,
    MessageType,
    SimulationConstants,
    MESSAGE_DELIMITER,
)


@dataclass
class LinkStatistics:
    """Link performance statistics."""
    packets_received: int = 0
    packets_lost: int = 0
    packets_total: int = 0
    bit_errors: int = 0
    snr_values: List[float] = field(default_factory=list)
    rssi_values: List[float] = field(default_factory=list)
    latency_values: List[float] = field(default_factory=list)
    doppler_values: List[float] = field(default_factory=list)
    
    @property
    def packet_loss_rate(self) -> float:
        """Calculate packet loss rate."""
        if self.packets_total == 0:
            return 0.0
        return self.packets_lost / self.packets_total
    
    @property
    def average_snr(self) -> float:
        """Calculate average SNR."""
        if not self.snr_values:
            return 0.0
        return statistics.mean(self.snr_values)
    
    @property
    def average_rssi(self) -> float:
        """Calculate average RSSI."""
        if not self.rssi_values:
            return -120.0
        return statistics.mean(self.rssi_values)
    
    @property
    def average_latency(self) -> float:
        """Calculate average latency."""
        if not self.latency_values:
            return 0.0
        return statistics.mean(self.latency_values)


@dataclass
class PassPrediction:
    """Satellite pass prediction data."""
    aos_time: datetime
    los_time: datetime
    max_elevation: float
    duration_seconds: float
    max_doppler: float
    azimuth_at_max: float


class GroundStationServer:
    """
    Ground Station server for CubeSat HIL simulation.
    Receives telemetry, calculates link statistics, and provides
    pass predictions.
    """
    
    def __init__(self, config: Optional[GroundStationConfig] = None):
        self.config = config or GroundStationConfig()
        self.logger = logging.getLogger("gs_server")
        
        self._socket: Optional[socket.socket] = None
        self._running = False
        self._connected = False
        
        self._link_stats = LinkStatistics()
        self._telemetry_buffer: Deque[Dict[str, Any]] = deque(maxlen=1000)
        self._orbital_history: Deque[Dict[str, Any]] = deque(maxlen=100)
        
        self._last_packet_time: Optional[datetime] = None
        self._current_orbital_state: Dict[str, Any] = {}
        self._start_time = time.time()
        
        self._stats_window_seconds = 60
        self._expected_packets: int = 0
        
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
                
                stats_thread = threading.Thread(
                    target=self._stats_loop,
                    daemon=True
                )
                stats_thread.start()
                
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
            "component_type": "gs_server",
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
            Topics.TELEMETRY.value,
            Topics.ORBITAL_STATE.value,
            Topics.SENSOR_DATA.value,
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
                self._handle_publish(topic, message)
                
            elif msg_type == MessageType.HEARTBEAT.value:
                self._send_heartbeat()
                
            elif msg_type == MessageType.ACK.value:
                self.logger.debug(f"ACK: {message.get('message')}")
                
        except json.JSONDecodeError:
            self.logger.error("Invalid JSON received")
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
    
    def _handle_publish(self, topic: str, message: dict) -> None:
        """Handle incoming published messages."""
        data = message.get("data", {})
        sender = message.get("sender", "unknown")
        
        if topic == Topics.TELEMETRY.value:
            self._process_telemetry(data, sender)
        elif topic == Topics.ORBITAL_STATE.value:
            self._process_orbital_state(data)
        elif topic == Topics.SENSOR_DATA.value:
            self._process_sensor_data(data)
    
    def _process_telemetry(self, data: dict, sender: str) -> None:
        """Process incoming telemetry data."""
        self._link_stats.packets_received += 1
        self._link_stats.packets_total += 1
        self._expected_packets += 1
        
        current_time = datetime.now()
        self._last_packet_time = current_time
        
        self._telemetry_buffer.append({
            "timestamp": current_time.isoformat(),
            "sender": sender,
            "data": data,
        })
        
        snr = self._calculate_snr(data)
        rssi = self._calculate_rssi(snr)
        doppler = self._calculate_doppler(data)
        
        self._link_stats.snr_values.append(snr)
        self._link_stats.rssi_values.append(rssi)
        self._link_stats.doppler_values.append(doppler)
        
        if len(self._link_stats.snr_values) > 100:
            self._link_stats.snr_values.pop(0)
            self._link_stats.rssi_values.pop(0)
            self._link_stats.doppler_values.pop(0)
        
        self.logger.debug(
            f"Telemetry received: SNR={snr:.1f} dB, "
            f"RSSI={rssi:.1f} dBm, "
            f"Doppler={doppler:.0f} Hz"
        )
    
    def _process_orbital_state(self, data: dict) -> None:
        """Process orbital state updates."""
        self._current_orbital_state = data
        
        self._orbital_history.append({
            "timestamp": datetime.now().isoformat(),
            "data": data,
        })
        
        if "altitude" in data:
            elevation = self._calculate_elevation(data)
            doppler = self._calculate_doppler_shift(data)
            
            self.logger.debug(
                f"Orbital state: lat={data.get('latitude', 0):.2f}, "
                f"lon={data.get('longitude', 0):.2f}, "
                f"alt={data.get('altitude', 0):.1f} km, "
                f"elev={elevation:.1f} deg"
            )
    
    def _process_sensor_data(self, data: dict) -> None:
        """Process sensor data updates."""
        self.logger.debug(f"Sensor data received: {list(data.keys())}")
    
    def _calculate_snr(self, telemetry: dict) -> float:
        """
        Calculate Signal-to-Noise Ratio based on link conditions.
        Uses simplified link budget model.
        """
        base_snr = 15.0
        
        orbital = self._current_orbital_state
        if orbital:
            elevation = self._calculate_elevation(orbital)
            if elevation < 10:
                base_snr -= (10 - elevation) * 0.5
            
            if orbital.get("eclipse", False):
                base_snr += 2
        
        noise = (random := __import__("random")).gauss(0, 1)
        return max(0, base_snr + noise)
    
    def _calculate_rssi(self, snr: float) -> float:
        """Calculate Received Signal Strength Indicator."""
        base_rssi = -100.0
        return base_rssi + snr * 2
    
    def _calculate_elevation(self, orbital: dict) -> float:
        """Calculate elevation angle to satellite."""
        gs_lat = 40.0
        gs_lon = -74.0
        
        sat_lat = orbital.get("latitude", 0)
        sat_lon = orbital.get("longitude", 0)
        altitude = orbital.get("altitude", 400)
        
        lat1 = math.radians(gs_lat)
        lat2 = math.radians(sat_lat)
        dlon = math.radians(sat_lon - gs_lon)
        
        slant_range = math.sqrt(
            altitude ** 2
            + SimulationConstants.EARTH_RADIUS_KM ** 2
            - 2 * altitude * SimulationConstants.EARTH_RADIUS_KM * (
                math.sin(lat1) * math.sin(lat2)
                + math.cos(lat1) * math.cos(lat2) * math.cos(dlon)
            )
        )
        
        elevation = math.degrees(
            math.asin(
                (SimulationConstants.EARTH_RADIUS_KM / slant_range) * (
                    math.cos(math.radians(elevation if (elevation := 0) > -90 else -89)) - 
                    SimulationConstants.EARTH_RADIUS_KM / slant_range
                )
            )
        )
        
        return max(0, elevation)
    
    def _calculate_doppler(self, data: dict) -> float:
        """Calculate Doppler shift."""
        if not self._orbital_history:
            return 0.0
        
        try:
            prev = self._orbital_history[-2]["data"]
            curr = self._current_orbital_state
            
            prev_lon = prev.get("longitude", 0)
            curr_lon = curr.get("longitude", 0)
            
            dlon = abs(curr_lon - prev_lon)
            if dlon > 180:
                dlon = 360 - dlon
            
            return dlon * 1000
        except IndexError:
            return 0.0
    
    def _calculate_doppler_shift(self, orbital: dict) -> float:
        """Calculate frequency Doppler shift in Hz."""
        velocity = orbital.get("velocity", [0, 0, 0])
        if len(velocity) >= 2:
            radial_velocity = (velocity[0] ** 2 + velocity[1] ** 2) ** 0.5
        else:
            radial_velocity = 0
        
        frequency = 437.505e6
        
        speed_of_light = 299792458
        doppler = (radial_velocity / speed_of_light) * frequency
        
        return doppler
    
    def _stats_loop(self) -> None:
        """Periodically update and report statistics."""
        while self._running and self._connected:
            time.sleep(self.config.stats_interval)
            self._check_packet_loss()
            self._report_statistics()
    
    def _check_packet_loss(self) -> None:
        """Check for lost packets."""
        time_since_last = (
            datetime.now() - self._last_packet_time
        ).total_seconds() if self._last_packet_time else 0
        
        expected_interval = 1.0
        if time_since_last > expected_interval * 3:
            lost = int(time_since_last / expected_interval) - 1
            self._link_stats.packets_lost += lost
            self._link_stats.packets_total += lost
            self.logger.warning(f"Packet loss detected: {lost} packets")
    
    def _report_statistics(self) -> None:
        """Report current link statistics."""
        stats = self.get_statistics()
        
        self.logger.info(
            f"Link Statistics - "
            f"SNR: {stats['average_snr']:.1f} dB, "
            f"RSSI: {stats['average_rssi']:.1f} dBm, "
            f"Packet Loss: {stats['packet_loss_rate']*100:.2f}%, "
            f"Received: {stats['packets_received']}, "
            f"Lost: {stats['packets_lost']}"
        )
    
    def _send_heartbeat(self) -> None:
        """Send heartbeat to broker."""
        message = {
            "type": MessageType.HEARTBEAT.value,
            "component": self.config.component_name,
            "timestamp": datetime.now().isoformat(),
        }
        self._send_message(message)
    
    def send_command(self, command: str, params: Optional[dict] = None) -> bool:
        """Send a command to the OBC via the broker."""
        message = {
            "type": MessageType.PUBLISH.value,
            "topic": Topics.COMMANDS.value,
            "data": {
                "command": command,
                "params": params or {},
                "timestamp": datetime.now().isoformat(),
            },
        }
        return self._send_message(message)
    
    def predict_next_pass(self) -> Optional[PassPrediction]:
        """
        Predict the next satellite pass over the ground station.
        Simplified prediction based on orbital period.
        """
        if not self._current_orbital_state:
            return None
        
        orbital = self._current_orbital_state
        orbital_period = orbital.get("orbital_period", 5550)
        
        next_aos = datetime.now() + timedelta(
            seconds=orbital_period / 2
        )
        next_los = next_aos + timedelta(seconds=orbital_period / 4)
        
        return PassPrediction(
            aos_time=next_aos,
            los_time=next_los,
            max_elevation=45.0,
            duration_seconds=orbital_period / 4,
            max_doppler=5000,
            azimuth_at_max=180,
        )
    
    def get_statistics(self) -> Dict[str, Any]:
        """Get current link statistics."""
        return {
            "packets_received": self._link_stats.packets_received,
            "packets_lost": self._link_stats.packets_lost,
            "packets_total": self._link_stats.packets_total,
            "packet_loss_rate": self._link_stats.packet_loss_rate,
            "average_snr": self._link_stats.average_snr,
            "average_rssi": self._link_stats.average_rssi,
            "average_latency": self._link_stats.average_latency,
            "buffer_size": len(self._telemetry_buffer),
        }
    
    def get_telemetry_buffer(self) -> List[Dict[str, Any]]:
        """Get recent telemetry data."""
        return list(self._telemetry_buffer)
    
    def get_orbital_state(self) -> Dict[str, Any]:
        """Get current orbital state."""
        return self._current_orbital_state
    
    def run(self) -> None:
        """Main execution loop."""
        if not self.connect():
            self.logger.error("Failed to start Ground Station Server")
            return
        
        self.logger.info(
            f"Ground Station Server running - "
            f"Listening for telemetry on topics: "
            f"telemetry, orbital_state, sensor_data"
        )
        
        try:
            while self._running and self._connected:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            self.disconnect()


def main():
    """Main entry point for running the ground station server directly."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    
    gs = GroundStationServer()
    try:
        gs.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

"""
Orbital Propagator Simulator for CubeSat HIL.
Calculates and publishes orbital state using SGP4 propagation.
"""

import json
import socket
import threading
import logging
import time
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, asdict
import signal
import sys
import math

from .config import (
    OrbitalConfig,
    Topics,
    MessageType,
    SimulationConstants,
    MESSAGE_DELIMITER,
)


@dataclass
class OrbitalState:
    """Orbital state vector and derived parameters."""
    latitude: float
    longitude: float
    altitude: float
    velocity: List[float]
    orbital_period: float
    mean_motion: float
    eccentricity: float
    inclination: float
    semi_major_axis: float
    b_field: Dict[str, float]
    local_time: float
    eclipse: bool


class OrbitalPropagator:
    """
    Simplified orbital propagator using two-line element (TLE) data.
    Provides orbital position, velocity, and environmental data.
    """
    
    def __init__(self, epoch: Optional[datetime] = None):
        self.logger = logging.getLogger("orbital_propagator")
        self.epoch = epoch or datetime.utcnow()
        self._t0 = time.time()
        
        self.semi_major_axis = (
            SimulationConstants.EARTH_RADIUS_KM
            + SimulationConstants.DEFAULT_ALTITUDE_KM
        )
        self.eccentricity = 0.0001
        self.inclination = 51.6  # degrees
        
        # RAAN (Right Ascension of Ascending Node) - for Argentina/South America pass
        # Buenos Aires: lat -34.6°, lon -58.4°
        # Adding 180° to invert orbit direction (ascending over Argentina)
        self.raan = 45.0  # degrees - slight adjustment for Buenos Aires

        # Calculate initial position to start over Argentina
        # Argentina lat: -34.6°, lon: -58.4°
        # Australia is opposite, so we need to add π (180°)
        inc_rad = math.radians(51.6)
        target_lat = math.radians(-34.6)
        true_anomaly_offset = math.asin(math.sin(target_lat) / math.sin(inc_rad))
        # Add π to get to the opposite side (Argentina vs Australia)
        self._initial_mean_anomaly = true_anomaly_offset + math.pi

        self.mean_motion = self._calculate_mean_motion()
        self.orbital_period = 2 * math.pi / self.mean_motion
    
    def _calculate_mean_motion(self) -> float:
        """Calculate orbital mean motion (rad/s)."""
        mu = SimulationConstants.EARTH_MU
        a = self.semi_major_axis
        return math.sqrt(mu / (a ** 3))
    
    def propagate(self, current_time: datetime) -> Dict[str, Any]:
        """
        Calculate orbital state at given time.
        Uses simplified Keplerian propagation with RAAN for Argentina passes.
        """
        elapsed = (current_time - self.epoch).total_seconds()
        mean_anomaly = (self._initial_mean_anomaly + self.mean_motion * elapsed) % (2 * math.pi)
        eccentric_anomaly = self._solve_kepler(mean_anomaly)

        true_anomaly = self._true_anomaly_from_eccentric(eccentric_anomaly)
        radius = self._radius_at_eccentric_anomaly(eccentric_anomaly)

        # Calculate position in orbital plane
        inc_rad = math.radians(self.inclination)
        raan_rad = math.radians(self.raan)

        # Position in perifocal frame (circular orbit, so r = a)
        x_orb = radius * math.cos(true_anomaly)
        y_orb = radius * math.sin(true_anomaly)

        # Transform to ECI (Earth-Centered Inertial)
        x_eci = x_orb * math.cos(raan_rad) - y_orb * math.cos(inc_rad) * math.sin(raan_rad)
        y_eci = x_orb * math.sin(raan_rad) + y_orb * math.cos(inc_rad) * math.cos(raan_rad)
        z_eci = y_orb * math.sin(inc_rad)

        # Calculate GMST (Greenwich Mean Sidereal Time) for Earth rotation
        jd = self._julian_date(current_time)
        gmst_deg = self._calculate_gmst(jd)
        gmst_rad = math.radians(gmst_deg)

        # Transform to ECEF (Earth-Centered Earth-Fixed) - Earth rotates
        x_ecef = x_eci * math.cos(gmst_rad) + y_eci * math.sin(gmst_rad)
        y_ecef = -x_eci * math.sin(gmst_rad) + y_eci * math.cos(gmst_rad)
        z_ecef = z_eci

        # Convert ECEF to geodetic
        lat, lon, alt = self._ecef_to_geodetic(x_ecef, y_ecef, z_ecef)
        
        altitude = radius - SimulationConstants.EARTH_RADIUS_KM
        
        velocity_magnitude = self._calculate_velocity(radius)
        velocity = self._velocity_vector(
            velocity_magnitude,
            true_anomaly,
            lat
        )
        
        b_field = self._calculate_b_field(lat, lon, altitude)
        local_time = self._calculate_local_time(lon)
        eclipse = self._check_eclipse(true_anomaly, lat)

        return {
            "latitude": lat,
            "longitude": lon,
            "altitude": altitude,
            "velocity": velocity,
            "orbital_period": self.orbital_period,
            "mean_motion": self.mean_motion,
            "eccentricity": self.eccentricity,
            "inclination": self.inclination,
            "raan": self.raan,
            "semi_major_axis": self.semi_major_axis,
            "b_field": b_field,
            "local_time": local_time,
            "eclipse": eclipse,
            "epoch": self.epoch.isoformat(),
            "simulation_time": elapsed,
        }
    
    def _solve_kepler(self, M: float, tol: float = 1e-10) -> float:
        """Solve Kepler's equation using Newton-Raphson."""
        E = M
        for _ in range(20):
            dE = (E - self.eccentricity * math.sin(E) - M) / (
                1 - self.eccentricity * math.cos(E)
            )
            E -= dE
            if abs(dE) < tol:
                break
        return E
    
    def _true_anomaly_from_eccentric(self, E: float) -> float:
        """Convert eccentric anomaly to true anomaly."""
        return 2 * math.atan2(
            math.sqrt(1 + self.eccentricity) * math.sin(E / 2),
            math.sqrt(1 - self.eccentricity) * math.cos(E / 2)
        )
    
    def _radius_at_eccentric_anomaly(self, E: float) -> float:
        """Calculate radius at given eccentric anomaly."""
        a = self.semi_major_axis
        e = self.eccentricity
        return a * (1 - e * math.cos(E))
    
    def _calculate_velocity(self, radius: float) -> float:
        """Calculate orbital velocity magnitude."""
        mu = SimulationConstants.EARTH_MU
        return math.sqrt(mu * (2 / radius - 1 / self.semi_major_axis))
    
    def _velocity_vector(
        self,
        magnitude: float,
        true_anomaly: float,
        latitude: float
    ) -> List[float]:
        """Calculate velocity vector components."""
        return [
            magnitude * math.cos(true_anomaly),
            magnitude * math.sin(true_anomaly),
            magnitude * math.sin(math.radians(latitude)) * 0.1,
        ]
    
    def _calculate_b_field(
        self,
        lat: float,
        lon: float,
        alt: float
    ) -> Dict[str, float]:
        """
        Calculate magnetic field components.
        Simplified dipole model of Earth's magnetic field.
        """
        lat_rad = math.radians(lat)
        lon_rad = math.radians(lon)
        
        r = SimulationConstants.EARTH_RADIUS_KM + alt
        
        B0 = 31100 * SimulationConstants.B_FIELD_UNITS
        
        B_r = -2 * B0 * (SimulationConstants.EARTH_RADIUS_KM / r) ** 3 * math.sin(lat_rad)
        B_theta = -B0 * (SimulationConstants.EARTH_RADIUS_KM / r) ** 3 * math.cos(lat_rad)
        B_phi = 0
        
        B_x = B_r * math.cos(lat_rad) * math.cos(lon_rad) - B_theta * math.sin(lat_rad) * math.cos(lon_rad)
        B_y = B_r * math.cos(lat_rad) * math.sin(lon_rad) - B_theta * math.sin(lat_rad) * math.sin(lon_rad)
        B_z = B_r * math.sin(lat_rad) + B_theta * math.cos(lat_rad)
        
        return {
            "x": round(B_x, 2),
            "y": round(B_y, 2),
            "z": round(B_z, 2),
            "magnitude": round(math.sqrt(B_x**2 + B_y**2 + B_z**2), 2),
        }
    
    def _calculate_local_time(self, lon: float) -> float:
        """Calculate satellite local solar time."""
        utc_hour = datetime.utcnow().hour + datetime.utcnow().minute / 60.0
        lst = (utc_hour + lon / 15.0) % 24
        return round(lst, 2)
    
    def _check_eclipse(self, true_anomaly: float, latitude: float) -> bool:
        """Check if satellite is in eclipse."""
        sun_angle = true_anomaly
        return abs(sun_angle - math.pi) < 0.3 or latitude > 70

    def _julian_date(self, dt: datetime) -> float:
        """Calculate Julian Date from datetime."""
        year = dt.year
        month = dt.month
        day = dt.day
        hour = dt.hour
        minute = dt.minute
        second = dt.second

        if month <= 2:
            year -= 1
            month += 12

        A = int(year / 100)
        B = 2 - A + int(A / 4)
        JD = int(365.25 * (year + 4716)) + int(30.6001 * (month + 1)) + day + B - 1524.5
        JD += (hour + minute / 60.0 + second / 3600.0) / 24.0

        return JD

    def _calculate_gmst(self, JD: float) -> float:
        """Calculate Greenwich Mean Sidereal Time in degrees."""
        T = (JD - 2451545.0) / 36525.0
        gmst = 280.46061837 + 360.98564736629 * (JD - 2451545.0)
        gmst += 0.000387933 * T * T - T * T * T / 38710000.0
        return gmst % 360.0

    def _ecef_to_geodetic(self, x: float, y: float, z: float) -> tuple:
        """Convert ECEF coordinates to geodetic (lat, lon, alt)."""
        a = 6378.137  # WGS84 semi-major axis
        f = 1 / 298.257223563
        e2 = 2 * f - f * f

        lon = math.degrees(math.atan2(y, x))
        p = math.sqrt(x * x + y * y)
        lat = math.atan2(z, p * (1 - e2))

        for _ in range(5):
            sin_lat = math.sin(lat)
            N = a / math.sqrt(1 - e2 * sin_lat * sin_lat)
            alt = p / math.cos(lat) - N
            lat = math.atan2(z, p * (1 - e2 * N / (N + alt)))

        lat = math.degrees(lat)
        return lat, lon, alt


class OrbitalSimulator:
    """
    Orbital propagator simulator for CubeSat HIL.
    Publishes orbital state updates to the message broker.
    """
    
    def __init__(self, config: Optional[OrbitalConfig] = None):
        self.config = config or OrbitalConfig()
        self.logger = logging.getLogger("orbital_sim")
        
        self._socket: Optional[socket.socket] = None
        self._running = False
        self._connected = False
        
        self._propagator = OrbitalPropagator()
        self._last_publish = 0.0
        self._publish_count = 0
        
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
            "component_type": "orbital_sim",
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
            
            if msg_type == MessageType.HEARTBEAT.value:
                self._send_heartbeat()
                
            elif msg_type == MessageType.COMMANDS.value:
                self._handle_command(message)
                
        except json.JSONDecodeError:
            self.logger.error("Invalid JSON received")
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
    
    def _handle_command(self, message: dict) -> None:
        """Handle commands from the broker."""
        data = message.get("data", {})
        cmd = data.get("command", "")
        
        self.logger.info(f"Received command: {cmd}")
        
        if cmd == "set_tle":
            self._update_orbital_parameters(data.get("params", {}))
        elif cmd == "set_epoch":
            self._update_epoch(data.get("params", {}))
    
    def _update_orbital_parameters(self, params: dict) -> None:
        """Update orbital parameters."""
        if "semi_major_axis" in params:
            self._propagator.semi_major_axis = params["semi_major_axis"]
        if "eccentricity" in params:
            self._propagator.eccentricity = params["eccentricity"]
        if "inclination" in params:
            self._propagator.inclination = params["inclination"]
        if "raan" in params:
            self._propagator.raan = params["raan"]
        
        self._propagator.mean_motion = self._propagator._calculate_mean_motion()
        self._propagator.orbital_period = 2 * math.pi / self._propagator.mean_motion
        
        self.logger.info(f"Orbital params: inc={self._propagator.inclination}°, raan={self._propagator.raan}°")
    
    def _update_epoch(self, params: dict) -> None:
        """Update orbital epoch."""
        epoch_str = params.get("epoch")
        if epoch_str:
            self._propagator.epoch = datetime.fromisoformat(epoch_str)
            self.logger.info(f"Epoch updated to {epoch_str}")
    
    def _send_heartbeat(self) -> None:
        """Send heartbeat to broker."""
        message = {
            "type": MessageType.HEARTBEAT.value,
            "component": self.config.component_name,
            "timestamp": datetime.now().isoformat(),
        }
        self._send_message(message)
    
    def run(self) -> None:
        """Main execution loop."""
        if not self.connect():
            self.logger.error("Failed to start Orbital Simulator")
            return
        
        self.logger.info("Orbital Simulator running")
        
        while self._running and self._connected:
            current_time = time.time()
            
            if current_time - self._last_publish >= self.config.update_interval:
                self._publish_orbital_state()
                self._last_publish = current_time
            
            time.sleep(0.1)
        
        self.disconnect()
    
    def _publish_orbital_state(self) -> None:
        """Publish orbital state to broker."""
        current_time = datetime.utcnow()
        state = self._propagator.propagate(current_time)
        
        message = {
            "type": MessageType.PUBLISH.value,
            "topic": Topics.ORBITAL_PROPAGATOR.value,
            "data": state,
            "timestamp": current_time.isoformat(),
        }
        
        if self._send_message(message):
            self._publish_count += 1
            
            self.logger.debug(
                f"Orbital state: lat={state['latitude']:.2f}, "
                f"lon={state['longitude']:.2f}, "
                f"alt={state['altitude']:.2f}, "
                f"B={state['b_field']['magnitude']:.2f} μT"
            )
    
    def get_status(self) -> dict:
        """Get current orbital simulator status."""
        return {
            "connected": self._connected,
            "publish_count": self._publish_count,
            "epoch": self._propagator.epoch.isoformat(),
            "semi_major_axis": self._propagator.semi_major_axis,
            "orbital_period": self._propagator.orbital_period,
        }


def main():
    """Main entry point for running the orbital simulator directly."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    
    orbital = OrbitalSimulator()
    try:
        orbital.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

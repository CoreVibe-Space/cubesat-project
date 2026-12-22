"""
Orbital Propagator Simulator for CubeSat HIL.
Calculates and publishes orbital state using Keplerian propagation.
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
from .orbital_propagator import KeplerianPropagator as OrbitalPropagator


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
                self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

                self._socket.connect((self.config.broker_host, self.config.broker_port))

                self._connected = True
                self._running = True

                self._register()

                self.logger.info(
                    f"Connected to broker at "
                    f"{self.config.broker_host}:{self.config.broker_port}"
                )

                receive_thread = threading.Thread(target=self._receive_loop, daemon=True)
                receive_thread.start()

                return True

            except Exception as e:
                self.logger.warning(f"Connection attempt {attempts + 1} failed: {e}")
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
            raw_message = json.dumps(message, default=str).encode("utf-8") + MESSAGE_DELIMITER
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
                if self._socket is None:
                    break
                data = self._socket.recv(self.config.recv_buffer_size)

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

        self.logger.info(
            f"Orbital params: inc={self._propagator.inclination}°, raan={self._propagator.raan}°"
        )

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
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )

    orbital = OrbitalSimulator()
    try:
        orbital.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

"""
Configuration module for microservices architecture.
Defines ports, addresses, timeouts, and message formats.
"""

import socket
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List


class Topics(Enum):
    """Available message topics for inter-component communication."""

    TELEMETRY = "telemetry"
    COMMANDS = "commands"
    ORBITAL_STATE = "orbital_state"
    ORBITAL_PROPAGATOR = "orbital_propagator"
    SENSOR_DATA = "sensor_data"
    GROUND_STATION = "ground_station"
    COMMAND_RESPONSES = "command_responses"


@dataclass
class BrokerConfig:
    """Configuration for the message broker (comms_broker.py)."""

    host: str = "0.0.0.0"
    port: int = 5555
    max_connections: int = 50
    recv_buffer_size: int = 4096
    send_buffer_size: int = 4096
    heartbeat_interval: float = 5.0
    topic_ttl: float = 300.0
    socket_timeout: float = 30.0


@dataclass
class ComponentConfig:
    """Base configuration for microservices components."""

    broker_host: str = "127.0.0.1"
    broker_port: int = 5555
    component_name: str = "unknown"
    reconnect_delay: float = 2.0
    max_reconnect_attempts: int = 10
    socket_timeout: float = 30.0
    recv_buffer_size: int = 4096


@dataclass
class OBCConfig(ComponentConfig):
    """Configuration specific to OBC simulator."""

    component_name: str = "obc_sim"
    telemetry_interval: float = 1.0
    sensor_interval: float = 0.1


@dataclass
class OrbitalConfig(ComponentConfig):
    """Configuration specific to orbital propagator."""

    component_name: str = "orbital_sim"
    orbital_port: int = 5556
    update_interval: float = 1.0
    initial_tle: str = "ISS (ZARYA)"
    initial_epoch: str = "2026-03-26T00:00:00Z"


@dataclass
class GroundStationConfig(ComponentConfig):
    """Configuration specific to ground station server."""

    component_name: str = "gs_server"
    gs_port: int = 5557
    stats_interval: float = 5.0
    snr_threshold: float = 3.0
    packet_loss_threshold: float = 0.05


@dataclass
class VisualizerConfig(ComponentConfig):
    """Configuration for the 3D visualizer."""

    component_name: str = "visualizer_3d"
    update_fps: int = 20
    earth_radius: float = 6371000.0
    orbit_altitude: float = 400000.0


@dataclass
class OrbitalVisualizerConfig(ComponentConfig):
    """Configuration for the 2D orbital visualizer."""

    component_name: str = "orbital_visualizer"
    update_fps: int = 30
    earth_radius: float = 6371000.0
    orbit_altitude: float = 400000.0
    window_width: int = 1200
    window_height: int = 800


@dataclass
class OrbitalVisualizer3DConfig(ComponentConfig):
    """Configuration for the 3D orbital visualizer."""

    component_name: str = "orbital_visualizer_3d"
    update_fps: int = 30
    earth_radius: float = 6371000.0
    orbit_altitude: float = 400000.0
    viewer_port: int = 8050


class MessageFormat(Enum):
    """Message format types."""

    JSON = "json"
    BINARY = "binary"
    PROTOBUF = "protobuf"


class MessageType(Enum):
    """Message type identifiers."""

    REGISTER = "REGISTER"
    DEREGISTER = "DEREGISTER"
    SUBSCRIBE = "SUBSCRIBE"
    UNSUBSCRIBE = "UNSUBSCRIBE"
    PUBLISH = "PUBLISH"
    HEARTBEAT = "HEARTBEAT"
    ACK = "ACK"
    NACK = "NACK"
    ERROR = "ERROR"
    COMMANDS = "COMMANDS"


@dataclass
class NetworkConstants:
    """Network-related constants."""

    DEFAULT_TCP_BACKLOG: int = 5
    KEEPALIVE_PROBE_COUNT: int = 3
    KEEPALIVE_PROBE_INTERVAL: int = 5
    TCP_NODELAY: bool = True
    SO_REUSEADDR: bool = True
    SO_KEEPALIVE: bool = True


@dataclass
class SimulationConstants:
    """Constants for simulation parameters."""

    EARTH_RADIUS_KM: float = 6371.0
    EARTH_MU: float = 398600.4418
    DEFAULT_ALTITUDE_KM: float = 400.0
    ORBITAL_PERIOD_S: float = 5550.0
    B_FIELD_UNITS: float = 1e-6


@dataclass
class LoggingConfig:
    """Logging configuration for microservices."""

    log_format: str = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    date_format: str = "%Y-%m-%d %H:%M:%S"
    default_level: str = "INFO"
    broker_level: str = "DEBUG"
    component_level: str = "INFO"


LOG_COLORS = {
    "DEBUG": "\033[36m",
    "INFO": "\033[32m",
    "WARNING": "\033[33m",
    "ERROR": "\033[31m",
    "CRITICAL": "\033[35m",
    "RESET": "\033[0m",
}

PROTOCOL_VERSION = "1.0.0"
MESSAGE_DELIMITER = b"\n"
MAX_MESSAGE_SIZE = 65536

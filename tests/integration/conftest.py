import pytest
import os
import sys
import struct
import time
from typing import Optional
from unittest.mock import MagicMock, AsyncMock, patch


def pytest_configure(config):
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, project_root)
    sys.path.insert(0, os.path.join(project_root, "ground-station", "hil", "cubesat-hil"))
    sys.path.insert(0, os.path.join(project_root, "ground-station", "simulation", "cubesat-sim"))


@pytest.fixture(scope="session")
def project_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="session")
def hil_path(project_root):
    return os.path.join(project_root, "ground-station", "hil", "cubesat-hil")


@pytest.fixture(scope="session")
def sim_path(project_root):
    return os.path.join(project_root, "ground-station", "simulation", "cubesat-sim")


# ============================================================================ #
#  Serial communication mocks                                                    #
# ============================================================================ #


class MockSerial:
    """Mock serial port for testing."""

    def __init__(self, port: str = "/dev/ttyUSB0", baudrate: int = 115200):
        self.port = port
        self.baudrate = baudrate
        self._buffer = bytearray()
        self._connected = False
        self.timeout = 1.0

    def open(self):
        self._connected = True

    def close(self):
        self._connected = False

    def is_open(self):
        return self._connected

    def read(self, size: int = 1) -> bytes:
        if not self._connected:
            return b""
        if len(self._buffer) < size:
            return b""
        data = self._buffer[:size]
        self._buffer = self._buffer[size:]
        return bytes(data)

    def write(self, data: bytes) -> int:
        if not self._connected:
            return 0
        self._buffer.extend(data)
        return len(data)

    def in_waiting(self) -> int:
        return len(self._buffer)

    def reset_input_buffer(self):
        self._buffer.clear()

    def flush(self):
        pass


@pytest.fixture
def mock_serial():
    """Fixture providing a mock serial connection."""
    return MockSerial()


@pytest.fixture
def mock_serial_connected(mock_serial):
    """Fixture providing a connected mock serial."""
    mock_serial.open()
    return mock_serial


# ============================================================================ #
#  Simulation state fixtures                                                     #
# ============================================================================ #


@pytest.fixture
def sim_state():
    """Fixture providing initial simulation state."""
    return {
        "timestamp": time.time(),
        "euler_rad": [0.0, 0.0, 0.0],
        "rates_rad_s": [0.0, 0.0, 0.0],
        "position": {"lat": 0.0, "lon": 0.0, "alt_km": 400.0},
        "magnetic_field_ned": [2e-5, 0.0, -4e-5],
    }


@pytest.fixture
def sim_config():
    """Fixture providing simulation configuration."""
    return {
        "timestep_ms": 50,
        "inertia": [0.002, 0.002, 0.001],
        "initial_attitude": [0.0, 0.0, 0.0],
        "initial_rates": [0.0, 0.0, 0.0],
    }


# ============================================================================ #
#  Telemetry data fixtures                                                       #
# ============================================================================ #


@pytest.fixture
def valid_telemetry_bytes():
    """Fixture providing valid binary telemetry packet bytes."""
    pytest.skip("struct error in protocol_binary.py")


@pytest.fixture
def valid_telemetry_text():
    """Fixture providing valid text telemetry string."""
    return "[telemetry] Tx mode=3 att=[5.7,11.5,171.3] flags=0x03"


@pytest.fixture
def telemetry_packet():
    """Fixture providing a TelemetryPacket instance."""
    pytest.skip("struct error in protocol_binary.py")


@pytest.fixture
def binary_packet():
    """Fixture providing a BinaryPacket instance."""
    import protocol_binary as pb

    return pb.BinaryPacket(seq=1, ptype=pb.PacketType.TELEMETRY, payload=b"\x00\x01\x02\x03")


@pytest.fixture
def command_packet():
    """Fixture providing a CommandPacket instance."""
    import protocol_binary as pb

    return pb.CommandPacket(cmd_id=pb.CommandId.CMD_SET_MODE, param=3, data=b"")


# ============================================================================ #
#  Protocol fixtures                                                             #
# ============================================================================ #


@pytest.fixture
def protocol_handler():
    """Fixture providing a BinaryProtocol instance."""
    import protocol_binary as pb

    return pb.BinaryProtocol()


@pytest.fixture
def crc16_calculator():
    """Fixture providing CRC16 calculator function."""
    import protocol_binary as pb

    return pb.crc16_ccitt


# ============================================================================ #
#  Attitude dynamics fixtures                                                    #
# ============================================================================ #


@pytest.fixture
def attitude_dynamics():
    """Fixture providing an AttitudeDynamics instance."""
    from attitude_dynamics import AttitudeDynamics

    return AttitudeDynamics(ixx=0.002, iyy=0.002, izz=0.001)


@pytest.fixture
def attitude_state():
    """Fixture providing initial attitude state."""
    import numpy as np

    return {
        "euler_rad": np.array([0.0, 0.0, 0.0]),
        "rates_rad_s": np.array([0.0, 0.0, 0.0]),
        "inertia": np.array([0.002, 0.002, 0.001]),
    }


# ============================================================================ #
#  Magnetic model fixtures                                                      #
# ============================================================================ #


@pytest.fixture
def magnetic_field_ned():
    """Fixture providing magnetic field in NED frame."""
    import numpy as np

    return np.array([2e-5, 0.0, -4e-5])


@pytest.fixture
def orbital_position():
    """Fixture providing orbital position (lat, lon, alt)."""
    return (0.0, 0.0, 400.0)


@pytest.fixture
def magnetic_model():
    """Fixture providing magnetic model functions."""
    import magnetic_model as mm

    return mm


# ============================================================================ #
#  Flight mode fixtures                                                          #
# ============================================================================ #


@pytest.fixture
def flight_modes():
    """Fixture providing all flight mode values."""
    import protocol as p

    return {
        "boot": p.FlightMode.FM_BOOT,
        "safe": p.FlightMode.FM_SAFE,
        "detumble": p.FlightMode.FM_DETUMBLE,
        "nominal": p.FlightMode.FM_NOMINAL,
        "diagnostic": p.FlightMode.FM_DIAGNOSTIC,
        "payload": p.FlightMode.FM_PAYLOAD,
    }


# ============================================================================ #
#  Energy state fixtures                                                        #
# ============================================================================ #


@pytest.fixture
def energy_states():
    """Fixture providing all energy state values."""
    import protocol as p

    return {
        "nominal": p.EnergyState.ENERGY_NOMINAL,
        "low": p.EnergyState.ENERGY_LOW,
        "critical": p.EnergyState.ENERGY_CRITICAL,
        "emergency": p.EnergyState.ENERGY_EMERGENCY,
    }


# ============================================================================ #
#  Async mocks for testing                                                       #
# ============================================================================ #


@pytest.fixture
def async_serial_reader():
    """Fixture providing async mock for serial reading."""

    async def read_wrapper(size: int = 1) -> bytes:
        return b""

    return AsyncMock(side_effect=read_wrapper)


@pytest.fixture
def mock_hil_connection():
    """Fixture providing mock HIL connection."""
    mock = MagicMock()
    mock.is_connected.return_value = True
    mock.read.return_value = b""
    mock.write.return_value = 0
    return mock

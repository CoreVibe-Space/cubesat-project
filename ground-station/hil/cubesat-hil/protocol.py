import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import ClassVar


class CmdId(IntEnum):
    CMD_ECHO = 1
    CMD_REBOOT = 2
    CMD_SET_MODE = 3
    CMD_PAYLOAD_CAPTURE = 4


class FlightMode(IntEnum):
    FM_BOOT = 0
    FM_SAFE = 1
    FM_DETUMBLE = 2
    FM_NOMINAL = 3
    FM_DIAGNOSTIC = 4
    FM_PAYLOAD = 5


class EnergyState(IntEnum):
    ENERGY_NOMINAL = 0
    ENERGY_LOW = 1
    ENERGY_CRITICAL = 2
    ENERGY_EMERGENCY = 3


FLIGHT_MODE_NAMES = {
    FlightMode.FM_BOOT: "BOOT",
    FlightMode.FM_SAFE: "SAFE",
    FlightMode.FM_DETUMBLE: "DETUMBLE",
    FlightMode.FM_NOMINAL: "NOMINAL",
    FlightMode.FM_DIAGNOSTIC: "DIAGNOSTIC",
    FlightMode.FM_PAYLOAD: "PAYLOAD",
}

TELEMETRY_PACKET_FORMAT = "<Ifiii ffff B"
TELEMETRY_PACKET_SIZE = 33


@dataclass
class TelemetryData:
    timestamp_ms: int
    attitude: tuple[float, float, float]
    rates: tuple[float, float, float]
    temp: float
    flags: int
    imu_valid: bool
    temp_valid: bool
    energy_state: EnergyState
    mode: FlightMode

    euler_deg: tuple[float, float, float]
    mode_name: str

    @property
    def roll_deg(self) -> float:
        return self.euler_deg[0]

    @property
    def pitch_deg(self) -> float:
        return self.euler_deg[1]

    @property
    def yaw_deg(self) -> float:
        return self.euler_deg[2]

    @property
    def roll_rad(self) -> float:
        return self.attitude[0]

    @property
    def pitch_rad(self) -> float:
        return self.attitude[1]

    @property
    def yaw_rad(self) -> float:
        return self.attitude[2]

    @property
    def p_rad_s(self) -> float:
        return self.rates[0]

    @property
    def q_rad_s(self) -> float:
        return self.rates[1]

    @property
    def r_rad_s(self) -> float:
        return self.rates[2]


class TelemetryPacket:
    __slots__ = (
        "timestamp_ms",
        "attitude",
        "rates",
        "temp",
        "flags",
        "imu_valid",
        "temp_valid",
        "energy_state",
    )

    _FORMAT: ClassVar[str] = "<IfffffB"
    _SIZE: ClassVar[int] = TELEMETRY_PACKET_SIZE

    def __init__(
        self,
        timestamp_ms: int,
        attitude: tuple[float, float, float],
        rates: tuple[float, float, float],
        temp: float,
        flags: int,
    ):
        self.timestamp_ms = timestamp_ms
        self.attitude = attitude
        self.rates = rates
        self.temp = temp
        self.flags = flags
        self.imu_valid = bool(flags & 0x01)
        self.temp_valid = bool(flags & 0x02)
        self.energy_state = EnergyState((flags >> 2) & 0x03)

    @classmethod
    def from_bytes(cls, data: bytes) -> "TelemetryPacket":
        if len(data) != cls._SIZE:
            raise ValueError(
                f"Expected {cls._SIZE} bytes, got {len(data)}"
            )

        unpacked = struct.unpack(cls._FORMAT, data)
        timestamp_ms = unpacked[0]
        attitude = (unpacked[1], unpacked[2], unpacked[3])
        rates = (unpacked[4], unpacked[5], unpacked[6])
        temp = unpacked[7]
        flags = unpacked[8]

        return cls(timestamp_ms, attitude, rates, temp, flags)

    @classmethod
    def from_text(cls, text: str) -> "TelemetryPacket":
        """
        Parse telemetry from text format sent by cubesat-obc.
        Format: [telemetry] Tx mode=0 att=[0.0,0.0,0.0] flags=0x02
        Values are in degrees according to cubesat-obc format.
        """
        import re
        import time
        
        # Extract mode (0=BOOT, 1=SAFE, 2=DETUMBLE, 3=NOMINAL, etc.)
        mode_match = re.search(r'mode=(\d+)', text)
        mode = int(mode_match.group(1)) if mode_match else 0
        
        # Extract attitude [roll, pitch, yaw] in DEGREES
        att_match = re.search(r'att=\[([^]]+)\]', text)
        if att_match:
            att_values = [float(x.strip()) for x in att_match.group(1).split(',')]
        else:
            att_values = [0.0, 0.0, 0.0]
        
        # Convert degrees to radians for internal representation
        import math
        attitude = (
            math.radians(att_values[0]) if len(att_values) > 0 else 0.0,
            math.radians(att_values[1]) if len(att_values) > 1 else 0.0,
            math.radians(att_values[2]) if len(att_values) > 2 else 0.0,
        )
        
        # Extract flags
        flags_match = re.search(r'flags=(0x[0-9a-fA-F]+)', text)
        flags = int(flags_match.group(1), 16) if flags_match else 0
        
        # Generate timestamp from system time
        timestamp_ms = int(time.time() * 1000) % (86400 * 1000)  # Wrap at 24h
        
        # Default rates (not sent in text format)
        rates = (0.0, 0.0, 0.0)
        temp = 25.0
        
        return cls(timestamp_ms, attitude, rates, temp, flags)

    def to_telemetry_data(self) -> TelemetryData:
        euler_deg = (
            self.attitude[0] * 180.0 / 3.141592653589793,
            self.attitude[1] * 180.0 / 3.141592653589793,
            self.attitude[2] * 180.0 / 3.141592653589793,
        )
        return TelemetryData(
            timestamp_ms=self.timestamp_ms,
            attitude=self.attitude,
            rates=self.rates,
            temp=self.temp,
            flags=self.flags,
            imu_valid=self.imu_valid,
            temp_valid=self.temp_valid,
            energy_state=self.energy_state,
            mode=FlightMode.FM_NOMINAL,
            euler_deg=euler_deg,
            mode_name="NOMINAL",
        )

    def __repr__(self) -> str:
        return (
            f"TelemetryPacket(ts={self.timestamp_ms}, "
            f"attitude={self.attitude}, rates={self.rates}, "
            f"temp={self.temp:.2f}, flags=0x{self.flags:02x})"
        )


class CommandBuilder:
    @staticmethod
    def build(cmd_id: CmdId, payload: bytes = b"") -> bytes:
        if len(payload) > 32:
            raise ValueError(f"Payload too large: {len(payload)} > 32")

        cmd_byte = bytes([cmd_id])
        return cmd_byte + payload

    @staticmethod
    def echo(message: str = "ping") -> bytes:
        payload = message.encode("utf-8")[:32]
        return CommandBuilder.build(CmdId.CMD_ECHO, payload)

    @staticmethod
    def reboot() -> bytes:
        return CommandBuilder.build(CmdId.CMD_REBOOT)

    @staticmethod
    def set_mode(mode: FlightMode) -> bytes:
        payload = bytes([mode])
        return CommandBuilder.build(CmdId.CMD_SET_MODE, payload)

    @staticmethod
    def payload_capture(enable: bool = True) -> bytes:
        payload = bytes([1 if enable else 0])
        return CommandBuilder.build(CmdId.CMD_PAYLOAD_CAPTURE, payload)


def parse_flags(flags: int) -> dict:
    return {
        "imu_valid": bool(flags & 0x01),
        "temp_valid": bool(flags & 0x02),
        "energy_state": EnergyState((flags >> 2) & 0x03),
    }


def radians_to_degrees(rad: float) -> float:
    return rad * 180.0 / 3.141592653589793


def degrees_to_radians(deg: float) -> float:
    return deg * 3.141592653589793 / 180.0

import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import ClassVar
from builtins import UserWarning  # type: ignore[attr-defined]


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


class ValidationWarning(UserWarning):
    """Base warning for telemetry validation failures."""
    pass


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
        "mode",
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
        mode: int = 0,
    ):
        self.timestamp_ms = timestamp_ms
        self.attitude = attitude
        self.rates = rates
        self.temp = temp
        self.flags = flags
        self.imu_valid = bool(flags & 0x01)
        self.temp_valid = bool(flags & 0x02)
        self.energy_state = EnergyState((flags >> 2) & 0x03)
        self.mode = mode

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
    def from_text(cls, text: str, strict: bool = False) -> "TelemetryPacket":
        """Parse telemetry from text format sent by cubesat-obc.

        Format: [telemetry] Tx mode=0 att=[0.0,0.0,0.0] flags=0x02
        Values are in degrees according to cubesat-obc format.

        Args:
            text: Telemetry text string to parse
            strict: If False (default), emit warnings and use defaults for invalid values.
                   If True, raise ValueError for any validation errors.

        Returns:
            TelemetryPacket with parsed data

        Raises:
            ValueError: If strict=True and any field fails validation
        """
        import re
        import time
        import warnings

        # Extract mode (0=BOOT, 1=SAFE, 2=DETUMBLE, 3=NOMINAL, etc.)
        mode_match = re.search(r'mode=(-?\d+)', text)
        mode = int(mode_match.group(1)) if mode_match else 0

        # Validate mode
        valid_mode, mode_warn = _validate_mode(mode, strict=strict)
        if mode_warn:
            warnings.warn(
                f"Invalid mode {mode}, expected 0-5. Using default FM_BOOT.",
                ValidationWarning,
            )

        # Extract attitude [roll, pitch, yaw] in DEGREES
        att_match = re.search(r'att=\[([^]]+)\]', text)
        if att_match:
            att_values = [float(x.strip()) for x in att_match.group(1).split(',')]
        else:
            att_values = [0.0, 0.0, 0.0]

        # Validate and clamp attitude (strict mode raises, lenient warns)
        attitude, att_warnings = _validate_attitude(att_values, strict=strict)
        for warn_msg in att_warnings:
            warnings.warn(warn_msg, ValidationWarning)

        # Extract flags
        flags_match = re.search(r'flags=(0x[0-9a-fA-F]+)', text)
        flags = int(flags_match.group(1), 16) if flags_match else 0

        # Validate flags
        valid_flags, flags_warn = _validate_flags(flags, strict=strict)
        if flags_warn:
            warnings.warn(
                f"Invalid flags 0x{flags:04x}, expected 0-255. Using default 0.",
                ValidationWarning,
            )

        # Generate timestamp from system time
        timestamp_ms = int(time.time() * 1000) % (86400 * 1000)  # Wrap at 24h

        # Default rates (not sent in text format)
        rates = (0.0, 0.0, 0.0)
        temp = 25.0

        # Create packet with validated mode
        packet = cls(timestamp_ms, attitude, rates, temp, valid_flags, mode=valid_mode)
        return packet

    def to_telemetry_data(self) -> TelemetryData:
        euler_deg = (
            self.attitude[0] * 180.0 / 3.141592653589793,
            self.attitude[1] * 180.0 / 3.141592653589793,
            self.attitude[2] * 180.0 / 3.141592653589793,
        )
        # Use stored mode (from from_text), default to NOMINAL if not set
        mode = FlightMode(self.mode) if hasattr(self, 'mode') and self.mode is not None else FlightMode.FM_NOMINAL
        mode_name = FLIGHT_MODE_NAMES.get(mode, "NOMINAL")
        return TelemetryData(
            timestamp_ms=self.timestamp_ms,
            attitude=self.attitude,
            rates=self.rates,
            temp=self.temp,
            flags=self.flags,
            imu_valid=self.imu_valid,
            temp_valid=self.temp_valid,
            energy_state=self.energy_state,
            mode=mode,
            euler_deg=euler_deg,
            mode_name=mode_name,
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


# Validation helpers for TelemetryPacket.from_text()


def _validate_mode(value: int, strict: bool = False) -> tuple[int, bool]:
    """Validate mode value is within FlightMode range (0-5).

    Args:
        value: Mode value to validate (0-5 for valid FlightMode values)
        strict: If True, raise ValueError for invalid values instead of warning

    Returns:
        Tuple of (validated_mode, warning_flag)

    Raises:
        ValueError: If strict=True and value is out of range
    """
    FM_BOOT = FlightMode.FM_BOOT
    is_valid = FM_BOOT <= value <= FlightMode.FM_PAYLOAD

    if not is_valid:
        if strict:
            raise ValueError(f"mode: {value} — expected 0-5")
        return (FM_BOOT, True)

    return (value, False)


def _validate_attitude(
    values: list[float],
    strict: bool = False,
) -> tuple[tuple[float, float, float], list[str]]:
    """Validate and clamp attitude angles to physical bounds.

    Roll: ±180°, Pitch: ±90°, Yaw: ±180°
    Returns (clamped_tuple, warnings_list)

    Args:
        values: List of [roll, pitch, yaw] in degrees
        strict: If True, raise ValueError for out-of-bounds instead of clamping

    Returns:
        Tuple of (clamped_attitude_as_radians, warnings_list)

    Raises:
        ValueError: If strict=True and any angle is out of bounds
    """
    import math

    warnings_list: list[str] = []

    # Default clamped values
    roll = 0.0
    pitch = 0.0
    yaw = 0.0

    # Get values with safe defaults
    r = values[0] if len(values) > 0 else 0.0
    p = values[1] if len(values) > 1 else 0.0
    y = values[2] if len(values) > 2 else 0.0

    violations: list[str] = []

    # Check roll: ±180
    MIN_ROLL = -180.0
    MAX_ROLL = 180.0
    if r < MIN_ROLL:
        roll = MIN_ROLL
        violations.append(f"Roll {r}° below minimum (-180°)")
    elif r > MAX_ROLL:
        roll = MAX_ROLL
        violations.append(f"Roll {r}° above maximum (+180°)")
    else:
        roll = r

    # Check pitch: ±90
    MIN_PITCH = -90.0
    MAX_PITCH = 90.0
    if p < MIN_PITCH:
        pitch = MIN_PITCH
        violations.append(f"Pitch {p}° below minimum (-90°)")
    elif p > MAX_PITCH:
        pitch = MAX_PITCH
        violations.append(f"Pitch {p}° above maximum (+90°)")
    else:
        pitch = p

    # Check yaw: ±180
    MIN_YAW = -180.0
    MAX_YAW = 180.0
    if y < MIN_YAW:
        yaw = MIN_YAW
        violations.append(f"Yaw {y}° below minimum (-180°)")
    elif y > MAX_YAW:
        yaw = MAX_YAW
        violations.append(f"Yaw {y}° above maximum (+180°)")
    else:
        yaw = y

    # Strict mode: raise on violations
    if violations:
        if strict:
            raise ValueError(
                f"attitude: {violations[0]}. Roll: ±180°, Pitch: ±90°, Yaw: ±180°"
            )
        # Lenient mode: emit warning and clamp
        warnings_list.append(
            f"Attitude out of bounds: {', '.join(violations)}, clamped to valid range"
        )

    # Convert to radians
    clamped = (math.radians(roll), math.radians(pitch), math.radians(yaw))
    return clamped, warnings_list


def _validate_flags(value: int, strict: bool = False) -> tuple[int, bool]:
    """Validate flags value is within 8-bit range (0-255).

    Args:
        value: Flags value to validate (0-255 for valid 8-bit range)
        strict: If True, raise ValueError for invalid values instead of warning

    Returns:
        Tuple of (validated_flags, warning_flag)

    Raises:
        ValueError: If strict=True and value is out of 8-bit range
    """
    is_valid = 0 <= value <= 255

    if not is_valid:
        if strict:
            raise ValueError(f"flags: 0x{value:04x} — expected 0-255")
        return (0, True)

    return (value, False)

"""HC12 protocol parser for telemetry dashboard.

This module provides:
1. HC12Telemetry dataclass with 19 parsed fields + 2 derived fields
2. CRC8 validation (polynomial 0x07)
3. HC12Parser class for parsing JSON packets with [JSON] prefix
4. Error handling with metrics tracking

Packet format:
[JSON]{"ts":1777141445,"m":2,"a":[r,p,y],"t":25.5,"h":60,"l":50000,
       "g":[lat,lon,alt],"v":1,"s":8,"p":[v,i,p],"sx":0.8,"sy":0.6,"sol":185,"bat":85,"f":35,"c":"A3"}

Fields:
- ts: uint32 - Timestamp (ms since boot)
- m: uint8 - Flight mode (0-5)
- a: float,float,float - Roll,pitch,yaw [°]
- t: float - Temperature [°C]
- h: float - Humidity [%]
- l: float - Lux
- g: float,float,float - GPS lat,lon,alt
- v: uint8 - GPS fix valid
- s: uint8 - Satellites
- p: int,int,int - V[mV],I[mA],P[mW]
- sx: float - Sun X
- sy: float - Sun Y
- sol: uint16 - Solar current [mA]
- bat: uint8 - Battery SoC [0-100%]
- b: int16 - Battery-sense voltage [mV] (optional)
- sp: int,int,int - Solar voltage [mV], current [mA], power [mW] (optional)
- f: uint8 - Flags
- c: hex - CRC8 (polynomial 0x07)

Also provides `lipo_1s_soc_percent()` for an approximate 1S LiPo voltage-based
state-of-charge estimate (returns None outside 2.5-4.35 V).
"""

import json
import warnings
from dataclasses import dataclass, field
from typing import Optional

# Polynomial for CRC8 (CRC-8-Maxim / Dallas 1-Wire)
CRC8_POLYNOMIAL = 0x07
CRC8_INITIAL = 0x00


def _crc8(data: bytes) -> int:
    """Compute CRC8 with polynomial 0x07.

    Standard CRC-8 algorithm:
    - Polynomial: x^8 + x^2 + x + 1 (0x07)
    - Initial value: 0x00
    - No final XOR

    Args:
        data: ASCII bytes to compute CRC over

    Returns:
        CRC8 value as int (0x00-0xFF)
    """
    crc = 0x00
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = (crc << 1) ^ 0x07
            else:
                crc <<= 1
    return crc & 0xFF


# Approximate 1S LiPo discharge curve (mV -> SoC %). Cell voltage only;
# intended for ground-side estimation, not precision fuel gauging.
LIPO_1S_CURVE = (
    (4200, 100.0),
    (4150, 95.0),
    (4100, 90.0),
    (4000, 80.0),
    (3900, 70.0),
    (3800, 60.0),
    (3700, 50.0),
    (3600, 35.0),
    (3500, 25.0),
    (3400, 15.0),
    (3300, 8.0),
    (3200, 3.0),
    (3000, 0.0),
)


def lipo_1s_soc_percent(voltage_mv: Optional[float]) -> Optional[float]:
    """Estimate 1S LiPo state of charge (0-100 %) from cell voltage in mV.

    Returns None when the reading is outside a plausible 1S cell range
    (2.5-4.35 V), e.g. when the divider is measuring a 5 V boost rail.
    """
    if voltage_mv is None:
        return None
    try:
        mv = float(voltage_mv)
    except (TypeError, ValueError):
        return None
    if mv < 2500.0 or mv > 4350.0:
        return None
    if mv >= 4200.0:
        return 100.0
    for idx in range(len(LIPO_1S_CURVE) - 1):
        hi_mv, hi_soc = LIPO_1S_CURVE[idx]
        lo_mv, lo_soc = LIPO_1S_CURVE[idx + 1]
        if lo_mv <= mv <= hi_mv:
            if hi_mv == lo_mv:
                return hi_soc
            ratio = (mv - lo_mv) / (hi_mv - lo_mv)
            return lo_soc + ratio * (hi_soc - lo_soc)
    return 0.0


class ParseError(Exception):
    """Raised when packet parsing fails due to invalid syntax."""

    pass


class CRCError(Exception):
    """Raised when CRC validation fails."""

    pass


@dataclass
class HC12Telemetry:
    """HC12 telemetry dataclass with 19 fields + 2 derived.

    Fields:
        - timestamp (ts): uint32 - Timestamp (ms since boot)
        - mission_phase (m): uint8 - Flight mode (0-5)
        - attitude_roll (a[0]): Roll [°]
        - attitude_pitch (a[1]): Pitch [°]
        - attitude_yaw (a[2]): Yaw [°]
        - temperature (t): Temperature [°C]
        - humidity (h): Humidity [%]
        - lux (l): Lux
        - gps_lat (g[0]): GPS latitude
        - gps_lon (g[1]): GPS longitude
        - gps_alt (g[2]): GPS altitude [m]
        - gps_valid (v): GPS fix valid (0/1)
        - satellites (s): Number of satellites
        - voltage (p[0]): Bus voltage [mV]
        - current (p[1]): Bus current [mA]
        - power (p[2]): Total power [mW]
        - sun_sensor_x (sx): Sun sensor X (0-1)
        - sun_sensor_y (sy): Sun sensor Y (0-1)
        - solar_current (sol): Solar panel current [mA]
        - battery_soc (bat): Battery state of charge [0-100%]
        - flags (f): Status flags
        - crc8 (c): CRC8 checksum

    Derived:
        - power_total: Total power (computed from power field)
        - is_valid: Whether CRC validation passed
    """

    timestamp: int = 0
    mission_phase: int = 0
    attitude_roll: float = 0.0
    attitude_pitch: float = 0.0
    attitude_yaw: float = 0.0
    temperature: float = 0.0
    humidity: float = 0.0
    lux: float = 0.0
    gps_lat: float = 0.0
    gps_lon: float = 0.0
    gps_alt: float = 0.0
    gps_valid: int = 0
    satellites: int = 0
    voltage: int = 0
    current: int = 0
    power: int = 0
    sun_sensor_x: float = 0.0
    sun_sensor_y: float = 0.0
    flags: int = 0
    crc8: int = 0
    solar_current: int = 0
    battery_soc: int = 0

    # New OBC fields
    battery_mv: int = 0  # Raw battery voltage via ADC0 [mV]
    solar_voltage_mv: int = 0  # Solar panel voltage [mV]
    solar_power_mw: int = 0  # Solar panel power [mW]
    energy_state: int = 0  # 0=NOMINAL, 1=LOW, 2=CRITICAL, 3=EMERGENCY
    received_at: float = 0.0  # Server receive time (Unix epoch), for COMM heartbeat

    # Internal computed CRC for validation
    _computed_crc: int = field(default=0, repr=False)
    _crc_matched: bool = field(default=True, repr=False)

    @property
    def power_total(self) -> int:
        """Total power in milliwatts."""
        return self.power

    @property
    def is_valid(self) -> bool:
        """Whether this telemetry passed CRC validation."""
        return self._crc_matched

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "timestamp": self.timestamp,
            "mission_phase": self.mission_phase,
            "attitude_roll": self.attitude_roll,
            "attitude_pitch": self.attitude_pitch,
            "attitude_yaw": self.attitude_yaw,
            "temperature": self.temperature,
            "humidity": self.humidity,
            "lux": self.lux,
            "gps_lat": self.gps_lat,
            "gps_lon": self.gps_lon,
            "gps_alt": self.gps_alt,
            "gps_valid": self.gps_valid,
            "gps_fix": self.gps_valid,
            "satellites": self.satellites,
            "voltage": self.voltage,
            "current": self.current,
            "power": self.power,
            "power_total": self.power_total,
            "isol_current": self.solar_current,
            "battery_soc": self.battery_soc,
            "sun_sensor_x": self.sun_sensor_x,
            "sun_sensor_y": self.sun_sensor_y,
            "flags": self.flags,
            "crc8": self.crc8,
            "is_valid": self.is_valid,
            # New OBC fields
            "battery_mv": self.battery_mv,
            "vbat_voltage": round(self.battery_mv / 1000, 2) if self.battery_mv else None,
            "solar_voltage_mv": self.solar_voltage_mv,
            "solar_power_mw": self.solar_power_mw,
            "energy_state": self.energy_state,
            "received_at": self.received_at,
        }


class HC12Parser:
    """Parser for HC12 telemetry packets.

    Handles:
    - Stripping [JSON] prefix
    - Extracting and validating CRC8
    - Parsing JSON payload
    - Mapping to HC12Telemetry dataclass
    - Tracking parse and CRC error metrics
    """

    PREFIX = "[JSON]"

    def __init__(self):
        """Initialize parser with error counters."""
        self.parse_errors: int = 0
        self.crc_errors: int = 0
        self.total_packets: int = 0

    def parse(self, packet: str) -> Optional[HC12Telemetry]:
        """Parse an HC12 telemetry packet.

        Args:
            packet: String packet in format [JSON]{"ts":...,"c":"XX"}

        Returns:
            HC12Telemetry instance if parsing succeeds (even with CRC failure),
            None if packet is unparseable or missing prefix

        Raises:
            ValueError: If JSON syntax is invalid
        """
        self.total_packets += 1

        # Step 1: Strip [JSON] prefix
        if not packet.startswith(self.PREFIX):
            warnings.warn(
                f"Missing [JSON] prefix in packet, got: {packet[:50]}...",
                UserWarning,
            )
            self.parse_errors += 1
            return None

        json_str = packet[len(self.PREFIX) :]

        # Step 2: Parse JSON
        try:
            data = json.loads(json_str)
        except json.JSONDecodeError as e:
            self.parse_errors += 1
            warnings.warn(
                f"Invalid JSON syntax: {e}",
                UserWarning,
            )
            return None

        if not isinstance(data, dict):
            self.parse_errors += 1
            return None

        # Step 3: Extract CRC from c: field
        crc_hex = data.get("c", "00")
        try:
            provided_crc = int(crc_hex, 16) if isinstance(crc_hex, str) else crc_hex
        except ValueError:
            provided_crc = 0

        # Step 4: Compute CRC over payload (excluding c: field)
        payload_for_crc = {k: v for k, v in data.items() if k != "c"}
        json_for_crc = json.dumps(payload_for_crc, separators=(",", ":"))
        computed_crc = _crc8(json_for_crc.encode("ascii"))

        # Step 5: Validate CRC
        crc_matched = provided_crc == computed_crc

        if not crc_matched:
            warnings.warn(
                f"CRC mismatch: provided=0x{provided_crc:02X}, computed=0x{computed_crc:02X}",
                UserWarning,
            )
            self.crc_errors += 1

        # Step 6: Map to HC12Telemetry (always, even when CRC mismatches; is_valid
        # reports the CRC result so callers can decide how to treat the packet).
        telemetry = HC12Telemetry(
            timestamp=data.get("ts", 0),
            mission_phase=data.get("m", 0),
            attitude_roll=self._get_nested(data, "a", 0, 0.0),
            attitude_pitch=self._get_nested(data, "a", 1, 0.0),
            attitude_yaw=self._get_nested(data, "a", 2, 0.0),
            temperature=data.get("t", 0.0),
            humidity=data.get("h", 0.0),
            lux=data.get("l", 0.0),
            gps_lat=self._get_nested(data, "g", 0, 0.0),
            gps_lon=self._get_nested(data, "g", 1, 0.0),
            gps_alt=self._get_nested(data, "g", 2, 0.0),
            gps_valid=data.get("v", 0),
            satellites=data.get("s", 0),
            voltage=self._get_nested(data, "p", 0, 0),
            current=self._get_nested(data, "p", 1, 0),
            power=self._get_nested(data, "p", 2, 0),
            sun_sensor_x=data.get("sx", 0.0),
            sun_sensor_y=data.get("sy", 0.0),
            flags=data.get("f", 0),
            solar_current=data.get("sol", self._get_nested(data, "sp", 1, 0)),
            battery_soc=data.get("bat", 0),
            # New OBC fields
            battery_mv=data.get("b", 0),
            solar_voltage_mv=self._get_nested(data, "sp", 0, 0),
            solar_power_mw=self._get_nested(data, "sp", 2, 0),
            energy_state=(data.get("f", 0) >> 5) & 0x07,
            crc8=provided_crc,
            _computed_crc=computed_crc,
            _crc_matched=crc_matched,
        )

        return telemetry

    def _get_nested(self, data: dict, key: str, index: int, default):
        """Safely get nested list value."""
        value = data.get(key)
        if isinstance(value, list) and len(value) > index:
            return value[index]
        return default

    def get_metrics(self) -> dict:
        """Get parser metrics."""
        return {
            "total_packets": self.total_packets,
            "parse_errors": self.parse_errors,
            "crc_errors": self.crc_errors,
            "success_rate": (
                (self.total_packets - self.parse_errors - self.crc_errors)
                / self.total_packets
                * 100
                if self.total_packets > 0
                else 0
            ),
        }

    def reset_metrics(self):
        """Reset error counters."""
        self.parse_errors = 0
        self.crc_errors = 0
        self.total_packets = 0


# Convenience function for quick parsing
def parse_hc12_packet(packet: str) -> Optional[HC12Telemetry]:
    """Parse an HC12 telemetry packet.

    Args:
        packet: String packet in format [JSON]{"ts":...,"c":"XX"}

    Returns:
        HC12Telemetry instance or None
    """
    parser = HC12Parser()
    return parser.parse(packet)

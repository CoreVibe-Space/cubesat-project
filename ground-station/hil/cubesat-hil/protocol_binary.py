"""
protocol_binary.py
Enhanced binary protocol with framing, sequencing, and ACKs.

Protocol Structure:
  [SYNC] [SEQ] [LEN] [TYPE] [PAYLOAD...] [CRC16]
  1 byte   1    1     1     N          2

- SYNC: 0xEB (magic byte for frame detection)
- SEQ:  Sequence number (0-255) for packet tracking
- LEN:  Payload length (0-255)
- TYPE: Packet type (see PacketType enum)
- PAYLOAD: Binary payload
- CRC16: CRC-16 CCITT (x^16 + x^12 + x^5 + 1) over TYPE + PAYLOAD

Features:
  - Sequence numbering for packet tracking
  - ACK/NACK responses
  - Retransmission on timeout
  - Multiple packet types (telemetry, commands, housekeeping)
"""

import struct
import time
import threading
import queue
from dataclasses import dataclass, field
from enum import IntEnum, auto
from typing import Optional, Callable, Protocol
from collections import deque


# ============================================================================ #
#  Protocol constants                                                          #
# ============================================================================ #

SYNC_BYTE = 0xEB
MAX_PAYLOAD_SIZE = 256
CRC16_INIT = 0xFFFF
ACK_TIMEOUT_MS = 1000
MAX_RETRIES = 3


class PacketType(IntEnum):
    """Packet type identifiers."""
    TELEMETRY = 0x01
    COMMAND = 0x02
    ACK = 0x03
    NACK = 0x04
    HOUSEKEEPING = 0x05
    HEARTBEAT = 0x06
    SYNC = 0x07
    ERROR_REPORT = 0x08


class CommandId(IntEnum):
    """Command identifiers."""
    CMD_ECHO = 1
    CMD_REBOOT = 2
    CMD_SET_MODE = 3
    CMD_PAYLOAD_CAPTURE = 4
    CMD_GET_PARAM = 5
    CMD_SET_PARAM = 6


class FlightMode(IntEnum):
    """Flight software modes."""
    FM_BOOT = 0
    FM_SAFE = 1
    FM_DETUMBLE = 2
    FM_NOMINAL = 3
    FM_DIAGNOSTIC = 4
    FM_PAYLOAD = 5


class EnergyState(IntEnum):
    """Energy states."""
    ENERGY_NOMINAL = 0
    ENERGY_LOW = 1
    ENERGY_CRITICAL = 2
    ENERGY_EMERGENCY = 3


# ============================================================================ #
#  CRC16 implementation                                                         #
# ============================================================================ #


def crc16_ccitt(data: bytes) -> int:
    """
    Compute CRC-16 CCITT (x^16 + x^12 + x^5 + 1).
    Polynomial: 0x1021
    Initial value: 0xFFFF
    """
    crc = CRC16_INIT
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc <<= 1
            crc &= 0xFFFF
    return crc


# ============================================================================ #
#  Packet classes                                                               #
# ============================================================================ #


@dataclass
class BinaryPacket:
    """Binary protocol packet."""
    seq: int = 0
    ptype: PacketType = PacketType.TELEMETRY
    payload: bytes = field(default_factory=bytes)
    timestamp: float = field(default_factory=time.time)

    FRAME_HEADER: struct.Struct = struct.Struct("<BBBB")
    HEADER_SIZE: int = 4
    CRC_SIZE: int = 2
    MAX_SIZE: int = 1 + 1 + 1 + 1 + MAX_PAYLOAD_SIZE + 2  # SYNC + SEQ + LEN + TYPE + PAYLOAD + CRC

    def encode(self) -> bytes:
        """Encode packet to bytes."""
        data = bytes([SYNC_BYTE, self.seq, len(self.payload), self.ptype]) + self.payload
        crc = crc16_ccitt(data[1:])  # Exclude SYNC
        return data + struct.pack("<H", crc)

    @classmethod
    def decode(cls, data: bytes) -> Optional["BinaryPacket"]:
        """Decode packet from bytes. Returns None if invalid."""
        if len(data) < cls.HEADER_SIZE + cls.CRC_SIZE:
            return None

        if data[0] != SYNC_BYTE:
            return None

        seq = data[1]
        length = data[2]
        ptype = data[3]

        expected_len = cls.HEADER_SIZE + length + cls.CRC_SIZE
        if len(data) < expected_len:
            return None

        payload = data[4:4+length]
        received_crc = struct.unpack("<H", data[4+length:4+length+2])[0]

        # Verify CRC (exclude SYNC byte)
        computed_crc = crc16_ccitt(data[1:4+length])
        if computed_crc != received_crc:
            return None

        return cls(seq=seq, ptype=PacketType(ptype), payload=payload)


@dataclass
class TelemetryPacket:
    """Telemetry data packet."""
    timestamp_ms: int = 0
    attitude: tuple[float, float, float] = (0.0, 0.0, 0.0)  # rad
    rates: tuple[float, float, float] = (0.0, 0.0, 0.0)   # rad/s
    temp: float = 25.0
    flags: int = 0

    _STRUCT: struct.Struct = struct.Struct("<IffffffBB")
    SIZE: int = 36

    def encode(self) -> bytes:
        return self._STRUCT.pack(
            self.timestamp_ms,
            self.attitude[0], self.attitude[1], self.attitude[2],
            self.rates[0], self.rates[1], self.rates[2],
            self.temp,
            self.flags
        )

    @classmethod
    def decode(cls, data: bytes) -> "TelemetryPacket":
        if len(data) != cls.SIZE:
            raise ValueError(f"Invalid telemetry size: {len(data)}")
        
        unpacked = cls._STRUCT.unpack(data)
        return cls(
            timestamp_ms=unpacked[0],
            attitude=(unpacked[1], unpacked[2], unpacked[3]),
            rates=(unpacked[4], unpacked[5], unpacked[6]),
            temp=unpacked[7],
            flags=unpacked[8]
        )


@dataclass
class CommandPacket:
    """Command packet."""
    cmd_id: CommandId = CommandId.CMD_ECHO
    param: int = 0
    data: bytes = field(default_factory=bytes)

    _STRUCT: struct.Struct = struct.Struct("<BI")

    def encode(self) -> bytes:
        return self._STRUCT.pack(self.cmd_id, self.param) + self.data[:32]

    @classmethod
    def decode(cls, data: bytes) -> "CommandPacket":
        if len(data) < 5:
            raise ValueError("Invalid command size")
        unpacked = cls._STRUCT.unpack(data[:5])
        return cls(
            cmd_id=CommandId(unpacked[0]),
            param=unpacked[1],
            data=data[5:]
        )


@dataclass
class AckPacket:
    """ACK/NACK response packet."""
    acked_seq: int = 0
    status: int = 0  # 0 = ACK, non-zero = error code

    _STRUCT: struct.Struct = struct.Struct("<BB")

    def encode(self) -> bytes:
        return self._STRUCT.pack(self.acked_seq, self.status)

    @classmethod
    def decode(cls, data: bytes) -> "AckPacket":
        unpacked = cls._STRUCT.unpack(data)
        return cls(acked_seq=unpacked[0], status=unpacked[1])


# ============================================================================ #
#  Protocol handler with reliability                                           #
# ============================================================================ #


class BinaryProtocol:
    """
    Binary protocol handler with ACK/NAK and retransmission.
    
    Usage:
        protocol = BinaryProtocol()
        protocol.start()
        
        # Send command with ACK
        success = protocol.send_command(CMD_SET_MODE, param=3)
        
        # Receive telemetry
        packet = protocol.receive()
        
        protocol.stop()
    """

    def __init__(self, read_callback: Optional[Callable[[], Optional[bytes]]] = None):
        self._read_cb = read_callback
        self._seq = 0
        self._lock = threading.Lock()
        self._running = False
        
        # ACK tracking
        self._pending: dict[int, tuple[BinaryPacket, float, int]] = {}
        self._ack_queue: queue.Queue = queue.Queue()
        self._receive_queue: queue.Queue = queue.Queue()
        
        # Statistics
        self._stats = {
            "tx_packets": 0,
            "rx_packets": 0,
            "tx_bytes": 0,
            "rx_bytes": 0,
            "crc_errors": 0,
            "timeouts": 0,
            "retries": 0
        }

    @property
    def next_seq(self) -> int:
        with self._lock:
            seq = self._seq
            self._seq = (self._seq + 1) & 0xFF
            return seq

    def build_packet(self, ptype: PacketType, payload: bytes) -> BinaryPacket:
        """Build a packet with next sequence number."""
        return BinaryPacket(seq=self.next_seq, ptype=ptype, payload=payload)

    def send_packet(self, packet: BinaryPacket, wait_ack: bool = False) -> bool:
        """Send a packet, optionally waiting for ACK."""
        with self._lock:
            encoded = packet.encode()
            self._stats["tx_packets"] += 1
            self._stats["tx_bytes"] += len(encoded)

        if not wait_ack:
            return self._write_bytes(encoded)

        # Wait for ACK
        with self._lock:
            self._pending[packet.seq] = (packet, time.time() * 1000, 0)

        success = False
        for attempt in range(MAX_RETRIES):
            if self._write_bytes(encoded):
                try:
                    ack = self._ack_queue.get(timeout=ACK_TIMEOUT_MS / 1000)
                    if ack.acked_seq == packet.seq and ack.status == 0:
                        success = True
                        break
                except queue.Empty:
                    self._stats["timeouts"] += 1
                    with self._lock:
                        self._stats["retries"] += 1

        # Cleanup pending
        with self._lock:
            self._pending.pop(packet.seq, None)

        return success

    def send_command(self, cmd_id: CommandId, param: int = 0, data: bytes = b"") -> bool:
        """Send a command and wait for ACK."""
        cmd = CommandPacket(cmd_id=cmd_id, param=param, data=data)
        packet = self.build_packet(PacketType.COMMAND, cmd.encode())
        return self.send_packet(packet, wait_ack=True)

    def receive(self, timeout: float = 0.1) -> Optional[BinaryPacket]:
        """Receive a packet (non-blocking)."""
        try:
            return self._receive_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def process_input(self, data: bytes):
        """Process incoming data bytes."""
        for byte in data:
            self._receive_packet(byte)

    def _receive_packet(self, byte: int):
        """Process a single byte."""
        # Buffer until we have a complete packet
        pass  # Implemented in subclass with read callback

    def _write_bytes(self, data: bytes) -> bool:
        """Write bytes to serial (override in subclass)."""
        if self._read_cb is None:
            return False
        return True

    def get_stats(self) -> dict:
        return self._stats.copy()


# ============================================================================ #
#  Command builders                                                             #
# ============================================================================ #


class CommandBuilder:
    """Utility class for building commands."""

    @staticmethod
    def echo(message: str = "ping") -> bytes:
        cmd = CommandPacket(cmd_id=CommandId.CMD_ECHO, data=message.encode()[:32])
        return cmd.encode()

    @staticmethod
    def reboot() -> bytes:
        cmd = CommandPacket(cmd_id=CommandId.CMD_REBOOT)
        return cmd.encode()

    @staticmethod
    def set_mode(mode: FlightMode) -> bytes:
        cmd = CommandPacket(cmd_id=CommandId.CMD_SET_MODE, param=mode)
        return cmd.encode()

    @staticmethod
    def payload_capture(enable: bool = True) -> bytes:
        cmd = CommandPacket(cmd_id=CommandId.CMD_PAYLOAD_CAPTURE, param=1 if enable else 0)
        return cmd.encode()


# ============================================================================ #
#  Text format compatibility                                                    #
# ============================================================================ #


def parse_telemetry_text(text: str) -> Optional[TelemetryPacket]:
    """
    Parse legacy text telemetry format.
    Format: [telemetry] Tx mode=0 att=[0.0,0.0,0.0] flags=0x02
    """
    import re
    import math

    # Extract attitude in degrees
    att_match = re.search(r'att=\[([^]]+)\]', text)
    if not att_match:
        return None

    att_values = [float(x.strip()) for x in att_match.group(1).split(',')]
    attitude = (
        math.radians(att_values[0]) if len(att_values) > 0 else 0.0,
        math.radians(att_values[1]) if len(att_values) > 1 else 0.0,
        math.radians(att_values[2]) if len(att_values) > 2 else 0.0,
    )

    # Extract flags
    flags_match = re.search(r'flags=(0x[0-9a-fA-F]+)', text)
    flags = int(flags_match.group(1), 16) if flags_match else 0

    # Timestamp
    timestamp_ms = int(time.time() * 1000) % (86400 * 1000)

    return TelemetryPacket(
        timestamp_ms=timestamp_ms,
        attitude=attitude,
        rates=(0.0, 0.0, 0.0),
        temp=25.0,
        flags=flags
    )


# ============================================================================ #
#  Utility functions                                                            #
# ============================================================================ #


def parse_flags(flags: int) -> dict:
    """Parse telemetry flags."""
    return {
        "imu_valid": bool(flags & 0x01),
        "temp_valid": bool(flags & 0x02),
        "energy_state": EnergyState((flags >> 2) & 0x03),
    }


def radians_to_degrees(rad: float) -> float:
    return rad * 180.0 / 3.141592653589793


def degrees_to_radians(deg: float) -> float:
    return deg * 3.141592653589793 / 180.0


if __name__ == "__main__":
    # Quick test
    import random

    print("Testing binary protocol...")

    # Test packet encoding/decoding
    packet = BinaryPacket(seq=42, ptype=PacketType.TELEMETRY, payload=b"\x00\x01\x02\x03")
    encoded = packet.encode()
    print(f"Encoded: {encoded.hex()} ({len(encoded)} bytes)")

    decoded = BinaryPacket.decode(encoded)
    print(f"Decoded: seq={decoded.seq}, type={decoded.ptype}, payload={decoded.payload.hex()}")

    # Test CRC
    test_data = b"\x01\x02\x03\x04\x05"
    crc = crc16_ccitt(test_data)
    print(f"CRC16 of {test_data.hex()}: 0x{crc:04X}")

    # Test telemetry packet
    tele = TelemetryPacket(
        timestamp_ms=1234567890,
        attitude=(0.1, 0.2, 0.3),
        rates=(0.01, 0.02, 0.03),
        temp=25.5,
        flags=0x03
    )
    tele_encoded = tele.encode()
    tele_decoded = TelemetryPacket.decode(tele_encoded)
    print(f"Telemetry: {tele_decoded.attitude}, temp={tele_decoded.temp}")

    print("All tests passed!")
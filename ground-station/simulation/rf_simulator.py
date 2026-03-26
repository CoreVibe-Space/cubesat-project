"""
rf_simulator.py
Simulador de RF para comunicaciones CubeSat.

Incluye:
  - Transceptor simulado
  - Codificación/decodificación de paquetes AX.25
  - Introducción de errores según SNR
  - Integración opcional con direwolf
"""

import random
import struct
import crcmod
from dataclasses import dataclass
from typing import Optional
from datetime import datetime

try:
    import serial
    _HAS_SERIAL = True
except ImportError:
    _HAS_SERIAL = False

try:
    import direwolf
    _HAS_DIREWOLF = True
except ImportError:
    _HAS_DIREWOLF = False


@dataclass
class Packet:
    """Paquete AX.25 simplificado."""
    callsign: str
    payload: bytes
    timestamp: datetime
    snr: float = 0.0
    frequency_offset: float = 0.0


class AX25Encoder:
    """Codificador/decodificador AX.25 simplificado."""

    AX25_FLAG = 0x7E
    AX25_ESCAPE = 0x7D

    def __init__(self, callsign: str = "GROUND"):
        self.callsign = callsign.upper().ljust(6)[:6]
        self.crc = crcmod.mkCrcFun(0x1021, initCrc=0xFFFF, rev=False)

    def encode(self, payload: bytes) -> bytes:
        """Codifica payload en trama AX.25."""
        frame = bytearray()

        dest_callsign = "APRS".ljust(6, ' ')
        frame.extend(self._callsign_to_bytes(dest_callsign))
        frame.append(0x00)

        frame.extend(self._callsign_to_bytes(self.callsign))
        frame.append(0x01)

        frame.append(0x03)
        frame.append(0xF0)

        frame.extend(payload)

        crc = self.crc(frame[1:])
        frame.extend(struct.pack(">H", crc))

        stuffed = self._bit_stuff(frame)
        return bytes([self.AX25_FLAG]) + stuffed + bytes([self.AX25_FLAG])

    def decode(self, frame: bytes) -> Optional[Packet]:
        """Decodifica trama AX.25."""
        if len(frame) < 18:
            return None
        try:
            payload = frame[16:-2]
            return Packet(
                callsign=self.callsign,
                payload=payload,
                timestamp=datetime.now()
            )
        except Exception:
            return None

    def _callsign_to_bytes(self, callsign: str) -> bytes:
        """Convierte callsign a bytes AX.25."""
        result = bytearray()
        for i, c in enumerate(callsign[:6]):
            shifted = ord(c) << 1
            result.append(shifted)
        if len(callsign) < 6:
            result.append(0x20)
        return bytes(result)

    def _bit_stuff(self, data: bytes) -> bytes:
        """Aplicación de bit stuffing."""
        result = bytearray()
        stuff_count = 0
        for byte in data:
            result.append(byte)
            if byte == 0x7E or byte == 0x7D:
                result.append(byte ^ 0x20)
        return bytes(result)


class RFTransmitter:
    """Simulador de transmisor RF."""

    def __init__(self, power_w: float = 1.0, frequency_hz: float = 437e6):
        self.power_w = power_w
        self.frequency_hz = frequency_hz
        self.encoder = AX25Encoder()

    def transmit(self, payload: bytes) -> bytes:
        """Transmite payload codificado."""
        return self.encoder.encode(payload)


class RFReceiver:
    """Simulador de receptor RF."""

    def __init__(self, noise_floor: float = -120.0):
        self.noise_floor = noise_floor
        self.encoder = AX25Encoder()
        self.received_packets = []

    def receive(self, frame: bytes, snr: float = 20.0) -> Optional[Packet]:
        """Recibe trama e introduce errores según SNR."""
        if snr < 5:
            corrupted = self._introduce_errors(frame, snr)
            return self.encoder.decode(corrupted)
        return self.encoder.decode(frame)

    def _introduce_errors(self, frame: bytes, snr: float) -> bytes:
        """Introduce errores aleatorios según SNR."""
        result = bytearray(frame)
        error_prob = 10 ** (-snr / 10)
        for i in range(len(result)):
            if random.random() < error_prob:
                result[i] ^= random.randint(1, 255)
        return bytes(result)


class RFSimulator:
    """Simulador completo de RF link."""

    def __init__(
        self,
        transmit_power_w: float = 1.0,
        frequency_hz: float = 437e6,
        noise_floor: float = -120.0
    ):
        self.transmitter = RFTransmitter(transmit_power_w, frequency_hz)
        self.receiver = RFReceiver(noise_floor)
        self.encoder = AX25Encoder()

    def send(self, payload: bytes) -> bytes:
        """Envía payload y retorna trama codificada."""
        return self.transmitter.transmit(payload)

    def receive(self, frame: bytes, snr: float = 20.0) -> Optional[Packet]:
        """Procesa trama recibida."""
        return self.receiver.receive(frame, snr)

    def simulate_link(self, payload: bytes, snr: float = 20.0) -> Optional[bytes]:
        """Simula enlace completo: codifica, posible error, decodifica."""
        frame = self.send(payload)
        packet = self.receive(frame, snr)
        if packet:
            return packet.payload
        return None


class DirewolfInterface:
    """Interfaz opcional con direwolf."""

    def __init__(self, callsign: str = "GROUND", device: str = "udp:127.0.0.1:8000"):
        if not _HAS_DIREWOLF:
            raise ImportError("direwolf not available")
        self.callsign = callsign
        self.device = device

    def transmit(self, payload: bytes) -> bool:
        """Transmite usando direwolf."""
        pass

    def receive(self) -> Optional[bytes]:
        """Recibe usando direwolf."""
        pass

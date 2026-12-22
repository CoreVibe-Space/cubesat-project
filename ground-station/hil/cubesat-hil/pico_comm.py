import logging
import os
import queue
import struct
import serial
import serial.tools.list_ports
import threading
import time
from typing import List, Optional, Union

from protocol import TelemetryPacket as TextTelemetryPacket, CommandBuilder, CmdId, FlightMode
from protocol_binary import (
    BinaryPacket,
    BinaryProtocol,
    TelemetryPacket as BinaryTelemetryPacket,
    CommandPacket,
    AckPacket,
    PacketType,
    CommandId as BinaryCommandId,
    FlightMode as BinaryFlightMode,
    crc16_ccitt,
    SYNC_BYTE,
)

logger = logging.getLogger(__name__)


class ConnectionState:
    DISCONNECTED = "disconnected"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"


class PicoComm:
    def __init__(
        self, port: Optional[str] = None, baudrate: int = 115200, use_binary_protocol: bool = False
    ):
        self.port = port
        self.baudrate = baudrate
        self.use_binary_protocol = use_binary_protocol
        self._serial: Optional[serial.Serial] = None
        self._state = ConnectionState.DISCONNECTED
        self._packet_queue: queue.Queue = queue.Queue()
        self._read_thread: Optional[threading.Thread] = None
        self._running = False
        self._buffer = b""
        self._last_packet: Optional[Union[TextTelemetryPacket, BinaryTelemetryPacket]] = None
        self._reconnect_thread: Optional[threading.Thread] = None
        self._reconnect_event = threading.Event()

        self._binary_buffer = bytearray()
        self._binary_protocol: Optional[BinaryProtocol] = None
        self._binary_seq = 0

    @staticmethod
    def find_ports() -> List[str]:
        ports = serial.tools.list_ports.comports()
        result = []
        for p in ports:
            device = p.device
            if any(x in device.lower() for x in ["usb", "usbserial", "slab", "tty", "com"]):
                result.append(device)
        logger.info(f"Available ports: {result}")
        return result

    def _auto_detect_port(self) -> Optional[str]:
        ports = self.find_ports()
        if not ports:
            return None

        for p in ports:
            if "usbmodem" in p.lower():
                return p

        for p in ports:
            if "bluetooth" not in p.lower():
                return p

        return None

    def connect(self) -> bool:
        if self._state == ConnectionState.CONNECTED:
            return True

        target_port = self.port
        if target_port is None:
            target_port = self._auto_detect_port()
            if target_port is None:
                logger.error("No serial port found")
                return False

        try:
            self._serial = serial.Serial(
                port=target_port,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.1,
                write_timeout=1.0,
            )
            self._state = ConnectionState.CONNECTED
            self._running = True
            self._binary_buffer = bytearray()
            if self.use_binary_protocol:
                self._binary_protocol = BinaryProtocol()
            self._start_read_thread()
            logger.info(f"Connected to Pico on {target_port} (binary={self.use_binary_protocol})")
            return True
        except serial.SerialException as e:
            logger.error(f"Failed to connect to {target_port}: {e}")
            self._state = ConnectionState.DISCONNECTED
            return False

    def disconnect(self):
        self._running = False
        if self._reconnect_thread and self._reconnect_thread.is_alive():
            self._reconnect_event.set()
            self._reconnect_thread.join(timeout=2.0)
        if self._read_thread and self._read_thread.is_alive():
            self._read_thread.join(timeout=2.0)
        if self._serial and self._serial.is_open:
            try:
                self._serial.close()
            except Exception as e:
                logger.warning(f"Error closing serial port: {e}")
        self._state = ConnectionState.DISCONNECTED
        self._binary_protocol = None
        logger.info("Disconnected from Pico")

    def _start_read_thread(self):
        self._read_thread = threading.Thread(target=self._read_loop, daemon=True)
        self._read_thread.start()

    def _read_loop(self):
        while self._running:
            if not self._serial or not self._serial.is_open:
                if self._running:
                    self._handle_disconnect()
                break
            try:
                data = self._serial.read(self._serial.in_waiting or 1)
                if data:
                    if self.use_binary_protocol:
                        self._process_binary_data(data)
                    else:
                        self._buffer += data
                        self._process_buffer()
            except serial.SerialException as e:
                logger.error(f"Read error: {e}")
                if self._running:
                    self._handle_disconnect()
                break
            time.sleep(0.01)

    def _process_binary_data(self, data: bytes):
        """Process incoming binary data with frame detection."""
        self._binary_buffer.extend(data)

        while len(self._binary_buffer) >= BinaryPacket.HEADER_SIZE + BinaryPacket.CRC_SIZE:
            try:
                sync_idx = self._binary_buffer.find(SYNC_BYTE)
                if sync_idx == -1:
                    self._binary_buffer.clear()
                    return

                if sync_idx > 0:
                    self._binary_buffer = self._binary_buffer[sync_idx:]

                if len(self._binary_buffer) < BinaryPacket.HEADER_SIZE + BinaryPacket.CRC_SIZE:
                    return

                length = self._binary_buffer[2]
                expected_len = BinaryPacket.HEADER_SIZE + length + BinaryPacket.CRC_SIZE

                if len(self._binary_buffer) < expected_len:
                    return

                packet_data = bytes(self._binary_buffer[:expected_len])
                self._binary_buffer = self._binary_buffer[expected_len:]

                packet = BinaryPacket.decode(packet_data)
                if packet is None:
                    continue

                self._handle_binary_packet(packet)

            except Exception as e:
                logger.warning(f"Binary packet parse error: {e}")
                self._binary_buffer.clear()
                continue

    def _handle_binary_packet(self, packet: BinaryPacket):
        """Handle decoded binary packet."""
        if packet.ptype == PacketType.TELEMETRY:
            try:
                tele = BinaryTelemetryPacket.decode(packet.payload)
                self._last_packet = tele
                self._packet_queue.put(tele)
                logger.debug(f"Received binary telemetry: flags=0x{tele.flags:02x}")
            except Exception as e:
                logger.warning(f"Failed to parse binary telemetry: {e}")

        elif packet.ptype == PacketType.ACK:
            try:
                ack = AckPacket.decode(packet.payload)
                logger.debug(f"Received ACK for seq={ack.acked_seq}, status={ack.status}")
                if self._binary_protocol:
                    self._binary_protocol._ack_queue.put(ack)
            except Exception as e:
                logger.warning(f"Failed to parse ACK: {e}")

        elif packet.ptype == PacketType.NACK:
            try:
                ack = AckPacket.decode(packet.payload)
                logger.warning(f"Received NACK for seq={ack.acked_seq}, status={ack.status}")
                if self._binary_protocol:
                    self._binary_protocol._ack_queue.put(ack)
            except Exception as e:
                logger.warning(f"Failed to parse NACK: {e}")

        else:
            logger.debug(f"Received binary packet type={packet.ptype}, seq={packet.seq}")

    def _process_buffer(self):
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue

            if line.startswith(b"\xeb"):
                logger.debug("Binary sync byte detected in text mode, attempting binary parse")
                try:
                    test_packet = BinaryPacket.decode(line)
                    if test_packet:
                        self._handle_binary_packet(test_packet)
                except Exception:
                    pass
                continue

            if line.startswith(b"[telemetry]"):
                try:
                    text = line.decode("utf-8", errors="ignore")
                    packet = TextTelemetryPacket.from_text(text)
                    self._last_packet = packet
                    self._packet_queue.put(packet)
                    logger.debug(
                        f"Received telemetry: mode={packet.energy_state}, flags=0x{packet.flags:02x}"
                    )
                except Exception as e:
                    logger.warning(f"Failed to parse telemetry: {e}")
            else:
                logger.debug(f"Received debug message: {line[:50]}")

    def _handle_disconnect(self):
        if self._state == ConnectionState.RECONNECTING:
            return
        self._state = ConnectionState.DISCONNECTED
        logger.warning("Connection lost, attempting reconnection...")
        self._start_reconnect()

    def _start_reconnect(self):
        self._state = ConnectionState.RECONNECTING
        self._reconnect_event.clear()
        self._reconnect_thread = threading.Thread(target=self._reconnect_loop, daemon=True)
        self._reconnect_thread.start()

    def _reconnect_loop(self):
        max_attempts = 10
        for attempt in range(max_attempts):
            if self._reconnect_event.is_set():
                break
            logger.info(f"Reconnection attempt {attempt + 1}/{max_attempts}")
            if self.connect():
                return
            time.sleep(2.0)
        logger.error("Failed to reconnect after max attempts")
        self._state = ConnectionState.DISCONNECTED

    @property
    def is_connected(self) -> bool:
        return bool(
            self._state == ConnectionState.CONNECTED
            and self._serial is not None
            and self._serial.is_open
        )

    def send_command(self, cmd: bytes) -> bool:
        if not self.is_connected:
            logger.error("Cannot send command: not connected")
            return False
        assert self._serial is not None
        try:
            self._serial.write(cmd)
            self._serial.flush()
            logger.debug(f"Sent command: {cmd!r}")
            return True
        except serial.SerialException as e:
            logger.error(f"Failed to send command: {e}")
            self._handle_disconnect()
            return False

    def send_command_binary(
        self, cmd_id: BinaryCommandId, param: int = 0, data: bytes = b"", wait_ack: bool = True
    ) -> bool:
        """Send a binary command with optional ACK wait."""
        if not self.is_connected:
            logger.error("Cannot send command: not connected")
            return False
        assert self._serial is not None

        try:
            cmd = CommandPacket(cmd_id=cmd_id, param=param, data=data)
            packet = BinaryPacket(
                seq=self._next_binary_seq(), ptype=PacketType.COMMAND, payload=cmd.encode()
            )
            encoded = packet.encode()
            self._serial.write(encoded)
            self._serial.flush()
            logger.debug(f"Sent binary command: cmd={cmd_id}, seq={packet.seq}")

            if wait_ack:
                return self._wait_for_ack(packet.seq)

            return True

        except serial.SerialException as e:
            logger.error(f"Failed to send binary command: {e}")
            self._handle_disconnect()
            return False
        except Exception as e:
            logger.error(f"Binary command error: {e}")
            return False

    def _next_binary_seq(self) -> int:
        seq = self._binary_seq
        self._binary_seq = (self._binary_seq + 1) & 0xFF
        return seq

    def _wait_for_ack(self, seq: int, timeout_ms: int = 1000) -> bool:
        """Wait for ACK response."""
        start_time = time.time()
        max_time = start_time + timeout_ms / 1000.0

        while time.time() < max_time:
            while b"\n" in self._buffer:
                line, self._buffer = self._buffer.split(b"\n", 1)
                line = line.strip()

                if line.startswith(b"\xeb") or line.startswith(b"ACK"):
                    try:
                        if line.startswith(b"\xeb"):
                            packet = BinaryPacket.decode(line)
                            if packet and packet.ptype == PacketType.ACK:
                                ack = AckPacket.decode(packet.payload)
                                if ack.acked_seq == seq:
                                    return ack.status == 0
                        elif b"ACK" in line:
                            parts = line.split()
                            if len(parts) >= 2:
                                ack_seq = int(parts[1])
                                if ack_seq == seq:
                                    return True
                    except Exception:
                        pass

            time.sleep(0.01)

        logger.warning(f"ACK timeout for seq={seq}")
        return False

    def send_mode(self, mode: FlightMode) -> bool:
        if self.use_binary_protocol:
            binary_mode = BinaryFlightMode(mode)
            return self.send_command_binary(BinaryCommandId.CMD_SET_MODE, param=binary_mode)
        cmd = CommandBuilder.set_mode(mode)
        return self.send_command(cmd)

    def send_mode_binary(self, mode: BinaryFlightMode) -> bool:
        """Send mode command in binary protocol."""
        return self.send_command_binary(BinaryCommandId.CMD_SET_MODE, param=mode)

    def send_reboot(self) -> bool:
        if self.use_binary_protocol:
            return self.send_command_binary(BinaryCommandId.CMD_REBOOT)
        cmd = CommandBuilder.reboot()
        return self.send_command(cmd)

    def send_echo_binary(self, message: str = "ping") -> bool:
        """Send echo command in binary protocol."""
        return self.send_command_binary(BinaryCommandId.CMD_ECHO, data=message.encode()[:32])

    def send_payload_capture_binary(self, enable: bool = True) -> bool:
        """Send payload capture command in binary protocol."""
        return self.send_command_binary(
            BinaryCommandId.CMD_PAYLOAD_CAPTURE, param=1 if enable else 0
        )

    def get_packet(self, timeout: float = 1.0) -> Optional[TextTelemetryPacket]:
        try:
            return self._packet_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    @property
    def last_packet(self) -> Optional[Union[TextTelemetryPacket, BinaryTelemetryPacket]]:
        return self._last_packet

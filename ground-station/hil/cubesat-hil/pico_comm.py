import logging
import os
import queue
import struct
import serial
import serial.tools.list_ports
import threading
import time
from typing import List, Optional

from protocol import TelemetryPacket, CommandBuilder, CmdId, FlightMode

logger = logging.getLogger(__name__)


class ConnectionState:
    DISCONNECTED = "disconnected"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"


class PicoComm:
    def __init__(self, port: str = None, baudrate: int = 115200):
        self.port = port
        self.baudrate = baudrate
        self._serial: Optional[serial.Serial] = None
        self._state = ConnectionState.DISCONNECTED
        self._packet_queue: queue.Queue = queue.Queue()
        self._read_thread: Optional[threading.Thread] = None
        self._running = False
        self._buffer = b""
        self._last_packet: Optional[TelemetryPacket] = None
        self._reconnect_thread: Optional[threading.Thread] = None
        self._reconnect_event = threading.Event()

    @staticmethod
    def find_ports() -> List[str]:
        ports = serial.tools.list_ports.comports()
        result = []
        for p in ports:
            device = p.device
            if any(x in device.lower() for x in ['usb', 'usbserial', 'slab', 'tty', 'com']):
                result.append(device)
        logger.info(f"Available ports: {result}")
        return result

    def _auto_detect_port(self) -> Optional[str]:
        ports = self.find_ports()
        if not ports:
            return None
        
        # Prioritize USB modem ports (Pico) over Bluetooth
        for p in ports:
            if 'usbmodem' in p.lower():
                return p
        
        # If no USB modem found, skip Bluetooth
        for p in ports:
            if 'bluetooth' not in p.lower():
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
            self._start_read_thread()
            logger.info(f"Connected to Pico on {target_port}")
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
                    self._buffer += data
                    self._process_buffer()
            except serial.SerialException as e:
                logger.error(f"Read error: {e}")
                if self._running:
                    self._handle_disconnect()
                break
            time.sleep(0.01)

    def _process_buffer(self):
        # Process text lines from the buffer
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue
            if line.startswith(b"[telemetry]"):
                try:
                    text = line.decode('utf-8', errors='ignore')
                    packet = TelemetryPacket.from_text(text)
                    self._last_packet = packet
                    self._packet_queue.put(packet)
                    logger.debug(f"Received telemetry: mode={packet.energy_state}, flags=0x{packet.flags:02x}")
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
        return self._state == ConnectionState.CONNECTED and self._serial and self._serial.is_open

    def send_command(self, cmd: bytes) -> bool:
        if not self.is_connected:
            logger.error("Cannot send command: not connected")
            return False
        try:
            self._serial.write(cmd)
            self._serial.flush()
            logger.debug(f"Sent command: {cmd!r}")
            return True
        except serial.SerialException as e:
            logger.error(f"Failed to send command: {e}")
            self._handle_disconnect()
            return False

    def send_mode(self, mode: FlightMode) -> bool:
        cmd = CommandBuilder.set_mode(mode)
        return self.send_command(cmd)

    def send_reboot(self) -> bool:
        cmd = CommandBuilder.reboot()
        return self.send_command(cmd)

    def get_packet(self, timeout: float = 1.0) -> Optional[TelemetryPacket]:
        try:
            return self._packet_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    @property
    def last_packet(self) -> Optional[TelemetryPacket]:
        return self._last_packet

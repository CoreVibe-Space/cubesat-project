#!/usr/bin/env python3
"""
Realtime HIL Simulator - integrates real satellite data with the simulator.

Usage:
    # With real satellite (Ground Station format)
    python realtime_hil.py --gs --port /dev/cu.usbserial-1120 --duration 30

    # With simulated data (for testing)
    python realtime_hil.py --mock --duration 30

    # Publish to broker for visualizer
    python realtime_hil.py --gs --port /dev/cu.usbserial-1120 --publish
"""

import argparse
import time
import json
import sys
import os
import numpy as np
from datetime import datetime
from typing import Optional
from enum import Enum
import re
import serial
import socket
from dataclasses import dataclass, field

# Add cubesat-hil path for gps_hybrid import
_HIL_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "hil", "cubesat-hil")
if os.path.isdir(_HIL_PATH) and _HIL_PATH not in sys.path:
    sys.path.insert(0, _HIL_PATH)
from gps_hybrid import GpsHybrid
from protocol_hc12 import lipo_1s_soc_percent
from secure_link import (
    MSG_RESPONSE,
    MSG_TELEMETRY,
    SecureLinkSession,
    decode_telemetry_payload,
)


class FusionMode(Enum):
    """Fusion mode for combining real data with simulation."""

    INITIALIZATION = "init"  # Use real data as initial condition only
    SYNC = "sync"  # Periodic state correction
    COMPARE = "compare"  # No correction - for validation


@dataclass
class RealtimeData:
    timestamp_ms: int = 0
    attitude_rad: np.ndarray = field(default_factory=lambda: np.zeros(3))
    rates_rad_s: np.ndarray = field(default_factory=lambda: np.zeros(3))
    temp_valid: bool = False
    imu_valid: bool = False
    gps_valid: bool = False
    gps_lat: float = 0.0
    gps_lon: float = 0.0
    gps_alt: float = 0.0
    gps_satellites: int = 0
    flags: int = 0
    received: bool = False

    # Extended telemetry
    temp: float = 25.0
    humidity: float = 0.0
    lux: float = 0.0
    sun_x: float = 0.0
    sun_y: float = 0.0
    voltage: int = 0
    current: int = 0
    power: int = 0
    solar_current: int = 0
    solar_voltage_mv: int = 0
    solar_power_mw: int = 0
    battery_mv: int = 0
    battery_soc: float = 0.0
    obc_battery_soc: float = 0.0
    mode: int = 0
    energy_state: int = 0  # 0=NOMINAL, 1=LOW, 2=CRITICAL, 3=EMERGENCY (from flags bits 5-7)


def find_usb_serial_port(preferred_port: str) -> Optional[str]:
    """Find a usable USB serial port when the preferred port is unavailable."""
    if preferred_port and os.path.exists(preferred_port):
        return preferred_port

    try:
        import serial.tools.list_ports

        ports = list(serial.tools.list_ports.comports())
    except Exception:
        return preferred_port

    usb_ports = []
    for p in ports:
        device = getattr(p, "device", None)
        if not device:
            continue
        name = device.lower()
        if any(
            tok in name
            for tok in ("usbserial", "usbmodem", "ttyusb", "ttyacm", "cu.usbserial", "cu.usbmodem")
        ):
            usb_ports.append(device)

    if usb_ports:
        return usb_ports[0]
    if ports:
        return getattr(ports[0], "device", preferred_port)
    return preferred_port


class BrokerPublisher:
    """Publishes telemetry to the message broker."""

    def __init__(self, host: str = "127.0.0.1", port: int = 5555):
        self.host = host
        self.port = port
        self._socket: Optional[socket.socket] = None
        self._connected = False
        self._ever_connected = False
        self._last_reconnect_attempt = 0.0
        self._recv_buffer = b""
        self._command_queue: list[str] = []
        self._orbital_buffer = b""
        self._sim_latitude = -34.6
        self._sim_longitude = -58.4
        self._sim_altitude = 400.0

    def connect(self) -> bool:
        try:
            if self._socket:
                try:
                    self._socket.close()
                except Exception:
                    pass
            self._recv_buffer = b""
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._socket.connect((self.host, self.port))
            self._socket.settimeout(0.1)  # Low timeout for non-blocking feel

            register_msg = {"type": "REGISTER", "component_type": "realtime_hil"}
            self._send(register_msg)

            subscribe_msg = {"type": "SUBSCRIBE", "topic": "telemetry"}
            self._send(subscribe_msg)

            orbital_msg = {"type": "SUBSCRIBE", "topic": "orbital_state"}
            self._send(orbital_msg)

            # Subscribe to commands from dashboard
            command_msg = {"type": "SUBSCRIBE", "topic": "commands"}
            self._send(command_msg)

            self._connected = True
            self._ever_connected = True
            print(f"[Broker] Connected to {self.host}:{self.port}")
            return True
        except Exception as e:
            print(f"[Broker] Connection failed: {e}")
            return False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def _maybe_reconnect(self) -> None:
        """Attempt to reconnect after an established broker connection was lost."""
        if not self._ever_connected:
            return
        now = time.time()
        if now - self._last_reconnect_attempt < 5.0:
            return
        self._last_reconnect_attempt = now
        print("[Broker] Connection lost, reconnecting...")
        self.connect()

    def get_command(self) -> Optional[str]:
        """Check for incoming commands from the broker."""
        if self._command_queue:
            return self._command_queue.pop(0)

        if not self._socket or not self._connected:
            self._maybe_reconnect()
            return None

        try:
            # Check for data without blocking too long
            import select

            ready = select.select([self._socket], [], [], 0)
            if not ready[0]:
                return None

            data = self._socket.recv(4096)
            if not data:
                self._connected = False
                return None

            self._recv_buffer += data
            while b"\n" in self._recv_buffer:
                raw_line, self._recv_buffer = self._recv_buffer.split(b"\n", 1)
                if not raw_line.strip():
                    continue
                try:
                    msg = json.loads(raw_line.decode())
                except (ValueError, UnicodeDecodeError):
                    continue

                msg_type = msg.get("type")
                if msg_type == "PUBLISH" and msg.get("topic") == "commands":
                    command = msg.get("data")
                    if command is not None:
                        self._command_queue.append(command)
                elif msg_type == "HEARTBEAT":
                    # Reply to broker heartbeats so the client is not considered stale.
                    self._send({"type": "HEARTBEAT"})

            if self._command_queue:
                return self._command_queue.pop(0)
        except Exception:
            pass
        return None

    def _send(self, msg: dict) -> None:
        if self._socket:
            try:
                data = json.dumps(msg).encode() + b"\n"
                self._socket.sendall(data)
            except Exception:
                pass

    def publish_response(self, response_text: str) -> None:
        """Publish a command response text to the broker."""
        if not self._connected:
            return

        msg = {"type": "PUBLISH", "topic": "command_responses", "data": response_text}
        self._send(msg)

    def publish(
        self,
        real_data: RealtimeData,
        sim_euler_deg: np.ndarray,
        t: float,
        obc_state: str = "NOMINAL",
        gps_lat: Optional[float] = None,
        gps_lon: Optional[float] = None,
        use_gps: bool = True,
        solar_mA: int = 0,
    ) -> None:
        """Publish telemetry to broker."""
        if not self._connected:
            return

        # Use REAL OBC attitude for published telemetry, not sim_euler_deg.
        # sim_euler_deg decays over time (fusion mode) and is only for the 3D viewer.
        real_euler_deg = real_data.attitude_rad * 180.0 / np.pi

        msg = {
            "type": "PUBLISH",
            "topic": "telemetry",
            "data": {
                "obc_state": obc_state,
                "uptime": t,
                "cpu_usage": 10.0,
                "memory_usage": 50.0,
                "roll": float(real_euler_deg[0]),
                "pitch": float(real_euler_deg[1]),
                "yaw": float(real_euler_deg[2]),
                "real": (
                    {
                        "timestamp_ms": real_data.timestamp_ms,
                        "attitude_rad": real_data.attitude_rad.tolist(),
                        "rates_rad_s": real_data.rates_rad_s.tolist(),
                        "flags": real_data.flags,
                        "gps_valid": real_data.gps_valid,
                        "gps_lat": real_data.gps_lat,
                        "gps_lon": real_data.gps_lon,
                        "gps_alt": real_data.gps_alt,
                        "gps_satellites": real_data.gps_satellites,
                        "temp": real_data.temp,
                        "humidity": real_data.humidity,
                        "lux": real_data.lux,
                        "sun_x": real_data.sun_x,
                        "sun_y": real_data.sun_y,
                        "voltage": real_data.voltage,
                        "current": real_data.current,
                        "power": real_data.power,
                        "battery_mv": real_data.battery_mv,
                        "solar_voltage_mv": real_data.solar_voltage_mv,
                        "solar_current_ma": real_data.solar_current,
                        "solar_power_mw": real_data.solar_power_mw,
                        "battery_soc": real_data.battery_soc if real_data else 0.0,
                        "obc_battery_soc": real_data.obc_battery_soc if real_data else 0.0,
                        "mode": real_data.mode,
                        "energy_state": real_data.energy_state,
                    }
                    if real_data
                    else None
                ),
                "error_count": 0,
                "command_count": 0,
                "packet_id": int(t * 10) % 1000,
            },
        }

        self._send(msg)

        if use_gps and gps_lat is not None and gps_lon is not None:
            orbital_msg = {
                "type": "PUBLISH",
                "topic": "orbital_state",
                "data": {
                    "latitude": gps_lat,
                    "longitude": gps_lon,
                    "altitude": 400.0,
                    "velocity": 7.6,
                    "simulation_time": t,
                    "roll": float(real_euler_deg[0]),
                    "pitch": float(real_euler_deg[1]),
                    "yaw": float(real_euler_deg[2]),
                    "source": "gps",
                },
            }
            self._send(orbital_msg)

    def get_orbital_state(self) -> Optional[dict]:
        """Get latest orbital state from broker."""
        if not self._connected or self._socket is None:
            return None

        try:
            self._socket.setblocking(False)
            while True:
                try:
                    data = self._socket.recv(4096)
                    if not data:
                        break
                    self._orbital_buffer += data

                    while b"\n" in self._orbital_buffer:
                        line, self._orbital_buffer = self._orbital_buffer.split(b"\n", 1)
                        try:
                            msg = json.loads(line.decode())
                            if msg.get("topic") == "orbital_state":
                                return msg.get("data", msg)
                        except (ValueError, UnicodeDecodeError):
                            continue
                except BlockingIOError:
                    break
        except Exception:
            pass

        return None

    def close(self) -> None:
        if self._socket:
            self._socket.close()
            self._connected = False


class SatelliteLinkBase:
    """Base class for satellite communication handlers."""

    def connect(self) -> bool:
        raise NotImplementedError

    def start(self):
        pass

    def stop(self):
        pass

    def get_latest(self) -> Optional[RealtimeData]:
        raise NotImplementedError

    def get_responses(self) -> list[str]:
        """Get any non-telemetry responses from the satellite."""
        return []

    def send_command(self, command: str) -> bool:
        """Send a command string to the satellite."""
        return False

    @property
    def is_connected(self) -> bool:
        return False


# Timings for the GS Arduino MCU handshake (opening the serial port resets it).
SL1_ARDUINO_BOOT_DELAY_S = 1.8
SL1_BRIDGE_SETTLE_S = 0.3

# Local help for Secure Link v1 mode: when SL1 is ready the OBC ignores legacy
# text commands, and the CSP command registry has no HELP id. The GS answers
# HELP itself so the dashboard command console still lists what it can send.
SL1_HELP_TEXT = (
    "[CMD] SL1 commands: STATUS | FAULTS | GPS | GPSSTATS | TELEMETRY_REQ | "
    "ECHO <text> | MODE=<0-5|BOOT|SAFE|DETUMBLE|NOMINAL|DIAGNOSTIC|PAYLOAD> | "
    "LOG [n] | DEPLOY | RESETGPS | REBOOT | "
    "RW_TEST <axis 1-3> <cmd -1..1> | RW_TEST STOP"
)


class GroundStationLink(SatelliteLinkBase):
    """
    Communication handler for Ground Station text format.
    Format: Mode=0 Roll=-1.40 Pitch=0.60 Yaw=-1.30 IMU=OK Temp=OK Energy=0 GPS=NO FIX
    """

    STALE_TIMEOUT_S = 5.0
    RECONNECT_INTERVAL_S = 5.0

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        sl1_keystore: Optional[str] = None,
        sl1_state: Optional[str] = None,
        sl1_bridge: bool = True,
    ):
        self.port = port
        self.baudrate = baudrate
        self._ser: Optional[serial.Serial] = None
        self._latest_data = RealtimeData()
        self._buffer = b""
        self._responses: list[str] = []
        self._last_rx_time: Optional[float] = None
        self._last_reconnect_time = 0.0
        self._stale_reported = False
        self._needs_reopen = False
        self._port_identity: Optional[int] = None
        self._sl1_keystore = sl1_keystore
        self._sl1_state = sl1_state
        self._sl1_bridge = sl1_bridge
        self._sl1_session: Optional[SecureLinkSession] = None
        self._sl1_error: Optional[str] = None

    def _sl1_configured(self) -> bool:
        return bool(self._sl1_keystore and self._sl1_state)

    def connect(self) -> bool:
        try:
            self._ser = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.1,
            )
            self._port_identity = self._read_port_identity()
            return True
        except serial.SerialException as e:
            print(f"[GS] Connection error: {e}", file=sys.stderr)
            if not getattr(self, "_tried_fallback", False):
                self._tried_fallback = True
                fallback = find_usb_serial_port(self.port)
                if fallback and fallback != self.port:
                    print(f"[GS] Retrying with fallback USB port: {fallback}", file=sys.stderr)
                    self.port = fallback
                    return self.connect()
            return False

    def stop(self):
        if self._ser and self._ser.is_open:
            self._ser.close()

    def _reconnect(self) -> bool:
        """Close the dead handle and reopen the serial port once."""
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
        if self.connect():
            self.start()
            print(f"[GS] Serial port reopened on {self.port}", file=sys.stderr)
            return True
        return False

    def _read_port_identity(self) -> Optional[int]:
        """Return the current device node identity, or None when it is absent."""
        try:
            return os.stat(self.port).st_rdev
        except OSError:
            return None

    def _handle_alive(self) -> bool:
        """Best-effort check that the open handle still maps to a live tty."""
        if self._ser is None:
            return False
        try:
            fd = self._ser.fileno()
        except Exception:
            return False
        if not isinstance(fd, int) or fd < 0:
            return False
        try:
            import termios
        except Exception:
            return True
        try:
            termios.tcgetattr(fd)
            return True
        except Exception:
            return False

    def _report_stale_and_maybe_reconnect(self, now: float) -> None:
        """Warn once per outage; reopen only after a disappeared port returns.

        Reopening a serial port toggles DTR and resets the GS MCU, so a brief
        silence on a live port must not trigger a reconnect loop. A live handle
        recovers by itself as soon as telemetry resumes; only a port that went
        away and came back (or a handle that raised on read) is reopened.
        """
        if not self._stale_reported:
            print(
                f"[GS] Link stale: no telemetry for >{self.STALE_TIMEOUT_S:.0f}s",
                file=sys.stderr,
            )
            self._stale_reported = True
        port_identity = self._read_port_identity()
        if port_identity is None:
            self._needs_reopen = True
            return
        if self._port_identity is not None and port_identity != self._port_identity:
            self._needs_reopen = True
        if not self._handle_alive():
            self._needs_reopen = True
        if not self._needs_reopen:
            return
        if now - self._last_reconnect_time >= self.RECONNECT_INTERVAL_S:
            self._last_reconnect_time = now
            if self._reconnect():
                self._needs_reopen = False

    def start(self):
        """Initialize the link: SL1 session (or legacy GS MCU JSON format)."""
        if self._sl1_configured():
            self._init_sl1()
            return
        self._start_legacy()

    def _init_sl1(self) -> None:
        if not self._ser or not self._ser.is_open:
            if self._sl1_error is None:
                self._sl1_error = "serial port not open"
            return
        import time as _time

        from sl1_keystore import Keystore

        if not self._sl1_keystore or not self._sl1_state:
            self._sl1_error = "SL1 keystore/state paths are not configured"
            return
        try:
            keystore = Keystore.load(self._sl1_keystore)
            session = SecureLinkSession(keystore, self._sl1_state)
        except Exception as exc:  # fail closed: no legacy fallback
            self._sl1_session = None
            self._sl1_error = str(exc)
            print(f"[GS] SL1 init failed (fail closed): {exc}", file=sys.stderr)
            return
        self._sl1_session = session

        if self._sl1_bridge:
            # Opening the serial port resets the Arduino Nano; wait for the
            # sketch to boot before sending BRIDGE, otherwise the command is
            # lost and the sketch stays in legacy text mode.
            _time.sleep(SL1_ARDUINO_BOOT_DELAY_S)
            try:
                while self._ser.in_waiting:
                    self._ser.read(self._ser.in_waiting)
            except Exception:
                pass
            # Arduino sketch BRIDGE mode: raw Serial <-> HC-12 passthrough.
            self._ser.write(b"BRIDGE\r\n")
            _time.sleep(SL1_BRIDGE_SETTLE_S)
            try:
                while self._ser.in_waiting:
                    self._ser.read(self._ser.in_waiting)
            except Exception:
                pass

        print(
            f"[GS] SL1 session ready (sat={keystore.sat_id}, " f"tx_boot_id={session.tx_boot_id})"
        )

    def _start_legacy(self):
        """Initialize the GS MCU: wait for boot, then set JSON telemetry format.

        The GS MCU (Arduino + HC-12) boots and prints a help menu, then
        automatically starts forwarding OBC radio packets to serial. We only
        need to switch telemetry format to JSON — no CAPTURE command needed
        (that's for the camera payload, not telemetry).
        """
        if not self._ser or not self._ser.is_open:
            return

        import time as _time

        # Wait for GS MCU to finish booting (menu text appears after ~2s)
        # Poll until we see data or timeout after 5s
        boot_timeout = 5.0
        boot_start = _time.monotonic()
        while _time.monotonic() - boot_start < boot_timeout:
            if self._ser.in_waiting:
                # Drain the boot menu
                self._ser.read(self._ser.in_waiting)
                _time.sleep(0.2)  # Give it a moment for more menu text
                while self._ser.in_waiting:
                    self._ser.read(self._ser.in_waiting)
                break
            _time.sleep(0.25)

        # Small pause before sending commands
        _time.sleep(0.3)

        # Switch OBC to JSON format so telemetry arrives as clean [JSON] lines
        self._ser.write(b"TLMFMT=JSON\r\n")
        _time.sleep(0.2)

        # Drain command echo responses
        try:
            while self._ser.in_waiting:
                self._ser.read(self._ser.in_waiting)
        except Exception:
            pass

        print("[GS] Init complete (TLMFMT=JSON)")

    @staticmethod
    def _encode_sl1_command(command) -> bytes:
        """Translate a HIL command string (or raw bytes) to an SL1 command payload."""
        if isinstance(command, (bytes, bytearray)):
            payload = bytes(command)
            if not (1 <= len(payload) <= 224):
                raise ValueError("raw command payload must be 1..224 bytes")
            return payload
        text = str(command).strip()
        if not text:
            raise ValueError("empty command")
        upper = text.upper()
        if upper == "STATUS":
            return bytes([6])
        if upper == "FAULTS":
            return bytes([7])
        if upper in ("GPS", "GPSSTATS"):
            return bytes([5])
        if upper in ("TELEMETRY", "TELEMETRY_REQ"):
            return bytes([8])
        if upper == "REBOOT":
            return bytes([2])
        if upper == "DEPLOY":
            return bytes([13])
        if upper == "RESETGPS":
            return bytes([11])
        if upper.startswith("ECHO"):
            rest = text[4:].lstrip()
            return bytes([1]) + rest.encode("ascii", errors="ignore")
        if upper.startswith("MODE=") or upper.startswith("MODE "):
            value = text[5:].strip().upper()
            modes = {
                "BOOT": 0,
                "SAFE": 1,
                "DETUMBLE": 2,
                "NOMINAL": 3,
                "DIAGNOSTIC": 4,
                "DIAG": 4,
                "PAYLOAD": 5,
            }
            if value in modes:
                mode = modes[value]
            else:
                try:
                    mode = int(value)
                except ValueError as exc:
                    raise ValueError(f"invalid MODE value: {value}") from exc
            if not (0 <= mode <= 5):
                raise ValueError(f"MODE out of range: {mode}")
            return bytes([3, mode])
        if upper.startswith("LOG"):
            parts = text.split()
            count = int(parts[1]) if len(parts) > 1 else 8
            if not (1 <= count <= 16):
                raise ValueError("LOG count out of range (1..16)")
            return bytes([9, count])
        if upper.startswith("RW_TEST"):
            parts = text.split()
            if len(parts) == 2 and parts[1].upper() == "STOP":
                return bytes([26, 0, 0])
            if len(parts) != 3:
                raise ValueError("RW_TEST requires <axis 1-3> <cmd -1..1> or STOP")
            try:
                axis = int(parts[1])
                rw_cmd = float(parts[2])
            except ValueError as exc:
                raise ValueError("RW_TEST requires <axis 1-3> <cmd -1..1> or STOP") from exc
            if not (1 <= axis <= 3):
                raise ValueError("RW_TEST axis out of range (1..3)")
            if not (-1.0 <= rw_cmd <= 1.0):
                raise ValueError("RW_TEST command out of range (-1..1)")
            percent = max(-100, min(100, int(round(rw_cmd * 100))))
            return bytes([26, axis, percent & 0xFF])
        raise ValueError(f"unsupported SL1 command: {text}")

    def _send_command_sl1(self, command) -> bool:
        if not self._ser or not self._ser.is_open or self._sl1_session is None:
            return False
        if isinstance(command, str) and command.strip().upper() == "HELP":
            self._append_response(SL1_HELP_TEXT)
            return True
        try:
            payload = self._encode_sl1_command(command)
        except ValueError as exc:
            self._append_response(f"[CMD] SL1 error: {exc} (send HELP)")
            print(f"[GS] SL1 send error: {exc}", file=sys.stderr)
            return False
        try:
            frame = self._sl1_session.encode_command_kiss(payload)
            self._ser.write(frame)
            label = command if isinstance(command, str) else f"raw[{len(payload)}]"
            print(f"[GS] SL1 command sent: {label}")
            return True
        except Exception as exc:
            print(f"[GS] SL1 send error: {exc}", file=sys.stderr)
            return False

    def send_command(self, command: str) -> bool:
        """Send command to Ground Station serial port."""
        if self._sl1_configured():
            return self._send_command_sl1(command)
        if self._ser and self._ser.is_open:
            try:
                # Add newline as expected by OBC
                full_cmd = command.strip() + "\n"
                self._ser.write(full_cmd.encode())
                print(f"[GS] Command sent: {command}")
                return True
            except Exception as e:
                print(f"[GS] Error sending command: {e}")
        return False

    @staticmethod
    def _fix_hc12_json(raw: str) -> str:
        """Fix non-standard HC12 JSON (unquoted keys, flat arrays) to valid JSON.

        OBC firmware sometimes sends pseudo-JSON like:
          {ts:3952791,m:3,a:-0.0,0.0,2.1,...}
        instead of proper:
          {"ts":3952791,"m":3,"a":[-0.0,0.0,2.1],...}
        """
        import re as _re

        # 1. Quote all unquoted keys (word characters before colon)
        fixed = _re.sub(r"([{,]\s*)(\w+)(\s*:)", r'\1"\2"\3', raw)

        # 2. Wrap known multi-value fields in brackets
        known_arrays = ["a", "g", "p", "sp"]
        for key in known_arrays:
            # "key":val1,val2,val3,... followed by next "key": or }
            pattern = (
                r'"' + key + r'":'
                r"([^,]+),([^,]+),([^,]+)"  # at least 3 values
                r'(?=,?\s*"\w+":|\})'  # next key or end
            )
            fixed = _re.sub(pattern, r'"' + key + r'":[\1,\2,\3]', fixed)

        # 3. Quote CRC hex value (c:FA → "c":"FA")
        fixed = _re.sub(r'("c"\s*:\s*)([A-Fa-f0-9]+)', r'\1"\2"', fixed)

        return fixed

    def _parse_json_payload(self, payload: dict) -> Optional[RealtimeData]:
        """Extract RealtimeData from a parsed JSON dict."""
        data = RealtimeData()
        data.timestamp_ms = payload.get("ts", int(time.time() * 1000))

        # attitude in radians (roll, pitch, yaw)
        att = payload.get("a", [0, 0, 0])
        if isinstance(att, (list, tuple)):
            data.attitude_rad = np.array([float(att[0]), float(att[1]), float(att[2])])
        else:
            data.attitude_rad = np.zeros(3)
        data.rates_rad_s = np.zeros(3)

        data.flags = int(payload.get("f", 0))
        data.imu_valid = bool(data.flags & 0x01)
        data.temp_valid = "t" in payload
        data.energy_state = (data.flags >> 5) & 0x07  # bits 5-7

        # GPS: g=[lat,lon,alt], v=valid, s=satellites
        gps = payload.get("g", [0, 0, 0])
        if isinstance(gps, (list, tuple)):
            data.gps_lat = float(gps[0]) if len(gps) > 0 else 0.0
            data.gps_lon = float(gps[1]) if len(gps) > 1 else 0.0
            data.gps_alt = float(gps[2]) if len(gps) > 2 else 0.0
        data.gps_valid = int(payload.get("v", 0)) != 0
        data.gps_satellites = int(payload.get("s", 0))

        # Temperature, humidity, lux
        if "t" in payload:
            data.temp = float(payload["t"])
        if "h" in payload:
            data.humidity = float(payload["h"])
        if "l" in payload:
            data.lux = float(payload["l"])

        # Sun sensors
        if "sx" in payload:
            data.sun_x = float(payload["sx"])
        if "sy" in payload:
            data.sun_y = float(payload["sy"])

        # Power: p=[bus_mv, current_ma, power_mw], b=battery_mv (ADC0 raw)
        pwr = payload.get("p", [0, 0, 0])
        if isinstance(pwr, (list, tuple)):
            data.voltage = int(pwr[0]) if len(pwr) > 0 else 0
            data.current = int(pwr[1]) if len(pwr) > 1 else 0
            data.power = int(pwr[2]) if len(pwr) > 2 else 0
        data.battery_mv = int(payload.get("b", 0))

        # Solar: sp=[voltage_mv, current_ma, power_mw]
        sol = payload.get("sp", [0, 0, 0])
        if isinstance(sol, (list, tuple)):
            data.solar_voltage_mv = int(sol[0]) if len(sol) > 0 else 0
            data.solar_current = int(sol[1]) if len(sol) > 1 else 0
            data.solar_power_mw = int(sol[2]) if len(sol) > 2 else 0

        # Mode
        data.mode = int(payload.get("m", 0))

        # Solar current
        data.solar_current = int(payload.get("sol", 0))

        # Battery SoC (0-100% from HC12, convert to 0.0-1.0 float)
        data.battery_soc = float(payload.get("bat", 0)) / 100.0
        data.obc_battery_soc = data.battery_soc

        data.received = True
        return data

    def _parse_tlm_format(self, line: str) -> Optional[RealtimeData]:
        """Parse [TLM] text format from OBC firmware (default format).

        Format: [TLM] m=3 a=-0.0,0.0,2.1 t=25.0 h=45.0 l=100.0 r=12345678
                 f=0x12 g=19.88,-58.4,400.0 v=0 s=0 p=5000,250,1250 b=4100
                 sp=5200,100,500 sx=0.5 sy=0.5 c=FA
        """
        pattern = (
            r"\[TLM\]\s+"
            r"m=(\d+)\s+"  # mode
            r"a=([-\d.]+),([-\d.]+),([-\d.]+)\s+"  # attitude roll,pitch,yaw (rad)
            r"t=([-\d.]+)\s+"  # temperature
            r"h=([-\d.]+)\s+"  # humidity
            r"l=([-\d.]+)\s+"  # lux
            r"r=(\d+)\s+"  # rtc_timestamp
            r"f=(0x[0-9a-fA-F]+)\s+"  # flags (hex)
            r"g=([-\d.]+),([-\d.]+),([-\d.]+)\s+"  # gps_lat,gps_lon,gps_alt
            r"v=(\d+)\s+"  # gps_valid
            r"s=(\d+)\s+"  # gps_satellites
            r"p=(\d+),(\d+),(\d+)\s+"  # bus_mv,current_ma,power_mw
            r"b=(\d+)\s+"  # battery_mv
            r"sp=(\d+),(\d+),(\d+)\s+"  # solar_mv,solar_ma,solar_mw
            r"sx=([-\d.]+)\s+"  # sun_x
            r"sy=([-\d.]+)\s+"  # sun_y
            r"c=[0-9a-fA-F]{2}"  # CRC8 (ignored)
        )
        match = re.search(pattern, line)
        if not match:
            return None

        data = RealtimeData()
        g = match.groups()

        data.mode = int(g[0])  # m
        data.attitude_rad = np.array([float(g[1]), float(g[2]), float(g[3])])  # a
        data.rates_rad_s = np.zeros(3)
        data.temp = float(g[4])  # t
        data.humidity = float(g[5])  # h
        data.lux = float(g[6])  # l
        data.timestamp_ms = int(g[7])  # r (seconds from RTC; used as ms)

        data.flags = int(g[8], 16)  # f
        data.imu_valid = bool(data.flags & 0x01)
        data.temp_valid = bool(data.flags & 0x02)
        data.energy_state = (data.flags >> 5) & 0x07  # bits 5-7

        data.gps_lat = float(g[9])  # g: lat
        data.gps_lon = float(g[10])  # g: lon
        data.gps_alt = float(g[11])  # g: alt (m)
        data.gps_valid = int(g[12]) != 0  # v
        data.gps_satellites = int(g[13])  # s

        data.voltage = int(g[14])  # p: bus_voltage_mv
        data.current = int(g[15])  # p: current_ma
        data.power = int(g[16])  # p: power_mw
        data.battery_mv = int(g[17])  # b: battery_mv (ADC0 raw)
        soc = lipo_1s_soc_percent(data.battery_mv)
        if soc is not None:
            data.battery_soc = soc / 100.0
            data.obc_battery_soc = data.battery_soc

        data.solar_voltage_mv = int(g[18])  # sp: solar_voltage_mv
        data.solar_current = int(g[19])  # sp: solar_current_ma
        data.solar_power_mw = int(g[20])  # sp: solar_power_mw

        data.sun_x = float(g[21])  # sx
        data.sun_y = float(g[22])  # sy

        data.received = True
        return data

    def _parse_line(self, line: str) -> Optional[RealtimeData]:
        """Parse Ground Station format line (Text, HC12 JSON, or [telemetry])."""
        if "[JSON]" in line:
            idx = line.index("[JSON]")
            content = line[idx + 6 :]

            # Try 1: Standard JSON
            try:
                payload = json.loads(content)
                return self._parse_json_payload(payload)
            except json.JSONDecodeError:
                pass

            # Try 2: Fix non-standard JSON and re-parse
            try:
                fixed = self._fix_hc12_json(content)
                payload = json.loads(fixed)
                return self._parse_json_payload(payload)
            except (json.JSONDecodeError, Exception):
                pass

        if line.startswith("[telemetry]"):
            try:
                data = RealtimeData()
                data.timestamp_ms = int(time.time() * 1000)

                att_match = re.search(r"att=\[([^\]]+)\]", line)
                if att_match:
                    att_vals = [float(x) for x in att_match.group(1).split(",")]
                    data.attitude_rad = np.array(att_vals)
                else:
                    data.attitude_rad = np.zeros(3)

                data.rates_rad_s = np.zeros(3)

                flags_match = re.search(r"flags=(0x[0-9a-fA-F]+)", line)
                flags = int(flags_match.group(1), 16) if flags_match else 0
                data.flags = flags
                data.imu_valid = bool(flags & 0x01)
                data.temp_valid = bool(flags & 0x02)
                data.energy_state = (flags >> 5) & 0x07  # bits 5-7

                data.received = True
                return data
            except Exception:
                pass

        if "[TLM]" in line or line.startswith("[TLM]"):
            try:
                parsed = self._parse_tlm_format(line)
                if parsed and parsed.received:
                    return parsed
            except Exception:
                pass

        try:
            roll_match = re.search(r"Roll=([-\d.]+)", line)
            pitch_match = re.search(r"Pitch=([-\d.]+)", line)
            yaw_match = re.search(r"Yaw=([-\d.]+)", line)

            if roll_match and pitch_match and yaw_match:
                data = RealtimeData()

                # Extract RTC timestamp if present (Unix seconds from OBC)
                rtc_match = re.search(r"RTC=(\d+)", line)
                if rtc_match:
                    # RTC is Unix seconds - store as timestamp_ms (bridge expects seconds)
                    data.timestamp_ms = int(rtc_match.group(1))
                else:
                    data.timestamp_ms = int(time.time() * 1000)  # ms from boot as fallback

                data.attitude_rad = np.array(
                    [
                        float(roll_match.group(1)) * np.pi / 180.0,  # Degrees to radians
                        float(pitch_match.group(1)) * np.pi / 180.0,  # Degrees to radians
                        float(yaw_match.group(1)) * np.pi / 180.0,  # Degrees to radians
                    ]
                )
                data.rates_rad_s = np.array([0.0, 0.0, 0.0])

                data.imu_valid = "IMU=OK" in line
                data.temp_valid = "Temp=" in line
                data.flags = 0x01 if data.imu_valid else 0x00

                mode_match = re.search(r"Mode=(\d+)", line)
                if mode_match:
                    data.mode = int(mode_match.group(1))

                temp_match = re.search(r"Temp=([-\d.]+)C?", line)
                if temp_match:
                    data.temp = float(temp_match.group(1))
                    data.temp_valid = True

                hum_match = re.search(r"Hum=([-\d.]+)%?", line)
                if hum_match:
                    data.humidity = float(hum_match.group(1))

                lux_match = re.search(r"Lux=([-\d.]+)", line)
                if lux_match:
                    data.lux = float(lux_match.group(1))

                sun_match = re.search(r"Sun=\[([-\d.]+),([-\d.]+)\]", line)
                if sun_match:
                    data.sun_x = float(sun_match.group(1))
                    data.sun_y = float(sun_match.group(2))

                v_match = re.search(r"V=([-\d]+)mV", line)
                if v_match:
                    data.voltage = int(v_match.group(1))

                i_match = re.search(r"I=([-\d]+)mA", line)
                if i_match:
                    data.current = int(i_match.group(1))

                p_match = re.search(r"P=([-\d]+)mW", line)
                if p_match:
                    data.power = int(p_match.group(1))

                sol_match = re.search(r"Sol=([-\d]+)mA", line)
                if sol_match:
                    data.solar_current = int(sol_match.group(1))

                gps_lat_match = re.search(r"gps_lat=([-\d.]+)", line) or re.search(
                    r"\bLat=([-\d.]+)", line
                )
                gps_lon_match = re.search(r"gps_lon=([-\d.]+)", line) or re.search(
                    r"\bLon=([-\d.]+)", line
                )
                gps_fix = "GPS=OK" in line or "GPS=FIX" in line or "GPS=FIXED" in line

                if gps_lat_match and gps_lon_match and gps_fix:
                    data.gps_valid = True
                    data.gps_lat = float(gps_lat_match.group(1))
                    data.gps_lon = float(gps_lon_match.group(1))

                alt_match = re.search(r"\bAlt=([-\d.]+)", line)
                if data.gps_valid and alt_match:
                    data.gps_alt = float(alt_match.group(1))

                sats_match = re.search(r"\bSats=(\d+)", line)
                if sats_match:
                    data.gps_satellites = int(sats_match.group(1))

                bat_match = re.search(r"\bBat=([-\d]+)mV", line)
                if bat_match:
                    data.battery_mv = int(bat_match.group(1))
                    soc = lipo_1s_soc_percent(data.battery_mv)
                    if soc is not None:
                        data.battery_soc = soc / 100.0
                    data.obc_battery_soc = data.battery_soc

                solar_v_match = re.search(r"\bSolarV=([-\d]+)mV", line)
                if solar_v_match:
                    data.solar_voltage_mv = int(solar_v_match.group(1))

                solar_i_match = re.search(r"\bSolarI=([-\d]+)mA", line)
                if solar_i_match:
                    data.solar_current = int(solar_i_match.group(1))

                solar_p_match = re.search(r"\bSolarP=([-\d]+)mW", line)
                if solar_p_match:
                    data.solar_power_mw = int(solar_p_match.group(1))

                data.received = True
                return data
            else:
                print(f"[DEBUG PARSE FAIL] Regex did not match Roll/Pitch/Yaw in: {line}")
        except Exception as e:
            print(f"[DEBUG EXCEPTION] {e}")
            import traceback

            traceback.print_exc()
        return None

    def _sl1_telemetry_to_realtime(self, payload: bytes) -> Optional[RealtimeData]:
        try:
            fields = decode_telemetry_payload(payload)
        except Exception as exc:
            print(f"[GS] SL1 telemetry decode failed: {exc}", file=sys.stderr)
            return None
        data = RealtimeData()
        data.timestamp_ms = int(fields["timestamp"])
        data.attitude_rad = np.array(
            [
                float(fields["attitude_roll"]),
                float(fields["attitude_pitch"]),
                float(fields["attitude_yaw"]),
            ]
        )
        data.rates_rad_s = np.zeros(3)
        data.temp = float(fields["temperature"])
        data.humidity = float(fields["humidity"])
        data.lux = float(fields["lux"])
        data.gps_lat = float(fields["gps_lat"])
        data.gps_lon = float(fields["gps_lon"])
        data.gps_alt = float(fields["gps_alt"])
        data.gps_valid = bool(fields["gps_valid"])
        data.gps_satellites = int(fields["satellites"])
        data.flags = int(fields["flags"])
        data.imu_valid = bool(data.flags & 0x01)
        data.temp_valid = bool(data.flags & 0x02)
        data.energy_state = (data.flags >> 5) & 0x07
        data.mode = int(fields["mode"])
        data.voltage = int(fields["voltage"])
        data.current = int(fields["current"])
        data.power = int(fields["power"])
        data.battery_mv = int(fields["battery_mv"])
        data.solar_voltage_mv = int(fields["solar_voltage_mv"])
        data.solar_current = int(fields["solar_current_ma"])
        data.solar_power_mw = int(fields["solar_power_mw"])
        data.sun_x = float(fields["sun_sensor_x"])
        data.sun_y = float(fields["sun_sensor_y"])
        soc = lipo_1s_soc_percent(data.battery_mv)
        if soc is not None:
            data.battery_soc = soc / 100.0
            data.obc_battery_soc = data.battery_soc
        data.received = True
        return data

    def _get_latest_sl1(self) -> Optional[RealtimeData]:
        if not self._ser or not self._ser.is_open:
            now = time.monotonic()
            if self._last_rx_time is not None and now - self._last_rx_time > self.STALE_TIMEOUT_S:
                self._report_stale_and_maybe_reconnect(now)
            return None
        if self._sl1_session is None:
            return None

        updated = False
        try:
            while self._ser.in_waiting:
                data = self._ser.read(self._ser.in_waiting)
                if not data:
                    break
                for msg in self._sl1_session.feed_bytes(data):
                    if msg.msg_type == MSG_TELEMETRY:
                        parsed = self._sl1_telemetry_to_realtime(msg.plaintext)
                        if parsed is not None:
                            self._latest_data = parsed
                            updated = True
                    elif msg.msg_type == MSG_RESPONSE:
                        self._append_response(f"[CMD] SL1_RESPONSE {msg.plaintext.hex()}")
        except Exception:
            self._needs_reopen = True
            now = time.monotonic()
            if self._last_rx_time is not None and now - self._last_rx_time > self.STALE_TIMEOUT_S:
                self._report_stale_and_maybe_reconnect(now)
            return None

        if updated:
            self._last_rx_time = time.monotonic()
            self._stale_reported = False
        if not self._latest_data.received:
            return None
        now = time.monotonic()
        if self._last_rx_time is None:
            self._last_rx_time = now
            return self._latest_data
        if now - self._last_rx_time <= self.STALE_TIMEOUT_S:
            return self._latest_data
        self._report_stale_and_maybe_reconnect(now)
        return None

    def get_latest(self) -> Optional[RealtimeData]:
        """Read and parse available data from serial port.

        After TLMFMT=JSON is sent, the OBC switches to [JSON] format.
        Any stale [TLM] packets still in the buffer from before the
        format switch are ignored to avoid interleaving old default
        telemetry with live real data.
        """
        if self._sl1_configured():
            return self._get_latest_sl1()
        if not self._ser or not self._ser.is_open:
            now = time.monotonic()
            if self._last_rx_time is not None and now - self._last_rx_time > self.STALE_TIMEOUT_S:
                self._report_stale_and_maybe_reconnect(now)
            return None

        updated = False
        try:
            while self._ser.in_waiting:
                data = self._ser.read(self._ser.in_waiting)
                self._buffer += data

            while b"\n" in self._buffer:
                raw_line, self._buffer = self._buffer.split(b"\n", 1)
                line = raw_line.strip().decode("utf-8", errors="ignore")

                if "Mode=" in line or "[JSON]" in line or "[telemetry]" in line or "[TLM]" in line:
                    parsed = self._parse_line(line)
                    if parsed:
                        # Once we've seen a [JSON] packet, ignore stale [TLM]
                        # packets leftover from before the format switch.
                        accepted = False
                        if "[JSON]" in line:
                            self._latest_data = parsed
                            self._json_seen = True
                            accepted = True
                        elif "[TLM]" in line:
                            # Only accept [TLM] if we haven't seen JSON yet
                            if not getattr(self, "_json_seen", False):
                                self._latest_data = parsed
                                accepted = True
                        elif "Mode=" in line:
                            if not getattr(self, "_json_seen", False):
                                self._latest_data = parsed
                                accepted = True
                        else:
                            self._latest_data = parsed
                            accepted = True
                        if accepted:
                            updated = True
                elif line.lstrip().startswith("[CMD]"):
                    # Capture command responses only; firmware boot menus and
                    # diagnostic lines (e.g. [CRC FAIL]) are not command replies.
                    self._append_response(line.lstrip())
        except Exception:
            self._needs_reopen = True
            now = time.monotonic()
            if self._last_rx_time is not None and now - self._last_rx_time > self.STALE_TIMEOUT_S:
                self._report_stale_and_maybe_reconnect(now)
            return None

        if updated:
            self._last_rx_time = time.monotonic()
            self._stale_reported = False

        if not self._latest_data.received:
            return None

        now = time.monotonic()
        if self._last_rx_time is None:
            self._last_rx_time = now
            return self._latest_data

        if now - self._last_rx_time <= self.STALE_TIMEOUT_S:
            return self._latest_data

        # The serial device may still look open after being unplugged; never
        # republish cached telemetry as if it were live.
        self._report_stale_and_maybe_reconnect(now)
        return None

    def _append_response(self, text: str) -> None:
        """Record one command response, keeping the newest 200."""
        self._responses.append(text)
        if len(self._responses) > 200:
            self._responses = self._responses[-200:]

    def get_responses(self) -> list[str]:
        """Get and clear captured responses."""
        resp = self._responses[:]
        self._responses = []
        return resp

    @property
    def is_connected(self) -> bool:
        return self._ser is not None and self._ser.is_open


class MockSatelliteLink(SatelliteLinkBase):
    """Mock satellite link for testing - generates simulated telemetry."""

    def __init__(
        self, initial_roll: float = 0.0, initial_pitch: float = 0.0, initial_yaw: float = 0.0
    ):
        self._t = 0.0
        self._initial = np.radians([initial_roll, initial_pitch, initial_yaw])
        self._connected = True
        self._responses: list[str] = []

    def connect(self) -> bool:
        return True

    @property
    def is_connected(self) -> bool:
        return self._connected

    def get_latest(self) -> Optional[RealtimeData]:
        self._t += 0.5

        data = RealtimeData()
        data.timestamp_ms = int(time.time() * 1000)
        data.mode = 3  # NOMINAL
        data.attitude_rad = self._initial + np.array(
            [0.1 * np.sin(self._t * 0.5), 0.05 * np.cos(self._t * 0.3), 0.2 * self._t]
        )
        data.rates_rad_s = np.array([0.01, 0.02, 0.005])
        data.imu_valid = True
        data.received = True
        # Simulated solar current (150-300 mA, varies with orbit phase)
        data.solar_current = int(150 + 100 * abs(np.sin(self._t * 0.2)))
        # Simulated GPS oscillating around Buenos Aires
        data.gps_lat = -34.6 + 0.1 * np.sin(self._t * 0.05)
        data.gps_lon = -58.4 + 0.1 * np.cos(self._t * 0.05)
        data.gps_alt = 400_000.0
        data.gps_valid = True
        data.gps_satellites = 8
        return data

    def send_command(self, command: str) -> bool:
        """Log received command in mock mode (no hardware to send to)."""
        print(f"[MOCK] Command received (simulated): {command}")
        self._responses.append(f"MOCK ECHO: {command}")
        return True

    def get_responses(self) -> list[str]:
        """Get and clear accumulated mock responses."""
        resp = self._responses[:]
        self._responses.clear()
        return resp


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for realtime_hil."""
    parser = argparse.ArgumentParser(
        description="Realtime HIL Simulator - integrates real satellite data with simulator"
    )
    parser.add_argument(
        "--port",
        type=str,
        default="/dev/cu.usbserial-1120",
        help="Serial port for satellite connection",
    )
    parser.add_argument(
        "--gs",
        "--ground-station",
        action="store_true",
        help="Use Ground Station format (9600 baud)",
    )
    parser.add_argument("--mock", action="store_true", help="Use simulated/mock satellite data")
    parser.add_argument(
        "--publish", action="store_true", help="Publish telemetry to broker for visualizer"
    )
    parser.add_argument(
        "--broker-host", type=str, default="127.0.0.1", help="Broker host (default: 127.0.0.1)"
    )
    parser.add_argument("--broker-port", type=int, default=5555, help="Broker port (default: 5555)")
    parser.add_argument(
        "--fusion",
        type=str,
        choices=["init", "sync", "compare"],
        default="init",
        help="Fusion mode: init=single init, sync=periodic correction, compare=no correction",
    )
    parser.add_argument(
        "--sync-interval", type=float, default=1.0, help="Sync interval for sync mode (seconds)"
    )
    parser.add_argument(
        "--duration", type=float, default=None, help="Duration in seconds (default: run forever)"
    )
    parser.add_argument(
        "--log", type=str, default=None, help="Output log file (default: auto-generated)"
    )
    parser.add_argument("--no-log", action="store_true", help="Disable logging")
    parser.add_argument("--list-ports", action="store_true", help="List available serial ports")
    parser.add_argument(
        "--startup-wait",
        type=float,
        default=3.0,
        help="Seconds to wait for initial satellite data (default: 3.0)",
    )
    parser.add_argument(
        "--sl1-keystore",
        type=str,
        default=None,
        help="SL1 local keystore path (outside git); enables Secure Link v1 mode",
    )
    parser.add_argument(
        "--sl1-state",
        type=str,
        default=None,
        help="SL1 persistent state path (outside git); required with --sl1-keystore",
    )
    parser.add_argument(
        "--sl1-direct",
        action="store_true",
        help="Serial port is a direct HC-12 adapter; do not send the GS MCU BRIDGE command",
    )
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    if args.list_ports:
        import serial.tools.list_ports

        ports = serial.tools.list_ports.comports()
        if ports:
            for p in ports:
                print(f"  {p.device}: {p.description}")
        else:
            print("No serial ports found.")
        return

    fusion_mode = FusionMode(args.fusion)

    # Create satellite link
    if args.mock:
        print("[RT-HIL] Using mock satellite data")
        sat_link = MockSatelliteLink()
    elif args.gs:
        if bool(args.sl1_keystore) != bool(args.sl1_state):
            parser.error("--sl1-keystore and --sl1-state must be used together")
        if args.sl1_keystore:
            print("[RT-HIL] Using Ground Station format with Secure Link v1 (SL1)")
            sat_link = GroundStationLink(
                port=args.port,
                baudrate=9600,
                sl1_keystore=args.sl1_keystore,
                sl1_state=args.sl1_state,
                sl1_bridge=not args.sl1_direct,
            )
        else:
            print("[RT-HIL] Using Ground Station format")
            sat_link = GroundStationLink(port=args.port, baudrate=9600)
        if not sat_link.connect():
            print(f"ERROR: Could not connect to {args.port}")
            return
    else:
        print("ERROR: Must specify either --gs or --mock")
        return

    sat_link.start()

    # Unified GPS source: real GPS in ground-station mode, simulated fallback
    gps_hybrid = GpsHybrid(
        use_real=args.gs,
        orbit_alt_km=400.0,
        orbit_inc_deg=97.0,
        initial_lat=-34.6,
        initial_lon=-58.4,
    )

    # Setup broker publisher
    publisher = None
    if args.publish:
        publisher = BrokerPublisher(host=args.broker_host, port=args.broker_port)
        if publisher.connect():
            print(f"[RT-HIL] Publishing to broker at {args.broker_host}:{args.broker_port}")
        else:
            print(f"[RT-HIL] Warning: Could not connect to broker, continuing without publishing")
            publisher = None

    # Power model (EPS + Orbital) for battery SoC
    try:
        from power_model import OrbitalPower, EPS

        _orbital_power = OrbitalPower(EPS(initial_soc=1.0))
        print("[RT-HIL] Power model initialized for battery SoC")
    except Exception:
        _orbital_power = None
        print("[RT-HIL] Warning: power_model not available, battery_soc=0")

    # Setup logging
    log_file = (
        args.log
        or f"realtime_hil_{fusion_mode.value}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jsonl"
    )
    log_f = open(log_file, "w") if not args.no_log else None

    if log_f:
        print(f"[RT-HIL] Logging to: {log_file}")

    print(f"[RT-HIL] Waiting for initial data from satellite...")
    time.sleep(args.startup_wait)  # Wait for satellite to send telemetry

    # Display header
    print(
        f"{'t[s]':>6} | {'Roll°':>6} {'Pitch°':>6} {'Yaw°':>6} | {'IMU':>3} | {'T[C]':>5} {'H[%]':>4} {'V[mV]':>5} {'Lux':>5} {'Bat%':>4} | {'Mode':>4}"
    )
    print("-" * 92)

    # Simulation state
    sim_euler_deg = np.array([0.0, 0.0, 0.0])
    sim_rates_deg_s = np.array([0.0, 0.0, 0.0])
    initialized = False
    last_sync = 0.0

    t = 0.0
    last_print = 0.0

    try:
        while True:
            real_data = sat_link.get_latest()

            if args.gs and real_data and real_data.gps_valid:
                gps_hybrid.update_real(
                    lat=real_data.gps_lat,
                    lon=real_data.gps_lon,
                    alt_m=real_data.gps_alt,
                    utc_time=real_data.timestamp_ms,
                    valid=True,
                )

            # Process real data based on fusion mode
            if real_data and real_data.received and real_data.imu_valid:
                real_euler_deg = real_data.attitude_rad * 180 / np.pi
                real_rates_deg_s = real_data.rates_rad_s * 180 / np.pi

                if not initialized and fusion_mode in (
                    FusionMode.INITIALIZATION,
                    FusionMode.SYNC,
                ):
                    sim_euler_deg = real_euler_deg.copy()
                    sim_rates_deg_s = real_rates_deg_s.copy()
                    initialized = True
                    print(
                        f"[RT-HIL] Initialized: roll={sim_euler_deg[0]:.2f}°, "
                        f"pitch={sim_euler_deg[1]:.2f}°, yaw={sim_euler_deg[2]:.2f}°"
                    )

                if fusion_mode == FusionMode.SYNC and initialized:
                    if t - last_sync >= args.sync_interval:
                        alpha = 0.5
                        sim_euler_deg = alpha * real_euler_deg + (1 - alpha) * sim_euler_deg
                        sim_rates_deg_s = alpha * real_rates_deg_s + (1 - alpha) * sim_rates_deg_s
                        last_sync = t

                has_real = True
            else:
                has_real = False

            # Publish to broker
            if publisher and has_real:
                # Get GPS position from GpsHybrid (real data or simulated fallback)
                gps_pos = gps_hybrid.get_position(t)

                # Fallback solar current if OBC doesn't provide it (mock between 150-250 mA)
                solar_mA = real_data.solar_current
                if solar_mA == 0:
                    solar_mA = int(150 + 100 * abs(np.sin(t * 0.2)))

                # OBC battery SoC is captured by the satellite link parser
                # (real_data.obc_battery_soc); do not overwrite it with the
                # simulated power-model value on repeated loop iterations.

                # Step power model for battery SoC (overrides with simulated value)
                if _orbital_power is not None:
                    try:
                        import math as _math

                        _sun_angle = abs(90 * _math.cos(t * 2 * _math.pi / 2700))
                        _metrics = _orbital_power.eps.update(_sun_angle, real_data.temp, 0.05)
                        real_data.battery_soc = _metrics.battery_soc
                    except Exception:
                        pass  # Keep default 0.0

                # Map OBC mode (int) to state string for viewer
                # From flight_mode.h: FM_BOOT=0, FM_SAFE=1, FM_DETUMBLE=2,
                # FM_NOMINAL=3, FM_DIAGNOSTIC=4, FM_PAYLOAD=5
                OBC_MODE_MAP = {
                    0: "BOOT",
                    1: "SAFE",
                    2: "DETUMBLE",
                    3: "NOMINAL",
                    4: "DIAGNOSTIC",
                    5: "PAYLOAD",
                }
                obc_state_str = OBC_MODE_MAP.get(real_data.mode, "UNKNOWN")

                publisher.publish(
                    real_data,
                    sim_euler_deg,
                    t,
                    obc_state_str,
                    gps_lat=gps_pos.lat,
                    gps_lon=gps_pos.lon,
                    solar_mA=solar_mA,
                )

            # Check for commands from dashboard
            if publisher:
                # Receive commands
                cmd = publisher.get_command()
                if cmd:
                    print(f"[RT-HIL] Received command from broker: {cmd}")
                    sat_link.send_command(cmd)

                # Publish responses
                responses = sat_link.get_responses()
                for resp in responses:
                    publisher.publish_response(resp)

            # Display output
            if t - last_print >= 1.0:
                if has_real:
                    mode_str = str(real_data.mode) if hasattr(real_data, "mode") else "N/A"
                    r = np.degrees(real_data.attitude_rad[0])
                    p = np.degrees(real_data.attitude_rad[1])
                    y = np.degrees(real_data.attitude_rad[2])
                    imu_st = "OK" if real_data.imu_valid else "ERR"
                    bat_pct = int(real_data.battery_soc * 100)
                    print(
                        f"{t:>6.1f} | {r:>6.1f} {p:>6.1f} {y:>6.1f} | {imu_st:>3} | "
                        f"{real_data.temp:>5.1f} {real_data.humidity:>4.1f} {real_data.voltage:>5d} {real_data.lux:>5.0f} {bat_pct:>4d} | "
                        f"{mode_str:>4}"
                    )
                else:
                    print(
                        f"{t:>6.1f} |   --     --     --   | --- |  --   --    --    --    --  | init"
                    )
                last_print = t

            # Write log
            if log_f:
                record = {
                    "t": round(t, 3),
                    "sim_euler_deg": sim_euler_deg.tolist(),
                    "sim_rates_deg_s": sim_rates_deg_s.tolist(),
                }
                if has_real:
                    record["real_euler_deg"] = real_euler_deg.tolist()
                    record["real_rates_deg_s"] = real_rates_deg_s.tolist()
                log_f.write(json.dumps(record) + "\n")

            # Simple simulation propagation (decay)
            sim_euler_deg *= 0.995
            sim_rates_deg_s *= 0.995

            time.sleep(0.05)
            t += 0.05

            if args.duration and t >= args.duration:
                break

    except KeyboardInterrupt:
        pass

    finally:
        print("\n[RT-HIL] Shutting down...")
        sat_link.stop()
        if publisher:
            publisher.close()
        if log_f:
            log_f.close()
            print(f"[RT-HIL] Log saved to: {log_file}")


if __name__ == "__main__":
    main()

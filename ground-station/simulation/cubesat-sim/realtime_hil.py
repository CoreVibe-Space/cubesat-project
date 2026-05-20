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
import numpy as np
from datetime import datetime
from typing import Optional
from enum import Enum
import re
import serial
import socket
from dataclasses import dataclass, field


class FusionMode(Enum):
    """Fusion mode for combining real data with simulation."""
    INITIALIZATION = "init"  # Use real data as initial condition only
    SYNC = "sync"            # Periodic state correction
    COMPARE = "compare"      # No correction - for validation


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
    battery_soc: float = 0.0
    obc_battery_soc: float = 0.0
    mode: int = 0


class BrokerPublisher:
    """Publishes telemetry to the message broker."""
    
    def __init__(self, host: str = "127.0.0.1", port: int = 5555):
        self.host = host
        self.port = port
        self._socket: Optional[socket.socket] = None
        self._connected = False
        self._orbital_buffer = b""
        self._sim_latitude = -34.6
        self._sim_longitude = -58.4
        self._sim_altitude = 400.0
    
    def connect(self) -> bool:
        try:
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
            print(f"[Broker] Connected to {self.host}:{self.port}")
            return True
        except Exception as e:
            print(f"[Broker] Connection failed: {e}")
            return False
    
    def get_command(self) -> Optional[str]:
        """Check for incoming commands from the broker."""
        if not self._socket or not self._connected:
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
                
            # Process received messages (might be multiple)
            # Broker sends: {"type": "PUBLISH", "topic": "commands", "data": "COMMAND_TEXT"}
            for line in data.split(b"\n"):
                if not line: continue
                try:
                    msg = json.loads(line.decode())
                    if msg.get("type") == "PUBLISH" and msg.get("topic") == "commands":
                        return msg.get("data")
                except:
                    continue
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
        
        msg = {
            "type": "PUBLISH",
            "topic": "command_responses",
            "data": response_text
        }
        self._send(msg)

    def publish(self, real_data: RealtimeData, sim_euler_deg: np.ndarray, 
                t: float, obc_state: str = "NOMINAL", 
                gps_lat: Optional[float] = None, gps_lon: Optional[float] = None,
                use_gps: bool = True,
                solar_mA: int = 0) -> None:
        """Publish telemetry to broker."""
        if not self._connected:
            return
        
        roll_deg = np.degrees(real_data.attitude_rad[0]) if real_data.received else 0.0
        pitch_deg = np.degrees(real_data.attitude_rad[1]) if real_data.received else 0.0
        yaw_deg = np.degrees(real_data.attitude_rad[2]) if real_data.received else 0.0
        
        msg = {
            "type": "PUBLISH",
            "topic": "telemetry",
            "data": {
                "obc_state": obc_state,
                "uptime": t,
                "cpu_usage": 10.0,
                "memory_usage": 50.0,
                "roll": roll_deg,
                "pitch": pitch_deg,
                "yaw": yaw_deg,
                "real": {
                "timestamp_ms": real_data.timestamp_ms,
                "attitude_rad": real_data.attitude_rad.tolist(),
                "rates_rad_s": real_data.rates_rad_s.tolist(),
                "flags": real_data.flags,
                "gps_valid": real_data.gps_valid,
                "gps_lat": real_data.gps_lat,
                "gps_lon": real_data.gps_lon,
                "temp": real_data.temp,
                "humidity": real_data.humidity,
                "lux": real_data.lux,
                "sun_x": real_data.sun_x,
                "sun_y": real_data.sun_y,
                "voltage": real_data.voltage,
                "current": real_data.current,
                "power": real_data.power,
                "solar_mA": solar_mA,
                "battery_soc": real_data.battery_soc if real_data else 0.0,
                "obc_battery_soc": real_data.obc_battery_soc if real_data else 0.0,
                "mode": real_data.mode
            } if real_data else None,
                "error_count": 0,
                "command_count": 0,
                "packet_id": int(t * 10) % 1000
            }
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
                    "roll": roll_deg,
                    "pitch": pitch_deg,
                    "yaw": yaw_deg,
                    "source": "gps"
                }
            }
            self._send(orbital_msg)
    
    def get_orbital_state(self) -> Optional[dict]:
        """Get latest orbital state from broker."""
        if not self._connected:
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
                        except:
                            pass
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


class GroundStationLink(SatelliteLinkBase):
    """
    Communication handler for Ground Station text format.
    Format: Mode=0 Roll=-1.40 Pitch=0.60 Yaw=-1.30 IMU=OK Temp=OK Energy=0 GPS=NO FIX
    """
    
    def __init__(self, port: str, baudrate: int = 9600):
        self.port = port
        self.baudrate = baudrate
        self._ser: Optional[serial.Serial] = None
        self._latest_data = RealtimeData()
        self._buffer = b""
        self._responses = []

    def connect(self) -> bool:
        try:
            self._ser = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.1
            )
            return True
        except serial.SerialException as e:
            print(f"[GS] Connection error: {e}", file=sys.stderr)
            return False

    def start(self):
        pass

    def stop(self):
        if self._ser and self._ser.is_open:
            self._ser.close()

    def send_command(self, command: str) -> bool:
        """Send command to Ground Station serial port."""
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
        fixed = _re.sub(r'([{,]\s*)(\w+)(\s*:)', r'\1"\2"\3', raw)
        
        # 2. Wrap known multi-value fields in brackets
        known_arrays = ['a', 'g', 'p', 'sp']
        for key in known_arrays:
            # "key":val1,val2,val3,... followed by next "key": or }
            pattern = (
                r'"' + key + r'":'
                r'([^,]+),([^,]+),([^,]+)'  # at least 3 values
                r'(?=,?\s*"\w+":|\})'       # next key or end
            )
            fixed = _re.sub(pattern, r'"' + key + r'":[\1,\2,\3]', fixed)
        
        # 3. Quote CRC hex value (c:FA → "c":"FA")
        fixed = _re.sub(r'("c"\s*:\s*)([A-Fa-f0-9]+)', r'\1"\2"', fixed)
        
        return fixed
    
    def _parse_json_payload(self, payload: dict) -> Optional[RealtimeData]:
        """Extract RealtimeData from a parsed JSON dict."""
        data = RealtimeData()
        data.timestamp_ms = payload.get('ts', int(time.time() * 1000))
        
        # attitude in radians (roll, pitch, yaw)
        att = payload.get('a', [0, 0, 0])
        if isinstance(att, (list, tuple)):
            data.attitude_rad = np.array([float(att[0]), float(att[1]), float(att[2])])
        else:
            data.attitude_rad = np.zeros(3)
        data.rates_rad_s = np.zeros(3)
        
        data.flags = int(payload.get('f', 0))
        data.imu_valid = True
        data.temp_valid = 't' in payload
        
        gps = payload.get('g', [0, 0, 0])
        if isinstance(gps, (list, tuple)) and any(float(v) != 0.0 for v in gps):
            data.gps_valid = True
            data.gps_lat = float(gps[0])
            data.gps_lon = float(gps[1])
        
        # Temperature, humidity, lux
        if 't' in payload:
            data.temp = float(payload['t'])
        if 'h' in payload:
            data.humidity = float(payload['h'])
        if 'l' in payload:
            data.lux = float(payload['l'])
        
        # Sun sensors
        if 'sx' in payload:
            data.sun_x = float(payload['sx'])
        if 'sy' in payload:
            data.sun_y = float(payload['sy'])
        
        # Power
        pwr = payload.get('p', [0, 0, 0])
        if isinstance(pwr, (list, tuple)):
            data.voltage = int(pwr[0]) if len(pwr) > 0 else 0
            data.current = int(pwr[1]) if len(pwr) > 1 else 0
            data.power = int(pwr[2]) if len(pwr) > 2 else 0
        
        # Mode
        data.mode = int(payload.get('m', 0))
        
        # Solar current
        data.solar_current = int(payload.get('sol', 0))
        
        # Battery SoC (0-100% from HC12, convert to 0.0-1.0 float)
        data.battery_soc = float(payload.get('bat', 0)) / 100.0
        
        data.received = True
        return data
    
    def _parse_line(self, line: str) -> Optional[RealtimeData]:
        """Parse Ground Station format line (Text, HC12 JSON, or [telemetry])."""
        if '[JSON]' in line:
            idx = line.index('[JSON]')
            content = line[idx + 6:]
            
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

        if line.startswith('[telemetry]'):
            try:
                data = RealtimeData()
                data.timestamp_ms = int(time.time() * 1000)
                
                att_match = re.search(r'att=\[([^\]]+)\]', line)
                if att_match:
                    att_vals = [float(x) for x in att_match.group(1).split(',')]
                    data.attitude_rad = np.array(att_vals)
                else:
                    data.attitude_rad = np.zeros(3)
                    
                data.rates_rad_s = np.zeros(3)
                
                flags_match = re.search(r'flags=(0x[0-9a-fA-F]+)', line)
                flags = int(flags_match.group(1), 16) if flags_match else 0
                data.flags = flags
                data.imu_valid = bool(flags & 0x01)
                data.temp_valid = bool(flags & 0x02)
                
                data.received = True
                return data
            except Exception:
                pass
                
        try:
            roll_match = re.search(r'Roll=([-\d.]+)', line)
            pitch_match = re.search(r'Pitch=([-\d.]+)', line)
            yaw_match = re.search(r'Yaw=([-\d.]+)', line)
            
            if roll_match and pitch_match and yaw_match:
                data = RealtimeData()
                
                # Extract RTC timestamp if present (Unix seconds from OBC)
                rtc_match = re.search(r'RTC=(\d+)', line)
                if rtc_match:
                    # RTC is Unix seconds - store as timestamp_ms (bridge expects seconds)
                    data.timestamp_ms = int(rtc_match.group(1))
                else:
                    data.timestamp_ms = int(time.time() * 1000)  # ms from boot as fallback
                
                data.attitude_rad = np.array([
                    float(roll_match.group(1)) * np.pi / 180.0,   # Degrees to radians
                    float(pitch_match.group(1)) * np.pi / 180.0,  # Degrees to radians
                    float(yaw_match.group(1)) * np.pi / 180.0      # Degrees to radians
                ])
                data.rates_rad_s = np.array([0.0, 0.0, 0.0])
                
                data.imu_valid = "IMU=OK" in line
                data.temp_valid = "Temp=" in line
                data.flags = 0x01 if data.imu_valid else 0x00
                
                mode_match = re.search(r'Mode=(\d+)', line)
                if mode_match:
                    data.mode = int(mode_match.group(1))
                    
                temp_match = re.search(r'Temp=([-\d.]+)C?', line)
                if temp_match:
                    data.temp = float(temp_match.group(1))
                    data.temp_valid = True
                    
                hum_match = re.search(r'Hum=([-\d.]+)%?', line)
                if hum_match:
                    data.humidity = float(hum_match.group(1))
                    
                lux_match = re.search(r'Lux=([-\d.]+)', line)
                if lux_match:
                    data.lux = float(lux_match.group(1))
                    
                sun_match = re.search(r'Sun=\[([-\d.]+),([-\d.]+)\]', line)
                if sun_match:
                    data.sun_x = float(sun_match.group(1))
                    data.sun_y = float(sun_match.group(2))
                    
                v_match = re.search(r'V=([-\d]+)mV', line)
                if v_match:
                    data.voltage = int(v_match.group(1))
                    
                i_match = re.search(r'I=([-\d]+)mA', line)
                if i_match:
                    data.current = int(i_match.group(1))
                    
                p_match = re.search(r'P=([-\d]+)mW', line)
                if p_match:
                    data.power = int(p_match.group(1))
                
                sol_match = re.search(r'Sol=([-\d]+)mA', line)
                if sol_match:
                    data.solar_current = int(sol_match.group(1))
                
                gps_lat_match = re.search(r'gps_lat=([-\d.]+)', line)
                gps_lon_match = re.search(r'gps_lon=([-\d.]+)', line)
                gps_fix = "GPS=FIX" in line or "GPS=FIXED" in line
                
                if gps_lat_match and gps_lon_match and gps_fix:
                    data.gps_valid = True
                    data.gps_lat = float(gps_lat_match.group(1))
                    data.gps_lon = float(gps_lon_match.group(1))
                
                data.received = True
                return data
            else:
                print(f"[DEBUG PARSE FAIL] Regex did not match Roll/Pitch/Yaw in: {line}")
        except Exception as e:
            print(f"[DEBUG EXCEPTION] {e}")
            import traceback
            traceback.print_exc()
        return None

    def get_latest(self) -> Optional[RealtimeData]:
        """Read and parse available data from serial port."""
        if not self._ser or not self._ser.is_open:
            return None
        
        try:
            while self._ser.in_waiting:
                data = self._ser.read(self._ser.in_waiting)
                self._buffer += data
            
            while b"\n" in self._buffer:
                line, self._buffer = self._buffer.split(b"\n", 1)
                line = line.strip().decode('utf-8', errors='ignore')
                
                if "Mode=" in line or "[JSON]" in line or "[telemetry]" in line:
                    parsed = self._parse_line(line)
                    if parsed:
                        self._latest_data = parsed
                elif line.strip():
                    # Capture unparsed lines as command responses
                    # Avoid noise like raw [telemetry] if parsing failed
                    if not line.startswith("[GS]") and not line.startswith("->"):
                        self._responses.append(line)
        except Exception:
            pass
        
        return self._latest_data if self._latest_data.received else None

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
    
    def __init__(self, initial_roll: float = 0.0, initial_pitch: float = 0.0, 
                 initial_yaw: float = 0.0):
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
        data.attitude_rad = self._initial + np.array([
            0.1 * np.sin(self._t * 0.5),
            0.05 * np.cos(self._t * 0.3),
            0.2 * self._t
        ])
        data.rates_rad_s = np.array([0.01, 0.02, 0.005])
        data.imu_valid = True
        data.received = True
        # Simulated solar current (150-300 mA, varies with orbit phase)
        data.solar_current = int(150 + 100 * abs(np.sin(self._t * 0.2)))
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


def main():
    parser = argparse.ArgumentParser(
        description="Realtime HIL Simulator - integrates real satellite data with simulator"
    )
    parser.add_argument("--port", type=str, default="/dev/cu.usbserial-1120",
                        help="Serial port for satellite connection")
    parser.add_argument("--gs", "--ground-station", action="store_true",
                        help="Use Ground Station format (9600 baud)")
    parser.add_argument("--mock", action="store_true",
                        help="Use simulated/mock satellite data")
    parser.add_argument("--publish", action="store_true",
                        help="Publish telemetry to broker for visualizer")
    parser.add_argument("--broker-host", type=str, default="127.0.0.1",
                        help="Broker host (default: 127.0.0.1)")
    parser.add_argument("--broker-port", type=int, default=5555,
                        help="Broker port (default: 5555)")
    parser.add_argument("--fusion", type=str, 
                        choices=["init", "sync", "compare"], 
                        default="init",
                        help="Fusion mode: init=single init, sync=periodic correction, compare=no correction")
    parser.add_argument("--sync-interval", type=float, default=1.0,
                        help="Sync interval for sync mode (seconds)")
    parser.add_argument("--duration", type=float, default=None,
                        help="Duration in seconds (default: run forever)")
    parser.add_argument("--log", type=str, default=None,
                        help="Output log file (default: auto-generated)")
    parser.add_argument("--no-log", action="store_true",
                        help="Disable logging")
    parser.add_argument("--list-ports", action="store_true",
                        help="List available serial ports")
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
        print("[RT-HIL] Using Ground Station format")
        sat_link = GroundStationLink(port=args.port, baudrate=9600)
        if not sat_link.connect():
            print(f"ERROR: Could not connect to {args.port}")
            return
    else:
        print("ERROR: Must specify either --gs or --mock")
        return
    
    sat_link.start()
    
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
    log_file = args.log or f"realtime_hil_{fusion_mode.value}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jsonl"
    log_f = open(log_file, "w") if not args.no_log else None
    
    if log_f:
        print(f"[RT-HIL] Logging to: {log_file}")
    
    print(f"[RT-HIL] Waiting for initial data from satellite...")
    time.sleep(3)  # Wait for satellite to send telemetry
    
    # Display header
    print(f"{'t[s]':>6} | {'Roll°':>6} {'Pitch°':>6} {'Yaw°':>6} | {'IMU':>3} | {'T[C]':>5} {'H[%]':>4} {'V[mV]':>5} {'Lux':>5} {'Bat%':>4} | {'Mode':>4}")
    print("-" * 92)
    
    # Simulation state
    sim_euler_deg = np.array([0.0, 0.0, 0.0])
    sim_rates_deg_s = np.array([0.0, 0.0, 0.0])
    initialized = False
    last_sync = 0.0
    
    # Simulated orbital position (Buenos Aires, Argentina default)
    sim_lat = -34.6
    sim_lon = -58.4
    sim_alt = 400.0
    
    t = 0.0
    last_print = 0.0
    last_orbital_publish = 0.0
    
    try:
        while True:
            real_data = sat_link.get_latest()
            
            # Process real data based on fusion mode
            if real_data and real_data.received and real_data.imu_valid:
                real_euler_deg = real_data.attitude_rad * 180 / np.pi
                real_rates_deg_s = real_data.rates_rad_s * 180 / np.pi
                
                if not initialized and fusion_mode == FusionMode.INITIALIZATION:
                    sim_euler_deg = real_euler_deg.copy()
                    sim_rates_deg_s = real_rates_deg_s.copy()
                    initialized = True
                    print(f"[RT-HIL] Initialized: roll={sim_euler_deg[0]:.2f}°, "
                          f"pitch={sim_euler_deg[1]:.2f}°, yaw={sim_euler_deg[2]:.2f}°")
                
                elif fusion_mode == FusionMode.SYNC and initialized:
                    if t - last_sync >= args.sync_interval_s:
                        alpha = 0.5
                        sim_euler_deg = alpha * real_euler_deg + (1 - alpha) * sim_euler_deg
                        sim_rates_deg_s = alpha * real_rates_deg_s + (1 - alpha) * sim_rates_deg_s
                        last_sync = t
                
                has_real = True
            else:
                has_real = False
            
            # Publish to broker
            if publisher and has_real:
                use_gps = real_data.gps_valid
                gps_lat = real_data.gps_lat if use_gps else None
                gps_lon = real_data.gps_lon if use_gps else None
                
                if not use_gps or real_data.gps_lat is None:
                    sim_lat += 0.01
                    if sim_lat > 90:
                        sim_lat = -90
                        sim_lon += 0.02
                    if sim_lon > 180:
                        sim_lon = -180
                    gps_lat = sim_lat
                    gps_lon = sim_lon
                
                # Fallback solar current if OBC doesn't provide it (mock between 150-250 mA)
                solar_mA = real_data.solar_current
                if solar_mA == 0:
                    solar_mA = int(150 + 100 * abs(np.sin(t * 0.2)))
                
                # Save OBC original battery_soc before power model override
                real_data.obc_battery_soc = real_data.battery_soc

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
                OBC_MODE_MAP = {0: "BOOT", 1: "SAFE", 2: "DETUMBLE", 3: "NOMINAL",
                                4: "CRITICAL", 5: "OFF"}
                obc_state_str = OBC_MODE_MAP.get(real_data.mode, "UNKNOWN")
                
                publisher.publish(real_data, sim_euler_deg, t, obc_state_str, 
                                  gps_lat=gps_lat, gps_lon=gps_lon, use_gps=True,
                                  solar_mA=solar_mA)
            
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
                    mode_str = str(real_data.mode) if hasattr(real_data, 'mode') else "N/A"
                    r = np.degrees(real_data.attitude_rad[0])
                    p = np.degrees(real_data.attitude_rad[1])
                    y = np.degrees(real_data.attitude_rad[2])
                    imu_st = "OK" if real_data.imu_valid else "ERR"
                    bat_pct = int(real_data.battery_soc * 100)
                    print(f"{t:>6.1f} | {r:>6.1f} {p:>6.1f} {y:>6.1f} | {imu_st:>3} | "
                          f"{real_data.temp:>5.1f} {real_data.humidity:>4.1f} {real_data.voltage:>5d} {real_data.lux:>5.0f} {bat_pct:>4d} | "
                          f"{mode_str:>4}")
                else:
                    print(f"{t:>6.1f} |   --     --     --   | --- |  --   --    --    --    --  | init")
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
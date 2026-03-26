"""
hil_interface.py
Serial interface between the HIL simulator and the actuator emulators.

Protocol (20 Hz, USB Serial, 115200 baud):

  Emulator → PC  (actuator commands from OBC):
    JSON line: {"rw": [tx, ty, tz], "mtq": [mx, my, mz], "ts": <ms>}
    rw  : reaction wheel torques [N·m] per axis
    mtq : magnetorquer dipole moments [A·m²] per axis
    ts  : OBC timestamp [ms] for latency measurement

  PC → Emulator  (not used in Phase 1 — sensor injection handled separately)

When no hardware is connected, HILInterface runs in STUB mode:
  - Generates synthetic actuator commands for simulator testing.
  - Call hil.set_stub_torque([tx, ty, tz]) to inject a test command.
"""

import json
import time
import threading
import numpy as np
from dataclasses import dataclass, field
from typing import Optional, Sequence

try:
    import serial
    import serial.tools.list_ports

    _HAS_SERIAL = True
except ImportError:
    _HAS_SERIAL = False


# --------------------------------------------------------------------------- #
#  Data structures                                                              #
# --------------------------------------------------------------------------- #


@dataclass
class ActuatorCommands:
    """Last received actuator commands from the OBC (via emulator)."""

    rw_torque: np.ndarray = field(default_factory=lambda: np.zeros(3))  # [N·m]
    mtq_dipole: np.ndarray = field(default_factory=lambda: np.zeros(3))  # [A·m²]
    timestamp_ms: int = 0
    rx_time: float = field(default_factory=time.monotonic)
    valid: bool = False


# --------------------------------------------------------------------------- #
#  Actuator limits (matches reaction_wheel.h and magnetorquer.h)               #
# --------------------------------------------------------------------------- #

RW_MAX_TORQUE = 1e-3  # [N·m]   — typical 1U RW
MTQ_MAX_DIPOLE = 0.1  # [A·m²]  — typical 1U magnetorquer


def _clip_commands(cmd: ActuatorCommands) -> ActuatorCommands:
    """Enforce hardware limits — mirrors rw_set_torque() saturation."""
    cmd.rw_torque = np.clip(cmd.rw_torque, -RW_MAX_TORQUE, RW_MAX_TORQUE)
    cmd.mtq_dipole = np.clip(cmd.mtq_dipole, -MTQ_MAX_DIPOLE, MTQ_MAX_DIPOLE)
    return cmd


# --------------------------------------------------------------------------- #
#  HIL Interface                                                                #
# --------------------------------------------------------------------------- #


class HILInterface:
    """
    Manages the serial link between PC simulator and actuator emulators.

    Usage (with hardware):
        hil = HILInterface(port="/dev/ttyUSB0", baud=115200)
        hil.start()
        ...
        cmd = hil.get_commands()
        hil.stop()

    Usage (stub — no hardware):
        hil = HILInterface(stub=True)
        hil.start()
        hil.set_stub_torque([0.0005, 0.0, -0.0003])
        cmd = hil.get_commands()
    """

    def __init__(self, port: Optional[str] = None, baud: int = 115200, stub: bool = False):
        self.stub = stub or (not _HAS_SERIAL) or (port is None)
        self.port = port
        self.baud = baud
        self._serial = None
        self._running = False
        self._lock = threading.Lock()
        self._commands = ActuatorCommands()
        self._stub_rw = np.zeros(3)
        self._stub_mtq = np.zeros(3)
        self._thread = None
        self._rx_count = 0
        self._parse_errors = 0

        if self.stub:
            print("[HIL] Running in STUB mode — no serial hardware required.")
        else:
            print(f"[HIL] Serial mode on {port} @ {baud} baud.")

    def start(self):
        """Open serial port and start receiver thread."""
        self._running = True
        if not self.stub:
            self._serial = serial.Serial(self.port, self.baud, timeout=0.1)
        self._thread = threading.Thread(target=self._receiver_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._serial:
            self._serial.close()

    def get_commands(self) -> ActuatorCommands:
        """Thread-safe read of latest actuator commands."""
        with self._lock:
            return ActuatorCommands(
                rw_torque=self._commands.rw_torque.copy(),
                mtq_dipole=self._commands.mtq_dipole.copy(),
                timestamp_ms=self._commands.timestamp_ms,
                rx_time=self._commands.rx_time,
                valid=self._commands.valid,
            )

    def set_stub_torque(self, rw: Sequence[float], mtq: Optional[Sequence[float]] = None):
        """Inject synthetic actuator commands in stub mode."""
        with self._lock:
            self._stub_rw = np.array(rw, dtype=float)
            self._stub_mtq = np.array(mtq if mtq is not None else [0, 0, 0], dtype=float)

    def stats(self) -> dict:
        return {"rx_packets": self._rx_count, "parse_errors": self._parse_errors}

    # ------------------------------------------------------------------ #
    #  Internal                                                            #
    # ------------------------------------------------------------------ #

    def _receiver_loop(self):
        while self._running:
            if self.stub:
                self._update_stub()
                time.sleep(0.05)  # 20 Hz
            else:
                self._read_serial_line()

    def _update_stub(self):
        with self._lock:
            cmd = ActuatorCommands(
                rw_torque=self._stub_rw.copy(),
                mtq_dipole=self._stub_mtq.copy(),
                timestamp_ms=int(time.monotonic() * 1000),
                rx_time=time.monotonic(),
                valid=True,
            )
            self._commands = _clip_commands(cmd)
            self._rx_count += 1

    def _read_serial_line(self):
        try:
            line = self._serial.readline().decode("utf-8").strip()
            if not line:
                return
            data = json.loads(line)
            cmd = ActuatorCommands(
                rw_torque=np.array(data.get("rw", [0, 0, 0]), dtype=float),
                mtq_dipole=np.array(data.get("mtq", [0, 0, 0]), dtype=float),
                timestamp_ms=int(data.get("ts", 0)),
                rx_time=time.monotonic(),
                valid=True,
            )
            with self._lock:
                self._commands = _clip_commands(cmd)
                self._rx_count += 1
        except (json.JSONDecodeError, KeyError, ValueError):
            self._parse_errors += 1
        except Exception:
            pass


# --------------------------------------------------------------------------- #
#  Serial port discovery utility                                                #
# --------------------------------------------------------------------------- #


def list_serial_ports() -> list:
    """List available serial ports — useful for finding the emulator's port."""
    if not _HAS_SERIAL:
        return []
    ports = serial.tools.list_ports.comports()
    return [(p.device, p.description) for p in ports]

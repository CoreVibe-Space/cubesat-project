"""
terminal_ui.py
ASCII terminal dashboard for monitoring the CubeSat HIL system.
"""

import sys
import os
import time
import threading
from dataclasses import dataclass, field
from typing import Optional, List
from datetime import datetime

_IS_WINDOWS = False
try:
    import msvcrt

    _IS_WINDOWS = True
except ImportError:
    pass

if not _IS_WINDOWS:
    import termios
    import tty
    import select


@dataclass
class TelemetryData:
    """Telemetry data from the CubeSat."""

    battery_voltage: float = 0.0
    temperature: float = 0.0
    flight_mode: str = "BOOT"
    energy_state: str = "NOMINAL"
    quaternion_valid: bool = False
    euler_deg: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    rates_deg_s: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    quaternion: List[float] = field(default_factory=lambda: [1.0, 0.0, 0.0, 0.0])
    mag_field: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    mtq_moment: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    rw_speed: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])


@dataclass
class GpsData:
    """GPS position data."""

    latitude: float = 0.0
    longitude: float = 0.0
    altitude_km: float = 400.0
    valid: bool = False


class TerminalUI:
    """
    ASCII terminal dashboard for monitoring the CubeSat HIL system.
    """

    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"

    BLACK = "\033[30m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"

    BG_BLACK = "\033[40m"
    BG_RED = "\033[41m"
    BG_GREEN = "\033[42m"
    BG_YELLOW = "\033[43m"
    BG_BLUE = "\033[44m"
    BG_MAGENTA = "\033[45m"
    BG_CYAN = "\033[46m"
    BG_WHITE = "\033[47m"

    FLIGHT_MODES = ["BOOT", "SAFE", "DETUMBLE", "NOMINAL", "DIAGNOSTIC", "PAYLOAD"]
    CONNECTION_STATES = ["PICO_CONNECTED", "PICO_NO_GPS", "SIMULATION"]
    ENERGY_STATES = ["NOMINAL", "LOW", "CRITICAL", "EMERGENCY"]

    def __init__(self):
        """Initialize the terminal UI."""
        self._lock = threading.Lock()
        self._telemetry = TelemetryData()
        self._gps = GpsData()
        self._connection_state = "SIMULATION"
        self._sim_time = 0.0
        self._port = "/dev/ttyACM0"
        self._messages: List[str] = []
        self._max_messages = 5
        self._old_settings = None
        self._input_enabled = False
        self._is_simulation = True
        self._recording = False
        self._visualizer = False
        self._logging = False
        self._termios_available = False

        if not _IS_WINDOWS:
            try:
                self._old_settings = termios.tcgetattr(sys.stdin)
                self._termios_available = True
            except (termios.error, OSError):
                self._termios_available = False

    def update(
        self,
        telemetry_data: TelemetryData,
        gps_data: GpsData,
        connection_state: str,
        sim_time: float = 0,
    ):
        """
        Update the display with new data.
        Call this in the main loop.
        """
        with self._lock:
            self._telemetry = telemetry_data
            self._gps = gps_data
            self._connection_state = connection_state
            self._sim_time = sim_time
            self._is_simulation = connection_state == "SIMULATION"

    def draw(self):
        """Redraw the entire terminal screen."""
        with self._lock:
            self._clear_screen()
            self._draw_header()
            self._draw_flight_info()
            self._draw_ekf_info()
            self._draw_actuators()
            self._draw_menu()
            self._draw_messages()
            sys.stdout.write("\n> ")
            sys.stdout.flush()

    def handle_input(self) -> Optional[str]:
        """
        Check for keyboard input. Returns command character or None.
        """
        if _IS_WINDOWS:
            if msvcrt.kbhit():  # type: ignore[attr-defined]
                ch = msvcrt.getch().decode("utf-8", errors="ignore")  # type: ignore[attr-defined]
                return ch.upper()
            return None
        else:
            dr, dw, de = select.select([sys.stdin], [], [], 0)
            if dr:
                ch = sys.stdin.read(1)
                return ch.upper() if ch else None
            return None

    def enable_input(self):
        """Enable non-blocking keyboard input."""
        if not _IS_WINDOWS and self._termios_available:
            try:
                self._old_settings = termios.tcgetattr(sys.stdin)
                tty.setcbreak(sys.stdin.fileno())
                self._input_enabled = True
            except (termios.error, OSError):
                self._input_enabled = False

    def disable_input(self):
        """Disable keyboard input and restore terminal settings."""
        if not _IS_WINDOWS and self._termios_available and self._old_settings:
            try:
                termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self._old_settings)
            except (termios.error, OSError):
                pass

    def print_message(self, msg: str):
        """Print a message in the status area."""
        with self._lock:
            timestamp = datetime.now().strftime("%H:%M:%S")
            self._messages.append(f"[{timestamp}] {msg}")
            if len(self._messages) > self._max_messages:
                self._messages.pop(0)

    def close(self):
        """Clean up terminal settings."""
        self.disable_input()
        self._clear_screen()
        print(self.RESET, end="")

    def _clear_screen(self):
        """Clear the terminal screen."""
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()

    def _draw_header(self):
        """Draw the header bar."""
        sim_time_str = self._format_time(self._sim_time)

        sys.stdout.write(self.BOLD)
        sys.stdout.write("╔" + "═" * 78 + "╗\n")
        sys.stdout.write("║" + " " * 3)
        sys.stdout.write(self.CYAN + "CubeSat HIL Terminal v1.0")
        sys.stdout.write(self.RESET + self.BOLD)
        sys.stdout.write(" " * 44)
        sys.stdout.write("║\n")
        sys.stdout.write("║" + " " * 3)

        conn_color = self._get_connection_color(self._connection_state)
        sys.stdout.write(conn_color + self._connection_state + self.RESET + self.BOLD)

        sys.stdout.write(" │ Port: " + self._port)
        sys.stdout.write(" │ Sim: " + sim_time_str)
        sys.stdout.write(" " * 20)
        sys.stdout.write("║\n")
        sys.stdout.write("╠" + "═" * 78 + "╣\n")
        sys.stdout.write(self.RESET)

    def _draw_flight_info(self):
        """Draw flight mode, battery, temperature, GPS info."""
        sys.stdout.write(self.BOLD)

        mode = self._telemetry.flight_mode
        mode_color = self._get_mode_color(mode)

        sys.stdout.write("║  Flight Mode: " + mode_color + mode + self.RESET + self.BOLD)
        sys.stdout.write(" " * (20 - len(str(mode))))

        battery_bar = self._draw_battery_bar(self._telemetry.battery_voltage)
        battery_color = self._get_battery_color(self._telemetry.battery_voltage)

        sys.stdout.write(
            "│ Battery: "
            + battery_color
            + f"{self._telemetry.battery_voltage:.2f}V"
            + self.RESET
            + self.BOLD
        )
        sys.stdout.write(" " + battery_bar + " ")
        sys.stdout.write(
            "│ Temp: " + self.CYAN + f"{self._telemetry.temperature:.1f}°C" + self.RESET + self.BOLD
        )
        sys.stdout.write(" " * 12)
        sys.stdout.write("║\n")

        gps_label = "GPS" if not self._is_simulation else "GPS (sim)"
        gps_color = self.GREEN if self._gps.valid else self.YELLOW

        sys.stdout.write("║  " + gps_label + ": " + gps_color)
        if self._gps.valid:
            sys.stdout.write(
                f"{self._gps.latitude:.1f}°, {self._gps.longitude:.1f}° @ {self._gps.altitude_km:.0f}km"
            )
        else:
            sys.stdout.write("--.---°, ---.---° @ ---km")
        sys.stdout.write(self.RESET + self.BOLD)
        sys.stdout.write(" " * 15)
        sys.stdout.write("║\n")

        sys.stdout.write("╠" + "═" * 78 + "╣\n")
        sys.stdout.write(self.RESET)

    def _draw_ekf_info(self):
        """Draw EKF quaternion, Euler angles, rates, magnetic field."""
        sys.stdout.write(self.BOLD)

        q = self._telemetry.quaternion
        q_valid = self._telemetry.quaternion_valid
        q_status = self.GREEN + "(valid)" if q_valid else self.RED + "(invalid)"

        sys.stdout.write(
            "║  EKF Quaternion: "
            + self.CYAN
            + f"[{q[0]:.3f}, {q[1]:.3f}, {q[2]:.3f}, {q[3]:.3f}]"
            + self.RESET
            + self.BOLD
        )
        sys.stdout.write(" " * 5 + q_status + self.RESET + self.BOLD)
        sys.stdout.write(" " * 10)
        sys.stdout.write("║\n")

        e = self._telemetry.euler_deg
        sys.stdout.write("║  Euler: ")
        sys.stdout.write(self.CYAN + f"Roll={e[0]:+07.2f}°" + self.RESET + self.BOLD)
        sys.stdout.write("  ")
        sys.stdout.write(self.CYAN + f"Pitch={e[1]:+07.2f}°" + self.RESET + self.BOLD)
        sys.stdout.write("  ")
        sys.stdout.write(self.CYAN + f"Yaw={e[2]:+07.2f}°" + self.RESET + self.BOLD)
        sys.stdout.write(" " * 21)
        sys.stdout.write("║\n")

        w = self._telemetry.rates_deg_s
        sys.stdout.write(
            "║  Rates: "
            + self.MAGENTA
            + f"[{w[0]:+.2f}, {w[1]:+.2f}, {w[2]:+.2f}]"
            + self.RESET
            + self.BOLD
            + " °/s"
        )
        sys.stdout.write(" " * 37)
        sys.stdout.write("║\n")

        B = self._telemetry.mag_field
        sys.stdout.write(
            "║  Mag Field: "
            + self.YELLOW
            + f"[{B[0]:+.1f}, {B[1]:+.1f}, {B[2]:+.1f}]"
            + self.RESET
            + self.BOLD
            + " µT"
        )
        sys.stdout.write(" " * 33)
        sys.stdout.write("║\n")

        sys.stdout.write("╠" + "═" * 78 + "╣\n")
        sys.stdout.write(self.RESET)

    def _draw_actuators(self):
        """Draw actuator states."""
        sys.stdout.write(self.BOLD)

        sys.stdout.write("║  Actuators:\n")

        mtq = self._telemetry.mtq_moment
        sys.stdout.write("║    MTQ (A·m²):  [" + self.CYAN)
        sys.stdout.write(
            f" {mtq[0]:+.3f}, {mtq[1]:+.3f}, {mtq[2]:+.3f}" + self.RESET + self.BOLD + "]"
        )
        sys.stdout.write(" " * 35)
        sys.stdout.write("║\n")

        rw = self._telemetry.rw_speed
        sys.stdout.write("║    RW (rad/s):  [" + self.GREEN)
        sys.stdout.write(
            f" {rw[0]:+.3f}, {rw[1]:+.3f}, {rw[2]:+.3f}" + self.RESET + self.BOLD + "]"
        )
        sys.stdout.write(" " * 34)
        sys.stdout.write("║\n")

        sys.stdout.write("╠" + "═" * 78 + "╣\n")
        sys.stdout.write(self.RESET)

    def _draw_menu(self):
        """Draw the menu bar."""
        sys.stdout.write(self.BOLD)

        sys.stdout.write(
            "║  [1] DETUMBLE  [2] SAFE  [3] NOMINAL  [4] DIAG  [5] PAYLOAD  [6] REBOOT  ║\n"
        )
        sys.stdout.write("║")

        v_color = self.GREEN if self._visualizer else self.DIM
        r_color = self.GREEN if self._recording else self.DIM
        l_color = self.GREEN if self._logging else self.DIM
        s_color = self.GREEN if self._is_simulation else self.YELLOW

        sys.stdout.write(f" {v_color}[V]{self.RESET}{self.BOLD} Visualizer  ")
        sys.stdout.write(f"{r_color}[R]{self.RESET}{self.BOLD} Record  ")
        sys.stdout.write(f"{s_color}[S]{self.RESET}{self.BOLD} Sim Mode  ")
        sys.stdout.write(f"{l_color}[L]{self.RESET}{self.BOLD} Log  ")
        sys.stdout.write(self.RED + "[Q] Quit" + self.RESET + self.BOLD)

        sys.stdout.write(" " * 22)
        sys.stdout.write("║\n")

        sys.stdout.write("╚" + "═" * 78 + "╝\n")
        sys.stdout.write(self.RESET)

    def _draw_messages(self):
        """Draw status messages."""
        if self._messages:
            sys.stdout.write(self.BOLD)
            for msg in self._messages:
                sys.stdout.write(self.DIM + msg + self.RESET + "\n")
            sys.stdout.write(self.RESET)

    def _draw_battery_bar(self, voltage: float) -> str:
        """Draw an ASCII battery bar."""
        if voltage <= 0:
            bar = "[" + self.RED + "░░░░░░░░░" + self.RESET + "]"
            return bar

        max_v = 8.4
        min_v = 6.0
        ratio = (voltage - min_v) / (max_v - min_v)
        ratio = max(0.0, min(1.0, ratio))

        filled = int(ratio * 10)
        empty = 10 - filled

        if ratio > 0.7:
            color = self.GREEN
        elif ratio > 0.3:
            color = self.YELLOW
        else:
            color = self.RED

        bar = "[" + color + "█" * filled + "░" * empty + self.RESET + "]"
        return bar

    def _format_time(self, seconds: float) -> str:
        """Format simulation time as HH:MM:SS."""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    def _get_connection_color(self, state: str) -> str:
        """Get color for connection state."""
        if state == "PICO_CONNECTED":
            return self.GREEN
        elif state == "PICO_NO_GPS":
            return self.YELLOW
        else:
            return self.CYAN

    def _get_mode_color(self, mode: str) -> str:
        """Get color for flight mode."""
        colors = {
            "BOOT": self.YELLOW,
            "SAFE": self.RED,
            "DETUMBLE": self.MAGENTA,
            "NOMINAL": self.GREEN,
            "DIAGNOSTIC": self.CYAN,
            "PAYLOAD": self.BLUE,
        }
        return colors.get(mode, self.WHITE)

    def _get_battery_color(self, voltage: float) -> str:
        """Get color for battery voltage."""
        if voltage > 7.0:
            return self.GREEN
        elif voltage > 6.5:
            return self.YELLOW
        else:
            return self.RED


def create_demo_telemetry() -> TelemetryData:
    """Create demo telemetry data for testing."""
    return TelemetryData(
        battery_voltage=7.52,
        temperature=25.3,
        flight_mode="NOMINAL",
        energy_state="NOMINAL",
        quaternion_valid=True,
        euler_deg=[12.45, -5.23, 178.90],
        rates_deg_s=[0.05, -0.03, 0.12],
        quaternion=[0.923, 0.001, 0.384, 0.001],
        mag_field=[24.5, -12.3, 45.1],
        mtq_moment=[0.050, -0.020, 0.000],
        rw_speed=[0.000, 0.000, 0.000],
    )


def create_demo_gps() -> GpsData:
    """Create demo GPS data for testing."""
    return GpsData(
        latitude=-34.6,
        longitude=-58.4,
        altitude_km=450,
        valid=True,
    )


def main():
    """Demo main loop."""
    ui = TerminalUI()
    ui.enable_input()

    telemetry = create_demo_telemetry()
    gps = create_demo_gps()

    sim_time = 0.0
    start_time = time.time()

    print("Terminal UI Demo - Press keys to interact, Q to quit")
    time.sleep(0.5)

    try:
        while True:
            ui.update(telemetry, gps, "SIMULATION", sim_time)
            ui.draw()

            cmd = ui.handle_input()
            if cmd:
                if cmd == "Q":
                    break
                elif cmd == "1":
                    telemetry.flight_mode = "DETUMBLE"
                    ui.print_message("Flight mode: DETUMBLE")
                elif cmd == "2":
                    telemetry.flight_mode = "SAFE"
                    ui.print_message("Flight mode: SAFE")
                elif cmd == "3":
                    telemetry.flight_mode = "NOMINAL"
                    ui.print_message("Flight mode: NOMINAL")
                elif cmd == "4":
                    telemetry.flight_mode = "DIAGNOSTIC"
                    ui.print_message("Flight mode: DIAGNOSTIC")
                elif cmd == "5":
                    telemetry.flight_mode = "PAYLOAD"
                    ui.print_message("Flight mode: PAYLOAD")
                elif cmd == "6":
                    telemetry.flight_mode = "BOOT"
                    ui.print_message("Flight mode: BOOT (reboot)")
                elif cmd == "V":
                    ui._visualizer = not ui._visualizer
                    ui.print_message(f"Visualizer: {'ON' if ui._visualizer else 'OFF'}")
                elif cmd == "R":
                    ui._recording = not ui._recording
                    ui.print_message(f"Recording: {'ON' if ui._recording else 'OFF'}")
                elif cmd == "S":
                    ui._is_simulation = not ui._is_simulation
                    gps.valid = not ui._is_simulation
                    ui.print_message(f"Simulation mode: {'ON' if ui._is_simulation else 'OFF'}")
                elif cmd == "L":
                    ui._logging = not ui._logging
                    ui.print_message(f"Logging: {'ON' if ui._logging else 'OFF'}")

            time.sleep(0.05)
            sim_time = time.time() - start_time

            telemetry.euler_deg[0] += 0.01
            if telemetry.euler_deg[0] > 180:
                telemetry.euler_deg[0] -= 360

    except KeyboardInterrupt:
        pass
    finally:
        ui.close()


if __name__ == "__main__":
    main()

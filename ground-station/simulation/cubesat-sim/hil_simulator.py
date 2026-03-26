"""
hil_simulator.py
Main HIL simulation loop.

Ties together:
  - AttitudeDynamics  (port of attitude_dynamics.c)
  - MagneticModel     (IGRF / dipole)
  - HILInterface      (serial link to actuator emulators)

Run modes:
  1. STUB mode (no hardware):
       python hil_simulator.py --stub --scenario detumble

  2. Serial mode (with emulator hardware):
       python hil_simulator.py --port /dev/ttyUSB0

  3. One-shot test:
       python hil_simulator.py --stub --scenario step --duration 30
"""

import argparse
import time
import json
import sys
import numpy as np
from datetime import datetime, UTC
from typing import Optional

from attitude_dynamics import AttitudeDynamics
from magnetic_model import (
    get_magnetic_field_ned,
    ned_to_body,
    magnetorquer_torque,
    CircularOrbit,
)
from hil_interface import HILInterface, list_serial_ports

# --------------------------------------------------------------------------- #
#  Simulation configuration                                                     #
# --------------------------------------------------------------------------- #

# Control loop rate — matches AttitudeControl task (20 Hz)
SIM_RATE_HZ = 20
DT = 1.0 / SIM_RATE_HZ

# 1U CubeSat inertia tensor [kg·m²] — adjust for your actual mass model
IXX = 0.002
IYY = 0.002
IZZ = 0.001

# Orbital parameters (LEO SSO — typical for 1U)
ORBIT_ALT_KM = 400.0
ORBIT_INC_DEG = 97.0

# Disturbance torques [N·m] — gravity gradient + residual magnetic
DISTURBANCE_SCALE = 1e-7


# --------------------------------------------------------------------------- #
#  Test scenarios                                                               #
# --------------------------------------------------------------------------- #

SCENARIOS = {
    "detumble": {
        "desc": "High initial rates — validates B-dot detumbling (FR-6, FR-9)",
        "euler_deg": [0.0, 0.0, 0.0],
        "rates_deg_s": [5.0, -8.0, 3.0],
    },
    "step": {
        "desc": "Step attitude command — validates LQR/PID response (FR-4, T-CLS-01..06)",
        "euler_deg": [10.0, -5.0, 20.0],
        "rates_deg_s": [0.0, 0.0, 0.0],
    },
    "momentum_sat": {
        "desc": "Sustained torque — triggers RW saturation + momentum dump (T-MDT-01..05)",
        "euler_deg": [0.0, 0.0, 0.0],
        "rates_deg_s": [0.1, 0.1, 0.1],
    },
    "zero": {
        "desc": "Zero initial condition — baseline stability test",
        "euler_deg": [0.0, 0.0, 0.0],
        "rates_deg_s": [0.0, 0.0, 0.0],
    },
}


# --------------------------------------------------------------------------- #
#  Disturbance torque model                                                     #
# --------------------------------------------------------------------------- #


def gravity_gradient_torque(euler: np.ndarray, inertia: np.ndarray, alt_km: float) -> np.ndarray:
    """
    Gravity gradient torque — dominant disturbance for nadir-pointing CubeSat.
    tau_gg = (3 * mu / r^3) * (I_z - I_y) * sin(theta) * cos(theta)  per axis.
    Simplified single-axis version for HIL purposes.
    """
    mu = 3.986e14
    r = 6.371e6 + alt_km * 1e3
    n_sq = mu / r**3  # [rad²/s²]

    Ixx, Iyy, Izz = inertia
    roll, pitch, _ = euler

    tgg_x = 3 * n_sq * (Izz - Iyy) * np.sin(pitch) * np.cos(pitch)
    tgg_y = 3 * n_sq * (Izz - Ixx) * np.sin(roll) * np.cos(roll)
    tgg_z = 0.0

    return np.array([tgg_x, tgg_y, tgg_z])


def random_disturbance() -> np.ndarray:
    """Small random disturbance torque (solar radiation, residual magnetic)."""
    return np.random.normal(0, DISTURBANCE_SCALE, 3)


# --------------------------------------------------------------------------- #
#  Telemetry logger                                                             #
# --------------------------------------------------------------------------- #


class TelemetryLogger:
    """Logs simulation state to a JSON-lines file for post-processing."""

    def __init__(self, filename: str):
        self.filename = filename
        self._f = open(filename, "w")
        self._count = 0
        print(f"[LOG] Telemetry → {filename}")

    def log(
        self,
        t: float,
        euler_deg: np.ndarray,
        rates_deg_s: np.ndarray,
        rw_torque: np.ndarray,
        mtq_dipole: np.ndarray,
        B_body: np.ndarray,
        lat: float,
        lon: float,
    ):
        record = {
            "t": round(t, 3),
            "euler_deg": euler_deg.round(4).tolist(),
            "rates_deg_s": rates_deg_s.round(4).tolist(),
            "rw_torque_Nm": rw_torque.round(8).tolist(),
            "mtq_dipole_Am2": mtq_dipole.round(6).tolist(),
            "B_body_nT": (B_body * 1e9).round(2).tolist(),
            "lat": round(lat, 4),
            "lon": round(lon, 4),
        }
        self._f.write(json.dumps(record) + "\n")
        self._count += 1

    def flush(self):
        self._f.flush()

    def close(self):
        self._f.close()
        print(f"[LOG] {self._count} records written to {self.filename}")


# --------------------------------------------------------------------------- #
#  Main simulation loop                                                         #
# --------------------------------------------------------------------------- #


class HILSimulator:
    """
    Main HIL simulation loop.

    Each cycle (50 ms / 20 Hz):
      1. Read actuator commands from HILInterface (or stub)
      2. Get orbital position → IGRF magnetic field
      3. Compute magnetorquer torque: tau_mtq = dipole x B
      4. Add gravity gradient + random disturbances
      5. Integrate attitude dynamics (RK2)
      6. Print / log state
    """

    def __init__(
        self,
        hil: HILInterface,
        scenario: str = "zero",
        duration_s: Optional[float] = None,
        log_file: Optional[str] = None,
        verbose: bool = True,
    ):
        self.hil = hil
        self.duration = duration_s
        self.verbose = verbose

        # Subsystems
        self.dynamics = AttitudeDynamics(ixx=IXX, iyy=IYY, izz=IZZ)
        self.orbit = CircularOrbit(alt_km=ORBIT_ALT_KM, inclination_deg=ORBIT_INC_DEG)

        # Apply scenario initial condition
        sc = SCENARIOS.get(scenario, SCENARIOS["zero"])
        e = np.asarray(sc["euler_deg"], dtype=float)
        w = np.asarray(sc["rates_deg_s"], dtype=float)
        e_rad = np.radians(e)
        w_rad = np.radians(w)
        self.dynamics.set_initial_condition(
            float(e_rad[0]),
            float(e_rad[1]),
            float(e_rad[2]),
            float(w_rad[0]),
            float(w_rad[1]),
            float(w_rad[2]),
        )
        print(f"[SIM] Scenario: '{scenario}' — {sc['desc']}")
        print(f"[SIM] Initial euler: {e.tolist()} deg | rates: {w.tolist()} deg/s")

        # Telemetry logger
        self.logger = TelemetryLogger(log_file) if log_file else None

        # State
        self.t = 0.0
        self._loop_count = 0
        self._running = False

    def run(self):
        self._running = True
        self.hil.start()
        print(f"[SIM] Starting at {SIM_RATE_HZ} Hz | dt={DT*1000:.1f} ms")
        print(
            f"{'t[s]':>7}  {'roll°':>8}  {'pitch°':>8}  {'yaw°':>8}  "
            f"{'p°/s':>7}  {'q°/s':>7}  {'r°/s':>7}  {'|tau_rw|':>10}  {'mode':>6}"
        )
        print("-" * 85)

        try:
            while self._running:
                loop_start = time.monotonic()

                self._step()

                # Timing: sleep to maintain 20 Hz
                elapsed = time.monotonic() - loop_start
                sleep_t = DT - elapsed
                if sleep_t > 0:
                    time.sleep(sleep_t)

                # Duration check
                if self.duration and self.t >= self.duration:
                    print(f"\n[SIM] Duration {self.duration}s reached. Done.")
                    break

        except KeyboardInterrupt:
            print("\n[SIM] Interrupted by user.")
        finally:
            self._running = False
            self.hil.stop()
            if self.logger:
                self.logger.close()
            stats = self.hil.stats()
            print(
                f"[SIM] Packets received: {stats['rx_packets']} | "
                f"Parse errors: {stats['parse_errors']}"
            )

    def _step(self):
        # 1. Actuator commands from OBC (via emulator or stub)
        cmd = self.hil.get_commands()
        rw_torque = cmd.rw_torque if cmd.valid else np.zeros(3)
        mtq_dipole = cmd.mtq_dipole if cmd.valid else np.zeros(3)

        # 2. Orbital position + magnetic field
        lat, lon, alt = self.orbit.position(self.t)
        B_ned = get_magnetic_field_ned(lat, lon, alt, date=datetime.now(UTC))
        B_body = ned_to_body(B_ned, self.dynamics.state.euler)

        # 3. Magnetorquer torque
        tau_mtq = magnetorquer_torque(mtq_dipole, B_body)

        # 4. Disturbances
        tau_gg = gravity_gradient_torque(
            self.dynamics.state.euler,
            self.dynamics.state.inertia,
            alt,
        )
        tau_dist = random_disturbance()

        # 5. Total torque
        tau_total = rw_torque + tau_mtq + tau_gg + tau_dist

        # 6. Integrate dynamics
        self.dynamics.step(tau_total, DT)

        # 7. Log / print
        e_deg = self.dynamics.euler_deg
        w_deg = self.dynamics.rates_deg_s
        tau_norm = np.linalg.norm(rw_torque)

        # Determine rough flight mode based on angular rate magnitude
        rate_norm = np.linalg.norm(self.dynamics.state.angular_rates)
        mode = "DETUMBLE" if rate_norm > np.radians(2) else "NOMINAL"

        if self.verbose and self._loop_count % 20 == 0:  # print every 1s
            print(
                f"{self.t:>7.1f}  {e_deg[0]:>8.3f}  {e_deg[1]:>8.3f}  {e_deg[2]:>8.3f}  "
                f"{w_deg[0]:>7.3f}  {w_deg[1]:>7.3f}  {w_deg[2]:>7.3f}  "
                f"{tau_norm:>10.2e}  {mode:>8}"
            )

        if self.logger and self._loop_count % 2 == 0:  # log at 10 Hz
            self.logger.log(self.t, e_deg, w_deg, rw_torque, mtq_dipole, B_body, lat, lon)
            if self._loop_count % 200 == 0:
                self.logger.flush()

        self.t += DT
        self._loop_count += 1


# --------------------------------------------------------------------------- #
#  CLI entry point                                                              #
# --------------------------------------------------------------------------- #


def main():
    parser = argparse.ArgumentParser(description="CubeSat HIL Attitude Dynamics Simulator")
    parser.add_argument(
        "--stub", action="store_true", help="Run without serial hardware (stub mode)"
    )
    parser.add_argument(
        "--port",
        type=str,
        default=None,
        help="Serial port for actuator emulator (e.g. /dev/ttyUSB0)",
    )
    parser.add_argument(
        "--baud", type=int, default=115200, help="Serial baud rate (default: 115200)"
    )
    parser.add_argument(
        "--scenario",
        choices=list(SCENARIOS.keys()),
        default="zero",
        help="Initial condition scenario",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=None,
        help="Simulation duration in seconds (default: run forever)",
    )
    parser.add_argument("--log", type=str, default=None, help="Output JSON-lines log file path")
    parser.add_argument(
        "--list-ports", action="store_true", help="List available serial ports and exit"
    )
    args = parser.parse_args()

    if args.list_ports:
        ports = list_serial_ports()
        if ports:
            for dev, desc in ports:
                print(f"  {dev:20s}  {desc}")
        else:
            print("No serial ports found.")
        sys.exit(0)

    # HIL interface
    hil = HILInterface(
        port=args.port,
        baud=args.baud,
        stub=args.stub or (args.port is None),
    )

    # Log file: auto-name if --log not given
    log_file = (
        args.log or f"hil_log_{args.scenario}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jsonl"
    )

    # Run simulator
    sim = HILSimulator(
        hil=hil,
        scenario=args.scenario,
        duration_s=args.duration,
        log_file=log_file,
        verbose=True,
    )
    sim.run()


if __name__ == "__main__":
    main()

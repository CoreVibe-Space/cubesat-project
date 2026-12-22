"""
hil_simulator.py
Main HIL simulation loop.

Ties together:
  - AttitudeDynamics  (port of attitude_dynamics.c)
  - MagneticModel     (IGRF / dipole)
  - HILInterface      (serial link to actuator emulators)
  - SensorEmulator   (I2C sensor emulation)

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
from power_model import EPS, OrbitalPower, PowerState
from thermal_model import OrbitalThermal, ThermalState, ThermalMetrics

try:
    from sensor_emulator import SensorEmulator, IMUData, MagData

    _HAS_SENSOR_EMULATOR = True
except ImportError:
    _HAS_SENSOR_EMULATOR = False
    SensorEmulator = None  # type: ignore[assignment,misc]
    IMUData = None  # type: ignore[assignment,misc]
    MagData = None  # type: ignore[assignment,misc]

# --------------------------------------------------------------------------- #
#  Simulation configuration                                                     #
# --------------------------------------------------------------------------- #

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

    def __init__(self, filename: str, include_sensor_data: bool = False):
        self.filename = filename
        self._f = open(filename, "w")
        self._count = 0
        self.include_sensor_data = include_sensor_data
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
        imu_data: Optional[IMUData] = None,
        mag_data: Optional[MagData] = None,
        temperature: Optional[float] = None,
        power_soc: Optional[float] = None,
        power_state: Optional[str] = None,
        power_generated_W: Optional[float] = None,
        power_consumed_W: Optional[float] = None,
        thermal_temp_C: Optional[float] = None,
        thermal_state: Optional[str] = None,
        thermal_gain_W: Optional[float] = None,
        thermal_loss_W: Optional[float] = None,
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

        if power_soc is not None:
            record["power_soc"] = round(power_soc, 4)
        if power_state is not None:
            record["power_state"] = power_state
        if power_generated_W is not None:
            record["power_generated_W"] = round(power_generated_W, 4)
        if power_consumed_W is not None:
            record["power_consumed_W"] = round(power_consumed_W, 4)

        if thermal_temp_C is not None:
            record["thermal_temp_C"] = round(thermal_temp_C, 2)
        if thermal_state is not None:
            record["thermal_state"] = thermal_state
        if thermal_gain_W is not None:
            record["thermal_gain_W"] = round(thermal_gain_W, 4)
        if thermal_loss_W is not None:
            record["thermal_loss_W"] = round(thermal_loss_W, 4)

        if self.include_sensor_data and imu_data is not None:
            record["imu_accel_m_s2"] = [
                round(imu_data.ax, 4),
                round(imu_data.ay, 4),
                round(imu_data.az, 4),
            ]
            record["imu_gyro_rad_s"] = [
                round(imu_data.gx, 5),
                round(imu_data.gy, 5),
                round(imu_data.gz, 5),
            ]

        if self.include_sensor_data and mag_data is not None:
            record["mag_body_ut"] = [
                round(mag_data.mx, 3),
                round(mag_data.my, 3),
                round(mag_data.mz, 3),
            ]

        if self.include_sensor_data and temperature is not None:
            record["temperature_C"] = round(temperature, 2)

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
      6. Update sensor emulator with current state
      7. Read sensor data (IMU, magnetometer, temperature)
      8. Print / log state
    """

    def __init__(
        self,
        hil: HILInterface,
        scenario: str = "zero",
        duration_s: Optional[float] = None,
        log_file: Optional[str] = None,
        verbose: bool = True,
        enable_sensors: bool = False,
        use_igrf: bool = True,
        add_sensor_noise: bool = True,
        beta_angle_deg: float = 0.0,
    ):
        self.hil = hil
        self.duration = duration_s
        self.verbose = verbose
        self.beta_angle_deg = beta_angle_deg

        # Subsystems
        self.dynamics = AttitudeDynamics(ixx=IXX, iyy=IYY, izz=IZZ)
        self.orbit = CircularOrbit(alt_km=ORBIT_ALT_KM, inclination_deg=ORBIT_INC_DEG)
        self.power_system = OrbitalPower(orbit_alt_km=ORBIT_ALT_KM, orbit_inc_deg=ORBIT_INC_DEG)
        self.thermal_system = OrbitalThermal(
            orbit_alt_km=ORBIT_ALT_KM, orbit_inc_deg=ORBIT_INC_DEG, beta_deg=beta_angle_deg
        )

        # Sensor emulator (optional)
        self.sensor_emulator: Optional[SensorEmulator] = None
        self.enable_sensors = enable_sensors and _HAS_SENSOR_EMULATOR
        self.include_sensor_data_in_log = False

        if self.enable_sensors:
            try:
                self.sensor_emulator = SensorEmulator(
                    use_igrf=use_igrf,
                    add_noise=add_sensor_noise,
                    orbit_alt_km=ORBIT_ALT_KM,
                    orbit_inc_deg=ORBIT_INC_DEG,
                )
                self.sensor_emulator.start()
                self.include_sensor_data_in_log = True
                print(f"[SIM] Sensor emulator enabled (IGRF={use_igrf}, noise={add_sensor_noise})")
            except Exception as exc:
                print(f"[SIM] Warning: Failed to start sensor emulator: {exc}")
                self.enable_sensors = False
        elif enable_sensors and not _HAS_SENSOR_EMULATOR:
            print("[SIM] Warning: sensor_emulator.py not available, running without sensors")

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
        self.logger = (
            TelemetryLogger(log_file, self.include_sensor_data_in_log) if log_file else None
        )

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
            f"{'p°/s':>7}  {'q°/s':>7}  {'r°/s':>7}  {'|tau_rw|':>10}  "
            f"{'mode':>8}  {'SoC':>6}  {'PwrSt':>8}  {'Temp°C':>7}"
        )
        print("-" * 110)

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
            if self.sensor_emulator:
                self.sensor_emulator.stop()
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

        # 7. Update sensor emulator with current state
        imu_data = None
        mag_data = None
        temperature = None

        if self.enable_sensors and self.sensor_emulator:
            self.sensor_emulator.update_from_dynamics(
                self.dynamics.state.euler,
                self.dynamics.state.angular_rates,
            )
            imu_data = self.sensor_emulator.read_imu()
            mag_data = self.sensor_emulator.read_mag()
            temperature = self.sensor_emulator.read_temp()

        # 8. Update power system
        rate_norm = np.linalg.norm(self.dynamics.state.angular_rates)
        flight_mode = "DETUMBLE" if rate_norm > np.radians(2) else "NOMINAL"
        self.power_system.eps.mode = flight_mode
        power_metrics = self.power_system.update(
            self.t,
            beta_deg=self.beta_angle_deg,
            temperature_C=temperature if temperature is not None else 25.0,
            dt_s=DT,
        )

        # 9. Update thermal system
        power_consumed = power_metrics.consumed_W
        if (
            power_metrics.power_state == PowerState.CRITICAL
            or power_metrics.power_state == PowerState.EMERGENCY
        ):
            power_consumed += 0.5
        thermal_metrics = self.thermal_system.update(
            t_s=self.t,
            power_consumed_W=power_consumed,
            dt_s=DT,
        )

        # 9. Log / print
        e_deg = self.dynamics.euler_deg
        w_deg = self.dynamics.rates_deg_s
        tau_norm = np.linalg.norm(rw_torque)

        if self.verbose and self._loop_count % 20 == 0:  # print every 1s
            print(
                f"{self.t:>7.1f}  {e_deg[0]:>8.3f}  {e_deg[1]:>8.3f}  {e_deg[2]:>8.3f}  "
                f"{w_deg[0]:>7.3f}  {w_deg[1]:>7.3f}  {w_deg[2]:>7.3f}  "
                f"{tau_norm:>10.2e}  {flight_mode:>8}  "
                f"{power_metrics.battery_soc*100:>5.1f}%  {power_metrics.power_state.value:>8}  "
                f"{thermal_metrics.temperature_C:>6.1f}"
            )

        if self.logger and self._loop_count % 2 == 0:  # log at 10 Hz
            self.logger.log(
                self.t,
                e_deg,
                w_deg,
                rw_torque,
                mtq_dipole,
                B_body,
                lat,
                lon,
                imu_data=imu_data,
                mag_data=mag_data,
                temperature=temperature,
                power_soc=power_metrics.battery_soc,
                power_state=power_metrics.power_state.value,
                power_generated_W=power_metrics.generated_W,
                power_consumed_W=power_metrics.consumed_W,
                thermal_temp_C=thermal_metrics.temperature_C,
                thermal_state=thermal_metrics.state.value,
                thermal_gain_W=thermal_metrics.heat_gain_W,
                thermal_loss_W=thermal_metrics.heat_loss_W,
            )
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
    parser.add_argument(
        "--enable-sensors",
        action="store_true",
        help="Enable sensor emulator (IMU, magnetometer, temperature)",
    )
    parser.add_argument(
        "--no-igrf",
        action="store_true",
        help="Use dipole magnetic field model instead of IGRF-13",
    )
    parser.add_argument(
        "--no-sensor-noise",
        action="store_true",
        help="Disable sensor noise for deterministic output",
    )
    parser.add_argument(
        "--beta-angle",
        type=float,
        default=0.0,
        help="Sun beta angle in degrees (orbit plane vs sun)",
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
        enable_sensors=args.enable_sensors,
        use_igrf=not args.no_igrf,
        add_sensor_noise=not args.no_sensor_noise,
        beta_angle_deg=args.beta_angle,
    )
    sim.run()


if __name__ == "__main__":
    main()

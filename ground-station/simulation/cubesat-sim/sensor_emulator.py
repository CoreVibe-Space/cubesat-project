"""
sensor_emulator.py
Emulates I2C sensors for HIL testing - provides realistic sensor data to OBC.

This module creates virtual I2C devices that the OBC can read from, simulating:
- MPU6050 IMU (accelerometer + gyroscope)
- HMC5883L magnetometer
- TMP102 temperature sensor

The emulator generates data based on the current spacecraft attitude and orbital position,
providing a realistic HIL test environment.

Usage:
    from sensor_emulator import SensorEmulator
    emulator = SensorEmulator()
    emulator.start()
    
    # Read sensor data (called by OBC I2C driver)
    imu_data = emulator.read_imu()    # [ax, ay, az, gx, gy, gz]
    mag_data = emulator.read_mag()    # [mx, my, mz]
    temp = emulator.read_temp()       # temperature in Celsius
"""

import time
import threading
import numpy as np
from dataclasses import dataclass
from typing import Optional
from datetime import datetime, UTC

try:
    from ppigrf import igrf as get_igrf
    _HAS_IGRF = True
except ImportError:
    _HAS_IGRF = False


# ============================================================================ #
#  Physical constants                                                          #
# ============================================================================ #

EARTH_RADIUS_M = 6.371e6
MU_EARTH = 3.986e14  # m³/s²


# ============================================================================ #
#  Sensor data structures                                                      #
# ============================================================================ #


@dataclass
class IMUData:
    """MPU6050 accelerometer and gyroscope data."""
    ax: float  # m/s²
    ay: float
    az: float
    gx: float  # rad/s
    gy: float
    gz: float
    timestamp_us: int


@dataclass
class MagData:
    """Magnetometer data (body frame)."""
    mx: float  # µT
    my: float
    mz: float
    timestamp_us: int


@dataclass
class SensorState:
    """Complete sensor state for simulation."""
    imu: IMUData
    mag: MagData
    temp: float
    gps_lat: float
    gps_lon: float
    gps_alt: float


# ============================================================================ #
#  Sensor noise models                                                         #
# ============================================================================ #


class SensorNoise:
    """Sensor noise models for realistic data generation."""

    # MPU6050 typical noise (from datasheet)
    IMU_ACCEL_NOISE_M_S2 = 0.04  # ±2g range, 16-bit ADC
    IMU_GYRO_NOISE_RAD_S = 0.0005  # ±250°/s range

    # HMC5883L typical noise
    MAG_NOISE_UT = 0.5  # ±8.1 Gauss range, 12-bit

    # TMP102 typical accuracy
    TEMP_NOISE_C = 0.5

    @staticmethod
    def add_gaussian(value: float, std: float) -> float:
        return value + np.random.normal(0, std)

    @staticmethod
    def quantize(value: float, bits: int, range_val: float) -> float:
        lsb = 2 * range_val / (2 ** bits)
        return round(value / lsb) * lsb


# ============================================================================ #
#  Orbital position provider                                                   #
# ============================================================================ #


class OrbitalPosition:
    """
    Provides orbital position for sensor simulation.
    Can use real propagation or simple circular orbit model.
    """

    def __init__(
        self,
        alt_km: float = 400.0,
        inclination_deg: float = 97.0,
        raan_deg: float = 0.0,
        use_igrf: bool = True
    ):
        self.alt_km = alt_km
        self.inc = np.radians(inclination_deg)
        self.raan = np.radians(raan_deg)
        self.use_igrf = use_igrf and _HAS_IGRF

        # Orbital period (Kepler's 3rd law)
        r = EARTH_RADIUS_M + alt_km * 1000
        self.period_s = 2 * np.pi * np.sqrt(r**3 / MU_EARTH)
        self.mean_motion = 2 * np.pi / self.period_s

    def get_position(self, t_s: float) -> tuple[float, float, float]:
        """Returns (lat, lon, alt_km) at time t_s."""
        nu = self.mean_motion * t_s

        x_orb = np.cos(nu)
        y_orb = np.sin(nu)

        # Simplified ECI (ignores Earth rotation for short sims)
        x_eci = np.cos(self.raan) * x_orb - np.sin(self.raan) * np.cos(self.inc) * y_orb
        y_eci = np.sin(self.raan) * x_orb + np.cos(self.raan) * np.cos(self.inc) * y_orb
        z_eci = np.sin(self.inc) * y_orb

        lat_rad = np.arcsin(np.clip(z_eci, -1, 1))
        lon_rad = np.arctan2(y_eci, x_eci)

        return np.degrees(lat_rad), np.degrees(lon_rad), self.alt_km

    def get_magnetic_field_ned(self, lat_deg: float, lon_deg: float, alt_km: float) -> np.ndarray:
        """Returns magnetic field in NED frame [T]."""
        if self.use_igrf:
            try:
                date = datetime.now(UTC).replace(tzinfo=None)
                Be, Bn, Bu = get_igrf(lon_deg, lat_deg, alt_km, date)
                return np.array([Bn * 1e-9, Be * 1e-9, -Bu * 1e-9])
            except Exception:
                pass

        # Fallback to dipole model
        return self._dipole_field(lat_deg, lon_deg, alt_km)

    def _dipole_field(self, lat_deg: float, lon_deg: float, alt_km: float) -> np.ndarray:
        """Simple dipole approximation fallback."""
        dipole_moment = 8.0e22  # A·m²
        lat = np.radians(lat_deg)
        r = EARTH_RADIUS_M + alt_km * 1000
        mu0 = 4 * np.pi * 1e-7

        B_r = -(mu0 * dipole_moment) / (4 * np.pi * r**3) * 2 * np.sin(lat)
        B_theta = -(mu0 * dipole_moment) / (4 * np.pi * r**3) * np.cos(lat)

        B_north = -B_theta
        B_east = 0.0
        B_down = -B_r

        return np.array([B_north, B_east, B_down])


# ============================================================================ #
#  Main sensor emulator                                                        #
# ============================================================================ #


class SensorEmulator:
    """
    Emulates spacecraft sensors for HIL testing.

    Generates realistic I2C sensor data based on:
    - Current attitude (Euler angles)
    - Angular rates
    - Orbital position
    - Magnetic field (IGRF or dipole)

    The emulator runs in its own thread to maintain real-time data generation.
    """

    # I2C addresses (matching OBC drivers)
    MPU6050_ADDR = 0x68
    HMC5883L_ADDR = 0x1E
    TMP102_ADDR = 0x48

    def __init__(
        self,
        use_igrf: bool = True,
        add_noise: bool = True,
        orbit_alt_km: float = 400.0,
        orbit_inc_deg: float = 97.0,
    ):
        self.orbit = OrbitalPosition(
            alt_km=orbit_alt_km,
            inclination_deg=orbit_inc_deg,
            use_igrf=use_igrf
        )
        self.add_noise = add_noise

        # Current state
        self._euler_rad = np.array([0.0, 0.0, 0.0])  # roll, pitch, yaw
        self._angular_rates = np.array([0.0, 0.0, 0.0])  # rad/s
        self._lock = threading.Lock()

        # GPS state
        self._gps_valid = False
        self._gps_lat = 0.0
        self._gps_lon = 0.0
        self._gps_alt = orbit_alt_km * 1000.0  # meters
        self._gps_utc = 0

        # Thread
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._update_period = 0.05  # 20 Hz, matches OBC sensor rate

    def start(self):
        """Start sensor emulation."""
        if self._running:
            return

        self._running = True
        self._thread = threading.Thread(target=self._update_loop, daemon=True)
        self._thread.start()
        print(f"[SENSOR] Emulator started (IGRF={self.orbit.use_igrf}, noise={self.add_noise})")

    def stop(self):
        """Stop sensor emulation."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=1.0)

    def set_attitude(self, euler_rad: np.ndarray):
        """Update current attitude ( radians)."""
        with self._lock:
            self._euler_rad = np.asarray(euler_rad, dtype=float).copy()

    def set_angular_rates(self, rates_rad_s: np.ndarray):
        """Update current angular rates (rad/s)."""
        with self._lock:
            self._angular_rates = np.asarray(rates_rad_s, dtype=float).copy()

    def update_from_dynamics(self, euler_rad: np.ndarray, rates_rad_s: np.ndarray):
        """Update both attitude and rates (called each simulation step)."""
        with self._lock:
            self._euler_rad = np.asarray(euler_rad, dtype=float).copy()
            self._angular_rates = np.asarray(rates_rad_s, dtype=float).copy()

    def read_imu(self) -> IMUData:
        """
        Read IMU data (MPU6050 emulation).
        Returns accelerometer [m/s²] and gyroscope [rad/s] data.
        """
        with self._lock:
            euler = self._euler_rad.copy()
            rates = self._angular_rates.copy()

        # Add noise if enabled
        if self.add_noise:
            ax = SensorNoise.add_gaussian(0, SensorNoise.IMU_ACCEL_NOISE_M_S2)
            ay = SensorNoise.add_gaussian(0, SensorNoise.IMU_ACCEL_NOISE_M_S2)
            az = SensorNoise.add_gaussian(9.81, SensorNoise.IMU_ACCEL_NOISE_M_S2)  # gravity
            gx = SensorNoise.add_gaussian(rates[0], SensorNoise.IMU_GYRO_NOISE_RAD_S)
            gy = SensorNoise.add_gaussian(rates[1], SensorNoise.IMU_GYRO_NOISE_RAD_S)
            gz = SensorNoise.add_gaussian(rates[2], SensorNoise.IMU_GYRO_NOISE_RAD_S)
        else:
            ax, ay, az = 0, 0, 9.81
            gx, gy, gz = rates

        return IMUData(
            ax=ax, ay=ay, az=az,
            gx=gx, gy=gy, gz=gz,
            timestamp_us=int(time.time() * 1e6)
        )

    def read_mag(self) -> MagData:
        """
        Read magnetometer data (HMC5883L emulation).
        Returns magnetic field in body frame [µT].
        """
        with self._lock:
            euler = self._euler_rad.copy()

        # Get orbital position
        t = time.monotonic()
        lat, lon, alt = self.orbit.get_position(t)

        # Get magnetic field in NED frame
        B_ned = self.orbit.get_magnetic_field_ned(lat, lon, alt)

        # Rotate to body frame (ZYX Euler convention)
        R_ned2body = self._euler_to_rotation_matrix(euler)
        B_body = R_ned2body @ B_ned

        # Convert to µT
        B_body_ut = B_body * 1e6

        if self.add_noise:
            mx = SensorNoise.add_gaussian(B_body_ut[0], SensorNoise.MAG_NOISE_UT)
            my = SensorNoise.add_gaussian(B_body_ut[1], SensorNoise.MAG_NOISE_UT)
            mz = SensorNoise.add_gaussian(B_body_ut[2], SensorNoise.MAG_NOISE_UT)
        else:
            mx, my, mz = B_body_ut

        return MagData(
            mx=mx, my=my, mz=mz,
            timestamp_us=int(time.time() * 1e6)
        )

    def read_temp(self) -> float:
        """Read temperature sensor (TMP102 emulation)."""
        # Simulate orbital temperature variation (Sun/eclipse)
        t = time.monotonic()
        orbit_phase = (t % self.orbit.period_s) / self.orbit.period_s

        # Temperature varies between ~-20°C (eclipse) and ~+40°C (Sun)
        base_temp = 20.0
        temp_amplitude = 30.0
        temp = base_temp + temp_amplitude * np.cos(2 * np.pi * orbit_phase)

        if self.add_noise:
            temp = SensorNoise.add_gaussian(temp, SensorNoise.TEMP_NOISE_C)

        return temp

    def get_gps(self) -> tuple[float, float, float, bool]:
        """Returns (lat, lon, alt_m, valid)."""
        t = time.monotonic()
        lat, lon, alt_km = self.orbit.get_position(t)

        # GPS is valid after some "warm-up" time
        valid = t > 2.0  # 2 seconds to get fix

        return lat, lon, alt_km * 1000.0, valid

    def _euler_to_rotation_matrix(self, euler: np.ndarray) -> np.ndarray:
        """Compute rotation matrix from Euler angles (ZYX convention)."""
        r, p, y = euler

        Rx = np.array([
            [1, 0, 0],
            [0, np.cos(r), np.sin(r)],
            [0, -np.sin(r), np.cos(r)]
        ])
        Ry = np.array([
            [np.cos(p), 0, -np.sin(p)],
            [0, 1, 0],
            [np.sin(p), 0, np.cos(p)]
        ])
        Rz = np.array([
            [np.cos(y), np.sin(y), 0],
            [-np.sin(y), np.cos(y), 0],
            [0, 0, 1]
        ])

        return Rx @ Ry @ Rz

    def _update_loop(self):
        """Background update loop."""
        while self._running:
            # Update GPS
            lat, lon, alt, valid = self.get_gps()
            with self._lock:
                self._gps_lat = lat
                self._gps_lon = lon
                self._gps_alt = alt
                self._gps_valid = valid

            time.sleep(self._update_period)


# ============================================================================ #
#  I2C register map (for OBC driver integration)                               #
# ============================================================================ #


class MPU6050Registers:
    """MPU6050 register addresses for I2C driver."""

    ACCEL_XOUT_H = 0x3B
    ACCEL_XOUT_L = 0x3C
    ACCEL_YOUT_H = 0x3D
    ACCEL_YOUT_L = 0x3E
    ACCEL_ZOUT_H = 0x3F
    ACCEL_ZOUT_L = 0x40

    GYRO_XOUT_H = 0x43
    GYRO_XOUT_L = 0x44
    GYRO_YOUT_H = 0x45
    GYRO_YOUT_L = 0x46
    GYRO_ZOUT_H = 0x47
    GYRO_ZOUT_L = 0x48

    TEMP_OUT_H = 0x41
    TEMP_OUT_L = 0x42

    WHO_AM_I = 0x75
    PWR_MGMT_1 = 0x6B


class HMC5883LRegisters:
    """HMC5883L register addresses for I2C driver."""

    CONFIG_A = 0x00
    CONFIG_B = 0x01
    MODE = 0x02
    DATA_X_H = 0x03
    DATA_X_L = 0x04
    DATA_Z_H = 0x05
    DATA_Z_L = 0x06
    DATA_Y_H = 0x07
    DATA_Y_L = 0x08
    STATUS = 0x09
    ID_A = 0x0A


if __name__ == "__main__":
    # Quick test
    emulator = SensorEmulator(use_igrf=False, add_noise=True)
    emulator.start()

    print("Testing sensor emulator...")
    for i in range(5):
        imu = emulator.read_imu()
        mag = emulator.read_mag()
        temp = emulator.read_temp()
        gps_lat, gps_lon, gps_alt, gps_valid = emulator.get_gps()

        print(f"IMU: ax={imu.ax:.3f} gx={imu.gx:.4f}")
        print(f"MAG: mx={mag.mx:.2f} my={mag.my:.2f} mz={mag.mz:.2f} µT")
        print(f"TEMP: {temp:.1f}°C | GPS: {gps_lat:.2f}, {gps_lon:.2f} (valid={gps_valid})")
        time.sleep(0.5)

    emulator.stop()
    print("Done.")
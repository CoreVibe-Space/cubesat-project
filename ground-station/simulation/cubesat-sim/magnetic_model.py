"""
magnetic_model.py
IGRF-based magnetic field model for HIL simulator.

Computes Earth's magnetic field vector B at a given orbital position,
used to calculate magnetorquer torque: tau = dipole x B.

Falls back to a simple dipole approximation if ppigrf is not installed.

Install:  pip install ppigrf
"""

import numpy as np
from datetime import datetime, UTC
from typing import Optional

try:
    import ppigrf

    _HAS_IGRF = True
except ImportError:
    _HAS_IGRF = False


# --------------------------------------------------------------------------- #
#  Simple dipole approximation (fallback — no external dependency)             #
# --------------------------------------------------------------------------- #

# Earth's magnetic dipole moment [A·m²] — IGRF-13 reference
_EARTH_DIPOLE_MOMENT = 8.0e22

# Mean Earth radius [m]
_RE = 6.371e6


def _dipole_field_ned(lat_deg: float, lon_deg: float, alt_m: float) -> np.ndarray:
    """
    Simple geocentric dipole model.
    Returns B in NED frame (North, East, Down) [T].
    Accuracy: ~5–10% — sufficient for HIL detumbling tests.
    """
    lat = np.radians(lat_deg)
    r = _RE + alt_m
    mu0 = 4 * np.pi * 1e-7
    m = _EARTH_DIPOLE_MOMENT

    B_r = -(mu0 * m) / (4 * np.pi * r**3) * 2 * np.sin(lat)
    B_theta = -(mu0 * m) / (4 * np.pi * r**3) * np.cos(lat)

    # NED: North = -B_theta, East = 0, Down = -B_r
    B_north = -B_theta
    B_east = 0.0
    B_down = -B_r

    return np.array([B_north, B_east, B_down])


# --------------------------------------------------------------------------- #
#  IGRF model (preferred if ppigrf is available)                               #
# --------------------------------------------------------------------------- #


def get_magnetic_field_ned(
    lat_deg: float,
    lon_deg: float,
    alt_km: float,
    date: Optional[datetime] = None,
) -> np.ndarray:
    """
    Returns Earth's magnetic field vector in NED frame [T].

    Args:
        lat_deg:  geodetic latitude  [degrees]
        lon_deg:  geodetic longitude [degrees]
        alt_km:   altitude above WGS-84 ellipsoid [km]
        date:     UTC datetime (defaults to today)

    Returns:
        B_ned: np.array([Bn, Be, Bd]) [T]
    """
    if date is None:
        date = datetime.now(UTC)

    if _HAS_IGRF:
        # ppigrf requires naive datetime (no timezone)
        date_naive = date.replace(tzinfo=None)
        Be, Bn, Bu = ppigrf.igrf(lon_deg, lat_deg, alt_km, date_naive)
        B_ned = np.array([Bn.item(), Be.item(), -Bu.item()]) * 1e-9  # nT → T
    else:
        B_ned = _dipole_field_ned(lat_deg, lon_deg, alt_km * 1e3)

    return B_ned


def ned_to_body(B_ned: np.ndarray, euler_rad: np.ndarray) -> np.ndarray:
    """
    Rotate magnetic field from NED to body frame using Euler angles (ZYX).
    euler_rad: [roll, pitch, yaw] in radians.
    """
    r, p, y = euler_rad

    # Rotation matrix NED → Body (ZYX convention — matches attitude_control.c)
    Rx = np.array([[1, 0, 0], [0, np.cos(r), np.sin(r)], [0, -np.sin(r), np.cos(r)]])

    Ry = np.array([[np.cos(p), 0, -np.sin(p)], [0, 1, 0], [np.sin(p), 0, np.cos(p)]])

    Rz = np.array([[np.cos(y), np.sin(y), 0], [-np.sin(y), np.cos(y), 0], [0, 0, 1]])

    R_ned2body = Rx @ Ry @ Rz
    return R_ned2body @ B_ned


# --------------------------------------------------------------------------- #
#  Magnetorquer torque                                                          #
# --------------------------------------------------------------------------- #


def magnetorquer_torque(dipole_am2: np.ndarray, B_body_T: np.ndarray) -> np.ndarray:
    """
    Compute magnetorquer torque in body frame.
    tau = m x B   [N·m]

    Args:
        dipole_am2:  magnetic dipole moment [A·m²], per axis
        B_body_T:    magnetic field in body frame [T]

    Returns:
        torque: np.array([tx, ty, tz]) [N·m]
    """
    return np.cross(dipole_am2, B_body_T)


# --------------------------------------------------------------------------- #
#  Orbital propagator (simple circular orbit)                                  #
# --------------------------------------------------------------------------- #


class CircularOrbit:
    """
    Simple circular orbit propagator for LEO CubeSat.
    Returns (lat, lon, alt) as a function of time — used to update IGRF field.

    Default: 400 km SSO-like orbit (inclination 97°).
    """

    def __init__(self, alt_km: float = 400.0, inclination_deg: float = 97.0, raan_deg: float = 0.0):
        self.alt_km = alt_km
        self.inc = np.radians(inclination_deg)
        self.raan = np.radians(raan_deg)

        # Orbital period (circular) — Kepler's 3rd law
        mu = 3.986e14  # Earth's gravitational parameter [m³/s²]
        r = _RE + alt_km * 1e3
        self.T = 2 * np.pi * np.sqrt(r**3 / mu)  # [s]
        self.n = 2 * np.pi / self.T  # mean motion [rad/s]

    def position(self, t_s: float):
        """
        Returns (lat_deg, lon_deg, alt_km) at elapsed time t_s [s].
        """
        # True anomaly (circular → mean = eccentric = true)
        nu = self.n * t_s

        # Position in orbital plane
        x_orb = np.cos(nu)
        y_orb = np.sin(nu)

        # Rotate to ECI (simplified — ignores Earth rotation for short sims)
        x_eci = np.cos(self.raan) * x_orb - np.sin(self.raan) * np.cos(self.inc) * y_orb
        y_eci = np.sin(self.raan) * x_orb + np.cos(self.raan) * np.cos(self.inc) * y_orb
        z_eci = np.sin(self.inc) * y_orb

        lat_rad = np.arcsin(np.clip(z_eci, -1, 1))
        lon_rad = np.arctan2(y_eci, x_eci)

        return np.degrees(lat_rad), np.degrees(lon_rad), self.alt_km

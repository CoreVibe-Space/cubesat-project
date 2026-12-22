"""
Orbital propagator using SGP4 from TLE (Two-Line Element) data.
This provides realistic satellite orbit propagation.
"""

import math
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import logging

try:
    from sgp4.ext import jday, days2mdhms, invjday
    from sgp4 import propagation as sgp4Propagation
    from sgp4.model import twoline2rv, Satrec, wgs84
    from sgp4 import ext

    SGP4_AVAILABLE = True
except ImportError:
    SGP4_AVAILABLE = False

try:
    from astropy.time import Time
    from astropy.coordinates import GCRS, ITRS, EarthLocation
    import astropy.units as u

    ASTROPY_AVAILABLE = True
except ImportError:
    ASTROPY_AVAILABLE = False


logger = logging.getLogger(__name__)

import importlib

try:
    _config_module = importlib.import_module(".config", __package__)
except (ImportError, TypeError):  # pragma: no cover - top-level module import
    _config_module = importlib.import_module("config")

SimulationConstants = _config_module.SimulationConstants


class OrbitalPropagator:
    """
    Orbital propagator using SGP4 algorithm.
    Takes TLE data and propagates satellite position.
    """

    DEFAULT_TLE = {
        "name": "ISS (ZARYA)",
        "line1": "1 25544U 98067A   24085.50000000  .00016717  00000-0  10270-3 0  9045",
        "line2": "2 25544  51.6400 235.2848 0006708 304.1565 167.6013 15.50195384396156",
    }

    def __init__(self, tle: Optional[dict] = None):
        """
        Initialize propagator with TLE data.

        Args:
            tle: Dict with 'name', 'line1', 'line2' keys
                 If None, uses default ISS TLE
        """
        if not SGP4_AVAILABLE:
            raise RuntimeError("sgp4 library not installed. Run: pip install sgp4")

        if tle is None:
            tle = self.DEFAULT_TLE

        self.tle = tle
        self._satellite = twoline2rv(tle["line1"], tle["line2"], wgs84)
        self._satellite_name = tle["name"]

        self.logger = logging.getLogger("orbital_propagator")
        self.logger.info(f"Loaded TLE for {self._satellite_name}")

    def propagate(self, time: datetime) -> dict:
        """
        Propagate orbit to given time.

        Args:
            time: UTC datetime to propagate to

        Returns:
            dict with:
                - position_ecef: (x, y, z) in km (ECEF frame)
                - velocity_ecef: (vx, vy, vz) in km/s
                - position_teme: (x, y, z) in km (TEME frame)
                - latitude: geodetic latitude in degrees
                - longitude: geodetic longitude in degrees
                - altitude: altitude above Earth in km
                - velocity: total velocity in km/s
        """
        year = time.year
        month = time.month
        day = time.day
        hour = time.hour
        minute = time.minute
        second = time.second + time.microsecond / 1e6

        jd = jday(year, month, day, hour, minute, second)

        tsince = (jd - self._satellite.jdsatepoch) * 1440.0

        position, velocity = sgp4Propagation.sgp4(self._satellite, tsince)

        if self._satellite.error != 0:
            self.logger.warning(
                f"SGP4 error code: {self._satellite.error}: {self._satellite.error_message}"
            )
            return self._empty_result()

        teme_pos = (position[0], position[1], position[2])
        teme_vel = (velocity[0], velocity[1], velocity[2])

        gmst_rad = math.radians(self._calculate_gmst(time))

        x, y, z = teme_pos

        ecef_x = x * math.cos(gmst_rad) + y * math.sin(gmst_rad)
        ecef_y = -x * math.sin(gmst_rad) + y * math.cos(gmst_rad)
        ecef_z = z

        lat, lon, alt = self._ecef_to_geodetic((ecef_x, ecef_y, ecef_z))
        vel_mag = math.sqrt(sum(v * v for v in teme_vel))

        return {
            "position_ecef": (ecef_x, ecef_y, ecef_z),
            "velocity_ecef": None,
            "position_teme": teme_pos,
            "velocity_teme": teme_vel,
            "latitude": lat,
            "longitude": lon,
            "altitude": alt,
            "velocity": vel_mag,
            "datetime": time,
        }

    def _teme_to_ecef(self, teme_pos: Tuple, time: datetime) -> Tuple:
        """Convert TEME to ECEF using astropy."""
        t = Time(time, format="datetime", scale="utc")

        teme_cart = GCRS(teme_pos * u.km, representation_type="cartesian")
        itrs_cart = teme_cart.transform_to(ITRS(obstime=t))

        return (itrs_cart.x.value, itrs_cart.y.value, itrs_cart.z.value)

    def _teme_to_ecef_simple(self, teme_pos: Tuple, time: datetime) -> Tuple:
        """Simple TEME to ECEF conversion using GMST."""
        gmst = self._calculate_gmst(time)

        x, y, z = teme_pos

        gmst_rad = math.radians(gmst)

        ecef_x = x * math.cos(gmst_rad) + y * math.sin(gmst_rad)
        ecef_y = -x * math.sin(gmst_rad) + y * math.cos(gmst_rad)
        ecef_z = z

        return (ecef_x, ecef_y, ecef_z)

    def _calculate_gmst(self, time: datetime) -> float:
        """Calculate Greenwich Mean Sidereal Time in degrees."""
        year = time.year
        month = time.month
        day = time.day
        hour = time.hour
        minute = time.minute
        second = time.second

        if month <= 2:
            year -= 1
            month += 12

        A = int(year / 100)
        B = 2 - A + int(A / 4)

        JD = int(365.25 * (year + 4716)) + int(30.6001 * (month + 1)) + day + B - 1524.5
        JD += (hour + minute / 60.0 + second / 3600.0) / 24.0

        T = (JD - 2451545.0) / 36525.0

        gmst = 280.46061837 + 360.98564736629 * (JD - 2451545.0)
        gmst += 0.000387933 * T * T - T * T * T / 38710000.0

        return gmst % 360.0

    def _ecef_to_geodetic(self, ecef: Tuple) -> Tuple[float, float, float]:
        """Convert ECEF to geodetic coordinates (lat, lon, alt)."""
        a = 6378.137
        f = 1 / 298.257223563
        e2 = 2 * f - f * f

        x, y, z = ecef

        lon = math.degrees(math.atan2(y, x))

        p = math.sqrt(x * x + y * y)

        lat = math.atan2(z, p * (1 - e2))

        for _ in range(5):
            sin_lat = math.sin(lat)
            N = a / math.sqrt(1 - e2 * sin_lat * sin_lat)
            alt = p / math.cos(lat) - N
            lat = math.atan2(z, p * (1 - e2 * N / (N + alt)))

        lat = math.degrees(lat)

        return lat, lon, alt

    def _empty_result(self) -> dict:
        """Return empty result on error."""
        return {
            "position_ecef": (0, 0, 0),
            "velocity_ecef": (0, 0, 0),
            "position_teme": (0, 0, 0),
            "velocity_teme": (0, 0, 0),
            "latitude": 0,
            "longitude": 0,
            "altitude": 400,
            "velocity": 7.66,
            "datetime": datetime.now(timezone.utc),
        }

    @property
    def satellite_name(self) -> str:
        return self._satellite_name

    @property
    def epoch(self) -> datetime:
        """Get TLE epoch."""
        jd = self._satellite.jdsatepoch
        fr = self._satellite.jdsatepochF
        year, month, day, hour, minute, second = invjday(jd + fr)
        return datetime(
            year,
            month,
            day,
            hour,
            minute,
            int(second),
            int((second % 1) * 1e6),
            tzinfo=timezone.utc,
        )


class KeplerianPropagator:
    """
    Simplified orbital propagator using two-line element (TLE) data.
    Provides orbital position, velocity, and environmental data.
    """

    def __init__(
        self,
        epoch: Optional[datetime] = None,
        semi_major_axis: Optional[float] = None,
        eccentricity: float = 0.0001,
        inclination: float = 51.6,
        raan: float = 30.0,
        arg_perigee: float = 0.0,
        initial_mean_anomaly: float = 4.5,
    ):
        self.logger = logging.getLogger("orbital_propagator")
        self.epoch = epoch or datetime.utcnow()
        self._t0 = time.time()

        self.semi_major_axis = (
            semi_major_axis
            if semi_major_axis is not None
            else SimulationConstants.EARTH_RADIUS_KM + SimulationConstants.DEFAULT_ALTITUDE_KM
        )
        self.eccentricity = eccentricity
        self.inclination = inclination  # degrees

        # RAAN (Right Ascension of Ascending Node) - for Argentina/South America pass
        # Buenos Aires: lat -34.6°, lon -58.4°
        self.raan = raan  # degrees
        self.arg_perigee = arg_perigee  # degrees

        # Initial mean anomaly (radians) - adjusted for Argentina pass by default
        self._initial_mean_anomaly = initial_mean_anomaly

        self.mean_motion = self._calculate_mean_motion()
        self.orbital_period = 2 * math.pi / self.mean_motion

    def _calculate_mean_motion(self) -> float:
        """Calculate orbital mean motion (rad/s)."""
        mu = SimulationConstants.EARTH_MU
        a = self.semi_major_axis
        return math.sqrt(mu / (a**3))

    def propagate(self, current_time: datetime) -> Dict[str, Any]:
        """
        Calculate orbital state at given time.
        Uses simplified Keplerian propagation with RAAN for Argentina passes.
        """
        current_utc = (
            current_time.astimezone(timezone.utc)
            if current_time.tzinfo is not None
            else current_time.replace(tzinfo=timezone.utc)
        )
        epoch_utc = (
            self.epoch.astimezone(timezone.utc)
            if self.epoch.tzinfo is not None
            else self.epoch.replace(tzinfo=timezone.utc)
        )
        elapsed = (current_utc - epoch_utc).total_seconds()
        mean_anomaly = (self._initial_mean_anomaly + self.mean_motion * elapsed) % (2 * math.pi)
        eccentric_anomaly = self._solve_kepler(mean_anomaly)

        true_anomaly = self._true_anomaly_from_eccentric(eccentric_anomaly)
        argument_of_latitude = true_anomaly + math.radians(self.arg_perigee)
        radius = self._radius_at_eccentric_anomaly(eccentric_anomaly)

        # Calculate position in orbital plane
        inc_rad = math.radians(self.inclination)
        raan_rad = math.radians(self.raan)

        # Position in perifocal frame (circular orbit, so r = a)
        x_orb = radius * math.cos(argument_of_latitude)
        y_orb = radius * math.sin(argument_of_latitude)

        # Transform to ECI (Earth-Centered Inertial)
        x_eci = x_orb * math.cos(raan_rad) - y_orb * math.cos(inc_rad) * math.sin(raan_rad)
        y_eci = x_orb * math.sin(raan_rad) + y_orb * math.cos(inc_rad) * math.cos(raan_rad)
        z_eci = y_orb * math.sin(inc_rad)

        # Calculate GMST (Greenwich Mean Sidereal Time) for Earth rotation
        jd = self._julian_date(current_time)
        gmst_deg = self._calculate_gmst(jd)
        gmst_rad = math.radians(gmst_deg)

        # Transform to ECEF (Earth-Centered Earth-Fixed) - Earth rotates
        x_ecef = x_eci * math.cos(gmst_rad) + y_eci * math.sin(gmst_rad)
        y_ecef = -x_eci * math.sin(gmst_rad) + y_eci * math.cos(gmst_rad)
        z_ecef = z_eci

        # Convert ECEF to geodetic
        lat, lon, alt = self._ecef_to_geodetic(x_ecef, y_ecef, z_ecef)

        altitude = radius - SimulationConstants.EARTH_RADIUS_KM

        velocity_magnitude = self._calculate_velocity(radius)
        velocity = self._velocity_vector(velocity_magnitude, argument_of_latitude, lat)

        b_field = self._calculate_b_field(lat, lon, altitude)
        local_time = self._calculate_local_time(lon)
        eclipse = self._check_eclipse(true_anomaly, lat)

        return {
            "latitude": lat,
            "longitude": lon,
            "altitude": altitude,
            "velocity": velocity,
            "orbital_period": self.orbital_period,
            "mean_motion": self.mean_motion,
            "eccentricity": self.eccentricity,
            "inclination": self.inclination,
            "raan": self.raan,
            "semi_major_axis": self.semi_major_axis,
            "b_field": b_field,
            "local_time": local_time,
            "eclipse": eclipse,
            "epoch": self.epoch.isoformat(),
            "simulation_time": elapsed,
        }

    def _solve_kepler(self, M: float, tol: float = 1e-10) -> float:
        """Solve Kepler's equation using Newton-Raphson."""
        E = M
        for _ in range(20):
            dE = (E - self.eccentricity * math.sin(E) - M) / (1 - self.eccentricity * math.cos(E))
            E -= dE
            if abs(dE) < tol:
                break
        return E

    def _true_anomaly_from_eccentric(self, E: float) -> float:
        """Convert eccentric anomaly to true anomaly."""
        return 2 * math.atan2(
            math.sqrt(1 + self.eccentricity) * math.sin(E / 2),
            math.sqrt(1 - self.eccentricity) * math.cos(E / 2),
        )

    def _radius_at_eccentric_anomaly(self, E: float) -> float:
        """Calculate radius at given eccentric anomaly."""
        a = self.semi_major_axis
        e = self.eccentricity
        return a * (1 - e * math.cos(E))

    def _calculate_velocity(self, radius: float) -> float:
        """Calculate orbital velocity magnitude."""
        mu = SimulationConstants.EARTH_MU
        return math.sqrt(mu * (2 / radius - 1 / self.semi_major_axis))

    def _velocity_vector(
        self, magnitude: float, true_anomaly: float, latitude: float
    ) -> List[float]:
        """Calculate velocity vector components."""
        return [
            magnitude * math.cos(true_anomaly),
            magnitude * math.sin(true_anomaly),
            magnitude * math.sin(math.radians(latitude)) * 0.1,
        ]

    def _calculate_b_field(self, lat: float, lon: float, alt: float) -> Dict[str, float]:
        """
        Calculate magnetic field components.
        Simplified dipole model of Earth's magnetic field.
        """
        lat_rad = math.radians(lat)
        lon_rad = math.radians(lon)

        r = SimulationConstants.EARTH_RADIUS_KM + alt

        B0 = 31100 * SimulationConstants.B_FIELD_UNITS

        B_r = -2 * B0 * (SimulationConstants.EARTH_RADIUS_KM / r) ** 3 * math.sin(lat_rad)
        B_theta = -B0 * (SimulationConstants.EARTH_RADIUS_KM / r) ** 3 * math.cos(lat_rad)
        B_phi = 0

        B_x = B_r * math.cos(lat_rad) * math.cos(lon_rad) - B_theta * math.sin(lat_rad) * math.cos(
            lon_rad
        )
        B_y = B_r * math.cos(lat_rad) * math.sin(lon_rad) - B_theta * math.sin(lat_rad) * math.sin(
            lon_rad
        )
        B_z = B_r * math.sin(lat_rad) + B_theta * math.cos(lat_rad)

        return {
            "x": round(B_x, 2),
            "y": round(B_y, 2),
            "z": round(B_z, 2),
            "magnitude": round(math.sqrt(B_x**2 + B_y**2 + B_z**2), 2),
        }

    def _calculate_local_time(self, lon: float) -> float:
        """Calculate satellite local solar time."""
        utc_hour = datetime.utcnow().hour + datetime.utcnow().minute / 60.0
        lst = (utc_hour + lon / 15.0) % 24
        return round(lst, 2)

    def _check_eclipse(self, true_anomaly: float, latitude: float) -> bool:
        """Check if satellite is in eclipse."""
        sun_angle = true_anomaly
        return abs(sun_angle - math.pi) < 0.3 or latitude > 70

    def _julian_date(self, dt: datetime) -> float:
        """Calculate Julian Date from datetime."""
        year = dt.year
        month = dt.month
        day = dt.day
        hour = dt.hour
        minute = dt.minute
        second = dt.second

        if month <= 2:
            year -= 1
            month += 12

        A = int(year / 100)
        B = 2 - A + int(A / 4)
        JD = int(365.25 * (year + 4716)) + int(30.6001 * (month + 1)) + day + B - 1524.5
        JD += (hour + minute / 60.0 + second / 3600.0) / 24.0

        return JD

    def _calculate_gmst(self, JD: float) -> float:
        """Calculate Greenwich Mean Sidereal Time in degrees."""
        T = (JD - 2451545.0) / 36525.0
        gmst = 280.46061837 + 360.98564736629 * (JD - 2451545.0)
        gmst += 0.000387933 * T * T - T * T * T / 38710000.0
        return gmst % 360.0

    def _ecef_to_geodetic(self, x: float, y: float, z: float) -> tuple:
        """Convert ECEF coordinates to geodetic (lat, lon, alt)."""
        a = 6378.137  # WGS84 semi-major axis
        f = 1 / 298.257223563
        e2 = 2 * f - f * f

        lon = math.degrees(math.atan2(y, x))
        p = math.sqrt(x * x + y * y)
        lat = math.atan2(z, p * (1 - e2))

        for _ in range(5):
            sin_lat = math.sin(lat)
            N = a / math.sqrt(1 - e2 * sin_lat * sin_lat)
            alt = p / math.cos(lat) - N
            lat = math.atan2(z, p * (1 - e2 * N / (N + alt)))

        lat = math.degrees(lat)
        return lat, lon, alt


class SimpleOrbitalPropagator:
    """Simple Keplerian orbit propagator (no external dependencies).

    Thin wrapper over KeplerianPropagator that preserves the historical
    compact result contract and constructor signature.
    """

    def __init__(
        self,
        semi_major_axis: float = 6778.0,
        eccentricity: float = 0.00067,
        inclination: float = 51.64,
        raan: float = 235.28,
        arg_perigee: float = 304.15,
        mean_anomaly: float = 167.60,
    ):
        self.a = semi_major_axis
        self.e = eccentricity
        self.i = math.radians(inclination)
        self.omega = math.radians(raan)
        self.w = math.radians(arg_perigee)
        self.M0 = math.radians(mean_anomaly)

        self._propagator = KeplerianPropagator(
            epoch=datetime(1970, 1, 1),
            semi_major_axis=semi_major_axis,
            eccentricity=eccentricity,
            inclination=inclination,
            raan=raan,
            arg_perigee=arg_perigee,
            initial_mean_anomaly=self.M0,
        )

    def propagate(self, time: datetime) -> dict:
        """Propagate orbit to given time using the shared Keplerian engine."""
        state = self._propagator.propagate(time)

        radius = SimulationConstants.EARTH_RADIUS_KM + state["altitude"]
        lat_rad = math.radians(state["latitude"])
        lon_rad = math.radians(state["longitude"])
        position = (
            radius * math.cos(lat_rad) * math.cos(lon_rad),
            radius * math.cos(lat_rad) * math.sin(lon_rad),
            radius * math.sin(lat_rad),
        )
        velocity_magnitude = math.sqrt(sum(component**2 for component in state["velocity"]))

        return {
            "position_ecef": position,
            "velocity_ecef": None,
            "position_teme": position,
            "velocity_teme": None,
            "latitude": state["latitude"],
            "longitude": state["longitude"],
            "altitude": state["altitude"],
            "velocity": velocity_magnitude,
            "datetime": time,
        }

    @property
    def satellite_name(self) -> str:
        return "Satellite (Keplerian)"

    @property
    def epoch(self) -> datetime:
        return datetime.now(timezone.utc)

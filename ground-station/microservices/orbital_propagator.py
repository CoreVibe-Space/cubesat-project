"""
Orbital propagator using SGP4 from TLE (Two-Line Element) data.
This provides realistic satellite orbit propagation.
"""

import math
from datetime import datetime, timezone
from typing import Tuple, Optional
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


class OrbitalPropagator:
    """
    Orbital propagator using SGP4 algorithm.
    Takes TLE data and propagates satellite position.
    """
    
    DEFAULT_TLE = {
        "name": "ISS (ZARYA)",
        "line1": "1 25544U 98067A   24085.50000000  .00016717  00000-0  10270-3 0  9045",
        "line2": "2 25544  51.6400 235.2848 0006708 304.1565 167.6013 15.50195384396156"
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
            self.logger.warning(f"SGP4 error code: {self._satellite.error}: {self._satellite.error_message}")
            return self._empty_result()
        
        teme_pos = (position[0], position[1], position[2])
        teme_vel = (velocity[0], velocity[1], velocity[2])
        
        gmst_rad = math.radians(self._calculate_gmst(time))
        
        x, y, z = teme_pos
        
        ecef_x = x * math.cos(gmst_rad) + y * math.sin(gmst_rad)
        ecef_y = -x * math.sin(gmst_rad) + y * math.cos(gmst_rad)
        ecef_z = z
        
        lat, lon, alt = self._ecef_to_geodetic((ecef_x, ecef_y, ecef_z))
        vel_mag = math.sqrt(sum(v*v for v in teme_vel))
        
        return {
            "position_ecef": (ecef_x, ecef_y, ecef_z),
            "velocity_ecef": None,
            "position_teme": teme_pos,
            "velocity_teme": teme_vel,
            "latitude": lat,
            "longitude": lon,
            "altitude": alt,
            "velocity": vel_mag,
            "datetime": time
        }
    
    def _teme_to_ecef(self, teme_pos: Tuple, time: datetime) -> Tuple:
        """Convert TEME to ECEF using astropy."""
        t = Time(time, format='datetime', scale='utc')
        
        teme_cart = GCRS(teme_pos * u.km, representation_type='cartesian')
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
            "datetime": datetime.now(timezone.utc)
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
        return datetime(year, month, day, hour, minute, int(second), int((second % 1) * 1e6), tzinfo=timezone.utc)


class SimpleOrbitalPropagator:
    """
    Simple Keplerian orbit propagator (no external dependencies).
    Used when SGP4 is not available.
    """
    
    def __init__(self, semi_major_axis: float = 6778.0, eccentricity: float = 0.00067,
                 inclination: float = 51.64, raan: float = 235.28,
                 arg_perigee: float = 304.15, mean_anomaly: float = 167.60):
        """
        Initialize with orbital elements.
        
        Args:
            semi_major_axis: Semi-major axis in km (default ~400km altitude + Earth radius)
            eccentricity: Orbit eccentricity
            inclination: Inclination in degrees
            raan: Right ascension of ascending node in degrees
            arg_perigee: Argument of perigee in degrees
            mean_anomaly: Mean anomaly in degrees
        """
        self.a = semi_major_axis
        self.e = eccentricity
        self.i = math.radians(inclination)
        self.omega = math.radians(raan)
        self.w = math.radians(arg_perigee)
        self.M0 = math.radians(mean_anomaly)
        
        self.EARTH_RADIUS = 6371.0
        self.GM = 398600.4418
        
        self.logger = logging.getLogger("simple_propagator")
        self.logger.info(f"Initialized simple propagator: a={semi_major_axis}km, e={eccentricity}, i={inclination}deg")
    
    def propagate(self, time: datetime) -> dict:
        """Propagate orbit to given time."""
        T = 2 * math.pi * math.sqrt(self.a ** 3 / self.GM)
        t = time.timestamp()
        n = 2 * math.pi / T
        
        M = (self.M0 + n * t) % (2 * math.pi)
        
        E = self._solve_kepler(M, self.e)
        
        x_prime = self.a * (math.cos(E) - self.e)
        y_prime = self.a * math.sqrt(1 - self.e * self.e) * math.sin(E)
        
        x_perifocal = x_prime * math.cos(self.w) - y_prime * math.sin(self.w)
        y_perifocal = x_prime * math.sin(self.w) + y_prime * math.cos(self.w)
        z_perifocal = 0
        
        gmst = self._calculate_gmst(time)
        gmst_rad = math.radians(gmst)
        
        x = (x_perifocal * (math.cos(self.omega) * math.cos(gmst_rad) - math.sin(self.omega) * math.cos(self.i) * math.sin(gmst_rad))
             - y_perifocal * (math.sin(self.omega) * math.cos(gmst_rad) + math.cos(self.omega) * math.cos(self.i) * math.sin(gmst_rad)))
        
        y = (x_perifocal * (math.cos(self.omega) * math.sin(gmst_rad) + math.sin(self.omega) * math.cos(self.i) * math.cos(gmst_rad))
             + y_perifocal * (math.cos(self.omega) * math.cos(self.i) * math.cos(gmst_rad) - math.sin(self.omega) * math.sin(gmst_rad)))
        
        z = (x_perifocal * math.sin(self.omega) * math.sin(self.i)
             + y_perifocal * math.cos(self.omega) * math.sin(self.i))
        
        r = math.sqrt(x**2 + y**2 + z**2)
        lat, lon = self._ecef_to_geodetic(x, y, z)
        alt = r - self.EARTH_RADIUS
        
        velocity = math.sqrt(self.GM * (2/r - 1/self.a))
        
        return {
            "position_ecef": (x, y, z),
            "velocity_ecef": None,
            "position_teme": (x, y, z),
            "velocity_teme": None,
            "latitude": lat,
            "longitude": lon,
            "altitude": alt,
            "velocity": velocity,
            "datetime": time
        }
    
    def _solve_kepler(self, M: float, e: float, tol: float = 1e-10) -> float:
        """Solve Kepler's equation M = E - e*sin(E)."""
        E = M if e < 0.8 else math.pi
        for _ in range(100):
            dE = (M - E + e * math.sin(E)) / (1 - e * math.cos(E))
            E += dE
            if abs(dE) < tol:
                break
        return E
    
    def _calculate_gmst(self, time: datetime) -> float:
        """Calculate Greenwich Mean Sidereal Time."""
        JD = time.timestamp() / 86400 + 2440587.5
        T = (JD - 2451545.0) / 36525.0
        gmst = 280.46061837 + 360.98564736629 * (JD - 2451545.0)
        gmst += 0.000387933 * T * T
        return gmst % 360.0
    
    def _ecef_to_geodetic(self, x: float, y: float, z: float) -> Tuple[float, float]:
        """Convert ECEF to geodetic lat/lon."""
        lon = math.degrees(math.atan2(y, x))
        
        p = math.sqrt(x*x + y*y)
        lat = math.degrees(math.atan2(z, p))
        
        return lat, lon
    
    @property
    def satellite_name(self) -> str:
        return "Satellite (Keplerian)"
    
    @property
    def epoch(self) -> datetime:
        return datetime.now(timezone.utc)

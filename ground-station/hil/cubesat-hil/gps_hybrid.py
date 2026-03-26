from dataclasses import dataclass
from typing import Optional
import math
import time


@dataclass
class GpsData:
    lat: float
    lon: float
    alt_m: float
    utc_time: int
    valid: bool
    source: str


class CircularOrbit:
    def __init__(self, altitude_km: float, inclination_deg: float, 
                 initial_lat: float, initial_lon: float):
        self.altitude_km = altitude_km
        self.inclination_deg = inclination_deg
        self.initial_lat = initial_lat
        self.initial_lon = initial_lon
        
        self.earth_radius_km = 6371.0
        self.orbital_radius_km = self.earth_radius_km + altitude_km
        self.inclination_rad = math.radians(inclination_deg)
        
        self.orbital_period_min = 2 * math.pi * math.sqrt(
            (self.orbital_radius_km ** 3) / 398600.4
        )
        self.orbital_period_sec = self.orbital_period_min * 60
        
        self.earth_rotation_rate = 360.0 / 86164.0
    
    def get_position(self, time_sec: float) -> tuple[float, float, float]:
        mean_anomaly = (2 * math.pi * time_sec) / self.orbital_period_sec
        
        raan = math.radians(self.initial_lon + self.earth_rotation_rate * time_sec)
        
        argument_of_latitude = mean_anomaly
        
        lat_sin = math.sin(self.inclination_rad) * math.sin(argument_of_latitude)
        lat_sin = max(-1.0, min(1.0, lat_sin))  # Clamp to [-1, 1]
        lat = math.degrees(math.asin(lat_sin))
        
        lon = math.degrees(raan + argument_of_latitude * math.cos(self.inclination_rad))
        
        alt_km = self.altitude_km
        
        return lat, lon, alt_km


class GpsHybrid:
    def __init__(self, 
                 use_real: bool = True,
                 orbit_alt_km: float = 400.0,
                 orbit_inc_deg: float = 97.0,
                 initial_lat: float = -34.6,
                 initial_lon: float = -58.4):
        self.use_real = use_real
        self._real_data: Optional[GpsData] = None
        self._last_real_update: float = 0
        self._stale_threshold_sec = 5.0
        
        self._orbit = CircularOrbit(
            altitude_km=orbit_alt_km,
            inclination_deg=orbit_inc_deg,
            initial_lat=initial_lat,
            initial_lon=initial_lon
        )
        self._sim_start_time = time.time()
        
        self._real_available = False
        self._current_mode = "none"
    
    def update_real(self, lat: float, lon: float, alt_m: float, 
                    utc_time: int, valid: bool):
        self._real_data = GpsData(
            lat=lat,
            lon=lon,
            alt_m=alt_m,
            utc_time=utc_time,
            valid=valid,
            source="real"
        )
        self._last_real_update = time.time()
        self._real_available = valid and self.use_real
    
    def get_position(self, sim_time: float = 0) -> GpsData:
        current_time = time.time()
        
        if self.use_real and self._real_data is not None:
            time_since_update = current_time - self._last_real_update
            
            if time_since_update < self._stale_threshold_sec and self._real_data.valid:
                self._current_mode = "real"
                return self._real_data
            
            if self._real_data.valid:
                self._current_mode = "simulated"
                return self._get_simulated_position(sim_time)
        
        self._current_mode = "simulated"
        return self._get_simulated_position(sim_time)
    
    def _get_simulated_position(self, sim_time: float) -> GpsData:
        actual_time = self._sim_start_time + sim_time
        
        lat, lon, alt_km = self._orbit.get_position(actual_time)
        
        lon = ((lon + 180) % 360) - 180
        
        utc_time = int(actual_time)
        
        return GpsData(
            lat=lat,
            lon=lon,
            alt_m=alt_km * 1000.0,
            utc_time=utc_time,
            valid=True,
            source="simulated"
        )
    
    @property
    def is_real_available(self) -> bool:
        if not self.use_real:
            return False
        
        if self._real_data is None:
            return False
        
        if not self._real_data.valid:
            return False
        
        time_since_update = time.time() - self._last_real_update
        return time_since_update < self._stale_threshold_sec
    
    @property
    def mode(self) -> str:
        return self._current_mode

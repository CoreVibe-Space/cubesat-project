"""
ground_station.py
Simulación de estación terrena para CubeSat.

Clases:
  - GroundStation: representa una estación terrena
  - RFLink: modelo de enlace de comunicaciones RF
  - PassScheduler: predice ventanas de contacto con el satélite
"""

import math
import numpy as np
from dataclasses import dataclass
from datetime import datetime, UTC, timedelta
from typing import Optional


@dataclass
class GroundStationConfig:
    """Configuración de la estación terrena."""

    latitude: float  # grados
    longitude: float  # grados
    elevation: float  # metros sobre nivel del mar
    antenna_gain_uhf: float = 3.0  # dBi
    antenna_gain_vhf: float = 2.0  # dBi
    antenna_gain_s: float = 6.0  # dBi
    system_noise_temp: float = 290.0  # K
    min_elevation: float = 10.0  # grados


class GroundStation:
    """Simula una estación terrena."""

    FREQ_UHF = 437.0e6  # MHz
    FREQ_VHF = 145.0e6  # MHz
    FREQ_S = 2400.0e6  # MHz

    def __init__(self, config: GroundStationConfig):
        self.config = config

    def get_antenna_gain(self, freq_hz: float) -> float:
        """Retorna gain de antena según frecuencia."""
        if freq_hz < 200e6:
            return self.config.antenna_gain_vhf
        elif freq_hz < 1e9:
            return self.config.antenna_gain_uhf
        else:
            return self.config.antenna_gain_s

    def position(self) -> tuple[float, float, float]:
        """Retorna (lat, lon, alt) de la estación."""
        return (self.config.latitude, self.config.longitude, self.config.elevation)


@dataclass
class SatelliteConfig:
    """Configuración del satélite."""

    altitude: float  # km sobre superficie terrestre
    inclination: float  # grados
    eccentricity: float = 0.0
    right_ascension_ascending_node: float = 0.0  # grados
    argument_of_perigee: float = 0.0  # grados
    mean_anomaly: float = 0.0  # grados
    transmit_power: float = 1.0  # W
    antenna_gain: float = 3.0  # dBi


@dataclass
class RFLinkConfig:
    """Configuración del enlace RF."""

    frequency: float  # Hz
    bandwidth: float = 12.5e3  # Hz
    data_rate: float = 1200  # bps
    modulation: str = "FSK"
    coding: str = "NRZ"


class RFLink:
    """Modelo de enlace de comunicaciones RF."""

    SPEED_OF_LIGHT = 299792458.0  # m/s
    EARTH_RADIUS = 6371000.0  # m
    BOLTZMANN_K = 1.380649e-23  # J/K

    def __init__(self, gs: GroundStation, sat: SatelliteConfig, link: RFLinkConfig):
        self.gs = gs
        self.sat = sat
        self.link = link

    def calculate_distance(self, elevation_angle_deg: float, sat_altitude_m: float) -> float:
        """Calcula distancia entre GS y satélite usando elevación."""
        re = self.EARTH_RADIUS + self.gs.config.elevation
        rs = self.EARTH_RADIUS + sat_altitude_m
        el_rad = math.radians(elevation_angle_deg)
        cos_zenith = re / rs * math.cos(el_rad)
        if cos_zenith > 1 or cos_zenith < -1:
            return rs - re
        zenith = math.acos(cos_zenith)
        return math.sqrt(re**2 + rs**2 - 2 * re * rs * math.cos(zenith))

    def path_loss_friis(self, distance_m: float) -> float:
        """Calcula path loss usando fórmula de Friis."""
        if distance_m <= 0:
            return 0.0
        wavelength = self.SPEED_OF_LIGHT / self.link.frequency
        return 20 * math.log10(4 * math.pi * distance_m / wavelength)

    def thermal_noise(self, bandwidth: float) -> float:
        """Calcula potencia de ruido térmico (dBW)."""
        noise_power = self.BOLTZMANN_K * self.gs.config.system_noise_temp * bandwidth
        return 10 * math.log10(noise_power)

    def received_power(self, elevation_deg: float) -> float:
        """Calcula potencia recibida (dBW)."""
        distance = self.calculate_distance(elevation_deg, self.sat.altitude * 1000)
        path_loss = self.path_loss_friis(distance)

        tx_power_w = self.sat.transmit_power
        tx_power_dbw = 10 * math.log10(tx_power_w)
        tx_gain_dbi = self.sat.antenna_gain
        rx_gain_dbi = self.gs.get_antenna_gain(self.link.frequency)

        eirp = tx_power_dbw + tx_gain_dbi
        return eirp + rx_gain_dbi - path_loss

    def snr(self, elevation_deg: float) -> float:
        """Calcula SNR (dB)."""
        rx_power = self.received_power(elevation_deg)
        noise = self.thermal_noise(self.link.bandwidth)
        return rx_power - noise

    def ber(self, snr_db: float, data_rate: float) -> float:
        """Calcula BER estimado para FSK/NRZ."""
        if snr_db < 0:
            snr_linear = 0.1
        else:
            snr_linear = 10 ** (snr_db / 10)
        if self.link.modulation == "FSK":
            return 0.5 * math.exp(-snr_linear / 2)
        else:
            return 0.5 * math.erfc(math.sqrt(snr_linear))

    def doppler_shift(self, elevation_deg: float, velocity_mps: float) -> float:
        """Calcula Doppler shift (Hz)."""
        el_rad = math.radians(elevation_deg)
        relative_velocity = velocity_mps * math.sin(el_rad)
        return self.link.frequency * relative_velocity / self.SPEED_OF_LIGHT


class PassScheduler:
    """Predice ventanas de contacto con el satélite."""

    def __init__(self, gs: GroundStation, sat: SatelliteConfig):
        self.gs = gs
        self.sat = sat

    def earth_rotation_rate(self) -> float:
        """Velocidad angular de rotación terrestre (rad/s)."""
        return 2 * math.pi / 86164  # día sideral

    def orbital_period(self) -> float:
        """Calcula período orbital (s)."""
        re = 6371000.0
        rs = re + self.sat.altitude * 1000
        mu = 3.986004418e14  # GM Earth
        a = rs
        return 2 * math.pi * math.sqrt(a**3 / mu)

    def orbital_angular_velocity(self) -> float:
        """Velocidad angular orbital (rad/s)."""
        return 2 * math.pi / self.orbital_period()

    def max_elevation(self, time: datetime) -> float:
        """Calcula elevación máxima aproximada para un tiempo dado."""
        lat = math.radians(self.gs.config.latitude)
        inc = math.radians(self.sat.inclination)
        raan = math.radians(self.sat.right_ascension_ascending_node)
        w = self.earth_rotation_rate()
        n = self.orbital_angular_velocity()
        t_sec = (time - datetime(2000, 1, 1, tzinfo=UTC)).total_seconds()
        theta = w * t_sec
        M = n * t_sec
        argument = math.sin(lat) * math.sin(inc) * math.cos(M + raan - theta)
        return math.degrees(math.asin(argument))

    def find_pass(self, start_time: datetime, duration_min: float = 1440) -> Optional[dict]:
        """Encuentra la siguiente ventana de contacto."""
        end_time = start_time + timedelta(minutes=duration_min)
        current = start_time
        step = timedelta(seconds=30)

        in_pass = False
        pass_start = None
        pass_peak = 0.0

        while current < end_time:
            el = self.max_elevation(current)
            if el >= self.gs.config.min_elevation:
                if not in_pass:
                    in_pass = True
                    pass_start = current
                if el > pass_peak:
                    pass_peak = el
            else:
                if in_pass:
                    assert pass_start is not None
                    duration = (current - pass_start).total_seconds()
                    return {
                        "start": pass_start,
                        "end": current,
                        "peak_elevation": pass_peak,
                        "duration_seconds": duration,
                    }
                in_pass = False
            current += step

        return None

    def predict_passes(self, start_time: datetime, days: int = 7) -> list[dict]:
        """Predice múltiples ventanas de contacto."""
        passes = []
        current = start_time
        for _ in range(days * 24):
            pass_info = self.find_pass(current, duration_min=60)
            if pass_info:
                passes.append(pass_info)
                current = pass_info["end"]
            else:
                current += timedelta(minutes=30)
        return passes

"""
power_model.py
EPS (Electrical Power System) model for CubeSat HIL simulation.

Classes:
  - SolarPanel: solar generation based on angle, efficiency, area
  - Battery: Li-ion battery model with SoC, voltage, capacity
  - EPS: integrates panels + battery + consumption
  - PowerState: energy states (NOMINAL, LOW, CRITICAL, EMERGENCY)

Typical 1U CubeSat parameters:
  - Solar panels: 3U-4U area (~0.03 m²), ~28% efficiency
  - Battery: 2x 18650 Li-ion, ~2600mAh, 7.4V nominal
  - Power consumption: 100mA-500mA depending on mode
"""

import numpy as np
from enum import Enum
from dataclasses import dataclass
from typing import Optional


class PowerState(Enum):
    NOMINAL = "NOMINAL"
    LOW = "LOW"
    CRITICAL = "CRITICAL"
    EMERGENCY = "EMERGENCY"


@dataclass
class PowerMetrics:
    generated_W: float
    consumed_W: float
    battery_soc: float
    battery_voltage_V: float
    power_state: PowerState
    current_A: float


class SolarPanel:
    """
    Solar panel generation model.
    P = A * efficiency * I_solar * cos(angle)
    """

    SOLAR_CONSTANT = 1361.0  # W/m² at 1 AU

    def __init__(
        self,
        area_m2: float = 0.03,
        efficiency: float = 0.28,
        degradation: float = 0.0,
    ):
        self.area = area_m2
        self.efficiency = efficiency * (1 - degradation)
        self._temp_coefficient = -0.004  # -0.4% per °C above 25°C

    def power_generated(self, sun_angle_deg: float, temperature_C: float = 25.0) -> float:
        """
        Calculate generated power.
        
        Args:
            sun_angle_deg: angle between panel normal and sun [degrees]
            temperature_C: panel temperature [°C]
            
        Returns:
            power [W]
        """
        angle_rad = np.radians(sun_angle_deg)
        cos_angle = np.cos(angle_rad)
        
        if cos_angle <= 0:
            return 0.0
        
        temp_factor = 1.0 + self._temp_coefficient * max(0, temperature_C - 25.0)
        
        power = self.area * self.efficiency * self.SOLAR_CONSTANT * cos_angle * temp_factor
        return max(0.0, power)


class Battery:
    """
    Li-ion battery model (2x 18650 in series).
    """

    def __init__(
        self,
        capacity_mAh: float = 2600.0,
        cells: int = 2,
        nominal_voltage_V: float = 3.7,
        min_voltage_V: float = 3.0,
        max_voltage_V: float = 4.2,
        efficiency: float = 0.95,
        initial_soc: float = 1.0,
    ):
        self.capacity_Ah = capacity_mAh / 1000.0
        self.cells = cells
        self.nominal_voltage_V = nominal_voltage_V
        self.min_voltage_V = min_voltage_V
        self.max_voltage_V = max_voltage_V
        self.efficiency = efficiency
        self._soc = np.clip(initial_soc, 0.0, 1.0)

    @property
    def soc(self) -> float:
        """State of Charge [0-1]"""
        return self._soc

    @property
    def voltage_V(self) -> float:
        """Current voltage [V]"""
        if self._soc >= 1.0:
            return self.max_voltage_V * self.cells
        elif self._soc <= 0.0:
            return self.min_voltage_V * self.cells
        
        v_cell = self.min_voltage_V + (self.max_voltage_V - self.min_voltage_V) * self._soc
        return v_cell * self.cells

    @property
    def capacity_Ah(self) -> float:
        return self._capacity_Ah

    @capacity_Ah.setter
    def capacity_Ah(self, value: float):
        self._capacity_Ah = value

    def charge(self, energy_Wh: float, dt_h: float) -> float:
        """
        Charge battery with energy.
        
        Args:
            energy_Wh: energy to add [Wh]
            dt_h: time step [hours]
            
        Returns:
            actual energy stored [Wh]
        """
        if energy_Wh <= 0 or self._soc >= 1.0:
            return 0.0
        
        max_storable = (1.0 - self._soc) * self.capacity_Ah * self.voltage_V
        stored = min(energy_Wh * self.efficiency, max_storable)
        
        self._soc = np.clip(self._soc + stored / (self.capacity_Ah * self.voltage_V), 0.0, 1.0)
        return stored

    def discharge(self, power_W: float, dt_h: float) -> float:
        """
        Discharge battery to provide power.
        
        Args:
            power_W: power demand [W]
            dt_h: time step [hours]
            
        Returns:
            actual power delivered [W]
        """
        if power_W <= 0 or self._soc <= 0:
            return 0.0
        
        available_energy_Wh = self._soc * self.capacity_Ah * self.voltage_V
        requested_energy_Wh = power_W * dt_h
        
        delivered = min(requested_energy_Wh, available_energy_Wh)
        
        self._soc = np.clip(self._soc - delivered / (self.capacity_Ah * self.voltage_V), 0.0, 1.0)
        return delivered / dt_h if dt_h > 0 else 0.0


class EPS:
    """
    Electrical Power System: integrates solar panels, battery, and consumption.
    """

    CONSUMPTION_MODES = {
        "DETUMBLE": 0.5,   # 500mA × 7.4V = 3.7W
        "NOMINAL": 0.15,   # 150mA × 7.4V = 1.1W
        "SAFE": 0.1,       # 100mA × 7.4V = 0.74W
        "TRANSMIT": 0.6,   # 600mA × 7.4V = 4.4W
    }

    def __init__(
        self,
        solar_area_m2: float = 0.03,
        solar_efficiency: float = 0.28,
        battery_capacity_mAh: float = 2600.0,
        battery_cells: int = 2,
        initial_soc: float = 1.0,
    ):
        self.solar = SolarPanel(area_m2=solar_area_m2, efficiency=solar_efficiency)
        self.battery = Battery(
            capacity_mAh=battery_capacity_mAh,
            cells=battery_cells,
            nominal_voltage_V=3.7,
            initial_soc=initial_soc,
        )
        self._mode = "NOMINAL"

    @property
    def mode(self) -> str:
        return self._mode

    @mode.setter
    def mode(self, value: str):
        if value in self.CONSUMPTION_MODES:
            self._mode = value

    @property
    def power_consumption_W(self) -> float:
        """Power consumption based on current mode [W]"""
        current_A = self.CONSUMPTION_MODES[self._mode]
        return current_A * self.battery.voltage_V

    @property
    def state(self) -> PowerState:
        """Determine power state based on SoC"""
        soc = self.battery.soc
        if soc >= 0.5:
            return PowerState.NOMINAL
        elif soc >= 0.2:
            return PowerState.LOW
        elif soc >= 0.1:
            return PowerState.CRITICAL
        else:
            return PowerState.EMERGENCY

    def update(
        self,
        sun_angle_deg: float,
        temperature_C: float = 25.0,
        dt_s: float = 1.0,
    ) -> PowerMetrics:
        """
        Update EPS state for one time step.
        
        Args:
            sun_angle_deg: angle between sun and panel normal [degrees]
            temperature_C: panel temperature [°C]
            dt_s: time step [seconds]
            
        Returns:
            PowerMetrics with current state
        """
        dt_h = dt_s / 3600.0
        
        generated = self.solar.power_generated(sun_angle_deg, temperature_C)
        consumed = self.power_consumption_W
        
        net_power = generated - consumed
        
        if net_power > 0:
            self.battery.charge(net_power * dt_h, dt_h)
        elif net_power < 0:
            self.battery.discharge(abs(net_power), dt_h)
        
        current_A = (generated - consumed) / self.battery.voltage_V if self.battery.voltage_V > 0 else 0.0
        
        return PowerMetrics(
            generated_W=generated,
            consumed_W=consumed,
            battery_soc=self.battery.soc,
            battery_voltage_V=self.battery.voltage_V,
            power_state=self.state,
            current_A=current_A,
        )


class OrbitalPower:
    """
    Power model integrated with orbital position.
    Computes sun angle based on orbital phase and attitude.
    """

    def __init__(
        self,
        eps: Optional[EPS] = None,
        orbit_alt_km: float = 400.0,
        orbit_inc_deg: float = 97.0,
    ):
        self.eps = eps or EPS()
        self.orbit_alt_km = orbit_alt_km
        self.orbit_inc_deg = orbit_inc_deg
        self._orbit_period_s = self._compute_period()

    def _compute_period_s(self) -> float:
        mu = 3.986e14
        r = 6.371e6 + self.orbit_alt_km * 1e3
        return 2 * np.pi * np.sqrt(r**3 / mu)

    def _compute_period(self) -> float:
        mu = 3.986e14
        r = 6.371e6 + self.orbit_alt_km * 1e3
        return 2 * np.pi * np.sqrt(r**3 / mu)

    def get_sun_angle(self, t_s: float, beta_deg: float = 0.0) -> float:
        """
        Estimate sun angle based on orbit phase.
        
        Args:
            t_s: elapsed time [seconds]
            beta_deg: sun beta angle (orbit plane vs sun) [degrees]
            
        Returns:
            sun angle to panel [degrees]
        """
        period = self._compute_period()
        orbit_phase = (t_s % period) / period * 2 * np.pi
        beta_rad = np.radians(beta_deg)
        
        sun_angle = abs(np.degrees(np.arccos(np.cos(beta_rad) * np.cos(orbit_phase))))
        return sun_angle

    def update(
        self,
        t_s: float,
        beta_deg: float = 0.0,
        temperature_C: float = 25.0,
        dt_s: float = 1.0,
    ) -> PowerMetrics:
        """
        Update power state based on orbital position.
        """
        sun_angle = self.get_sun_angle(t_s, beta_deg)
        return self.eps.update(sun_angle, temperature_C, dt_s)
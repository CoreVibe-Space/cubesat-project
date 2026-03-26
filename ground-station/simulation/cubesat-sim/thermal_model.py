"""
thermal_model.py
Thermal model for CubeSat HIL simulation.

Classes:
  - ThermalState: temperature states (COLD, NOMINAL, HOT, CRITICAL)
  - Component: thermal properties of individual components
  - ThermalModel: orbital thermal simulation with sun/eclipse phases

Physics:
  - Sun: Q_sun = α * A * I_solar (absorption)
  - Eclipse: Q_loss = ε * σ * A * (T⁴ - T_space⁴) (radiative cooling)
  - Internal conduction between components
  - Reference: space ~3K, albedo ~230 W/m²

1U CubeSat parameters:
  - Mass: ~1.33 kg (aluminum 6061)
  - Area: ~0.1 m² (10x10x10 cm)
  - Temperature range: -40°C to +60°C (commercial)
  - Battery: 0°C to +45°C operative
"""

import numpy as np
from enum import Enum
from dataclasses import dataclass
from typing import Optional


class ThermalState(Enum):
    COLD = "COLD"
    NOMINAL = "NOMINAL"
    HOT = "HOT"
    CRITICAL = "CRITICAL"


@dataclass
class ThermalMetrics:
    temperature_C: float
    state: ThermalState
    heat_gain_W: float
    heat_loss_W: float
    component_temps: dict


class Component:
    """Thermal properties of a CubeSat component."""

    THERMAL_PROPERTIES = {
            "battery": {
                "mass_kg": 0.1,
                "heat_capacity_J_K": 150.0,
                "emissivity": 0.9,
                "absorption": 0.3,
                "min_temp_C": 0.0,
                "max_temp_C": 50.0,
                "nominal_min_C": 15.0,
                "nominal_max_C": 40.0,
            },
        "electronics": {
            "mass_kg": 0.15,
            "heat_capacity_J_K": 200.0,
            "emissivity": 0.85,
            "absorption": 0.4,
            "min_temp_C": -40.0,
            "max_temp_C": 70.0,
            "nominal_min_C": -10.0,
            "nominal_max_C": 50.0,
        },
        "solar_panels": {
            "mass_kg": 0.2,
            "heat_capacity_J_K": 100.0,
            "emissivity": 0.8,
            "absorption": 0.9,
            "min_temp_C": -40.0,
            "max_temp_C": 85.0,
            "nominal_min_C": -20.0,
            "nominal_max_C": 65.0,
        },
        "structure": {
            "mass_kg": 0.8,
            "heat_capacity_J_K": 800.0,
            "emissivity": 0.7,
            "absorption": 0.3,
            "min_temp_C": -40.0,
            "max_temp_C": 60.0,
            "nominal_min_C": -20.0,
            "nominal_max_C": 45.0,
        },
    }

    def __init__(
        self,
        name: str,
        mass_kg: Optional[float] = None,
        heat_capacity_J_K: Optional[float] = None,
        emissivity: Optional[float] = None,
        absorption: Optional[float] = None,
        initial_temp_C: float = 20.0,
    ):
        self.name = name
        props = self.THERMAL_PROPERTIES.get(name, self.THERMAL_PROPERTIES["electronics"])
        
        self.mass_kg = mass_kg if mass_kg is not None else props["mass_kg"]
        self.heat_capacity_J_K = heat_capacity_J_K if heat_capacity_J_K is not None else props["heat_capacity_J_K"]
        self.emissivity = emissivity if emissivity is not None else props["emissivity"]
        self.absorption = absorption if absorption is not None else props["absorption"]
        
        self.min_temp_C = props["min_temp_C"]
        self.max_temp_C = props["max_temp_C"]
        self.nominal_min_C = props["nominal_min_C"]
        self.nominal_max_C = props["nominal_max_C"]
        
        self._temperature_C = initial_temp_C

    @property
    def temperature_C(self) -> float:
        return self._temperature_C

    @temperature_C.setter
    def temperature_C(self, value: float):
        self._temperature_C = value

    def get_state(self) -> ThermalState:
        """Determine thermal state based on temperature."""
        if self.temperature_C < self.nominal_min_C:
            return ThermalState.COLD
        elif self.temperature_C <= self.nominal_max_C:
            return ThermalState.NOMINAL
        elif self.temperature_C <= self.max_temp_C:
            return ThermalState.HOT
        return ThermalState.CRITICAL


class ThermalModel:
    """
    Thermal model for 1U CubeSat in orbital environment.
    
    Simulates:
      - Solar heating (direct + albedo)
      - Radiative cooling to deep space
      - Internal conduction between components
      - Power dissipation from electronics
    """

    STEFAN_BOLTZMANN = 5.67e-8  # W/m²/K⁴
    SOLAR_CONSTANT = 1361.0  # W/m² at 1 AU
    SPACE_TEMP_K = 3.0  # cosmic microwave background
    ALBEDO_FLUX = 230.0  # W/m² average Earth albedo

    def __init__(
        self,
        area_m2: float = 0.1,
        mass_kg: float = 1.33,
        initial_temp_C: float = 20.0,
        orbit_alt_km: float = 400.0,
    ):
        self.area_m2 = area_m2
        self.mass_kg = mass_kg
        
        self.components = {
            "battery": Component("battery", initial_temp_C=initial_temp_C),
            "electronics": Component("electronics", initial_temp_C=initial_temp_C),
            "solar_panels": Component("solar_panels", initial_temp_C=initial_temp_C),
            "structure": Component("structure", initial_temp_C=initial_temp_C),
        }
        
        self.orbit_alt_km = orbit_alt_km
        self._orbit_period_s = self._compute_orbit_period()
        
        self._in_sun = True
        self._sun_angle_deg = 0.0

    def _compute_orbit_period(self) -> float:
        mu = 3.986e14
        r = 6.371e6 + self.orbit_alt_km * 1e3
        return 2 * np.pi * np.sqrt(r**3 / mu)

    def get_orbit_phase(self, t_s: float) -> bool:
        """
        Determine if satellite is in sun or eclipse.
        
        Simplified model: ~35 min sun, ~35 min eclipse for 400km LEO.
        """
        period = self._orbit_period_s
        phase = (t_s % period) / period
        
        eclipse_fraction = 0.4
        return bool(phase < (1.0 - eclipse_fraction))

    def set_sun_exposure(self, in_sun: bool, sun_angle_deg: float = 0.0):
        """Set sun exposure conditions."""
        self._in_sun = in_sun
        self._sun_angle_deg = sun_angle_deg

    def compute_heat_balance(
        self,
        in_sun: bool,
        sun_angle_deg: float = 0.0,
        power_consumed_W: float = 0.0,
    ) -> tuple[float, float]:
        """
        Compute heat gain and loss.
        
        Returns:
            (heat_gain_W, heat_loss_W)
        """
        component = self.components["structure"]
        
        heat_gain = 0.0
        heat_loss = 0.0
        
        if in_sun:
            cos_angle = max(0, np.cos(np.radians(sun_angle_deg)))
            absorbed = component.absorption * self.area_m2 * self.SOLAR_CONSTANT * cos_angle
            albedo_absorbed = component.absorption * self.area_m2 * self.ALBEDO_FLUX * 0.5
            heat_gain = absorbed + albedo_absorbed
        else:
            heat_gain = component.absorption * self.area_m2 * self.ALBEDO_FLUX * 0.1
        
        T_k = component.temperature_C + 273.15
        T_space_k = self.SPACE_TEMP_K
        radiative = component.emissivity * self.STEFAN_BOLTZMANN * self.area_m2 * (T_k**4 - T_space_k**4)
        heat_loss = max(0, radiative)
        
        heat_gain += power_consumed_W * 0.3
        
        return heat_gain, heat_loss

    def update(
        self,
        t_s: float,
        in_sun: bool,
        sun_angle_deg: float = 0.0,
        power_consumed_W: float = 0.0,
        dt_s: float = 1.0,
    ) -> ThermalMetrics:
        """
        Update thermal state for one time step.
        
        Args:
            t_s: elapsed time [seconds]
            in_sun: whether satellite is in sunlight
            sun_angle_deg: angle to sun [degrees]
            power_consumed_W: power consumed by components [W]
            dt_s: time step [seconds]
            
        Returns:
            ThermalMetrics with current thermal state
        """
        heat_gain, heat_loss = self.compute_heat_balance(
            in_sun, sun_angle_deg, power_consumed_W
        )
        
        net_heat = heat_gain - heat_loss
        
        structure = self.components["structure"]
        temp_change = (net_heat * dt_s) / structure.heat_capacity_J_K
        new_temp = structure.temperature_C + temp_change
        structure.temperature_C = np.clip(new_temp, -100.0, 120.0)
        
        for name, comp in self.components.items():
            if name != "structure":
                conduction = 0.1 * (structure.temperature_C - comp.temperature_C)
                comp.temperature_C = np.clip(
                    comp.temperature_C + conduction * dt_s / comp.heat_capacity_J_K * 100,
                    comp.min_temp_C - 20,
                    comp.max_temp_C + 20,
                )
        
        if power_consumed_W > 1.0:
            self.components["electronics"].temperature_C += power_consumed_W * 0.01 * dt_s
            self.components["battery"].temperature_C += power_consumed_W * 0.005 * dt_s
        
        component_temps = {name: c.temperature_C for name, c in self.components.items()}
        
        overall_state = structure.get_state()
        
        return ThermalMetrics(
            temperature_C=structure.temperature_C,
            state=overall_state,
            heat_gain_W=heat_gain,
            heat_loss_W=heat_loss,
            component_temps=component_temps,
        )


class OrbitalThermal:
    """Thermal model integrated with orbital position."""

    def __init__(
        self,
        thermal: Optional[ThermalModel] = None,
        orbit_alt_km: float = 400.0,
        orbit_inc_deg: float = 97.0,
        beta_deg: float = 0.0,
    ):
        self.thermal = thermal or ThermalModel(orbit_alt_km=orbit_alt_km)
        self.orbit_alt_km = orbit_alt_km
        self.orbit_inc_deg = orbit_inc_deg
        self.beta_deg = beta_deg
        self._orbit_period_s = self.thermal._orbit_period_s

    def get_sun_exposure(self, t_s: float) -> tuple[bool, float]:
        """
        Determine sun exposure and angle based on orbital position.
        
        Returns:
            (in_sun: bool, sun_angle_deg: float)
        """
        period = self._orbit_period_s
        orbit_phase = (t_s % period) / period
        
        eclipse_fraction = 0.4
        in_sun = bool(orbit_phase < (1.0 - eclipse_fraction))
        
        beta_rad = np.radians(self.beta_deg)
        sun_angle = abs(np.degrees(np.arccos(np.cos(beta_rad) * np.cos(orbit_phase * 2 * np.pi))))
        
        return in_sun, sun_angle

    def update(
        self,
        t_s: float,
        power_consumed_W: float = 0.0,
        dt_s: float = 1.0,
    ) -> ThermalMetrics:
        """
        Update thermal state based on orbital position.
        """
        in_sun, sun_angle = self.get_sun_exposure(t_s)
        
        return self.thermal.update(
            t_s=t_s,
            in_sun=in_sun,
            sun_angle_deg=sun_angle,
            power_consumed_W=power_consumed_W,
            dt_s=dt_s,
        )
"""
test_thermal_model.py
Integration tests for thermal model.
"""

import pytest
import numpy as np
from thermal_model import (
    Component,
    ThermalModel,
    OrbitalThermal,
    ThermalState,
    ThermalMetrics,
)


class TestComponent:
    def test_initial_temperature(self):
        comp = Component("battery", initial_temp_C=25.0)
        assert comp.temperature_C == 25.0

    def test_default_properties(self):
        comp = Component("battery")
        assert comp.mass_kg > 0
        assert comp.heat_capacity_J_K > 0
        assert 0 < comp.emissivity <= 1
        assert 0 <= comp.absorption <= 1

    def test_temperature_state_cold(self):
        comp = Component("battery", initial_temp_C=0.0)
        assert comp.get_state() == ThermalState.COLD

    def test_temperature_state_nominal(self):
        comp = Component("battery", initial_temp_C=25.0)
        assert comp.get_state() == ThermalState.NOMINAL

    def test_temperature_state_hot(self):
        comp = Component("battery", initial_temp_C=50.0)
        assert comp.get_state() == ThermalState.HOT

    def test_temperature_state_critical(self):
        comp = Component("battery", initial_temp_C=70.0)
        assert comp.get_state() == ThermalState.CRITICAL


class TestThermalModel:
    def test_initialization(self):
        thermal = ThermalModel(area_m2=0.1, mass_kg=1.33)
        assert thermal.area_m2 == 0.1
        assert thermal.mass_kg == 1.33

    def test_orbit_period_calculation(self):
        thermal = ThermalModel(orbit_alt_km=400)
        period = thermal._orbit_period_s
        assert 5500 < period < 6000

    def test_sun_phase_detection(self):
        thermal = ThermalModel(orbit_alt_km=400)
        in_sun_early = thermal.get_orbit_phase(100)
        in_sun_late = thermal.get_orbit_phase(3500)
        assert in_sun_early == True
        assert in_sun_late == False

    def test_heat_balance_in_sun(self):
        thermal = ThermalModel()
        heat_gain, heat_loss = thermal.compute_heat_balance(
            in_sun=True, sun_angle_deg=0, power_consumed_W=0
        )
        assert heat_gain > 0

    def test_heat_balance_in_eclipse(self):
        thermal = ThermalModel()
        heat_gain_sun, heat_loss_sun = thermal.compute_heat_balance(
            in_sun=True, sun_angle_deg=0, power_consumed_W=0
        )
        heat_gain_eclipse, heat_loss_eclipse = thermal.compute_heat_balance(
            in_sun=False, sun_angle_deg=0, power_consumed_W=0
        )
        assert heat_gain_eclipse < heat_gain_sun

    def test_thermal_update_sun(self):
        thermal = ThermalModel(initial_temp_C=20.0)
        metrics = thermal.update(
            t_s=0, in_sun=True, sun_angle_deg=0, power_consumed_W=1.0, dt_s=1.0
        )
        assert isinstance(metrics, ThermalMetrics)
        assert metrics.temperature_C > 20.0

    def test_thermal_update_eclipse_cools(self):
        thermal = ThermalModel(initial_temp_C=30.0)
        for _ in range(100):
            thermal.update(
                t_s=0, in_sun=False, sun_angle_deg=90, power_consumed_W=0.5, dt_s=1.0
            )
        assert thermal.components["structure"].temperature_C < 30.0


class TestOrbitalThermal:
    def test_initialization(self):
        orbital = OrbitalThermal(orbit_alt_km=400, orbit_inc_deg=97, beta_deg=30)
        assert orbital.orbit_alt_km == 400
        assert orbital.beta_deg == 30

    def test_sun_exposure_periodicity(self):
        orbital = OrbitalThermal(orbit_alt_km=400)
        period = orbital._orbit_period_s
        
        in_sun_start, _ = orbital.get_sun_exposure(0)
        in_sun_end, _ = orbital.get_sun_exposure(period)
        
        assert in_sun_start == in_sun_end

    def test_full_orbit_cycle(self):
        orbital = OrbitalThermal(orbit_alt_km=400)
        period = orbital._orbit_period_s
        
        temps = []
        for t in np.linspace(0, period, 50):
            metrics = orbital.update(t_s=t, power_consumed_W=1.0, dt_s=period/50)
            temps.append(metrics.temperature_C)
        
        assert min(temps) > -100 and max(temps) < 150

    def test_orbit_with_beta_angle(self):
        orbital = OrbitalThermal(orbit_alt_km=400, beta_deg=45)
        in_sun, sun_angle = orbital.get_sun_exposure(0)
        
        assert isinstance(in_sun, bool)
        assert 0 <= sun_angle <= 180


class TestThermalIntegration:
    def test_orbital_thermal_update(self):
        orbital = OrbitalThermal()
        metrics = orbital.update(t_s=0, power_consumed_W=1.0, dt_s=1.0)
        
        assert isinstance(metrics, ThermalMetrics)
        assert "battery" in metrics.component_temps
        assert "electronics" in metrics.component_temps
        assert "solar_panels" in metrics.component_temps
        assert "structure" in metrics.component_temps

    def test_thermal_equilibrium(self):
        thermal = ThermalModel(initial_temp_C=20.0)
        
        for _ in range(1000):
            thermal.update(t_s=0, in_sun=True, sun_angle_deg=30, power_consumed_W=1.0, dt_s=1.0)
        
        final_temp = thermal.components["structure"].temperature_C
        assert -40 < final_temp < 80

    def test_eclipse_thermal_decrease(self):
        thermal = ThermalModel(initial_temp_C=40.0)
        
        for _ in range(500):
            thermal.update(t_s=0, in_sun=False, sun_angle_deg=90, power_consumed_W=0.5, dt_s=1.0)
        
        assert thermal.components["structure"].temperature_C < 40.0


class TestThermalStates:
    def test_component_state_determination(self):
        comp = Component("battery")
        
        comp.temperature_C = -5
        assert comp.get_state() == ThermalState.COLD
        
        comp.temperature_C = 20
        assert comp.get_state() == ThermalState.NOMINAL
        
        comp.temperature_C = 50
        assert comp.get_state() == ThermalState.HOT
        
        comp.temperature_C = 70
        assert comp.get_state() == ThermalState.CRITICAL

    def test_electronics_wider_range(self):
        comp = Component("electronics")
        
        comp.temperature_C = -30
        assert comp.get_state() == ThermalState.COLD
        
        comp.temperature_C = 0
        assert comp.get_state() == ThermalState.NOMINAL
        
        comp.temperature_C = 55
        assert comp.get_state() == ThermalState.HOT


class TestOrbitalPosition:
    def test_sun_angle_changes_with_orbit(self):
        orbital = OrbitalThermal(orbit_alt_km=400, beta_deg=20)
        
        angles = []
        for t in np.linspace(0, orbital._orbit_period_s, 20):
            _, sun_angle = orbital.get_sun_exposure(t)
            angles.append(sun_angle)
        
        assert max(angles) > 0

    def test_power_consumption_affects_temp(self):
        thermal_low_power = ThermalModel(initial_temp_C=20.0)
        thermal_high_power = ThermalModel(initial_temp_C=20.0)
        
        for _ in range(50):
            thermal_low_power.update(t_s=0, in_sun=True, sun_angle_deg=0, power_consumed_W=0.5, dt_s=1.0)
            thermal_high_power.update(t_s=0, in_sun=True, sun_angle_deg=0, power_consumed_W=3.0, dt_s=1.0)
        
        assert thermal_high_power.components["electronics"].temperature_C > thermal_low_power.components["electronics"].temperature_C
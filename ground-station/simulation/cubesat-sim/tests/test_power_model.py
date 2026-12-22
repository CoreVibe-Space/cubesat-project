"""
test_power_model.py
Integration tests for power model (EPS).
"""

import pytest
import numpy as np
from power_model import (
    SolarPanel,
    Battery,
    EPS,
    OrbitalPower,
    PowerState,
    PowerMetrics,
)


class TestSolarPanel:
    def test_max_generation_at_normal_incidence(self):
        panel = SolarPanel(area_m2=0.03, efficiency=0.28)
        power = panel.power_generated(sun_angle_deg=0, temperature_C=25)
        expected_max = 0.03 * 0.28 * 1361.0
        assert np.isclose(power, expected_max, rtol=0.01)

    def test_zero_generation_at_90_degrees(self):
        panel = SolarPanel(area_m2=0.03, efficiency=0.28)
        power = panel.power_generated(sun_angle_deg=90, temperature_C=25)
        assert power < 1e-10

    def test_decreased_generation_at_45_degrees(self):
        panel = SolarPanel(area_m2=0.03, efficiency=0.28)
        power_0 = panel.power_generated(sun_angle_deg=0, temperature_C=25)
        power_45 = panel.power_generated(sun_angle_deg=45, temperature_C=25)
        assert power_45 < power_0
        assert np.isclose(power_45, power_0 * np.cos(np.radians(45)), rtol=0.01)

    def test_temperature_degradation(self):
        panel = SolarPanel(area_m2=0.03, efficiency=0.28)
        power_25 = panel.power_generated(sun_angle_deg=0, temperature_C=25)
        power_75 = panel.power_generated(sun_angle_deg=0, temperature_C=75)
        assert power_75 < power_25


class TestBattery:
    def test_initial_soc(self):
        battery = Battery(capacity_mAh=2600, initial_soc=0.8)
        assert battery.soc == 0.8

    def test_voltage_at_full_soc(self):
        battery = Battery(capacity_mAh=2600, cells=2, initial_soc=1.0)
        assert np.isclose(battery.voltage_V, 2 * 4.2, rtol=0.01)

    def test_voltage_at_empty_soc(self):
        battery = Battery(capacity_mAh=2600, cells=2, initial_soc=0.0)
        assert np.isclose(battery.voltage_V, 2 * 3.0, rtol=0.01)

    def test_discharge(self):
        battery = Battery(capacity_mAh=2600, cells=2, initial_soc=1.0)
        initial_soc = battery.soc
        battery.discharge(power_W=1.0, dt_h=0.1)
        assert battery.soc < initial_soc

    def test_charge(self):
        battery = Battery(capacity_mAh=2600, cells=2, initial_soc=0.5)
        initial_soc = battery.soc
        battery.charge(energy_Wh=10.0, dt_h=1.0)
        assert battery.soc > initial_soc

    def test_soc_clamped_to_0_1(self):
        battery = Battery(capacity_mAh=2600, cells=2, initial_soc=0.5)
        battery.discharge(power_W=1000.0, dt_h=10.0)
        assert battery.soc >= 0.0
        battery.charge(energy_Wh=10000.0, dt_h=1.0)
        assert battery.soc <= 1.0


class TestEPS:
    def test_initial_state_nominal(self):
        eps = EPS(initial_soc=0.8)
        assert eps.state == PowerState.NOMINAL

    def test_state_changes_with_soc(self):
        eps = EPS(initial_soc=0.8)
        assert eps.state == PowerState.NOMINAL

        eps.battery._soc = 0.3
        assert eps.state == PowerState.LOW

        eps.battery._soc = 0.15
        assert eps.state == PowerState.CRITICAL

        eps.battery._soc = 0.05
        assert eps.state == PowerState.EMERGENCY

    def test_power_consumption_by_mode(self):
        eps = EPS()
        eps.mode = "DETUMBLE"
        assert eps.power_consumption_W > eps.CONSUMPTION_MODES["NOMINAL"] * 7.4

        eps.mode = "NOMINAL"
        nominal_power = eps.power_consumption_W

        eps.mode = "SAFE"
        assert eps.power_consumption_W < nominal_power

    def test_update_generates_metrics(self):
        eps = EPS(initial_soc=0.8)
        metrics = eps.update(sun_angle_deg=0, temperature_C=25, dt_s=1.0)

        assert isinstance(metrics, PowerMetrics)
        assert metrics.battery_soc >= 0.0
        assert metrics.battery_soc <= 1.0
        assert metrics.power_state in PowerState


class TestPowerStates:
    def test_state_thresholds(self):
        eps = EPS()

        eps.battery._soc = 0.6
        assert eps.state == PowerState.NOMINAL

        eps.battery._soc = 0.5
        assert eps.state == PowerState.NOMINAL

        eps.battery._soc = 0.49
        assert eps.state == PowerState.LOW

        eps.battery._soc = 0.2
        assert eps.state == PowerState.LOW

        eps.battery._soc = 0.19
        assert eps.state == PowerState.CRITICAL

        eps.battery._soc = 0.1
        assert eps.state == PowerState.CRITICAL

        eps.battery._soc = 0.09
        assert eps.state == PowerState.EMERGENCY


class TestOrbitalPower:
    def test_sun_angle_periodicity(self):
        orbital = OrbitalPower(orbit_alt_km=400)
        period = orbital._compute_period()
        angle1 = orbital.get_sun_angle(t_s=0, beta_deg=0)
        angle2 = orbital.get_sun_angle(t_s=period, beta_deg=0)
        assert np.isclose(angle1, angle2, atol=1.0)

    def test_orbital_power_update(self):
        orbital = OrbitalPower(orbit_alt_km=400, orbit_inc_deg=97)
        metrics = orbital.update(t_s=0, beta_deg=0, temperature_C=25, dt_s=1.0)
        assert isinstance(metrics, PowerMetrics)

    def test_power_integration_with_orbit(self):
        orbital = OrbitalPower(orbit_alt_km=400)
        soc_values = []
        for t in range(0, 6000, 60):
            metrics = orbital.update(t_s=t, beta_deg=30, temperature_C=25, dt_s=60)
            soc_values.append(metrics.battery_soc)

        soc_changes = [soc_values[i + 1] - soc_values[i] for i in range(len(soc_values) - 1)]
        assert any(c > 0 for c in soc_changes) or any(c < 0 for c in soc_changes)


class TestIntegration:
    def test_full_orbit_cycle(self):
        orbital = OrbitalPower(orbit_alt_km=400, orbit_inc_deg=97)
        period = orbital._compute_period()

        metrics_start = orbital.update(t_s=0, beta_deg=30, temperature_C=25, dt_s=1.0)
        soc_start = metrics_start.battery_soc

        for t in np.linspace(0, period, 100):
            orbital.update(t_s=t, beta_deg=30, temperature_C=25, dt_s=period / 100)

        metrics_end = orbital.update(t_s=period, beta_deg=30, temperature_C=25, dt_s=1.0)
        soc_end = metrics_end.battery_soc

        assert 0 <= soc_end <= 1

    def test_detumble_high_consumption(self):
        eps = EPS(initial_soc=1.0)
        eps.mode = "DETUMBLE"

        initial_soc = eps.battery.soc
        for _ in range(100):
            eps.update(sun_angle_deg=90, temperature_C=25, dt_s=1.0)

        final_soc = eps.battery.soc
        assert final_soc < initial_soc

    def test_sun_facing_panel_charging(self):
        eps = EPS(initial_soc=0.5)
        eps.mode = "NOMINAL"

        initial_soc = eps.battery.soc
        for _ in range(100):
            eps.update(sun_angle_deg=0, temperature_C=25, dt_s=1.0)

        final_soc = eps.battery.soc
        assert final_soc > initial_soc

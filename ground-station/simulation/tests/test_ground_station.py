"""
test_ground_station.py
Tests para el módulo de Ground Station.
"""

import pytest
import math
from datetime import datetime, UTC

from ground_station import (
    GroundStation,
    GroundStationConfig,
    SatelliteConfig,
    RFLink,
    RFLinkConfig,
    PassScheduler,
)


@pytest.fixture
def gs_config():
    return GroundStationConfig(
        latitude=-33.4484,
        longitude=-70.6690,
        elevation=570.0,
        antenna_gain_uhf=3.0,
        antenna_gain_vhf=2.0,
        antenna_gain_s=6.0,
        system_noise_temp=290.0,
        min_elevation=10.0,
    )


@pytest.fixture
def sat_config():
    return SatelliteConfig(
        altitude=400.0,
        inclination=97.0,
        eccentricity=0.0,
        right_ascension_ascending_node=0.0,
        argument_of_perigee=0.0,
        mean_anomaly=0.0,
        transmit_power=1.0,
        antenna_gain=3.0,
    )


@pytest.fixture
def link_config():
    return RFLinkConfig(
        frequency=437.0e6,
        bandwidth=12.5e3,
        data_rate=1200,
        modulation="FSK",
        coding="NRZ",
    )


@pytest.fixture
def gs(gs_config):
    return GroundStation(gs_config)


@pytest.fixture
def rf_link(gs, sat_config, link_config):
    return RFLink(gs, sat_config, link_config)


@pytest.fixture
def pass_scheduler(gs, sat_config):
    return PassScheduler(gs, sat_config)


class TestGroundStation:
    def test_position(self, gs, gs_config):
        lat, lon, alt = gs.position()
        assert lat == gs_config.latitude
        assert lon == gs_config.longitude
        assert alt == gs_config.elevation

    def test_antenna_gain_uhf(self, gs):
        gain = gs.get_antenna_gain(437.0e6)
        assert gain == 3.0

    def test_antenna_gain_vhf(self, gs):
        gain = gs.get_antenna_gain(145.0e6)
        assert gain == 2.0

    def test_antenna_gain_s_band(self, gs):
        gain = gs.get_antenna_gain(2400.0e6)
        assert gain == 6.0


class TestRFLink:
    def test_calculate_distance(self, rf_link):
        distance = rf_link.calculate_distance(45.0, 400.0 * 1000)
        assert distance > 0
        assert distance < 6000000

    def test_path_loss_friis(self, rf_link):
        path_loss = rf_link.path_loss_friis(500000)
        assert path_loss > 100
        assert path_loss < 200

    def test_thermal_noise(self, rf_link):
        noise = rf_link.thermal_noise(12.5e3)
        assert noise < -100
        assert noise > -170

    def test_received_power(self, rf_link):
        rx_power = rf_link.received_power(45.0)
        assert rx_power < 0
        assert rx_power > -170

    def test_snr(self, rf_link):
        snr = rf_link.snr(45.0)
        assert snr > 0

    def test_ber_high_snr(self, rf_link):
        ber = rf_link.ber(20.0, 1200)
        assert ber < 1e-3

    def test_ber_low_snr(self, rf_link):
        ber = rf_link.ber(5.0, 1200)
        assert ber > 0.01

    def test_doppler_shift(self, rf_link):
        doppler = rf_link.doppler_shift(45.0, 7500.0)
        assert abs(doppler) < 10000


class TestPassScheduler:
    def test_orbital_period(self, pass_scheduler):
        period = pass_scheduler.orbital_period()
        assert period > 5000
        assert period < 10000

    def test_earth_rotation_rate(self, pass_scheduler):
        rate = pass_scheduler.earth_rotation_rate()
        assert rate > 0
        assert rate < 1e-4

    def test_max_elevation(self, pass_scheduler):
        now = datetime.now(UTC)
        el = pass_scheduler.max_elevation(now)
        assert -90 <= el <= 90

    def test_find_pass(self, pass_scheduler):
        start = datetime(2024, 1, 1, tzinfo=UTC)
        pass_info = pass_scheduler.find_pass(start, duration_min=60)
        if pass_info:
            assert pass_info["peak_elevation"] >= 10.0
            assert pass_info["duration_seconds"] > 0

    def test_predict_passes(self, pass_scheduler):
        start = datetime(2024, 1, 1, tzinfo=UTC)
        passes = pass_scheduler.predict_passes(start, days=1)
        assert isinstance(passes, list)


class TestIntegration:
    def test_end_to_end_link(self, gs, sat_config, link_config):
        rf = RFLink(gs, sat_config, link_config)
        assert rf.snr(45.0) > 0

    def test_pass_with_gs_and_sat(self, gs_config, sat_config):
        gs = GroundStation(gs_config)
        scheduler = PassScheduler(gs, sat_config)
        period = scheduler.orbital_period()
        assert period > 5000

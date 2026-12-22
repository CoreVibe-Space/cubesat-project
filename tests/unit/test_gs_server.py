"""Unit tests for GroundStationServer link geometry helpers."""

import importlib
import math
import os
import sys

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

GS_LAT = 40.0
GS_LON = -74.0
EARTH_RADIUS_KM = 6371.0
ALTITUDE_KM = 400.0


@pytest.fixture(scope="module")
def gs_module():
    return importlib.import_module("ground-station.microservices.gs_server")


@pytest.fixture
def station(gs_module, monkeypatch):
    monkeypatch.setattr("signal.signal", lambda *_args, **_kwargs: None)
    return gs_module.GroundStationServer()


def test_satellite_overhead_has_90_degree_elevation(station):
    orbital = {"latitude": GS_LAT, "longitude": GS_LON, "altitude": ALTITUDE_KM}

    elevation = station._calculate_elevation(orbital)

    assert elevation == pytest.approx(90.0, abs=0.01)


def test_elevation_matches_geometry_for_small_central_angle(station):
    delta_deg = 5.0
    orbital = {"latitude": GS_LAT + delta_deg, "longitude": GS_LON, "altitude": ALTITUDE_KM}

    gamma = math.radians(delta_deg)
    orbital_radius = EARTH_RADIUS_KM + ALTITUDE_KM
    expected = math.degrees(
        math.atan2(math.cos(gamma) - EARTH_RADIUS_KM / orbital_radius, math.sin(gamma))
    )

    assert station._calculate_elevation(orbital) == pytest.approx(expected, abs=0.01)
    assert 0.0 < expected < 90.0


def test_satellite_below_horizon_returns_zero(station):
    # 30 degrees of central angle is beyond the ~20 degree horizon for 400 km altitude
    orbital = {"latitude": GS_LAT + 30.0, "longitude": GS_LON, "altitude": ALTITUDE_KM}

    assert station._calculate_elevation(orbital) == 0.0


def test_elevation_never_exceeds_90(station):
    for lat in range(-80, 81, 20):
        for lon in range(-180, 181, 45):
            elevation = station._calculate_elevation(
                {"latitude": lat, "longitude": lon, "altitude": ALTITUDE_KM}
            )
            assert isinstance(elevation, float)
            assert 0.0 <= elevation <= 90.0

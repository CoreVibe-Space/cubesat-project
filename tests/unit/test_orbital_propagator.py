"""Tests for consolidated orbital propagators."""

import math
import os
import sys
from datetime import datetime, timezone

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MICROSERVICES = os.path.join(REPO_ROOT, "ground-station", "microservices")
GROUND_STATION = os.path.join(REPO_ROOT, "ground-station")
for path in (GROUND_STATION,):
    if path not in sys.path:
        sys.path.insert(0, path)


def test_keplerian_propagator_shape():
    """KeplerianPropagator provides the rich orbital state used by OrbitalSimulator."""
    from microservices.orbital_propagator import KeplerianPropagator

    prop = KeplerianPropagator()
    state = prop.propagate(datetime(2026, 1, 1, 0, 0, 0))

    for key in (
        "latitude",
        "longitude",
        "altitude",
        "velocity",
        "orbital_period",
        "mean_motion",
        "eccentricity",
        "inclination",
        "raan",
        "semi_major_axis",
        "b_field",
        "local_time",
        "eclipse",
        "epoch",
        "simulation_time",
    ):
        assert key in state

    assert -90.0 <= state["latitude"] <= 90.0
    assert -180.0 <= state["longitude"] <= 180.0
    assert math.isfinite(state["altitude"])
    assert state["altitude"] > 0
    assert len(state["velocity"]) == 3
    assert "magnitude" in state["b_field"]


def test_orbital_simulator_uses_keplerian_propagator():
    """OrbitalSimulator reuses the shared KeplerianPropagator implementation."""
    from microservices.orbital_propagator import KeplerianPropagator
    from microservices.orbital_sim import OrbitalPropagator, OrbitalSimulator

    assert OrbitalPropagator is KeplerianPropagator

    sim = OrbitalSimulator()
    assert isinstance(sim._propagator, KeplerianPropagator)


def test_simple_propagator_api_preserved():
    """SimpleOrbitalPropagator keeps its constructor and compact result contract."""
    from microservices.orbital_propagator import SimpleOrbitalPropagator

    prop = SimpleOrbitalPropagator(
        semi_major_axis=6778.0,
        eccentricity=0.00067,
        inclination=51.64,
        raan=235.28,
        arg_perigee=304.15,
        mean_anomaly=167.60,
    )
    state = prop.propagate(datetime(2026, 1, 1, tzinfo=timezone.utc))

    for key in (
        "position_ecef",
        "velocity_ecef",
        "position_teme",
        "velocity_teme",
        "latitude",
        "longitude",
        "altitude",
        "velocity",
        "datetime",
    ):
        assert key in state

    assert -90.0 <= state["latitude"] <= 90.0
    assert math.isfinite(state["altitude"])
    assert prop.satellite_name == "Satellite (Keplerian)"
    assert isinstance(prop.epoch, datetime)


def test_sgp4_propagator_api_preserved():
    """SGP4 propagator class remains available with its existing constructor API."""
    from microservices.orbital_propagator import SGP4_AVAILABLE, OrbitalPropagator

    assert hasattr(OrbitalPropagator, "DEFAULT_TLE")
    if not SGP4_AVAILABLE:
        return
    prop = OrbitalPropagator()
    state = prop.propagate(datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert "latitude" in state
    assert "longitude" in state
    assert "altitude" in state

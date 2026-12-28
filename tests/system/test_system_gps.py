"""System scenarios: orbital state publishing and GPS fallback semantics."""

import pytest

pytestmark = pytest.mark.system

FALLBACK_TIMESTAMP_MS = 990001
FIXED_GPS_TIMESTAMP_MS = 990002


def _is_orbital_state(message: dict) -> bool:
    data = message.get("data")
    return isinstance(data, dict) and all(
        key in data for key in ("latitude", "longitude", "altitude")
    )


def _wait_orbital_samples(stack, samples: int = 2) -> list[dict]:
    client = stack.broker_client()
    client.subscribe("orbital_propagator")
    collected = []
    for _ in range(samples):
        message = client.wait_for(
            "orbital_propagator",
            _is_orbital_state,
            description="orbital propagator state",
        )
        collected.append(message["data"])
    return collected


def _latest_for(stack, timestamp_ms: int) -> dict:
    def check():
        payload = stack.get_json("/api/latest")
        if isinstance(payload, dict) and payload.get("timestamp") == timestamp_ms:
            return payload
        return None

    return stack.wait_for(f"/api/latest record timestamp={timestamp_ms}", check)


def test_orbital_simulator_publishes_updating_state(control_stack):
    samples = _wait_orbital_samples(control_stack, samples=2)
    for sample in samples:
        assert isinstance(sample["latitude"], (int, float))
        assert isinstance(sample["longitude"], (int, float))
        assert isinstance(sample["altitude"], (int, float))
        assert -90.0 <= sample["latitude"] <= 90.0
        assert -180.0 <= sample["longitude"] <= 180.0
        assert sample["altitude"] > 0.0

    changed = any(samples[0][key] != samples[1][key] for key in ("latitude", "longitude"))
    assert changed, "orbital state did not change between consecutive publishes"


def test_missing_gps_fix_uses_propagator_fallback(control_stack):
    samples = _wait_orbital_samples(control_stack, samples=2)
    observed_lat = samples[-1]["latitude"]

    client = control_stack.broker_client()
    client.publish(
        "telemetry",
        {
            "timestamp_ms": FALLBACK_TIMESTAMP_MS,
            "mode": "NOMINAL",
            "gps_valid": False,
            "gps_lat": 0.0,
            "gps_lon": 0.0,
            "gps_alt": 0.0,
            "temperature": 21.5,
        },
    )

    latest = _latest_for(control_stack, FALLBACK_TIMESTAMP_MS)
    assert latest["gps_source"] == "propagator"
    assert latest["gps_valid"] == 0
    assert latest["gps_propagator_lat"] == pytest.approx(observed_lat, abs=2.0)
    assert isinstance(latest["gps_propagator_lon"], (int, float))
    assert isinstance(latest["gps_propagator_alt"], (int, float))


def test_valid_obc_gps_is_not_overwritten_by_propagator(control_stack):
    _wait_orbital_samples(control_stack, samples=2)

    client = control_stack.broker_client()
    client.publish(
        "telemetry",
        {
            "timestamp_ms": FIXED_GPS_TIMESTAMP_MS,
            "mode": "NOMINAL",
            "gps_valid": True,
            "gps_lat": 12.34,
            "gps_lon": 56.78,
            "gps_alt": 400000.0,
            "temperature": 21.5,
        },
    )

    latest = _latest_for(control_stack, FIXED_GPS_TIMESTAMP_MS)
    assert latest["gps_source"] == "obc"
    assert latest["gps_lat"] == pytest.approx(12.34)
    assert latest["gps_lon"] == pytest.approx(56.78)
    assert "gps_propagator_lat" not in latest

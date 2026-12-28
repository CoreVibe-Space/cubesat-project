"""System scenarios: boot, telemetry producers and bridge-to-dashboard flow."""

import pytest

pytestmark = pytest.mark.system

REQUIRED_LATEST_KEYS = (
    "timestamp",
    "mission_phase",
    "temperature",
    "gps_lat",
    "gps_lon",
    "voltage",
)


def _is_obc_telemetry(message: dict) -> bool:
    data = message.get("data")
    return isinstance(data, dict) and "obc_state" in data and "sensors" in data


def _is_hil_telemetry(message: dict) -> bool:
    data = message.get("data")
    return isinstance(data, dict) and isinstance(data.get("real"), dict)


def test_all_services_stay_running(main_stack):
    main_stack.assert_running()


def test_broker_carries_obc_simulator_flat_telemetry(main_stack):
    client = main_stack.broker_client()
    client.subscribe("telemetry")
    message = client.wait_for(
        "telemetry",
        _is_obc_telemetry,
        description="OBC simulator telemetry on broker",
    )
    data = message["data"]
    assert data["obc_state"] in {"boot", "safe", "detumble", "nominal", "critical", "off"}
    assert isinstance(data["sensors"]["temperature"], (int, float))
    assert "packet_id" in data


def test_broker_carries_realtime_hil_nested_telemetry(main_stack):
    client = main_stack.broker_client()
    client.subscribe("telemetry")
    message = client.wait_for(
        "telemetry",
        _is_hil_telemetry,
        description="realtime HIL telemetry on broker",
    )
    data = message["data"]
    real = data["real"]
    assert data["obc_state"] == "NOMINAL"
    assert real["mode"] == 3
    assert real["gps_valid"] is True
    assert len(real["attitude_rad"]) == 3
    assert isinstance(real["temp"], (int, float))


def test_bridge_forwards_telemetry_to_dashboard_latest(main_stack):
    def latest_telemetry():
        payload = main_stack.get_json("/api/latest")
        if isinstance(payload, dict) and "error" not in payload:
            return payload
        return None

    latest = main_stack.wait_for("/api/latest telemetry", latest_telemetry)
    missing = [key for key in REQUIRED_LATEST_KEYS if key not in latest]
    assert not missing, f"/api/latest missing keys: {missing}"
    assert isinstance(latest["temperature"], (int, float))
    assert isinstance(latest["gps_lat"], (int, float))

    metrics = main_stack.get_json("/api/metrics")
    assert metrics["packets_stored"] >= 1
    assert metrics["parser_crc_errors"] == 0

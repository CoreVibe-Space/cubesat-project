"""System scenarios: dashboard HTTP contract consumed by the UI."""

import pytest

pytestmark = pytest.mark.system


def _latest_record(stack) -> dict:
    def check():
        payload = stack.get_json("/api/latest")
        if isinstance(payload, dict) and "error" not in payload:
            return payload
        return None

    return stack.wait_for("/api/latest telemetry", check)


def test_health_endpoint_reports_healthy(main_stack):
    assert main_stack.get_json("/api/health") == {"status": "healthy"}


def test_latest_exposes_dashboard_fields(main_stack):
    latest = _latest_record(main_stack)
    for key in (
        "timestamp",
        "mission_phase",
        "attitude_roll",
        "attitude_pitch",
        "attitude_yaw",
        "temperature",
        "gps_lat",
        "gps_lon",
        "voltage",
        "battery_soc",
    ):
        assert key in latest, f"/api/latest missing dashboard field: {key}"
    assert isinstance(latest["mission_phase"], int)


def test_telemetry_list_and_metrics(main_stack):
    def stored_records():
        records = main_stack.get_json("/api/telemetry")
        if isinstance(records, list) and records:
            return records
        return None

    records = main_stack.wait_for("/api/telemetry stored records", stored_records)
    assert isinstance(records[0], dict)
    assert "timestamp" in records[0]

    def bridge_forwarded():
        metrics = main_stack.get_json("/api/metrics")
        if metrics.get("parser_total", 0) >= 1:
            return metrics
        return None

    metrics = main_stack.wait_for("/api/metrics bridge-forwarded packets", bridge_forwarded)
    assert metrics["packets_stored"] >= 1
    assert metrics["parser_crc_errors"] == 0


def test_responses_endpoint_returns_list(main_stack):
    responses = main_stack.get_json("/api/responses")
    assert isinstance(responses, list)

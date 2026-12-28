"""System scenarios: command round-trips across the broker."""

import pytest

pytestmark = pytest.mark.system


def _wait_for_hil_subscription(stack) -> None:
    """Wait until realtime_hil is connected and subscribed to the broker."""
    client = stack.broker_client()
    client.subscribe("telemetry")
    client.wait_for(
        "telemetry",
        lambda m: isinstance(m.get("data"), dict) and isinstance(m["data"].get("real"), dict),
        description="realtime HIL telemetry (proves broker subscription is active)",
    )


def _is_obc_telemetry(message: dict) -> bool:
    data = message.get("data")
    return isinstance(data, dict) and "obc_state" in data and "sensors" in data


def _wait_for_obc_subscription(client) -> None:
    """Wait until obc_sim is connected and subscribed to the broker."""
    client.subscribe("telemetry")
    client.wait_for(
        "telemetry",
        _is_obc_telemetry,
        description="OBC simulator telemetry (proves broker subscription is active)",
    )


def test_dashboard_command_roundtrip_through_mock_hil(main_stack):
    main_stack.assert_running()
    _wait_for_hil_subscription(main_stack)
    response = main_stack.post_json("/api/command", {"command": "PING"})
    assert response.status_code == 200
    assert response.json()["status"] == "success"

    def has_echo():
        responses = main_stack.get_json("/api/responses")
        return any("MOCK ECHO: PING" in str(entry) for entry in responses)

    main_stack.wait_for("/api/responses mock echo", has_echo)


def test_obc_simulator_handles_set_state_command(main_stack):
    client = main_stack.broker_client()
    _wait_for_obc_subscription(client)
    client.publish("commands", {"command": "set_state", "params": {"state": "nominal"}})

    def is_response(message: dict) -> bool:
        data = message.get("data")
        if not isinstance(data, dict):
            return False
        response = data.get("response")
        return isinstance(response, dict) and response.get("command") == "set_state"

    response_message = client.wait_for(
        "telemetry",
        is_response,
        description="OBC simulator set_state response",
    )
    payload = response_message["data"]["response"]
    assert payload["status"] == "success"
    assert payload["data"]["new_state"] == "nominal"

    def is_nominal(message: dict) -> bool:
        data = message.get("data")
        return isinstance(data, dict) and "sensors" in data and data.get("obc_state") == "nominal"

    telemetry = client.wait_for(
        "telemetry",
        is_nominal,
        description="OBC simulator telemetry after set_state",
    )
    assert telemetry["data"]["obc_state"] == "nominal"

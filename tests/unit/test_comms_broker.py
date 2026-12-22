"""Unit tests for CommsBroker message handlers (no network I/O)."""

import importlib
import json
import os
import sys
from datetime import datetime
from unittest.mock import MagicMock

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


@pytest.fixture(scope="module")
def broker_module():
    return importlib.import_module("ground-station.microservices.comms_broker")


@pytest.fixture
def broker(broker_module, monkeypatch):
    monkeypatch.setattr("signal.signal", lambda *_args, **_kwargs: None)
    transport = broker_module.CommsBroker()
    socket_mock = MagicMock()
    client = broker_module.ClientInfo(
        client_id="client_1",
        socket=socket_mock,
        address=("127.0.0.1", 12345),
        subscribed_topics={"telemetry"},
        registered_at=datetime.now(),
        last_heartbeat=datetime.now(),
    )
    transport._clients["client_1"] = client
    transport._topics["telemetry"].add("client_1")
    return transport, socket_mock


def _last_message(socket_mock):
    raw = socket_mock.sendall.call_args[0][0]
    return json.loads(raw.decode("utf-8"))


def test_unsubscribe_unknown_topic_does_not_raise(broker):
    transport, socket_mock = broker

    transport._handle_unsubscribe("client_1", "not-a-topic")

    msg = _last_message(socket_mock)
    assert msg["type"] == "NACK"
    assert "Unknown topic" in msg["error"]
    assert "client_1" in transport._topics["telemetry"]


def test_unsubscribe_known_topic_removes_subscription(broker):
    transport, socket_mock = broker

    transport._handle_unsubscribe("client_1", "telemetry")

    assert "client_1" not in transport._topics["telemetry"]
    assert "telemetry" not in transport._clients["client_1"].subscribed_topics
    assert _last_message(socket_mock)["type"] == "ACK"


def test_unsubscribe_unknown_client_is_noop(broker):
    transport, socket_mock = broker

    transport._handle_unsubscribe("ghost", "telemetry")

    socket_mock.sendall.assert_not_called()
    assert "client_1" in transport._topics["telemetry"]


def test_publish_to_unknown_topic_is_ignored(broker):
    transport, socket_mock = broker

    transport._handle_publish("client_1", "not-a-topic", {"type": "PUBLISH", "data": {}})

    socket_mock.sendall.assert_not_called()

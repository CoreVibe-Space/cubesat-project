"""System scenario: realtime_hil serial link stale timeout and recovery.

Feeds [TLM] frames into a pseudo-terminal used as the realtime_hil --gs serial
port, verifies telemetry reaches the broker, then verifies publishing stops
after the 5 s stale timeout and resumes when frames return.
"""

import os
import pty
import threading
import time

import pytest

from tests.system.harness import REALTIME_HIL, wait_until

pytestmark = pytest.mark.system

STALE_TIMEOUT_S = 5.0
FEED_INTERVAL_S = 0.25
FRAME_TEMPLATE = (
    "[TLM] m=3 a=0.0,0.0,0.0 t=25.0 h=45.0 l=100.0 r={rtc} "
    "f=0x03 g=-34.6,-58.4,400000.0 v=1 s=8 p=3300,500,1650 b=4100 "
    "sp=5200,150,780 sx=0.5 sy=0.5 c=FA\n"
)


def _is_hil_telemetry(message: dict) -> bool:
    data = message.get("data")
    return isinstance(data, dict) and isinstance(data.get("real"), dict)


class FrameFeeder:
    """Writes telemetry frames to the pty master while enabled."""

    def __init__(self, master_fd: int):
        self._master_fd = master_fd
        self._enabled = threading.Event()
        self._stop = threading.Event()
        self._rtc = 1000
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def enable(self) -> None:
        self._enabled.set()

    def disable(self) -> None:
        self._enabled.clear()

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self._enabled.is_set():
                self._rtc += 1
                frame = FRAME_TEMPLATE.format(rtc=self._rtc).encode("ascii")
                try:
                    os.write(self._master_fd, frame)
                except OSError:
                    return
            self._stop.wait(FEED_INTERVAL_S)

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)


def test_serial_link_stops_publishing_when_stale_and_resumes(broker_only_stack):
    stack = broker_only_stack
    master_fd, slave_fd = pty.openpty()
    feeder = FrameFeeder(master_fd)
    client = stack.broker_client()
    client.subscribe("telemetry")
    try:
        # A boot banner lets GroundStationLink.start() drain immediately.
        os.write(master_fd, b"GS ready\r\n")
        feeder.start()
        feeder.enable()
        stack.start_script(
            "hil_serial",
            REALTIME_HIL,
            [
                "--gs",
                "--port",
                os.ttyname(slave_fd),
                "--publish",
                "--broker-host",
                stack.broker_host,
                "--broker-port",
                str(stack.broker_port),
                "--no-log",
                "--startup-wait",
                "0",
            ],
        )

        first = client.wait_for(
            "telemetry",
            _is_hil_telemetry,
            timeout=20.0,
            description="serial telemetry published to broker",
        )
        assert first["data"]["real"]["mode"] == 3
        first_timestamp = first["data"]["real"]["timestamp_ms"]
        second = client.wait_for(
            "telemetry",
            lambda m: _is_hil_telemetry(m)
            and m["data"]["real"]["timestamp_ms"] != first_timestamp,
            timeout=5.0,
            description="fresh serial telemetry sample",
        )
        assert second["data"]["real"]["timestamp_ms"] != first_timestamp

        # Stop feeding: publishing must cease after the 5 s stale timeout.
        feeder.disable()
        last_feed = time.monotonic()
        wait_until(
            lambda: time.monotonic() - last_feed > STALE_TIMEOUT_S + 1.5,
            timeout=STALE_TIMEOUT_S + 5.0,
            description="stale timeout window after last serial frame",
        )
        client.clear()
        quiet_start = time.monotonic()
        wait_until(
            lambda: time.monotonic() - quiet_start > 1.0,
            timeout=3.0,
            description="one-second quiet observation window",
        )
        assert client.messages("telemetry") == [], "telemetry kept publishing while link was stale"
        stack.assert_running()

        # Resume feeding: publishing must resume.
        feeder.enable()
        resumed = client.wait_for(
            "telemetry",
            _is_hil_telemetry,
            timeout=5.0,
            description="telemetry after serial frames resume",
        )
        assert isinstance(resumed["data"]["real"], dict)
    finally:
        feeder.stop()
        try:
            os.close(master_fd)
        except OSError:
            pass
        try:
            os.close(slave_fd)
        except OSError:
            pass

"""Fixtures for the simulated system testbench.

Each stack starts the real services as subprocesses on ephemeral ports and
stops them after its module finishes, so scenarios are isolated from each other.
"""

import pytest

from tests.system.harness import SystemStack


@pytest.fixture(scope="module")
def main_stack(tmp_path_factory):
    """Full simulated stack: broker, OBC/orbital/GS sims, bridge, server, HIL."""
    log_dir = tmp_path_factory.mktemp("system_stack_main")
    stack = SystemStack(log_dir).start()
    try:
        yield stack
    finally:
        stack.stop()


@pytest.fixture(scope="module")
def control_stack(tmp_path_factory):
    """Broker + orbital sim + bridge + server only; tests own all telemetry."""
    log_dir = tmp_path_factory.mktemp("system_stack_control")
    stack = SystemStack(
        log_dir,
        with_obc=False,
        with_orbital=True,
        with_gs=False,
        with_bridge=True,
        with_server=True,
        with_hil=False,
    ).start()
    try:
        yield stack
    finally:
        stack.stop()


@pytest.fixture(scope="module")
def broker_only_stack(tmp_path_factory):
    """Broker only, for scenarios that start their own producer."""
    log_dir = tmp_path_factory.mktemp("system_stack_broker_only")
    stack = SystemStack(
        log_dir,
        with_obc=False,
        with_orbital=False,
        with_gs=False,
        with_bridge=False,
        with_server=False,
        with_hil=False,
    ).start()
    try:
        yield stack
    finally:
        stack.stop()

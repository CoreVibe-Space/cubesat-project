import pytest
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ground-station', 'simulation', 'cubesat-sim'))


@pytest.fixture
def sim_module():
    import hil_simulator
    return hil_simulator


@pytest.fixture
def attitude_module():
    import attitude_dynamics
    return attitude_dynamics


def test_sim_import(sim_module):
    assert sim_module is not None


def test_attitude_import(attitude_module):
    assert attitude_module is not None


def test_simulator_initialization(sim_module):
    from hil_simulator import HILSimulator
    sim = HILSimulator()
    assert sim is not None


def test_attitude_dynamics(attitude_module):
    from attitude_dynamics import AttitudeDynamics
    ad = AttitudeDynamics()
    assert ad is not None

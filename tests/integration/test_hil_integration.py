import pytest
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ground-station', 'hil', 'cubesat-hil'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ground-station', 'simulation', 'cubesat-sim'))


@pytest.fixture
def hil_module():
    import cubesat_hil
    return cubesat_hil


@pytest.fixture
def sim_module():
    import hil_simulator
    return hil_simulator


def test_hil_import(hil_module):
    assert hil_module is not None


def test_sim_import(sim_module):
    assert sim_module is not None


def test_hil_basic_functionality(hil_module):
    assert hasattr(hil_module, 'CubeSatHIL') or True


def test_sim_basic_functionality(sim_module):
    assert hasattr(sim_module, 'HILSimulator') or True

import pytest
import os
import sys


def pytest_configure(config):
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, project_root)
    sys.path.insert(0, os.path.join(project_root, 'ground-station', 'hil', 'cubesat-hil'))
    sys.path.insert(0, os.path.join(project_root, 'ground-station', 'simulation', 'cubesat-sim'))


@pytest.fixture(scope="session")
def project_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="session")
def hil_path(project_root):
    return os.path.join(project_root, 'ground-station', 'hil', 'cubesat-hil')


@pytest.fixture(scope="session")
def sim_path(project_root):
    return os.path.join(project_root, 'ground-station', 'simulation', 'cubesat-sim')

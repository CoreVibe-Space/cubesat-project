"""Unit tests for the microservices launcher CLI and service registration."""

import importlib
import os
import sys

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


@pytest.fixture(scope="module")
def launcher():
    return importlib.import_module("ground-station.microservices.launcher")


def test_import_services_returns_real_classes_only(launcher):
    services = launcher.import_services()

    assert set(services) == {"broker", "obc", "orbital", "gs"}
    for name, (component_class, config_class) in services.items():
        assert component_class is not None, f"{name} has no component class"
        assert isinstance(component_class, type), f"{name} component is not a class"
        assert isinstance(config_class, type), f"{name} config is not a class"


def test_select_services_all(launcher):
    args = launcher.build_parser().parse_args(["--all"])

    assert launcher.select_services(args) == ["broker", "orbital", "obc", "gs"]


def test_select_services_all_prefers_viewer3d(launcher):
    parser = launcher.build_parser()

    args_3d = parser.parse_args(["--all", "--viewer", "--viewer3d"])
    assert launcher.select_services(args_3d) == [
        "broker",
        "orbital",
        "obc",
        "gs",
        "viewer3d",
    ]

    args_2d = parser.parse_args(["--all", "--viewer"])
    assert launcher.select_services(args_2d) == ["broker", "orbital", "obc", "gs", "viewer"]


def test_select_services_individual_flags(launcher):
    parser = launcher.build_parser()

    assert launcher.select_services(parser.parse_args(["--viewer3d"])) == ["viewer3d"]
    assert launcher.select_services(parser.parse_args(["--viewer"])) == ["viewer"]
    assert launcher.select_services(parser.parse_args(["--broker", "--gs"])) == ["broker", "gs"]

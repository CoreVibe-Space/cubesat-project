"""Tests for 1S LiPo voltage-to-SoC estimation."""

import os
import sys

import pytest

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)


@pytest.mark.parametrize(
    "mv,expected",
    [
        (4200, 100.0),
        (4100, 90.0),
        (4000, 80.0),
        (3900, 70.0),
        (3800, 60.0),
        (3700, 50.0),
        (3600, 35.0),
        (3500, 25.0),
        (3400, 15.0),
        (3300, 8.0),
        (3200, 3.0),
        (3000, 0.0),
    ],
)
def test_lipo_1s_curve_points(mv, expected):
    from protocol_hc12 import lipo_1s_soc_percent

    assert lipo_1s_soc_percent(mv) == pytest.approx(expected)


def test_lipo_1s_interpolates_between_points():
    from protocol_hc12 import lipo_1s_soc_percent

    # Between 3900 mV (70%) and 3800 mV (60%)
    assert lipo_1s_soc_percent(3850) == pytest.approx(65.0)


@pytest.mark.parametrize("mv", [4892, 2499, 0, -1, 5000])
def test_lipo_1s_rejects_out_of_range(mv):
    from protocol_hc12 import lipo_1s_soc_percent

    assert lipo_1s_soc_percent(mv) is None


def test_lipo_1s_clamps_above_full():
    from protocol_hc12 import lipo_1s_soc_percent

    assert lipo_1s_soc_percent(4300) == pytest.approx(100.0)

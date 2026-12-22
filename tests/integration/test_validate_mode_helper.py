"""Tests for validation helper functions."""

import warnings
import sys
import os

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)

import protocol as p


class TestValidateModeHelper:
    """Tests for _validate_mode helper."""

    def test_validate_mode_helper_exists(self):
        """Test _validate_mode helper exists."""
        assert hasattr(p, "_validate_mode")
        assert callable(p._validate_mode)

    def test_validate_mode_valid_mode_0(self):
        """Test valid mode=0 returns 0, no warning."""
        result = p._validate_mode(0)
        assert result == (0, False)

    def test_validate_mode_valid_mode_3(self):
        """Test valid mode=3 returns 3, no warning."""
        result = p._validate_mode(3)
        assert result == (3, False)

    def test_validate_mode_valid_mode_5(self):
        """Test valid mode=5 returns 5, no warning."""
        result = p._validate_mode(5)
        assert result == (5, False)

    def test_validate_mode_out_of_range_99(self):
        """Test out-of-range mode=99 returns 0, warning."""
        result = p._validate_mode(99)
        assert result == (0, True)

    def test_validate_mode_negative(self):
        """Test negative mode=-1 returns 0, warning."""
        result = p._validate_mode(-1)
        assert result == (0, True)

    def test_validate_mode_invalid_upper(self):
        """Test invalid mode=6 returns 0, warning."""
        result = p._validate_mode(6)
        assert result == (0, True)

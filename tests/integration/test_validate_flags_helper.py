"""Tests for flags validation helper."""

import sys
import os

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)

import protocol as p


class TestValidateFlagsHelper:
    """Tests for _validate_flags helper."""

    def test_validate_flags_helper_exists(self):
        """Test _validate_flags helper exists."""
        assert hasattr(p, "_validate_flags")
        assert callable(p._validate_flags)

    def test_validate_flags_valid_0(self):
        """Test valid flags=0 returns 0, no warning."""
        result = p._validate_flags(0)
        assert result == (0, False)

    def test_validate_flags_valid_255(self):
        """Test valid flags=255 returns 255, no warning."""
        result = p._validate_flags(255)
        assert result == (255, False)

    def test_validate_flags_valid_mid(self):
        """Test valid mid-range flags returns same."""
        result = p._validate_flags(0x03)
        assert result == (0x03, False)

    def test_validate_flags_exceeds_max(self):
        """Test flags > 255 returns 0, True."""
        result = p._validate_flags(0xFF01)
        assert result == (0, True)

    def test_validate_flags_negative(self):
        """Test negative flags returns 0, True."""
        result = p._validate_flags(-1)
        assert result == (0, True)

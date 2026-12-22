"""Tests for attitude validation helper."""

import sys
import os
import math

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)

import protocol as p


class TestValidateAttitudeHelper:
    """Tests for _validate_attitude helper."""

    def test_validate_attitude_helper_exists(self):
        """Test _validate_attitude helper exists."""
        assert hasattr(p, "_validate_attitude")
        assert callable(p._validate_attitude)

    def test_validate_attitude_valid_values(self):
        """Test valid attitude returns same values, no warnings."""
        att = [45.0, -30.0, 90.0]
        result, warnings = p._validate_attitude(att)

        # Check values in radians
        expected = (math.radians(45.0), math.radians(-30.0), math.radians(90.0))
        assert result == expected
        assert warnings == []

    def test_validate_attitude_roll_exceeds_positive(self):
        """Test roll > +180 clamped with warning."""
        att = [200.0, 0.0, 0.0]
        result, warnings = p._validate_attitude(att)

        assert result[0] == math.radians(180.0)
        assert len(warnings) == 1
        assert "Roll" in warnings[0]

    def test_validate_attitude_pitch_exceeds_negative(self):
        """Test pitch < -90 clamped with warning."""
        att = [0.0, -120.0, 0.0]
        result, warnings = p._validate_attitude(att)

        assert result[1] == math.radians(-90.0)
        assert len(warnings) == 1
        assert "Pitch" in warnings[0]

    def test_validate_attitude_all_exceeded(self):
        """Test all three values exceed bounds - single warning."""
        att = [200.0, -120.0, 300.0]
        result, warnings = p._validate_attitude(att)

        assert result[0] == math.radians(180.0)
        assert result[1] == math.radians(-90.0)
        assert result[2] == math.radians(180.0)
        # Should produce a single warning listing all
        assert len(warnings) == 1

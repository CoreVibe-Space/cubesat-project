"""Tests for ValidationWarning class."""

import warnings
import sys
import os
from builtins import UserWarning  # type: ignore

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)

import protocol as p


class TestValidationWarning:
    """Tests for ValidationWarning warning class."""

    def test_validation_warning_exists(self):
        """Test ValidationWarning class exists."""
        assert hasattr(p, "ValidationWarning")

    def test_validation_warning_inherits_from_user_warning(self):
        """Test ValidationWarning inherits from UserWarning."""
        assert issubclass(p.ValidationWarning, UserWarning)

    def test_validation_warning_can_be_raised(self):
        """Test ValidationWarning can be raised and caught."""
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            warnings.warn("Test message", p.ValidationWarning)
            assert len(w) == 1
            assert issubclass(w[0].category, p.ValidationWarning)
            assert str(w[0].message) == "Test message"

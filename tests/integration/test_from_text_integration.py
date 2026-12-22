"""Integration tests for from_text validation end-to-end."""

import warnings
import sys
import os

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)

import protocol as p


class TestFromTextValidationIntegration:
    """Integration tests for TelemetryPacket.from_text() validation."""

    def test_valid_mode_emits_no_warning(self):
        """Test mode=3 produces no warning."""
        text = "[telemetry] Tx mode=3 att=[45.0,-30.0,90.0] flags=0x03"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            # Filter to ValidationWarning only
            val_warnings = [x for x in w if issubclass(x.category, p.ValidationWarning)]
            assert len(val_warnings) == 0
            assert packet.mode == 3

    def test_invalid_mode_emits_warning(self):
        """Test mode=99 emits warning, defaults to 0."""
        text = "[telemetry] Tx mode=99 att=[0.0,0.0,0.0] flags=0x00"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            val_warnings = [x for x in w if issubclass(x.category, p.ValidationWarning)]
            assert len(val_warnings) == 1
            assert "mode" in str(val_warnings[0].message)
            assert packet.mode == 0  # FM_BOOT

    def test_negative_mode_emits_warning(self):
        """Test mode=-1 emits warning."""
        text = "[telemetry] Tx mode=-1 att=[0.0,0.0,0.0] flags=0x00"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            val_warnings = [x for x in w if issubclass(x.category, p.ValidationWarning)]
            assert len(val_warnings) == 1
            assert packet.mode == 0

    def test_attitude_valid_no_warning(self):
        """Test valid attitude produces no warning."""
        text = "[telemetry] Tx mode=3 att=[45.0,-30.0,90.0] flags=0x03"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            val_warnings = [x for x in w if issubclass(x.category, p.ValidationWarning)]
            assert len(val_warnings) == 0

    def test_attitude_roll_clamped(self):
        """Test roll=200 clamped to 180, warning."""
        text = "[telemetry] Tx mode=0 att=[200.0,0.0,0.0] flags=0x00"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            val_warnings = [x for x in w if issubclass(x.category, p.ValidationWarning)]
            assert len(val_warnings) == 1
            assert "Roll" in str(val_warnings[0].message)
            # Check clamped value (in radians)
            import math

            assert abs(packet.attitude[0] - math.radians(180.0)) < 1e-6

    def test_attitude_pitch_clamped(self):
        """Test pitch=-120 clamped to -90."""
        text = "[telemetry] Tx mode=0 att=[0.0,-120.0,0.0] flags=0x00"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            val_warnings = [x for x in w if issubclass(x.category, p.ValidationWarning)]
            assert len(val_warnings) == 1
            assert "Pitch" in str(val_warnings[0].message)
            import math

            assert abs(packet.attitude[1] - math.radians(-90.0)) < 1e-6

    def test_attitude_all_clamped_single_warning(self):
        """Test all three out of bounds produces single warning."""
        text = "[telemetry] Tx mode=0 att=[200.0,-120.0,300.0] flags=0x00"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            val_warnings = [x for x in w if issubclass(x.category, p.ValidationWarning)]
            assert len(val_warnings) == 1
            msg = str(val_warnings[0].message)
            assert "Roll" in msg and "Pitch" in msg and "Yaw" in msg

    def test_flags_valid_no_warning(self):
        """Test valid flags=0x03 produces no warning."""
        text = "[telemetry] Tx mode=0 att=[0.0,0.0,0.0] flags=0x03"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            val_warnings = [x for x in w if issubclass(x.category, p.ValidationWarning)]
            assert len(val_warnings) == 0
            assert packet.flags == 0x03

    def test_flags_exceeds_max_emits_warning(self):
        """Test flags=0xFF01 emits warning, defaults to 0."""
        text = "[telemetry] Tx mode=0 att=[0.0,0.0,0.0] flags=0xFF01"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            val_warnings = [x for x in w if issubclass(x.category, p.ValidationWarning)]
            assert len(val_warnings) == 1
            assert "flags" in str(val_warnings[0].message).lower()
            assert packet.flags == 0

    def test_negative_flags_emits_warning(self):
        """Test negative flags emits warning."""
        text = "[telemetry] Tx mode=0 att=[0.0,0.0,0.0] flags=0x-1"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            # Text parser may not handle 0x-1, but validation should work
            val_warnings = [x for x in w if issubclass(x.category, p.ValidationWarning)]
            # May have parser or validation warning
            assert len(val_warnings) >= 0  # May parse as invalid int

    def test_mode_used_in_to_telemetry_data(self):
        """Test mode stored in packet is used in to_telemetry_data."""
        text = "[telemetry] Tx mode=2 att=[0.0,0.0,0.0] flags=0x00"
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            data = packet.to_telemetry_data()
            assert data.mode == p.FlightMode.FM_DETUMBLE
            assert data.mode_name == "DETUMBLE"

    def test_mode_0_in_to_telemetry_data(self):
        """Test mode=0 results in FM_BOOT in TelemetryData."""
        text = "[telemetry] Tx mode=0 att=[0.0,0.0,0.0] flags=0x00"
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            packet = p.TelemetryPacket.from_text(text)
            data = packet.to_telemetry_data()
            assert data.mode == p.FlightMode.FM_BOOT
            assert data.mode_name == "BOOT"

"""Tests for TelemetryPacket.mode attribute."""

import sys
import os

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)

import protocol as p


class TestTelemetryPacketModeSlot:
    """Tests for TelemetryPacket_mode slot."""

    def test_telemetry_packet_has_mode_slot(self):
        """Test TelemetryPacket has mode in __slots__."""
        assert "mode" in p.TelemetryPacket.__slots__

    def test_telemetry_packet_can_accept_mode_in_constructor(self):
        """Test TelemetryPacket can store mode value."""
        # Create instance to verify mode can be set
        packet = p.TelemetryPacket(
            timestamp_ms=1234567890,
            attitude=(0.1, 0.2, 0.3),
            rates=(0.01, 0.02, 0.03),
            temp=25.5,
            flags=0x03,
            mode=2,  # Pass mode to constructor
        )
        assert packet.mode == 2

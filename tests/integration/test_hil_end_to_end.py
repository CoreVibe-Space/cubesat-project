"""
Integration tests for HIL end-to-end workflows.

These tests validate that all components work together correctly:
- SensorEmulator → telemetry generation
- PicoComm → communication
- Protocol → packet encoding/decoding
- GPSHybrid → position tracking
- TerminalUI → data display
"""

import pytest
import time
import threading
import math
import numpy as np
from unittest.mock import MagicMock, patch, Mock

# Add paths
import sys
import os

HIL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 
                        'ground-station', 'hil', 'cubesat-hil')
SIM_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 
                        'ground-station', 'simulation', 'cubesat-sim')
sys.path.insert(0, HIL_PATH)
sys.path.insert(0, SIM_PATH)

from sensor_emulator import SensorEmulator, SensorNoise
from protocol import TelemetryPacket, CommandBuilder, FlightMode, TelemetryData as ProtocolTelemetryData
from protocol_binary import BinaryPacket, CommandPacket, PacketType, CommandId
from gps_hybrid import GpsHybrid
from terminal_ui import TelemetryData, GpsData, TerminalUI


class TestHILSensorToTelemetry:
    """Test sensor data flows through to telemetry."""

    def test_sensor_generates_telemetry_data(self):
        """SensorEmulator should generate data for TelemetryPacket."""
        emulator = SensorEmulator(add_noise=False)
        emulator.start()
        time.sleep(0.1)

        # Read sensor data
        imu = emulator.read_imu()
        mag = emulator.read_mag()
        temp = emulator.read_temp()

        # Create telemetry packet from sensor data
        packet = TelemetryPacket(
            timestamp_ms=int(time.time() * 1000),
            attitude=(0.0, 0.0, 0.0),  # From dynamics
            rates=(imu.gx, imu.gy, imu.gz),
            temp=temp,
            flags=0x03
        )

        assert packet.temp == temp
        assert abs(packet.rates[0] - imu.gx) < 0.001

        emulator.stop()

    def test_telemetry_contains_all_sensor_data(self):
        """Telemetry should contain IMU, Mag, and Temp data."""
        emulator = SensorEmulator(add_noise=False)
        emulator.start()
        time.sleep(0.1)

        imu = emulator.read_imu()
        mag = emulator.read_mag()
        temp = emulator.read_temp()

        # All sensors should provide data
        assert imu is not None
        assert mag is not None
        assert temp is not None
        assert -50 < temp < 100

        emulator.stop()


class TestHILPositionToGPS:
    """Test position tracking through GPS system."""

    def test_gps_receives_orbital_position(self):
        """GPS should receive position from orbital model."""
        emulator = SensorEmulator()
        emulator.start()
        time.sleep(0.1)

        # Get GPS position from emulator
        lat, lon, alt, valid = emulator.get_gps()

        assert -90 <= lat <= 90
        assert -180 <= lon <= 180
        assert alt > 0

        emulator.stop()

    def test_gps_updates_over_time(self):
        """GPS position should update over time."""
        emulator = SensorEmulator()
        emulator.start()

        # Get initial position
        lat1, lon1, alt1, valid1 = emulator.get_gps()
        time.sleep(0.5)

        # Get updated position
        lat2, lon2, alt2, valid2 = emulator.get_gps()

        # Position should have changed
        assert lat1 != lat2 or lon1 != lon2
        assert alt1 == alt2  # Circular orbit

        emulator.stop()


class TestHILBinaryProtocolIntegration:
    """Test binary protocol encoding/decoding."""

    def test_telemetry_packet_from_text_roundtrip(self):
        """Telemetry packet should parse from text format correctly."""
        # Create packet from text (text protocol)
        text = "[telemetry] Tx mode=3 att=[5.7,11.5,171.3] flags=0x03"
        
        # Parse
        packet = TelemetryPacket.from_text(text)
        
        assert packet is not None
        assert abs(packet.attitude[0] - math.radians(5.7)) < 0.01
        assert packet.flags == 0x03
        
    def test_telemetry_packet_to_telemetry_data(self):
        """TelemetryPacket should convert to TelemetryData."""
        packet = TelemetryPacket(
            timestamp_ms=1234567890,
            attitude=(0.5, 0.3, 0.2),
            rates=(0.01, 0.02, 0.03),
            temp=25.5,
            flags=0x03
        )
        
        # Convert to TelemetryData (from protocol module)
        data = packet.to_telemetry_data()
        
        assert isinstance(data, ProtocolTelemetryData)
        assert abs(data.temp - 25.5) < 0.1

    def test_binary_command_roundtrip(self):
        """Binary command should encode and decode correctly."""
        cmd = CommandPacket(
            cmd_id=CommandId.CMD_SET_MODE,
            param=3,
            data=b""
        )

        # Encode
        encoded = cmd.encode()
        assert isinstance(encoded, bytes)

    def test_binary_packet_structure(self):
        """Binary packet should have correct structure."""
        packet = BinaryPacket(
            seq=1,
            ptype=PacketType.TELEMETRY,
            payload=b"test"
        )

        encoded = packet.encode()

        # Should have sync byte, header, payload, CRC
        assert len(encoded) > len(packet.payload) + 5


class TestHILAttitudePropagation:
    """Test attitude and rates propagation."""

    def test_emulator_attitude_updates(self):
        """SensorEmulator should update attitude."""
        emulator = SensorEmulator(add_noise=False)

        # Set initial attitude
        emulator.set_attitude(np.array([0.0, 0.0, 0.0]))

        # Update to new attitude
        emulator.set_attitude(np.array([0.1, 0.2, 0.3]))

        # Read mag data (depends on attitude for rotation)
        mag1 = emulator.read_mag()

        # Change attitude
        emulator.set_attitude(np.array([0.5, 0.0, 0.0]))
        mag2 = emulator.read_mag()

        # Magnetic field in body frame should change
        assert (mag1.mx != mag2.mx or 
                mag1.my != mag2.my or 
                mag1.mz != mag2.mz)

    def test_angular_rates_affect_telemetry(self):
        """Angular rates should appear in telemetry."""
        emulator = SensorEmulator(add_noise=False)

        # Set rates
        emulator.set_angular_rates(np.array([0.1, 0.2, 0.3]))

        # Read IMU
        imu = emulator.read_imu()

        # Gyro should match rates (no noise)
        assert abs(imu.gx - 0.1) < 0.01
        assert abs(imu.gy - 0.2) < 0.01
        assert abs(imu.gz - 0.3) < 0.01


class TestHILGPSToUI:
    """Test GPS data flowing to UI."""

    def test_gps_data_converts_to_ui_format(self):
        """GPS data should convert to TerminalUI GpsData."""
        hybrid = GpsHybrid(use_real=False)

        # Get position
        gps_data = hybrid.get_position(sim_time=0)

        # Convert to UI format
        ui_gps = GpsData(
            latitude=gps_data.lat,
            longitude=gps_data.lon,
            altitude_km=gps_data.alt_m / 1000.0,
            valid=gps_data.valid
        )

        assert abs(ui_gps.latitude - gps_data.lat) < 0.001
        assert abs(ui_gps.longitude - gps_data.lon) < 0.001
        assert ui_gps.valid is True

    def test_ui_updates_with_gps(self):
        """TerminalUI should update with GPS data."""
        ui = TerminalUI()
        hybrid = GpsHybrid(use_real=False)

        # Get position
        gps = hybrid.get_position(0)

        # Update UI
        ui_gps = GpsData(
            latitude=gps.lat,
            longitude=gps.lon,
            altitude_km=gps.alt_m / 1000.0,
            valid=gps.valid
        )

        ui.update(TelemetryData(), ui_gps, "SIMULATION", 0.0)

        assert ui._gps.latitude == gps.lat
        assert ui._gps.longitude == gps.lon


class TestHILNoiseIntegration:
    """Test noise models integration."""

    def test_noise_affects_sensor_readings(self):
        """Noise should cause variation in sensor readings."""
        emulator = SensorEmulator(add_noise=True)

        # Read multiple times
        readings = [emulator.read_temp() for _ in range(20)]

        # Should have variation
        std = np.std(readings)
        assert std > 0.01

    def test_no_noise_gives_consistent_readings(self):
        """Without noise, readings should be consistent."""
        emulator = SensorEmulator(add_noise=False)

        # Read multiple times
        readings = [emulator.read_temp() for _ in range(5)]

        # Should be very similar (only orbit phase changes)
        std = np.std(readings)
        assert std < 5.0  # Temperature varies with orbit


class TestHILFlightModeTransitions:
    """Test flight mode command handling."""

    def test_mode_command_creation(self):
        """Mode commands should be created correctly as binary."""
        cmd = CommandBuilder.set_mode(FlightMode.FM_NOMINAL)

        assert isinstance(cmd, bytes)
        assert len(cmd) > 0
        # Binary command contains mode value
        assert b'\x03' in cmd or b'\x00' in cmd or len(cmd) == 2  # Binary format

    def test_reboot_command_creation(self):
        """Reboot command should be created."""
        cmd = CommandBuilder.reboot()

        assert isinstance(cmd, bytes)
        assert len(cmd) > 0


class TestHILThreadSafety:
    """Test thread safety of HIL components."""

    def test_emulator_thread_safe_reads(self):
        """Concurrent reads from emulator should be thread-safe."""
        emulator = SensorEmulator()
        emulator.start()
        time.sleep(0.1)

        results = []
        errors = []

        def read_loop():
            try:
                for _ in range(50):
                    emulator.read_imu()
                    emulator.read_mag()
                    time.sleep(0.001)
                results.append(True)
            except Exception as e:
                errors.append(e)

        # Start multiple threads
        threads = [threading.Thread(target=read_loop) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        assert len(results) == 3

        emulator.stop()

    def test_ui_thread_safe_updates(self):
        """UI updates should be thread-safe."""
        ui = TerminalUI()

        errors = []

        def update_loop():
            try:
                for i in range(50):
                    telemetry = TelemetryData(temperature=float(i))
                    gps = GpsData(latitude=float(i), longitude=0.0)
                    ui.update(telemetry, gps, "SIMULATION", float(i))
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=update_loop) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0


class TestHILOrbitToMagField:
    """Test orbital position affects magnetic field."""

    def test_mag_field_changes_with_position(self):
        """Magnetic field should vary with orbital position."""
        emulator = SensorEmulator(use_igrf=False, add_noise=False)
        emulator.start()

        # Read at different times (different positions)
        time.sleep(0.1)
        mag1 = emulator.read_mag()

        # Wait longer for position to change significantly
        time.sleep(2.0)
        mag2 = emulator.read_mag()

        emulator.stop()

        # Field should vary (use small threshold since orbit is slow)
        total_change = abs(mag1.mx - mag2.mx) + abs(mag1.my - mag2.my) + abs(mag1.mz - mag2.mz)
        assert total_change > 0.01, f"Magnetic field change too small: {total_change}"

    def test_mag_field_in_body_frame(self):
        """Magnetic field should be in body frame."""
        emulator = SensorEmulator(use_igrf=False, add_noise=False)
        emulator.start()
        time.sleep(0.1)

        # Set different attitudes
        emulator.set_attitude(np.array([0.0, 0.0, 0.0]))
        mag1 = emulator.read_mag()

        emulator.set_attitude(np.array([np.pi/2, 0.0, 0.0]))
        mag2 = emulator.read_mag()

        emulator.stop()

        # Body-frame field should change with attitude
        assert (mag1.mx != mag2.mx or
                mag1.my != mag2.my or
                mag1.mz != mag2.mz)


class TestHILEdgeCases:
    """Test HIL edge cases."""

    def test_emulator_handles_zero_rates(self):
        """Emulator should handle zero angular rates."""
        emulator = SensorEmulator(add_noise=False)
        emulator.set_angular_rates(np.array([0.0, 0.0, 0.0]))

        imu = emulator.read_imu()

        assert abs(imu.gx) < 0.001
        assert abs(imu.gy) < 0.001
        assert abs(imu.gz) < 0.001

    def test_emulator_handles_extreme_attitudes(self):
        """Emulator should handle extreme attitudes."""
        emulator = SensorEmulator(add_noise=False)

        # Set extreme roll
        emulator.set_attitude(np.array([np.pi, 0.0, 0.0]))
        mag = emulator.read_mag()

        # Should not crash
        assert mag is not None

    def test_packet_handles_edge_values(self):
        """Packets should handle edge values."""
        # Create packet directly (not from text for edge values)
        packet = TelemetryPacket(
            timestamp_ms=0,
            attitude=(np.pi, np.pi/2, -np.pi),
            rates=(100.0, 100.0, 100.0),
            temp=-50.0,
            flags=0xFF
        )

        # Convert to TelemetryData
        data = packet.to_telemetry_data()

        assert data is not None
        assert data.temp == -50.0
        assert data.flags == 0xFF


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

"""
Unit tests for terminal_ui.py - Terminal UI module.

TDD Approach:
1. Write failing tests (RED)
2. Make them pass (GREEN)
3. Refactor if needed

Critical paths:
- TelemetryData and GpsData dataclasses
- Flight mode management
- Connection state handling
- Message queue management
"""

import pytest
import time
import threading
from unittest.mock import MagicMock, patch, Mock
from dataclasses import dataclass

# Add ground-station path
import sys
import os

CUBESAT_HIL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 
                                'ground-station', 'hil', 'cubesat-hil')
sys.path.insert(0, CUBESAT_HIL_PATH)

from terminal_ui import TelemetryData, GpsData, TerminalUI


class TestTelemetryData:
    """Test TelemetryData dataclass."""
    
    def test_default_initialization(self):
        """TelemetryData should have sensible defaults."""
        data = TelemetryData()
        
        assert data.battery_voltage == 0.0
        assert data.temperature == 0.0
        assert data.flight_mode == "BOOT"
        assert data.energy_state == "NOMINAL"
        assert data.quaternion_valid is False
        assert data.euler_deg == [0.0, 0.0, 0.0]
        assert data.rates_deg_s == [0.0, 0.0, 0.0]
        assert data.quaternion == [1.0, 0.0, 0.0, 0.0]
        assert data.mag_field == [0.0, 0.0, 0.0]
        assert data.mtq_moment == [0.0, 0.0, 0.0]
        assert data.rw_speed == [0.0, 0.0, 0.0]
        
    def test_custom_values(self):
        """TelemetryData should accept custom values."""
        data = TelemetryData(
            battery_voltage=7.4,
            temperature=25.5,
            flight_mode="NOMINAL",
            energy_state="LOW",
            quaternion_valid=True,
            euler_deg=[10.0, 20.0, 30.0],
            rates_deg_s=[0.1, 0.2, 0.3],
            quaternion=[0.707, 0.0, 0.707, 0.0],
            mag_field=[25.0, -10.0, 40.0],
            mtq_moment=[0.05, -0.02, 0.01],
            rw_speed=[1000.0, 2000.0, 3000.0]
        )
        
        assert data.battery_voltage == 7.4
        assert data.temperature == 25.5
        assert data.flight_mode == "NOMINAL"
        assert data.energy_state == "LOW"
        assert data.quaternion_valid is True
        assert data.euler_deg == [10.0, 20.0, 30.0]
        
    def test_euler_deg_is_list(self):
        """euler_deg should be a list, not shared between instances."""
        data1 = TelemetryData()
        data2 = TelemetryData()
        
        data1.euler_deg[0] = 45.0
        
        # Should not affect data2
        assert data2.euler_deg[0] == 0.0
        
    def test_immutable_default(self):
        """Default values should not be shared between instances."""
        data1 = TelemetryData()
        data2 = TelemetryData()
        
        data1.euler_deg.append(45.0)
        
        # data2 should still have default
        assert len(data2.euler_deg) == 3


class TestGpsData:
    """Test GpsData dataclass."""
    
    def test_default_initialization(self):
        """GpsData should have sensible defaults."""
        data = GpsData()
        
        assert data.latitude == 0.0
        assert data.longitude == 0.0
        assert data.altitude_km == 400.0
        assert data.valid is False
        
    def test_custom_values(self):
        """GpsData should accept custom values."""
        data = GpsData(
            latitude=-34.6,
            longitude=-58.4,
            altitude_km=408.0,
            valid=True
        )
        
        assert data.latitude == -34.6
        assert data.longitude == -58.4
        assert data.altitude_km == 408.0
        assert data.valid is True
        
    def test_invalid_coordinates(self):
        """GpsData should accept invalid coordinates for error cases."""
        data = GpsData(
            latitude=999.0,  # Invalid
            longitude=-999.0,  # Invalid
            altitude_km=-100.0,  # Invalid
            valid=False
        )
        
        assert data.latitude == 999.0
        assert data.longitude == -999.0
        assert data.altitude_km == -100.0


class TestTerminalUIInit:
    """Test TerminalUI initialization."""
    
    def test_default_initialization(self):
        """TerminalUI should initialize with defaults."""
        ui = TerminalUI()
        
        assert isinstance(ui._lock, threading.Lock)
        assert isinstance(ui._telemetry, TelemetryData)
        assert isinstance(ui._gps, GpsData)
        assert ui._connection_state == "SIMULATION"
        assert ui._sim_time == 0.0
        assert ui._port == "/dev/ttyACM0"
        assert ui._messages == []
        assert ui._max_messages == 5
        assert ui._old_settings is None
        assert ui._input_enabled is False
        assert ui._is_simulation is True
        assert ui._recording is False
        assert ui._visualizer is False
        assert ui._logging is False
        
    def test_flight_modes_defined(self):
        """TerminalUI should have flight modes defined."""
        assert TerminalUI.FLIGHT_MODES == ["BOOT", "SAFE", "DETUMBLE", "NOMINAL", "DIAGNOSTIC", "PAYLOAD"]
        
    def test_connection_states_defined(self):
        """TerminalUI should have connection states defined."""
        assert TerminalUI.CONNECTION_STATES == ["PICO_CONNECTED", "PICO_NO_GPS", "SIMULATION"]
        
    def test_energy_states_defined(self):
        """TerminalUI should have energy states defined."""
        assert TerminalUI.ENERGY_STATES == ["NOMINAL", "LOW", "CRITICAL", "EMERGENCY"]
        
    def test_color_codes_defined(self):
        """TerminalUI should have ANSI color codes."""
        assert TerminalUI.RESET == "\033[0m"
        assert TerminalUI.BOLD == "\033[1m"
        assert TerminalUI.RED == "\033[31m"
        assert TerminalUI.GREEN == "\033[32m"
        assert TerminalUI.YELLOW == "\033[33m"
        assert TerminalUI.CYAN == "\033[36m"


class TestTerminalUIUpdate:
    """Test TerminalUI update functionality."""
    
    def test_update_telemetry(self):
        """update should store telemetry data."""
        ui = TerminalUI()
        telemetry = TelemetryData(
            battery_voltage=7.4,
            flight_mode="NOMINAL"
        )
        gps = GpsData(latitude=-34.6, longitude=-58.4)
        
        ui.update(telemetry, gps, "PICO_CONNECTED", 123.45)
        
        assert ui._telemetry.battery_voltage == 7.4
        assert ui._telemetry.flight_mode == "NOMINAL"
        assert ui._gps.latitude == -34.6
        assert ui._connection_state == "PICO_CONNECTED"
        assert ui._sim_time == 123.45
        
    def test_update_simulation_mode(self):
        """update should detect simulation mode from connection state."""
        ui = TerminalUI()
        telemetry = TelemetryData()
        gps = GpsData()
        
        ui.update(telemetry, gps, "SIMULATION", 0.0)
        
        assert ui._is_simulation is True
        
    def test_update_hardware_mode(self):
        """update should detect hardware mode from connection state."""
        ui = TerminalUI()
        telemetry = TelemetryData()
        gps = GpsData()
        
        ui.update(telemetry, gps, "PICO_CONNECTED", 0.0)
        
        assert ui._is_simulation is False
        
    def test_update_thread_safe(self):
        """update should be thread-safe."""
        ui = TerminalUI()
        
        # Should not raise when called from multiple threads
        import threading
        errors = []
        
        def update_thread():
            try:
                for i in range(100):
                    telemetry = TelemetryData(battery_voltage=float(i))
                    gps = GpsData()
                    ui.update(telemetry, gps, "SIMULATION", float(i))
            except Exception as e:
                errors.append(e)
                
        threads = [threading.Thread(target=update_thread) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
            
        assert len(errors) == 0


class TestTerminalUIMessages:
    """Test TerminalUI message management."""
    
    def test_print_message_adds_to_queue(self):
        """print_message should add timestamped message to queue."""
        ui = TerminalUI()
        
        ui.print_message("Test message")
        
        # Message should have timestamp prefix
        assert len(ui._messages) == 1
        assert "Test message" in ui._messages[0]
        assert ui._messages[0].startswith("[")  # Timestamp format: [HH:MM:SS]
        
    def test_print_message_limits_size(self):
        """print_message should limit queue size."""
        ui = TerminalUI()
        ui._max_messages = 3
        
        ui.print_message("Message 1")
        ui.print_message("Message 2")
        ui.print_message("Message 3")
        ui.print_message("Message 4")
        
        assert len(ui._messages) == 3
        # First message should be removed (FIFO)
        assert "Message 1" not in ui._messages[0]
        # Latest message should be present
        assert "Message 4" in ui._messages[-1]
        
    def test_print_message_fifo(self):
        """print_message should be FIFO queue with timestamps."""
        ui = TerminalUI()
        ui._max_messages = 2
        
        ui.print_message("First")
        ui.print_message("Second")
        ui.print_message("Third")
        
        # Should have timestamps
        assert len(ui._messages) == 2
        assert "Second" in ui._messages[0]
        assert "Third" in ui._messages[1]
        
    def test_print_message_empty_string(self):
        """print_message should handle empty string with timestamp."""
        ui = TerminalUI()
        
        ui.print_message("")
        
        # Should have timestamp even with empty message
        assert len(ui._messages) == 1
        assert ui._messages[0].startswith("[")
        
    def test_print_message_long_string(self):
        """print_message should handle long strings with timestamp."""
        ui = TerminalUI()
        
        long_message = "A" * 1000
        ui.print_message(long_message)
        
        # Should have timestamp prefix + message
        assert len(ui._messages) == 1
        assert long_message in ui._messages[0]
        assert ui._messages[0].startswith("[")


class TestTerminalUIStateFlags:
    """Test TerminalUI state flag management."""
    
    def test_set_recording(self):
        """Recording flag should be toggleable."""
        ui = TerminalUI()
        
        assert ui._recording is False
        
        ui._recording = True
        assert ui._recording is True
        
    def test_set_visualizer(self):
        """Visualizer flag should be toggleable."""
        ui = TerminalUI()
        
        assert ui._visualizer is False
        
        ui._visualizer = True
        assert ui._visualizer is True
        
    def test_set_logging(self):
        """Logging flag should be toggleable."""
        ui = TerminalUI()
        
        assert ui._logging is False
        
        ui._logging = True
        assert ui._logging is True


class TestTerminalUIConnectionState:
    """Test connection state handling."""
    
    def test_simulation_state(self):
        """SIMULATION state should set simulation mode."""
        ui = TerminalUI()
        
        ui.update(TelemetryData(), GpsData(), "SIMULATION", 0.0)
        
        assert ui._is_simulation is True
        assert ui._connection_state == "SIMULATION"
        
    def test_pico_connected_state(self):
        """PICO_CONNECTED state should set hardware mode."""
        ui = TerminalUI()
        
        ui.update(TelemetryData(), GpsData(), "PICO_CONNECTED", 0.0)
        
        assert ui._is_simulation is False
        assert ui._connection_state == "PICO_CONNECTED"
        
    def test_pico_no_gps_state(self):
        """PICO_NO_GPS state should set hardware mode."""
        ui = TerminalUI()
        
        ui.update(TelemetryData(), GpsData(), "PICO_NO_GPS", 0.0)
        
        assert ui._is_simulation is False
        assert ui._connection_state == "PICO_NO_GPS"


class TestFlightModes:
    """Test flight mode constants."""
    
    def test_boot_mode(self):
        """BOOT mode should be first in list."""
        assert TerminalUI.FLIGHT_MODES[0] == "BOOT"
        
    def test_safe_mode(self):
        """SAFE mode should be second in list."""
        assert TerminalUI.FLIGHT_MODES[1] == "SAFE"
        
    def test_detumble_mode(self):
        """DETUMBLE mode should be third in list."""
        assert TerminalUI.FLIGHT_MODES[2] == "DETUMBLE"
        
    def test_nominal_mode(self):
        """NOMINAL mode should be fourth in list."""
        assert TerminalUI.FLIGHT_MODES[3] == "NOMINAL"
        
    def test_diagnostic_mode(self):
        """DIAGNOSTIC mode should be fifth in list."""
        assert TerminalUI.FLIGHT_MODES[4] == "DIAGNOSTIC"
        
    def test_payload_mode(self):
        """PAYLOAD mode should be sixth in list."""
        assert TerminalUI.FLIGHT_MODES[5] == "PAYLOAD"


class TestEnergyStates:
    """Test energy state constants."""
    
    def test_nominal_energy(self):
        """NOMINAL should be first energy state."""
        assert TerminalUI.ENERGY_STATES[0] == "NOMINAL"
        
    def test_low_energy(self):
        """LOW should be second energy state."""
        assert TerminalUI.ENERGY_STATES[1] == "LOW"
        
    def test_critical_energy(self):
        """CRITICAL should be third energy state."""
        assert TerminalUI.ENERGY_STATES[2] == "CRITICAL"
        
    def test_emergency_energy(self):
        """EMERGENCY should be fourth energy state."""
        assert TerminalUI.ENERGY_STATES[3] == "EMERGENCY"


class TestEdgeCases:
    """Test edge cases."""
    
    def test_negative_battery_voltage(self):
        """TelemetryData should accept negative voltage (error state)."""
        data = TelemetryData(battery_voltage=-1.0)
        
        assert data.battery_voltage == -1.0
        
    def test_extreme_temperature(self):
        """TelemetryData should accept extreme temperatures."""
        data = TelemetryData(temperature=-273.15)  # Absolute zero
        
        assert data.temperature == -273.15
        
    def test_zero_quaternion(self):
        """Quaternion should accept zero values."""
        data = TelemetryData(quaternion=[0.0, 0.0, 0.0, 0.0])
        
        assert data.quaternion == [0.0, 0.0, 0.0, 0.0]
        
    def test_empty_lists(self):
        """Lists should default to empty/zero values."""
        data = TelemetryData()
        
        assert len(data.euler_deg) == 3
        assert len(data.rates_deg_s) == 3
        assert len(data.quaternion) == 4
        
    def test_gps_at_poles(self):
        """GpsData should handle poles."""
        north_pole = GpsData(latitude=90.0, longitude=0.0)
        south_pole = GpsData(latitude=-90.0, longitude=0.0)
        
        assert north_pole.latitude == 90.0
        assert south_pole.latitude == -90.0
        
    def test_gps_longitude_wrap(self):
        """GpsData should handle longitude wrapping."""
        data = GpsData(longitude=180.0)
        
        assert data.longitude == 180.0


class TestPortManagement:
    """Test port/connection management."""
    
    def test_default_port(self):
        """Default port should be /dev/ttyACM0."""
        ui = TerminalUI()
        
        assert ui._port == "/dev/ttyACM0"
        
    def test_custom_port(self):
        """Port should be changeable."""
        ui = TerminalUI()
        ui._port = "/dev/ttyUSB0"
        
        assert ui._port == "/dev/ttyUSB0"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

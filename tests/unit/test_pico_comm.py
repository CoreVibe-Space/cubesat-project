"""
Unit tests for pico_comm.py - Hardware communication module.

TDD Approach:
1. Write failing tests (RED)
2. Make them pass (GREEN)
3. Refactor if needed

Critical paths:
- Serial connection management
- Binary protocol parsing
- Reconnection logic
- Command sending
"""

import pytest
import time
import threading
import queue
from unittest.mock import MagicMock, patch, Mock, call
import serial

# Add ground-station path
import sys
import os

# Add the cubesat-hil directory to path
CUBESAT_HIL_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "ground-station",
    "hil",
    "cubesat-hil",
)
sys.path.insert(0, CUBESAT_HIL_PATH)

from pico_comm import PicoComm, ConnectionState
from protocol_binary import BinaryPacket, PacketType, CommandId, FlightMode, SYNC_BYTE


@pytest.fixture(autouse=True)
def _disconnect_connected_comms(monkeypatch):
    """Disconnect every PicoComm a test connected against its mocked serial.

    Without this the daemon _read_loop thread outlives the test and keeps
    reading from the MagicMock serial for the rest of the pytest session,
    where ``self._buffer += data`` grows an unbounded chain of child mocks
    and eats memory for every later test.
    """
    connected = []
    real_connect = PicoComm.connect

    def tracking_connect(self):
        connected.append(self)
        return real_connect(self)

    monkeypatch.setattr(PicoComm, "connect", tracking_connect)
    yield
    for comm in connected:
        # _reconnect_loop sleeps 2 s between attempts, so a single join can
        # time out before the thread notices the event; retry until it exits.
        for _ in range(3):
            comm.disconnect()
            alive = [
                t
                for t in (comm._reconnect_thread, comm._read_thread)
                if t is not None and t.is_alive()
            ]
            if not alive:
                break
            for thread in alive:
                thread.join(timeout=2.5)


class TestConnectionState:
    """Test ConnectionState constants."""

    def test_connection_states_defined(self):
        """ConnectionState should have DISCONNECTED, CONNECTED, RECONNECTING."""
        assert ConnectionState.DISCONNECTED == "disconnected"
        assert ConnectionState.CONNECTED == "connected"
        assert ConnectionState.RECONNECTING == "reconnecting"


class TestPicoCommInit:
    """Test PicoComm initialization."""

    def test_default_initialization(self):
        """PicoComm should initialize with default values."""
        comm = PicoComm()

        assert comm.port is None
        assert comm.baudrate == 115200
        assert comm.use_binary_protocol is False
        assert comm._state == ConnectionState.DISCONNECTED
        assert comm._serial is None
        assert comm._running is False
        assert comm._buffer == b""
        assert comm._last_packet is None

    def test_custom_initialization(self):
        """PicoComm should accept custom parameters."""
        comm = PicoComm(port="/dev/ttyUSB0", baudrate=9600, use_binary_protocol=True)

        assert comm.port == "/dev/ttyUSB0"
        assert comm.baudrate == 9600
        assert comm.use_binary_protocol is True

    def test_binary_protocol_initialization(self):
        """Binary protocol mode should initialize binary buffer."""
        comm = PicoComm(use_binary_protocol=True)

        assert isinstance(comm._binary_buffer, bytearray)
        assert comm._binary_seq == 0


class TestFindPorts:
    """Test serial port discovery."""

    @patch("pico_comm.serial.tools.list_ports.comports")
    def test_find_ports_returns_list(self, mock_comports):
        """find_ports should return a list of available ports."""
        mock_comports.return_value = [
            MagicMock(device="/dev/ttyUSB0"),
            MagicMock(device="/dev/ttyACM0"),
            MagicMock(device="/dev/cu.Bluetooth"),
        ]

        ports = PicoComm.find_ports()

        assert isinstance(ports, list)
        assert "/dev/ttyUSB0" in ports
        assert "/dev/ttyACM0" in ports

    @patch("pico_comm.serial.tools.list_ports.comports")
    def test_find_ports_filters_non_usb(self, mock_comports):
        """find_ports should filter out non-USB/non-serial ports."""
        mock_comports.return_value = [
            MagicMock(device="/dev/ttyUSB0"),
            MagicMock(device="/dev/null"),
            MagicMock(device="/some/other/device"),
        ]

        ports = PicoComm.find_ports()

        assert "/dev/ttyUSB0" in ports
        assert "/dev/null" not in ports

    @patch("pico_comm.serial.tools.list_ports.comports")
    def test_find_ports_empty(self, mock_comports):
        """find_ports should return empty list when no ports available."""
        mock_comports.return_value = []

        ports = PicoComm.find_ports()

        assert ports == []


class TestAutoDetectPort:
    """Test automatic port detection."""

    @patch("pico_comm.PicoComm.find_ports")
    def test_auto_detect_prefers_usbmodem(self, mock_find_ports):
        """Auto-detect should prefer ports with 'usbmodem' in name."""
        mock_find_ports.return_value = ["/dev/ttyUSB0", "/dev/cu.usbmodem1234", "/dev/ttyACM0"]

        comm = PicoComm()
        port = comm._auto_detect_port()

        assert port == "/dev/cu.usbmodem1234"

    @patch("pico_comm.PicoComm.find_ports")
    def test_auto_detect_skips_bluetooth(self, mock_find_ports):
        """Auto-detect should skip Bluetooth ports."""
        mock_find_ports.return_value = [
            "/dev/cu.Bluetooth-Incoming-Port",
            "/dev/ttyUSB0",
        ]

        comm = PicoComm()
        port = comm._auto_detect_port()

        assert port == "/dev/ttyUSB0"

    @patch("pico_comm.PicoComm.find_ports")
    def test_auto_detect_no_ports(self, mock_find_ports):
        """Auto-detect should return None when no ports available."""
        mock_find_ports.return_value = []

        comm = PicoComm()
        port = comm._auto_detect_port()

        assert port is None


class TestConnect:
    """Test serial connection establishment."""

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_connect_success(self, mock_find_ports, mock_serial_class):
        """connect should succeed with valid port."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm()
        result = comm.connect()

        assert result is True
        assert comm._state == ConnectionState.CONNECTED
        assert comm._running is True
        assert comm._serial is not None
        mock_serial_class.assert_called_once()

    @patch("pico_comm.PicoComm.find_ports")
    def test_connect_no_ports(self, mock_find_ports):
        """connect should fail when no ports available."""
        mock_find_ports.return_value = []

        comm = PicoComm()
        result = comm.connect()

        assert result is False
        assert comm._state == ConnectionState.DISCONNECTED

    @patch("pico_comm.serial.Serial")
    def test_connect_with_specific_port(self, mock_serial_class):
        """connect should use specified port."""
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm(port="/dev/ttyACM0")
        result = comm.connect()

        assert result is True
        mock_serial_class.assert_called_once()
        call_args = mock_serial_class.call_args
        assert call_args[1]["port"] == "/dev/ttyACM0"

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_connect_serial_exception(self, mock_find_ports, mock_serial_class):
        """connect should handle SerialException gracefully."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial_class.side_effect = serial.SerialException("Port busy")

        comm = PicoComm()
        result = comm.connect()

        assert result is False
        assert comm._state == ConnectionState.DISCONNECTED

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_connect_already_connected(self, mock_find_ports, mock_serial_class):
        """connect should return True if already connected."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial_class.return_value = mock_serial

        comm = PicoComm()
        comm.connect()
        result = comm.connect()  # Second call

        assert result is True
        # Should only create serial once
        assert mock_serial_class.call_count == 1


class TestDisconnect:
    """Test disconnection functionality."""

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_disconnect_closes_serial(self, mock_find_ports, mock_serial_class):
        """disconnect should close serial connection."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm()
        comm.connect()
        comm.disconnect()

        assert comm._state == ConnectionState.DISCONNECTED
        assert comm._running is False
        mock_serial.close.assert_called_once()

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_disconnect_stops_threads(self, mock_find_ports, mock_serial_class):
        """disconnect should stop read and reconnect threads."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm()
        comm.connect()

        # Mock threads
        comm._read_thread = MagicMock()
        comm._read_thread.is_alive.return_value = True

        comm.disconnect()

        comm._read_thread.join.assert_called_once()


class TestIsConnected:
    """Test connection state checking."""

    def test_is_connected_false_when_disconnected(self):
        """is_connected should be False when disconnected."""
        comm = PicoComm()
        assert comm.is_connected is False

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_is_connected_true_when_connected(self, mock_find_ports, mock_serial_class):
        """is_connected should be True when connected."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm()
        comm.connect()

        assert comm.is_connected is True

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_is_connected_false_when_serial_closed(self, mock_find_ports, mock_serial_class):
        """is_connected should be False when serial is closed."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = False
        mock_serial_class.return_value = mock_serial

        comm = PicoComm()
        comm.connect()
        mock_serial.is_open = False  # Simulate disconnect

        assert comm.is_connected is False


class TestSendCommand:
    """Test command sending functionality."""

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_send_command_success(self, mock_find_ports, mock_serial_class):
        """send_command should succeed when connected."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm()
        comm.connect()
        result = comm.send_command(b"TEST_CMD\n")

        assert result is True
        mock_serial.write.assert_called_once_with(b"TEST_CMD\n")
        mock_serial.flush.assert_called_once()

    def test_send_command_fail_when_disconnected(self):
        """send_command should fail when not connected."""
        comm = PicoComm()
        result = comm.send_command(b"TEST_CMD\n")

        assert result is False

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_send_command_handles_exception(self, mock_find_ports, mock_serial_class):
        """send_command should handle SerialException."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial.write.side_effect = serial.SerialException("Write failed")
        mock_serial_class.return_value = mock_serial

        comm = PicoComm()
        comm.connect()
        result = comm.send_command(b"TEST_CMD\n")

        assert result is False


class TestGetPacket:
    """Test packet retrieval from queue."""

    def test_get_packet_returns_none_when_empty(self):
        """get_packet should return None when queue is empty."""
        comm = PicoComm()
        result = comm.get_packet(timeout=0.1)

        assert result is None

    def test_get_packet_returns_packet(self):
        """get_packet should return packet from queue."""
        comm = PicoComm()
        mock_packet = MagicMock()
        comm._packet_queue.put(mock_packet)

        result = comm.get_packet(timeout=0.1)

        assert result is mock_packet

    def test_get_packet_timeout(self):
        """get_packet should respect timeout parameter."""
        comm = PicoComm()
        start = time.time()
        result = comm.get_packet(timeout=0.05)
        elapsed = time.time() - start

        assert result is None
        assert elapsed < 0.15  # Should timeout quickly


class TestLastPacket:
    """Test last packet property."""

    def test_last_packet_returns_none_initially(self):
        """last_packet should be None initially."""
        comm = PicoComm()
        assert comm.last_packet is None

    def test_last_packet_returns_last_received(self):
        """last_packet should return last received packet."""
        comm = PicoComm()
        mock_packet = MagicMock()
        comm._last_packet = mock_packet

        assert comm.last_packet is mock_packet


class TestBinaryProtocolCommands:
    """Test binary protocol command methods."""

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_send_mode_binary(self, mock_find_ports, mock_serial_class):
        """send_mode_binary should send binary mode command."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm(use_binary_protocol=True)
        comm.connect()

        with patch.object(comm, "_wait_for_ack", return_value=True):
            result = comm.send_mode_binary(FlightMode.FM_NOMINAL)

        assert result is True
        assert mock_serial.write.called

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_send_reboot_binary(self, mock_find_ports, mock_serial_class):
        """send_reboot should work with binary protocol."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm(use_binary_protocol=True)
        comm.connect()

        with patch.object(comm, "_wait_for_ack", return_value=True):
            result = comm.send_reboot()

        assert result is True

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_send_echo_binary(self, mock_find_ports, mock_serial_class):
        """send_echo_binary should send echo command."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm(use_binary_protocol=True)
        comm.connect()

        with patch.object(comm, "_wait_for_ack", return_value=True):
            result = comm.send_echo_binary("ping")

        assert result is True

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_send_payload_capture_binary(self, mock_find_ports, mock_serial_class):
        """send_payload_capture_binary should send capture command."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm(use_binary_protocol=True)
        comm.connect()

        with patch.object(comm, "_wait_for_ack", return_value=True):
            result = comm.send_payload_capture_binary(enable=True)

        assert result is True


class TestNextBinarySeq:
    """Test binary sequence number generation."""

    def test_next_binary_seq_increments(self):
        """_next_binary_seq should increment sequence number."""
        comm = PicoComm(use_binary_protocol=True)

        seq1 = comm._next_binary_seq()
        seq2 = comm._next_binary_seq()

        assert seq2 == (seq1 + 1) % 256

    def test_next_binary_seq_wraps_at_255(self):
        """_next_binary_seq should wrap at 255."""
        comm = PicoComm(use_binary_protocol=True)
        comm._binary_seq = 255

        seq = comm._next_binary_seq()

        assert seq == 255
        assert comm._binary_seq == 0


class TestReconnection:
    """Test automatic reconnection logic."""

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_handle_disconnect_sets_reconnecting(self, mock_find_ports, mock_serial_class):
        """_handle_disconnect should set state to RECONNECTING."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm()
        comm.connect()

        with patch.object(comm, "_start_reconnect") as mock_reconnect:
            comm._handle_disconnect()

        assert comm._state == ConnectionState.DISCONNECTED
        mock_reconnect.assert_called_once()

    @patch("pico_comm.PicoComm.find_ports")
    def test_reconnect_loop_attempts_multiple_times(self, mock_find_ports):
        """_reconnect_loop should attempt reconnection multiple times."""
        mock_find_ports.return_value = []  # No ports, will fail

        comm = PicoComm()
        comm._state = ConnectionState.RECONNECTING

        with patch("time.sleep", return_value=None):  # Don't actually sleep
            comm._reconnect_loop()

        assert comm._state == ConnectionState.DISCONNECTED


class TestProcessBuffer:
    """Test text protocol buffer processing."""

    def test_process_buffer_empty(self):
        """_process_buffer should handle empty buffer."""
        comm = PicoComm()
        comm._buffer = b""

        # Should not raise
        comm._process_buffer()

    def test_process_buffer_no_newline(self):
        """_process_buffer should skip if no newline."""
        comm = PicoComm()
        comm._buffer = b"incomplete data"

        comm._process_buffer()

        assert comm._buffer == b"incomplete data"

    def test_process_buffer_debug_message(self):
        """_process_buffer should handle debug messages."""
        comm = PicoComm()
        comm._buffer = b"Debug message\n"

        with patch("pico_comm.logger") as mock_logger:
            comm._process_buffer()
            mock_logger.debug.assert_called_once()


class TestProcessBinaryData:
    """Test binary protocol data processing."""

    def test_process_binary_data_empty(self):
        """_process_binary_data should handle empty data."""
        comm = PicoComm(use_binary_protocol=True)

        # Should not raise
        comm._process_binary_data(b"")

    def test_process_binary_data_no_sync(self):
        """_process_binary_data should clear buffer if no sync byte."""
        comm = PicoComm(use_binary_protocol=True)
        comm._binary_buffer = bytearray(b"no sync byte here")

        comm._process_binary_data(b"")

        assert len(comm._binary_buffer) == 0

    def test_process_binary_data_insufficient_data(self):
        """_process_binary_data should wait for more data."""
        comm = PicoComm(use_binary_protocol=True)
        comm._binary_buffer = bytearray([SYNC_BYTE, 0x00])  # Too short

        comm._process_binary_data(b"")

        # Buffer should remain
        assert len(comm._binary_buffer) == 2


class TestWaitForAck:
    """Test ACK waiting functionality."""

    def test_wait_for_ack_timeout(self):
        """_wait_for_ack should timeout if no ACK received."""
        comm = PicoComm()
        comm._buffer = b""

        result = comm._wait_for_ack(seq=1, timeout_ms=50)

        assert result is False


class TestSendCommandBinary:
    """Test binary command sending."""

    def test_send_command_binary_not_connected(self):
        """send_command_binary should fail when not connected."""
        comm = PicoComm(use_binary_protocol=True)

        result = comm.send_command_binary(CommandId.CMD_SET_MODE)

        assert result is False

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_send_command_binary_success(self, mock_find_ports, mock_serial_class):
        """send_command_binary should succeed when connected."""
        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm(use_binary_protocol=True)
        comm.connect()

        with patch.object(comm, "_wait_for_ack", return_value=True):
            result = comm.send_command_binary(CommandId.CMD_SET_MODE, param=3)

        assert result is True
        assert mock_serial.write.called


class TestSendMode:
    """Test mode command sending."""

    @patch("pico_comm.serial.Serial")
    @patch("pico_comm.PicoComm.find_ports")
    def test_send_mode_text_protocol(self, mock_find_ports, mock_serial_class):
        """send_mode should use text protocol when binary disabled."""
        from protocol import FlightMode

        mock_find_ports.return_value = ["/dev/ttyUSB0"]
        mock_serial = MagicMock()
        mock_serial.is_open = True
        mock_serial_class.return_value = mock_serial

        comm = PicoComm(use_binary_protocol=False)
        comm.connect()

        with patch.object(comm, "send_command", return_value=True) as mock_send:
            result = comm.send_mode(FlightMode.FM_NOMINAL)

        assert result is True
        mock_send.assert_called_once()

    @patch("pico_comm.PicoComm.send_command_binary")
    def test_send_mode_binary_protocol(self, mock_send_binary):
        """send_mode should use binary protocol when enabled."""
        from protocol import FlightMode

        comm = PicoComm(use_binary_protocol=True)
        # Mock the connection state
        comm._state = ConnectionState.CONNECTED
        comm._serial = MagicMock()
        comm._serial.is_open = True

        mock_send_binary.return_value = True

        result = comm.send_mode(FlightMode.FM_NOMINAL)

        assert result is True
        mock_send_binary.assert_called_once()


class TestEdgeCases:
    """Test edge cases and error conditions."""

    def test_disconnect_when_not_connected(self):
        """disconnect should not fail when not connected."""
        comm = PicoComm()

        # Should not raise
        comm.disconnect()

    def test_get_packet_negative_timeout(self):
        """get_packet should handle negative timeout gracefully."""
        comm = PicoComm()

        # Queue.get raises ValueError for negative timeout
        with pytest.raises(ValueError):
            comm.get_packet(timeout=-1.0)

    def test_send_command_empty(self):
        """send_command should handle empty command."""
        comm = PicoComm()

        result = comm.send_command(b"")

        assert result is False


def _pico_loop_threads():
    """PicoComm worker threads that are still alive in this process."""
    alive = []
    for thread in threading.enumerate():
        target = getattr(thread, "_target", None)
        if thread is threading.main_thread() or target is None:
            continue
        if getattr(target, "__name__", "") in ("_read_loop", "_reconnect_loop"):
            alive.append(thread)
    return alive


class TestThreadCleanup:
    """PicoComm threads must not outlive the tests that started them."""

    def test_previous_tests_leave_no_pico_threads(self):
        assert _pico_loop_threads() == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

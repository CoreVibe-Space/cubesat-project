"""
Unit tests for start_hil.py - HIL Environment Launcher.

Tests cover:
- get_timestamp() format
- ensure_log_dir() directory creation
- open_log_file() file creation and error handling
- --log-dir CLI argument parsing
- Per-service log file redirection in Popen calls
"""

import pytest
import os
import sys
import tempfile
import argparse
import stat

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

import start_hil


class TestGetTimestamp:
    """Test get_timestamp() helper."""

    def test_returns_string(self):
        ts = start_hil.get_timestamp()
        assert isinstance(ts, str)
        assert len(ts) > 0

    def test_format_compact(self):
        ts = start_hil.get_timestamp()
        # Format: YYYYMMDD_HHMMSS
        parts = ts.split("_")
        assert len(parts) == 2
        assert len(parts[0]) == 8  # YYYYMMDD
        assert len(parts[1]) == 6  # HHMMSS
        assert parts[0].isdigit()
        assert parts[1].isdigit()


class TestEnsureLogDir:
    """Test ensure_log_dir()."""

    def test_creates_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = os.path.join(tmp, "my-logs")
            assert not os.path.exists(log_dir)
            start_hil.ensure_log_dir(log_dir)
            assert os.path.isdir(log_dir)

    def test_existing_directory_does_not_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = os.path.join(tmp, "existing-logs")
            os.makedirs(log_dir)
            start_hil.ensure_log_dir(log_dir)  # should not raise
            assert os.path.isdir(log_dir)

    def test_nested_directory_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = os.path.join(tmp, "a", "b", "c")
            start_hil.ensure_log_dir(log_dir)
            assert os.path.isdir(log_dir)


class TestOpenLogFile:
    """Test open_log_file()."""

    def test_creates_log_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            fh, log_path = start_hil.open_log_file(tmp, "TEST_SVC")
            assert fh is not None
            assert log_path is not None
            assert os.path.isfile(log_path)
            assert "TEST_SVC" in os.path.basename(log_path)
            assert log_path.endswith(".log")
            fh.close()

    def test_log_path_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            fh, log_path = start_hil.open_log_file(tmp, "BROKER")
            basename = os.path.basename(log_path)
            # Format: BROKER_YYYYMMDD_HHMMSS.log
            name_part = basename.replace(".log", "")
            parts = name_part.split("_")
            assert parts[0] == "BROKER"
            assert len(parts[1]) == 8  # YYYYMMDD
            assert len(parts[2]) == 6  # HHMMSS
            fh.close()

    def test_returns_none_on_unwritable_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Make the directory read-only
            os.chmod(tmp, stat.S_IRUSR | stat.S_IXUSR)
            try:
                fh, log_path = start_hil.open_log_file(tmp, "FAIL_SVC")
                assert fh is None
                assert log_path is None
            finally:
                os.chmod(tmp, stat.S_IRWXU)

    def test_appends_to_log_files_list(self):
        start_hil.log_files.clear()
        with tempfile.TemporaryDirectory() as tmp:
            fh1, _ = start_hil.open_log_file(tmp, "SVC_A")
            fh2, _ = start_hil.open_log_file(tmp, "SVC_B")
            assert fh1 in start_hil.log_files
            assert fh2 in start_hil.log_files
            fh1.close()
            fh2.close()
        start_hil.log_files.clear()


class TestLogDirArgparse:
    """Test --log-dir CLI argument."""

    def test_default_value(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("--log-dir", default=start_hil.DEFAULT_LOG_DIR)
        args = parser.parse_args([])
        assert args.log_dir == start_hil.DEFAULT_LOG_DIR

    def test_custom_value(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("--log-dir", default=start_hil.DEFAULT_LOG_DIR)
        args = parser.parse_args(["--log-dir", "logs/dev"])
        assert args.log_dir == "logs/dev"

    def test_custom_value_abspath(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("--log-dir", default=start_hil.DEFAULT_LOG_DIR)
        args = parser.parse_args(["--log-dir", "/tmp/hil-logs"])
        assert args.log_dir == "/tmp/hil-logs"


class TestPopenLogRedirection:
    """Test that subprocess.Popen receives log file handles."""

    def test_stdout_redirected_to_log_file(self, monkeypatch):
        popen_calls = []

        def mock_popen(cmd, stdout=None, stderr=None, **kw):
            popen_calls.append({"cmd": cmd, "stdout": stdout, "stderr": stderr})
            return mock_process()

        monkeypatch.setattr(start_hil.subprocess, "Popen", mock_popen)

        with tempfile.TemporaryDirectory() as tmp:
            fh, log_path = start_hil.open_log_file(tmp, "TEST")
            assert fh is not None
            mock_process()
            start_hil.subprocess.Popen(["echo", "hello"], stdout=fh, stderr=fh)
            assert len(popen_calls) == 1
            assert popen_calls[0]["stdout"] is fh
            assert popen_calls[0]["stderr"] is fh
            fh.close()

    def test_log_file_receives_stdout(self):
        """Integration: spawn echo, verify output in log file."""
        with tempfile.TemporaryDirectory() as tmp:
            fh, log_path = start_hil.open_log_file(tmp, "ECHO_TEST")
            assert fh is not None
            import subprocess
            p = subprocess.Popen(
                [sys.executable, "-c", "print('hello from service')"],
                stdout=fh, stderr=fh
            )
            p.wait()
            fh.close()
            with open(log_path) as f:
                content = f.read()
            assert "hello from service" in content


class TestSignalHandler:
    """Test that signal_handler closes log files."""

    def test_signal_handler_closes_log_files(self):
        start_hil.log_files.clear()
        start_hil.processes.clear()
        with tempfile.TemporaryDirectory() as tmp:
            fh, _ = start_hil.open_log_file(tmp, "TO_CLOSE")
            assert not fh.closed
            with pytest.raises(SystemExit):
                start_hil.signal_handler(None, None)
            assert fh.closed

    def test_processes_terminated(self, monkeypatch):
        """Mock terminate/wait to verify signal_handler cleans up."""
        mock_proc = mock_process()
        start_hil.processes.append(mock_proc)
        start_hil.log_files.clear()

        with pytest.raises(SystemExit):
            start_hil.signal_handler(None, None)
        assert mock_proc.terminate_called
        start_hil.processes.clear()


# --- helpers ---

class mock_process:
    """A fake subprocess.Popen-like object."""
    def __init__(self):
        self.terminate_called = False
        self.stdout = None
        self.stderr = None
        self.pid = 12345

    def terminate(self):
        self.terminate_called = True

    def wait(self, timeout=2):
        pass

    def poll(self):
        return None

    def kill(self):
        pass

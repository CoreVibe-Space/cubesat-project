"""Regression tests for realtime_hil fusion modes and CLI arguments."""

import os
import sys

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(__file__), "..", "..", "ground-station", "simulation", "cubesat-sim"
    ),
)
sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)

import realtime_hil


def _run_main(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["realtime_hil.py", *argv])
    monkeypatch.setattr(realtime_hil.time, "sleep", lambda *_args, **_kwargs: None)
    realtime_hil.main()


def test_sync_fusion_initializes_and_runs(monkeypatch, capsys):
    """--fusion sync must initialize from real data and exercise the sync branch."""
    _run_main(
        monkeypatch,
        [
            "--mock",
            "--no-log",
            "--fusion",
            "sync",
            "--sync-interval",
            "0.1",
            "--duration",
            "0.2",
        ],
    )

    out = capsys.readouterr().out
    assert "[RT-HIL] Initialized" in out


def test_sync_interval_flag_is_used(monkeypatch, capsys):
    """--sync-interval must be read from the parsed args (no AttributeError)."""
    _run_main(
        monkeypatch,
        [
            "--mock",
            "--no-log",
            "--fusion",
            "sync",
            "--sync-interval",
            "0.05",
            "--duration",
            "0.15",
        ],
    )

    out = capsys.readouterr().out
    assert "[RT-HIL] Shutting down" in out

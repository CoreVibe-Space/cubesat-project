"""
simulation package
Ground Station simulation modules for CubeSat HIL.
"""

from .ground_station import (
    GroundStation,
    GroundStationConfig,
    SatelliteConfig,
    RFLink,
    RFLinkConfig,
    PassScheduler,
)

from .rf_simulator import RFSimulator, AX25Encoder, Packet
from .comms_hil import CommsHIL, CommsConfig, CommsLog

__all__ = [
    "GroundStation",
    "GroundStationConfig",
    "SatelliteConfig",
    "RFLink",
    "RFLinkConfig",
    "PassScheduler",
    "RFSimulator",
    "AX25Encoder",
    "Packet",
    "CommsHIL",
    "CommsConfig",
    "CommsLog",
]

HAS_DIREWOLF = False


def check_direwolf():
    """Check if direwolf is available."""
    global HAS_DIREWOLF
    try:
        import direwolf

        HAS_DIREWOLF = True
        return True
    except ImportError:
        return False

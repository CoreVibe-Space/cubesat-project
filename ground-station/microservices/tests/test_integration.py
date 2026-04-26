"""Integration test for telemetry flow - simulates end-to-end.

Tests the complete flow:
1. OBC/Simulator/HIL sends telemetry
2. Bridge receives and transforms to canonical
3. Bridge converts to HC-12 format
4. Server receives HC-12 packet
5. Dashboard reads canonical fields

Pattern tested:
[Source] → [transform_to_canonical()] → [_convert_to_hc12()] → [HC-12 packet]
"""
import unittest
import sys
import os
import json

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Add HIL path for protocol_hc12
hil_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '..', 'hil', 'cubesat-hil')
sys.path.insert(0, hil_path)

from telemetry_bridge import (
    transform_to_canonical,
    OBCState,
    TelemetryBridge,
)
from protocol_hc12 import HC12Parser


class TestEndToEnd(unittest.TestCase):
    """End-to-end telemetry flow test."""
    
    def test_obc_to_dashboard_flow(self):
        """Simulate OBC → Bridge → Dashboard flow."""
        # 1. OBC sends telemetry (raw format)
        obc_telemetry = {
            "obc_state": "nominal",
            "sensors": {
                "imu_gyro": [0.1, 0.05, 0.02],
                "temperature": 25.0,
                "voltage": 3.3,
                "current": 500,
                "sun_sensor": [0.8, 0.7, 0.0],
            },
            "timestamp_ms": 1704067200000,
        }
        
        # 2. Bridge transforms to canonical
        canonical = transform_to_canonical(obc_telemetry)
        
        # Verify canonical fields
        self.assertEqual(canonical["mission_phase"], OBCState.NOMINAL)
        self.assertIn("attitude_deg", canonical)
        self.assertEqual(canonical["timestamp_ms"], 1704067200000)
        
        # 3. Bridge converts to HC-12 (create mock bridge instance)
        import time
        bridge = TelemetryBridge()
        bridge._start_time = time.time()  # Initialize for timestamp calculations
        
        hc12_packet = bridge._convert_to_hc12(obc_telemetry)
        
        # Verify HC-12 packet format
        self.assertTrue(hc12_packet.startswith("[JSON]{"))
        self.assertIn('"m":', hc12_packet)  # flight mode
        self.assertIn('"a":', hc12_packet)  # attitude
        
        # 4. Parse HC-12 packet (simulating server)
        parser = HC12Parser()
        parsed = parser.parse(hc12_packet)
        
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.ts, 1704067200000)
        
        print(f"✓ OBC → Dashboard flow complete")
        print(f"  OBC input: {obc_telemetry['obc_state']}")
        print(f"  Canonical: {canonical.get('mission_phase')}, attitude_deg={canonical.get('attitude_deg')[:1]}...")
        print(f"  HC-12 packet: {hc12_packet[:60]}...")

    def test_simulator_to_dashboard_flow(self):
        """Simulate Simulator → Bridge → Dashboard flow."""
        # 1. Simulator sends (already has some canonical fields)
        sim_telemetry = {
            "mission_phase": "IMAGING",
            "attitude_rad": [0.5, 0.25, 0.1],
            "temperature": 28.0,
            "humidity": 45.0,
            "timestamp_ms": 1704067300000,
        }
        
        # 2. Bridge transforms (should preserve canonical)
        canonical = transform_to_canonical(sim_telemetry)
        
        # Verify preserved
        self.assertEqual(canonical["mission_phase"], "IMAGING")
        self.assertIn("attitude_deg", canonical)
        self.assertEqual(canonical["timestamp_ms"], 1704067300000)
        
        # 3. Bridge converts to HC-12
        import time
        bridge = TelemetryBridge()
        bridge._start_time = time.time()
        
        hc12_packet = bridge._convert_to_hc12(sim_telemetry)
        
        # Verify
        parser = HC12Parser()
        parsed = parser.parse(hc12_packet)
        
        self.assertIsNotNone(parsed)
        
        print(f"✓ Simulator → Dashboard flow complete")

    def test_hil_to_dashboard_flow(self):
        """Simulate HIL → Bridge → Dashboard flow."""
        # 1. HIL sends telemetry
        hil_telemetry = {
            "mode": 3,  # NOMINAL
            "attitude_rad": [0.0, 0.0, 0.785398],  # 45° yaw
            "temp": 25.0,
            "humidity": 50.0,
            "voltage": 3300,
            "current": 500,
            "timestamp_ms": 1704067400000,
        }
        
        # 2. Bridge transforms
        canonical = transform_to_canonical(hil_telemetry)
        
        # Verify mode mapped to mission_phase
        self.assertEqual(canonical["mission_phase"], 3)
        
        # Verify attitude converted (0.785398 rad ≈ 45°)
        self.assertAlmostEqual(canonical["attitude_deg"][2], 45.0, places=1)
        
        # 3. Bridge converts to HC-12
        import time
        bridge = TelemetryBridge()
        bridge._start_time = time.time()
        
        hc12_packet = bridge._forward_hil_to_dashboard(hil_telemetry)
        
        # Verify HC-12 format
        parser = HC12Parser()
        parsed = parser.parse(hc12_packet)
        
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.ts, 1704067400000)
        
        print(f"✓ HIL → Dashboard flow complete")

    def test_field_consistency_across_all_sources(self):
        """All sources produce consistent canonical output structure."""
        sources = [
            {"flight_mode": "NOMINAL", "attitude_rad": [0, 0, 0]},
            {"mission_phase": "NOMINAL", "attitude_rad": [0, 0, 0]},
            {"mode": "NOMINAL", "attitude_rad": [0, 0, 0]},
        ]
        
        results = [transform_to_canonical(s) for s in sources]
        
        # All have mission_phase and attitude_deg
        for r in results:
            self.assertIn("mission_phase", r)
            self.assertIn("attitude_deg", r)
            self.assertIsInstance(r["attitude_deg"], list)
            self.assertEqual(len(r["attitude_deg"]), 3)
        
        print(f"✓ Field consistency verified across all sources")


if __name__ == "__main__":
    unittest.main(verbosity=2)
"""Tests for telemetry_bridge canonical transformation.

Per telemetry-flow-fix spec:
- AC-1: Bridge renames flight_mode → mission_phase
- AC-2: Bridge converts attitude_rad → attitude_deg
- AC-3: Timestamp preserved unchanged
- AC-4: Single path for all sources
"""
import unittest
import sys
import os

# Add parent to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from telemetry_bridge import (
    CANONICAL_FIELD_MAP,
    RAD_TO_DEG,
    transform_to_canonical,
    DEFAULTS,
)


class TestCanonicalTransformation(unittest.TestCase):
    """Test canonical transformation per spec requirements."""

    def test_field_map_contains_expected(self):
        """Verify CANONICAL_FIELD_MAP has required mappings."""
        self.assertIn("flight_mode", CANONICAL_FIELD_MAP)
        self.assertIn("attitude_rad", CANONICAL_FIELD_MAP)
        self.assertEqual(CANONICAL_FIELD_MAP["flight_mode"], "mission_phase")
        self.assertEqual(CANONICAL_FIELD_MAP["attitude_rad"], "attitude_deg")

    def test_rad_to_deg_constant(self):
        """Verify RAD_TO_DEG is approximately 57.2958."""
        self.assertAlmostEqual(RAD_TO_DEG, 57.2957795, places=4)

    def test_obc_telemetry_flow(self):
        """TS-1: OBC telemetry flow - flight_mode → mission_phase, attitude_rad → deg.
        
        GIVEN: OBC sends flight_mode, attitude_rad
        THEN: output has mission_phase, attitude_deg
        """
        input_data = {
            "flight_mode": "POINTING",
            "attitude_rad": [1.0, 0.5, 0.25],
            "timestamp_ms": 1704067200000,
        }
        
        result = transform_to_canonical(input_data)
        
        # AC-1: flight_mode -> mission_phase
        self.assertEqual(result.get("mission_phase"), "POINTING")
        
        # AC-2: attitude_rad -> attitude_deg
        expected_att = [1.0 * RAD_TO_DEG, 0.5 * RAD_TO_DEG, 0.25 * RAD_TO_DEG]
        self.assertAlmostEqual(result["attitude_deg"][0], expected_att[0])
        self.assertAlmostEqual(result["attitude_deg"][1], expected_att[1])
        self.assertAlmostEqual(result["attitude_deg"][2], expected_att[2])
        
        # AC-3: timestamp preserved
        self.assertEqual(result.get("timestamp_ms"), 1704067200000)

    def test_simulator_telemetry_flow(self):
        """TS-2: Simulator telemetry flow - mission_phase passes through.
        
        GIVEN: Simulator sends mission_phase (already canonical)
        THEN: output preserves mission_phase unchanged
        """
        input_data = {
            "mission_phase": "IMAGING",
            "attitude_rad": [0.5, 0.25, 0.1],
            "timestamp_ms": 1704067200000,
        }
        
        result = transform_to_canonical(input_data)
        
        # Already canonical - should preserve
        self.assertEqual(result.get("mission_phase"), "IMAGING")
        
        # Attitude converted
        self.assertAlmostEqual(result["attitude_deg"][0], 0.5 * RAD_TO_DEG)

    def test_hil_telemetry_flow(self):
        """HIL telemetry - mode, attitude_rad -> canonical fields."""
        input_data = {
            "mode": 3,  # NOMINAL
            "attitude_rad": [0.0, 0.0, 0.785398],  # 45 deg yaw
            "timestamp_ms": 1704067200000,
            "temp": 25.0,
        }
        
        result = transform_to_canonical(input_data)
        
        # flight_mode -> mission_phase
        self.assertEqual(result.get("mission_phase"), 3)
        
        # attitude converted
        self.assertAlmostEqual(result["attitude_deg"][2], 45.0, places=1)

    def test_field_consistency_across_paths(self):
        """TS-3: All outputs have identical field structure.
        
        Given telemetry from OBC, Simulator, or HIL
        When: Bridge processes
        Then: output structure identical regardless of source
        """
        obc_data = {"flight_mode": "NOMINAL", "attitude_rad": [0, 0, 0]}
        sim_data = {"mission_phase": "NOMINAL", "attitude_rad": [0, 0, 0]}
        hil_data = {"mode": "NOMINAL", "attitude_rad": [0, 0, 0]}
        
        result_obc = transform_to_canonical(obc_data)
        result_sim = transform_to_canonical(sim_data)
        result_hil = transform_to_canonical(hil_data)
        
        # All have mission_phase and attitude_deg
        self.assertIn("mission_phase", result_obc)
        self.assertIn("attitude_deg", result_obc)
        self.assertIn("mission_phase", result_sim)
        self.assertIn("attitude_deg", result_sim)
        self.assertIn("mission_phase", result_hil)
        self.assertIn("attitude_deg", result_hil)

    def test_attitude_rad_to_deg_conversion(self):
        """Verify attitude_rad converts correctly to attitude_deg."""
        # 180 degrees = π radians
        input_data = {"attitude_rad": [3.14159265, 0, 0]}
        
        result = transform_to_canonical(input_data)
        
        # Should be approximately 180 degrees
        self.assertAlmostEqual(result["attitude_deg"][0], 180.0, places=1)

    def test_timestamp_preserved(self):
        """AC-3: Timestamp preserved from source."""
        test_ts = 1704067200000
        
        input_data = {"timestamp_ms": test_ts}
        result = transform_to_canonical(input_data)
        
        self.assertEqual(result["timestamp_ms"], test_ts)

    def test_missing_field_defaults_to_unknown(self):
        """Missing flight_mode/mission_phase defaults to UNKNOWN.
        
        GIVEN: no flight_mode or mission_phase
        WHEN: Bridge processes
        THEN: output has mission_phase: "UNKNOWN"
        """
        input_data = {}
        result = transform_to_canonical(input_data)
        
        self.assertEqual(result.get("mission_phase"), "UNKNOWN")

    def test_attitude_zero_degrees(self):
        """Zero attitude_rad converts to zero attitude_deg.
        
        GIVEN: attitude_rad: [0, 0, 0]
        WHEN: Bridge processes
        THEN: output has attitude_deg: [0.0, 0.0, 0.0]
        """
        input_data = {"attitude_rad": [0, 0, 0]}
        result = transform_to_canonical(input_data)
        
        self.assertEqual(result["attitude_deg"], [0.0, 0.0, 0.0])

    def test_timestamp_not_added_when_missing(self):
        """Timestamp missing is optional (spec says MAY add).
        
        GIVEN: no timestamp_ms
        WHEN: Bridge processes
        THEN: timestamp_ms not required (MAY, not MUST)
        """
        input_data = {"flight_mode": "NOMINAL"}
        result = transform_to_canonical(input_data)
        
        # Spec says MAY add timestamp — either behavior is compliant
        # Current implementation does NOT add, which is valid
        if "timestamp_ms" in result:
            # Verify it's a reasonable recent timestamp
            import time
            self.assertGreater(result["timestamp_ms"], 1700000000000)
        # else: also compliant — spec says MAY not MUST

    def test_attitude_deg_passthrough(self):
        """attitude_deg already in degrees passes through unchanged."""
        input_data = {"attitude_deg": [45.0, -30.0, 90.0]}
        result = transform_to_canonical(input_data)
        
        self.assertEqual(result["attitude_deg"], [45.0, -30.0, 90.0])

    def test_mission_phase_passthrough(self):
        """mission_phase already canonical passes through unchanged."""
        input_data = {"mission_phase": "NOMINAL"}
        result = transform_to_canonical(input_data)
        
        self.assertEqual(result["mission_phase"], "NOMINAL")


if __name__ == "__main__":
    unittest.main()
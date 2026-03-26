import unittest
import numpy as np
from magnetic_model import get_magnetic_field_ned, ned_to_body, CircularOrbit


class TestMagneticModel(unittest.TestCase):
    def test_magnetic_field_shape(self):
        B = get_magnetic_field_ned(0, 0, 400)
        self.assertEqual(B.shape, (3,))

    def test_ned_to_body_identity(self):
        v = np.array([1.0, 0.0, 0.0])
        euler = np.zeros(3)
        v_body = ned_to_body(v, euler)
        self.assertTrue(np.allclose(v, v_body))

    def test_circular_orbit(self):
        orb = CircularOrbit(alt_km=400)
        lat_deg, lon_deg, alt_km = orb.position(0)
        self.assertIsInstance(lat_deg, float)
        self.assertIsInstance(lon_deg, float)
        self.assertEqual(alt_km, 400)


if __name__ == "__main__":
    unittest.main()

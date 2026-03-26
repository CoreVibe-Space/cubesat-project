import unittest
import numpy as np
from attitude_dynamics import AttitudeDynamics


class TestAttitudeDynamics(unittest.TestCase):
    def setUp(self):
        self.ad = AttitudeDynamics(ixx=0.01, iyy=0.01, izz=0.02)

    def test_initial_state(self):
        self.assertTrue(np.allclose(self.ad.state.euler, [0.0, 0.0, 0.0]))
        self.assertTrue(np.allclose(self.ad.state.angular_rates, [0.0, 0.0, 0.0]))

    def test_step_no_torque(self):
        self.ad.reset()
        self.ad.step(np.zeros(3), 1.0)
        self.assertTrue(np.allclose(self.ad.state.euler, [0.0, 0.0, 0.0]))
        self.assertTrue(np.allclose(self.ad.state.angular_rates, [0.0, 0.0, 0.0]))

    def test_step_with_torque(self):
        self.ad.reset()
        torque = np.array([0.001, 0.0, 0.0])
        self.ad.step(torque, 0.1)
        self.assertEqual(self.ad.state.euler.shape, (3,))
        self.assertEqual(self.ad.state.angular_rates.shape, (3,))


if __name__ == "__main__":
    unittest.main()

import unittest
import time
import numpy as np
from hil_simulator import SCENARIOS, gravity_gradient_torque, random_disturbance, HILSimulator
from hil_interface import HILInterface


class TestHILSimulator(unittest.TestCase):
    def test_scenarios_exist(self):
        for key in ["detumble", "step", "momentum_sat", "zero"]:
            self.assertIn(key, SCENARIOS)
            self.assertIn("euler_deg", SCENARIOS[key])
            self.assertIn("rates_deg_s", SCENARIOS[key])

    def test_gravity_gradient_torque_zero_euler(self):
        inertia = np.array([0.002, 0.002, 0.002])
        torque = gravity_gradient_torque(np.zeros(3), inertia, 400.0)
        self.assertTrue(np.allclose(torque, np.zeros(3), atol=1e-12))

    def test_random_disturbance_shape(self):
        d = random_disturbance()
        self.assertEqual(d.shape, (3,))

    def test_hil_simulator_step_updates_state(self):
        hil = HILInterface(stub=True)
        hil.start()
        hil.set_stub_torque([0.0005, -0.0003, 0.0001], [0.05, 0.0, -0.02])
        time.sleep(0.05)

        try:
            sim = HILSimulator(
                hil=hil, scenario="zero", duration_s=1.0, log_file=None, verbose=False
            )
            initial_euler = sim.dynamics.euler_deg.copy()
            sim._step()
            self.assertNotEqual(sim._loop_count, 0)
            self.assertGreater(sim.t, 0.0)
            self.assertFalse(np.allclose(sim.dynamics.euler_deg, initial_euler))
        finally:
            hil.stop()

    def test_hil_simulator_run_for_duration(self):
        hil = HILInterface(stub=True)
        sim = HILSimulator(hil=hil, scenario="zero", duration_s=0.2, log_file=None, verbose=False)

        try:
            sim.run()
            self.assertGreaterEqual(sim.t, 0.2)
            self.assertFalse(sim._running)
            stats = hil.stats()
            self.assertGreaterEqual(stats["rx_packets"], 1)
        finally:
            hil.stop()


if __name__ == "__main__":
    unittest.main()

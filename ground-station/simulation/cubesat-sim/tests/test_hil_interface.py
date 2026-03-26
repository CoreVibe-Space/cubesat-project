import unittest
import time
import numpy as np
from hil_interface import HILInterface, list_serial_ports


class TestHILInterface(unittest.TestCase):
    def test_stub_mode(self):
        hi = HILInterface(stub=True)
        hi.start()
        hi.set_stub_torque([0.0005, -0.0003, 0.0001], [0.05, 0.0, -0.02])
        time.sleep(0.1)
        cmd = hi.get_commands()
        hi.stop()

        self.assertTrue(cmd.valid)
        self.assertTrue(np.allclose(cmd.rw_torque, [0.0005, -0.0003, 0.0001], atol=1e-7))
        self.assertTrue(np.allclose(cmd.mtq_dipole, [0.05, 0.0, -0.02], atol=1e-7))

    def test_list_serial_ports_stub(self):
        ports = list_serial_ports()
        self.assertIsInstance(ports, list)


if __name__ == "__main__":
    unittest.main()

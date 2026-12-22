import os
import json
import tempfile
import unittest
import numpy as np
import matplotlib

matplotlib.use("Agg")
from plot_telemetry import load_log, plot


class TestPlotTelemetry(unittest.TestCase):
    def test_load_log_and_plot_generates_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "teslog.jsonl")
            record = {
                "t": 0.0,
                "euler_deg": [0.0, 0.0, 0.0],
                "rates_deg_s": [0.0, 0.0, 0.0],
                "rw_torque_Nm": [0.0, 0.0, 0.0],
                "mtq_dipole_Am2": [0.0, 0.0, 0.0],
                "B_body_nT": [10000.0, 0.0, 0.0],
                "lat": 0.0,
                "lon": 0.0,
            }
            with open(path, "w") as f:
                f.write(json.dumps(record) + "\n")
                f.write(json.dumps({**record, "t": 1.0, "euler_deg": [1.0, 1.0, 1.0]}) + "\n")

            data = load_log(path)
            self.assertIn("t", data)
            self.assertEqual(data["t"].shape, (2,))

            output_file_stem = "test_plot"
            expected_png = output_file_stem + "_plots.png"
            if os.path.exists(expected_png):
                os.remove(expected_png)

            plot(data, title=output_file_stem)
            self.assertTrue(os.path.exists(expected_png))
            os.remove(expected_png)


if __name__ == "__main__":
    unittest.main()

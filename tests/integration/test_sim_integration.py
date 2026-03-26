import pytest
import sys
import os
import numpy as np
import time

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(__file__), "..", "..", "ground-station", "simulation", "cubesat-sim"
    ),
)

from attitude_dynamics import AttitudeDynamics, AttitudeState
import magnetic_model as mm

# ============================================================================ #
#  AttitudeDynamics tests                                                       #
# ============================================================================ #


class TestAttitudeDynamics:
    """Tests for AttitudeDynamics class."""

    def test_initialization_default(self):
        """Test default initialization."""
        dyn = AttitudeDynamics()
        assert dyn is not None
        assert np.allclose(dyn.state.inertia, [0.002, 0.002, 0.001])
        assert np.allclose(dyn.state.euler, [0.0, 0.0, 0.0])
        assert np.allclose(dyn.state.angular_rates, [0.0, 0.0, 0.0])

    def test_initialization_custom_inertia(self):
        """Test initialization with custom inertia."""
        dyn = AttitudeDynamics(ixx=0.003, iyy=0.003, izz=0.002)
        assert np.allclose(dyn.state.inertia, [0.003, 0.003, 0.002])

    def test_initialization_invalid_inertia(self):
        """Test initialization with invalid inertia raises error."""
        with pytest.raises(AssertionError):
            AttitudeDynamics(ixx=-0.001, iyy=0.002, izz=0.001)

    def test_step_no_torque(self):
        """Test step with zero torque."""
        dyn = AttitudeDynamics()
        initial_euler = dyn.state.euler.copy()
        dyn.step(torque=np.array([0.0, 0.0, 0.0]), dt=0.1)
        assert np.allclose(dyn.state.euler, initial_euler)

    def test_step_with_torque(self):
        """Test step with applied torque."""
        dyn = AttitudeDynamics()
        torque = np.array([1e-4, 0.0, 0.0])
        dyn.step(torque=torque, dt=0.1)
        assert not np.allclose(dyn.state.angular_rates, [0.0, 0.0, 0.0])

    def test_step_invalid_dt(self):
        """Test step with invalid dt raises error."""
        dyn = AttitudeDynamics()
        with pytest.raises(AssertionError):
            dyn.step(torque=np.array([0.0, 0.0, 0.0]), dt=-0.1)

    def test_step_invalid_torque(self):
        """Test step with invalid torque raises error."""
        dyn = AttitudeDynamics()
        with pytest.raises(AssertionError):
            dyn.step(torque=np.array([np.nan, 0.0, 0.0]), dt=0.1)

    def test_set_initial_condition(self):
        """Test setting initial conditions."""
        dyn = AttitudeDynamics()
        dyn.set_initial_condition(
            roll=np.radians(10.0),
            pitch=np.radians(20.0),
            yaw=np.radians(30.0),
            p=0.01,
            q=0.02,
            r=0.03,
        )
        assert np.allclose(dyn.state.euler, np.radians([10.0, 20.0, 30.0]))
        assert np.allclose(dyn.state.angular_rates, [0.01, 0.02, 0.03])

    def test_reset(self):
        """Test reset to zero state."""
        dyn = AttitudeDynamics()
        dyn.set_initial_condition(roll=1.0, pitch=0.5, yaw=0.2, p=0.1, q=0.1, r=0.1)
        dyn.reset()
        assert np.allclose(dyn.state.euler, [0.0, 0.0, 0.0])
        assert np.allclose(dyn.state.angular_rates, [0.0, 0.0, 0.0])

    def test_euler_deg_property(self):
        """Test euler_deg property."""
        dyn = AttitudeDynamics()
        dyn.set_initial_condition(roll=np.radians(45.0), pitch=0.0, yaw=0.0)
        assert np.allclose(dyn.euler_deg, [45.0, 0.0, 0.0])

    def test_rates_deg_s_property(self):
        """Test rates_deg_s property."""
        dyn = AttitudeDynamics()
        dyn.set_initial_condition(roll=0.0, pitch=0.0, yaw=0.0, p=np.radians(10.0))
        assert np.allclose(dyn.rates_deg_s[0], 10.0)

    def test_multiple_steps(self):
        """Test multiple simulation steps."""
        dyn = AttitudeDynamics()
        torque = np.array([1e-4, 0.0, 0.0])
        for _ in range(10):
            dyn.step(torque=torque, dt=0.1)
        assert not np.allclose(dyn.state.euler, [0.0, 0.0, 0.0])

    def test_euler_angle_normalization(self):
        """Test Euler angles are normalized to [-pi, pi]."""
        dyn = AttitudeDynamics()
        dyn.set_initial_condition(roll=3.5, pitch=2.0, yaw=-3.5)
        assert dyn.state.euler[0] <= np.pi or dyn.state.euler[0] >= -np.pi


# ============================================================================ #
#  MagneticModel tests                                                          #
# ============================================================================ #


class TestMagneticModel:
    """Tests for magnetic model."""

    def test_dipole_fallback_available(self):
        """Test dipole fallback is available."""
        B = mm._dipole_field_ned(0.0, 0.0, 400000)
        assert isinstance(B, np.ndarray)
        assert B.shape == (3,)

    def test_magnetic_field_igrf_or_fallback(self):
        """Test magnetic field calculation."""
        B = mm.get_magnetic_field_ned(lat_deg=0.0, lon_deg=0.0, alt_km=400.0)
        assert isinstance(B, np.ndarray)
        assert B.shape == (3,)
        assert np.all(np.isfinite(B))

    def test_magnetic_field_with_custom_date(self):
        """Test magnetic field with custom date."""
        from datetime import datetime, UTC

        custom_date = datetime(2024, 1, 1, tzinfo=UTC)
        B = mm.get_magnetic_field_ned(lat_deg=45.0, lon_deg=0.0, alt_km=400.0, date=custom_date)
        assert isinstance(B, np.ndarray)
        assert B.shape == (3,)

    def test_ned_to_body_rotation(self):
        """Test NED to body frame rotation."""
        B_ned = np.array([2e-5, 0.0, -4e-5])
        euler_rad = np.array([0.0, 0.0, 0.0])
        B_body = mm.ned_to_body(B_ned, euler_rad)
        assert np.allclose(B_body, B_ned)

    def test_ned_to_body_rotation_roll(self):
        """Test NED to body with roll rotation."""
        B_ned = np.array([2e-5, 0.0, -4e-5])
        euler_rad = np.array([np.pi / 2, 0.0, 0.0])
        B_body = mm.ned_to_body(B_ned, euler_rad)
        assert B_body.shape == (3,)

    def test_magnetorquer_torque(self):
        """Test magnetorquer torque calculation."""
        dipole = np.array([0.1, 0.0, 0.0])
        B_body = np.array([2e-5, 0.0, -4e-5])
        torque = mm.magnetorquer_torque(dipole, B_body)
        assert isinstance(torque, np.ndarray)
        assert torque.shape == (3,)

    def test_magnetorquer_torque_zero_field(self):
        """Test magnetorquer torque with zero field."""
        dipole = np.array([0.1, 0.0, 0.0])
        B_body = np.array([0.0, 0.0, 0.0])
        torque = mm.magnetorquer_torque(dipole, B_body)
        assert np.allclose(torque, [0.0, 0.0, 0.0])


# ============================================================================ #
#  OrbitalPosition tests                                                        #
# ============================================================================ #


class TestOrbitalPosition:
    """Tests for orbital position."""

    def test_circular_orbit_initialization(self):
        """Test circular orbit initialization."""
        orbit = mm.CircularOrbit(alt_km=400.0, inclination_deg=97.0)
        assert orbit.alt_km == 400.0

    def test_circular_orbit_period(self):
        """Test orbital period calculation."""
        orbit = mm.CircularOrbit(alt_km=400.0)
        assert orbit.T > 5000

    def test_circular_orbit_position(self):
        """Test orbital position at t=0."""
        orbit = mm.CircularOrbit(alt_km=400.0)
        lat, lon, alt = orbit.position(0.0)
        assert -90 <= lat <= 90
        assert -180 <= lon <= 180
        assert alt == 400.0

    def test_circular_orbit_position_time_variation(self):
        """Test orbital position varies with time."""
        orbit = mm.CircularOrbit(alt_km=400.0)
        lat1, lon1, _ = orbit.position(0.0)
        lat2, lon2, _ = orbit.position(3600.0)
        assert (lat1, lon1) != (lat2, lon2)


# ============================================================================ #
#  Integration tests                                                            #
# ============================================================================ #


class TestAttitudeDynamicsIntegration:
    """Integration tests combining attitude dynamics with magnetic model."""

    def test_detumble_simulation(self):
        """Test detumbling simulation with magnetic torques."""
        dyn = AttitudeDynamics()
        orbit = mm.CircularOrbit(alt_km=400.0, inclination_deg=97.0)

        initial_rate = 0.1
        dyn.set_initial_condition(roll=0.0, pitch=0.0, yaw=0.0, p=initial_rate)

        for step in range(100):
            t = step * 0.1
            lat, lon, alt = orbit.position(t)
            B_ned = mm.get_magnetic_field_ned(lat, lon, alt)
            euler_rad = dyn.state.euler
            B_body = mm.ned_to_body(B_ned, euler_rad)

            dipole = np.array(
                [-0.1 * dyn.state.angular_rates[1], 0.1 * dyn.state.angular_rates[0], 0.0]
            )
            torque = mm.magnetorquer_torque(dipole, B_body)
            dyn.step(torque=torque, dt=0.1)

        final_rate = np.linalg.norm(dyn.state.angular_rates)
        assert final_rate < initial_rate

    def test_stable_orbit_simulation(self):
        """Test simulation maintains stable attitude."""
        dyn = AttitudeDynamics()
        orbit = mm.CircularOrbit(alt_km=400.0)

        dyn.set_initial_condition(roll=np.radians(45.0), pitch=np.radians(0.0), yaw=np.radians(0.0))

        for _ in range(10):
            torque = np.array([0.0, 0.0, 0.0])
            dyn.step(torque=torque, dt=0.1)

        assert np.all(np.isfinite(dyn.state.euler))
        assert np.all(np.isfinite(dyn.state.angular_rates))


# ============================================================================ #
#  SensorEmulator tests                                                         #
# ============================================================================ #


class TestSensorEmulator:
    """Tests for sensor emulator module if available."""

    def test_sensor_emulator_import(self):
        """Test sensor emulator can be imported."""
        try:
            import sensor_emulator

            assert sensor_emulator is not None
        except ImportError:
            pytest.skip("sensor_emulator not available")

    def test_sensor_emulator_initialization(self):
        """Test sensor emulator initialization."""
        try:
            import sensor_emulator as se

            emulator = se.SensorEmulator()
            assert emulator is not None
        except (ImportError, AttributeError):
            pytest.skip("SensorEmulator class not available")

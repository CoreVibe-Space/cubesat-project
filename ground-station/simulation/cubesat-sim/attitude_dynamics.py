"""
attitude_dynamics.py
Port of src/dynamics/attitude_dynamics.c — RK2 integration (Phase 4 upgrade).

Matches exactly:
  attitude_dynamics_init()  →  AttitudeDynamics.__init__()
  attitude_dynamics_step()  →  AttitudeDynamics.step()

Units:
  euler         [rad]    roll, pitch, yaw
  angular_rates [rad/s]  p, q, r
  inertia       [kg·m²]  Ixx, Iyy, Izz
  torque        [N·m]
"""

import numpy as np
from dataclasses import dataclass, field


@dataclass
class AttitudeState:
    euler: np.ndarray = field(default_factory=lambda: np.zeros(3))
    angular_rates: np.ndarray = field(default_factory=lambda: np.zeros(3))
    inertia: np.ndarray = field(default_factory=lambda: np.array([0.002, 0.002, 0.001]))


def _normalize_angle(angle: float) -> float:
    """Normalize angle to [-pi, pi] — matches attitude_control.c error normalization."""
    while angle > np.pi:
        angle -= 2 * np.pi
    while angle < -np.pi:
        angle += 2 * np.pi
    return angle


def _euler_derivatives(state: AttitudeState, torque: np.ndarray):
    """
    Rigid body rotational dynamics (Euler equations).
    alpha_i = (torque_i - cross_terms) / I_i
    Returns (d_euler/dt, d_omega/dt).
    """
    p, q, r = state.angular_rates
    Ixx, Iyy, Izz = state.inertia

    # Euler's equations for a rigid body
    alpha = np.array(
        [
            (torque[0] - (Izz - Iyy) * q * r) / Ixx,
            (torque[1] - (Ixx - Izz) * p * r) / Iyy,
            (torque[2] - (Iyy - Ixx) * p * q) / Izz,
        ]
    )

    # Kinematic equations (small angle valid for CubeSat nadir-pointing)
    # Full version; matches upgrade path to quaternions in Phase 5
    d_euler = np.array(
        [
            p + (q * np.sin(state.euler[0]) + r * np.cos(state.euler[0])) * np.tan(state.euler[1]),
            q * np.cos(state.euler[0]) - r * np.sin(state.euler[0]),
            (q * np.sin(state.euler[0]) + r * np.cos(state.euler[0]))
            / (np.cos(state.euler[1]) + 1e-12),
        ]
    )

    return d_euler, alpha


class AttitudeDynamics:
    """
    Rigid body attitude dynamics — RK2 (midpoint method).
    Direct port of attitude_dynamics.c / attitude_dynamics_step() with RK2 upgrade.

    Usage:
        dyn = AttitudeDynamics(ixx=0.002, iyy=0.002, izz=0.001)
        dyn.step(torque=np.array([0.0, 0.001, 0.0]), dt=0.05)
        print(dyn.state.euler)
    """

    def __init__(self, ixx: float = 0.002, iyy: float = 0.002, izz: float = 0.001):
        """
        Matches attitude_dynamics_init(state, ixx, iyy, izz).
        Default inertia: 1U CubeSat ~10×10×10 cm, ~1 kg.
        """
        assert ixx > 0 and iyy > 0 and izz > 0, "Inertia values must be positive"
        self.state = AttitudeState(inertia=np.array([ixx, iyy, izz]))

    def step(self, torque: np.ndarray, dt: float):
        """
        RK2 (midpoint) integration — matches Phase 4 upgrade in attitude_dynamics.c.
        torque: np.array([roll, pitch, yaw]) [N·m]
        dt: time step [s]
        """
        assert dt > 0, "dt must be positive"
        assert np.all(np.isfinite(torque)), "Torque must be finite"

        s = self.state

        # --- RK2 Stage 1: evaluate at t ---
        d_euler_1, d_omega_1 = _euler_derivatives(s, torque)

        # --- RK2 Stage 2: evaluate at t + dt/2 (midpoint) ---
        s_mid = AttitudeState(
            euler=s.euler + d_euler_1 * (dt / 2),
            angular_rates=s.angular_rates + d_omega_1 * (dt / 2),
            inertia=s.inertia,
        )
        d_euler_2, d_omega_2 = _euler_derivatives(s_mid, torque)

        # --- Final update ---
        s.euler += d_euler_2 * dt
        s.angular_rates += d_omega_2 * dt

        # Normalize yaw and pitch to [-pi, pi]
        s.euler[0] = _normalize_angle(s.euler[0])
        s.euler[1] = _normalize_angle(s.euler[1])
        s.euler[2] = _normalize_angle(s.euler[2])

    def set_initial_condition(
        self, roll: float, pitch: float, yaw: float, p: float = 0.0, q: float = 0.0, r: float = 0.0
    ):
        """Set initial attitude and rates for a test scenario."""
        self.state.euler = np.array([roll, pitch, yaw])
        self.state.angular_rates = np.array([p, q, r])

    def reset(self):
        """Reset to zero attitude and rates."""
        self.state.euler = np.zeros(3)
        self.state.angular_rates = np.zeros(3)

    @property
    def euler_deg(self) -> np.ndarray:
        """Convenience: Euler angles in degrees."""
        return np.degrees(self.state.euler)

    @property
    def rates_deg_s(self) -> np.ndarray:
        """Convenience: angular rates in deg/s."""
        return np.degrees(self.state.angular_rates)

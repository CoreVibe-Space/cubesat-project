"""
CubeSat 3D Visualizer using Matplotlib.

Provides 3D visualization of a CubeSat in orbit around Earth
with real-time position and orientation updates.
"""

from __future__ import annotations

import math
import threading
from typing import Callable, Optional, Tuple
from dataclasses import dataclass, field

import numpy as np

try:
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d import Axes3D
    import matplotlib

    matplotlib.use("macosx")
    VISUALIZER_AVAILABLE = True
except ImportError:
    VISUALIZER_AVAILABLE = False

import os


@dataclass
class OrbitalElements:
    period: float = 0.0
    eccentricity: float = 0.0
    semi_major_axis: float = 0.0
    inclination: float = 0.0
    altitude: float = 0.0
    velocity: float = 0.0


def _generate_continent_mask(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """
    Generate procedural continent mask using layered sine waves.
    Returns values 0-1 where 1 = land, 0 = ocean.
    """
    lat = np.pi / 2 - v
    lon = u

    mask = np.zeros_like(u)

    mask += 0.5 * np.sin(lat * 2 + lon * 1.5) * np.cos(lat * 1.2 + lon * 0.8)
    mask += 0.4 * np.sin(lat * 3 + lon * 2) * np.cos(lat * 2 + lon * 1.5)
    mask += 0.3 * np.sin(lat * 4 + lon * 2.5) * np.cos(lat * 3 + lon * 2)
    mask += 0.25 * np.sin(lat * 5 + lon * 3) * np.cos(lat * 4 + lon * 2.5)
    mask += 0.2 * np.sin(lat * 6 + lon * 3.5) * np.cos(lat * 5 + lon * 3)
    mask += 0.15 * np.sin(lat * 7 + lon * 4) * np.cos(lat * 6 + lon * 4)

    mask += 0.3 * np.sin(lon * 4 + lat * 2)
    mask += 0.2 * np.cos(lon * 5 - lat * 3)

    polar_mask = np.maximum(0, np.abs(lat) / (np.pi / 2) - 0.7) / 0.3
    mask = mask * (1 - polar_mask)

    mask = (mask - mask.min()) / (mask.max() - mask.min())

    continent_threshold = 0.55
    land = (mask > continent_threshold).astype(float)

    land = np.clip(land + 0.15 * np.random.rand(*land.shape), 0, 1)

    return land


def _compute_day_night_shading(u: np.ndarray, v: np.ndarray, sun_lon: float = 0.0) -> np.ndarray:
    """
    Compute day/night terminator shading.
    sun_lon is the longitude of the subsolar point.
    Returns brightness 0-1 (0=night, 1=day).
    """
    lon = u - math.radians(sun_lon)

    terminator_width = 0.3
    terminator = 1.0 / (1.0 + np.exp(-np.cos(lon) / terminator_width))

    return np.clip(terminator, 0.1, 1.0)


class CubeSatVisualizer:
    """
    3D visualization of a CubeSat using Matplotlib.

    Features:
        - Smooth camera following
        - Manual rotation with keyboard (arrow keys)
        - Adaptive zoom based on orbit altitude
        - Orbital elements display (period, eccentricity, etc.)
    """

    EARTH_RADIUS = 6371000.0
    SATELLITE_SIZE = 0.1
    MU = 3.986004418e14

    def __init__(
        self, offscreen: bool = False, smooth_camera: float = 0.08, auto_zoom: bool = True
    ):
        """
        Initialize the visualizer.

        Args:
            offscreen: If True, run without display
            smooth_camera: Camera smoothing factor (0-1, lower = smoother)
            auto_zoom: If True, zoom adapts to orbit height
        """
        self._offscreen = offscreen
        self._fig = None
        self._ax = None
        self._open = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

        self._current_position: Tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._current_euler: Tuple[float, float, float] = (0.0, 0.0, 0.0)

        self._smooth_camera = smooth_camera
        self._auto_zoom = auto_zoom
        self._manual_rotation = False
        self._manual_elevation = 25
        self._manual_azimuth = 45
        self._camera_distance = 35e6
        self._target_camera_pos = np.array([0.0, 0.0, 0.0])
        self._current_camera_pos = np.array([20e6, 20e6, 15e6])

        self._orbital_elements = OrbitalElements()
        self._kepler_period = 0.0
        self._orbit_start_alt = None

        # Load Earth texture image
        self.earth_image_path = os.path.join(
            os.path.dirname(__file__), "../../../microservices/static/Earth.jpg"
        )
        try:
            self.earth_image = plt.imread(self.earth_image_path)
        except Exception as e:
            print(f"Could not load Earth image: {e}")
            self.earth_image = None  # type: ignore[assignment]

        plt.ion()
        self._init_plot()
        self._setup_key_events()

    def _init_plot(self):
        """Initialize the matplotlib plot."""
        self._fig = plt.figure(figsize=(12, 9))
        self._ax = self._fig.add_subplot(111, projection="3d")

        self._ax.set_facecolor("#050510")

        u = np.linspace(0, 2 * np.pi, 64)
        v = np.linspace(0, np.pi, 32)
        u_grid, v_grid = np.meshgrid(u, v)

        x = self.EARTH_RADIUS * np.outer(np.cos(u), np.sin(v))
        y = self.EARTH_RADIUS * np.outer(np.sin(u), np.sin(v))
        z = self.EARTH_RADIUS * np.outer(np.ones(np.size(u)), np.cos(v))

        land_mask = _generate_continent_mask(u_grid, v_grid)
        land_mask = land_mask.T

        base_ocean = np.array([26.0, 82.0, 118.0]) / 255.0
        land_green = np.array([34.0, 139.0, 34.0]) / 255.0
        land_brown = np.array([139.0, 90.0, 43.0]) / 255.0
        ice_white = np.array([240.0, 240.0, 245.0]) / 255.0

        earth_color = np.zeros((*x.shape, 3))

        if self.earth_image is not None:
            img_h, img_w = self.earth_image.shape[:2]
            for i in range(x.shape[0]):
                for j in range(x.shape[1]):
                    lat_deg = 90 - np.degrees(v[j])
                    lon_deg = np.degrees(u[i])
                    img_row = int(np.clip((90 - lat_deg) / 180 * img_h, 0, img_h - 1))
                    img_col = int(np.clip((lon_deg % 360) / 360 * img_w, 0, img_w - 1))
                    earth_color[i, j] = self.earth_image[img_row, img_col][:3]
        else:
            land_color_mix = land_mask * 0.7
            land_color = (
                np.outer(1 - land_color_mix.flatten(), land_green)
                + np.outer(land_color_mix.flatten(), land_brown)
            ).reshape((*land_color_mix.shape, 3))

            lat_grid = np.pi / 2 - v_grid.T
            polar = np.abs(lat_grid) / (np.pi / 2)
            ice_factor = np.maximum(0, polar - 0.7) / 0.3
            land_color = (
                land_color * (1 - ice_factor[:, :, np.newaxis])
                + ice_white * ice_factor[:, :, np.newaxis]
            )

            for i in range(x.shape[0]):
                for j in range(x.shape[1]):
                    if land_mask[i, j] > 0.5:
                        earth_color[i, j] = land_color[i, j]
                    else:
                        earth_color[i, j] = base_ocean

        light_dir = np.array([0.5, 0.3, 1.0])
        light_dir = light_dir / np.linalg.norm(light_dir)

        x_norm = x / self.EARTH_RADIUS
        y_norm = y / self.EARTH_RADIUS
        z_norm = z / self.EARTH_RADIUS

        dot_product = x_norm * light_dir[0] + y_norm * light_dir[1] + z_norm * light_dir[2]
        shading = np.clip(dot_product * 0.5 + 0.5, 0.2, 1.0)

        ambient = 0.15
        diffuse = 0.75
        earth_lit = earth_color * (ambient + diffuse * shading[:, :, np.newaxis])

        earth_lit = np.clip(earth_lit, 0, 1)

        self._ax.plot_surface(x, y, z, facecolors=earth_lit, alpha=1.0, shade=False)

        atmosphere_u = np.linspace(0, 2 * np.pi, 48)
        atmosphere_v = np.linspace(0, np.pi, 24)
        atmo_x = (self.EARTH_RADIUS * 1.02) * np.outer(np.cos(atmosphere_u), np.sin(atmosphere_v))
        atmo_y = (self.EARTH_RADIUS * 1.02) * np.outer(np.sin(atmosphere_u), np.sin(atmosphere_v))
        atmo_z = (self.EARTH_RADIUS * 1.02) * np.outer(
            np.ones(np.size(atmosphere_u)), np.cos(atmosphere_v)
        )

        self._ax.plot_surface(atmo_x, atmo_y, atmo_z, color="#5599ff", alpha=0.12, shade=False)

        atmo_x_outer = (self.EARTH_RADIUS * 1.06) * np.outer(
            np.cos(atmosphere_u), np.sin(atmosphere_v)
        )
        atmo_y_outer = (self.EARTH_RADIUS * 1.06) * np.outer(
            np.sin(atmosphere_u), np.sin(atmosphere_v)
        )
        atmo_z_outer = (self.EARTH_RADIUS * 1.06) * np.outer(
            np.ones(np.size(atmosphere_u)), np.cos(atmosphere_v)
        )
        self._ax.plot_surface(
            atmo_x_outer, atmo_y_outer, atmo_z_outer, color="#88ccff", alpha=0.06, shade=False
        )

        self._ax.plot_surface(
            x * 1.005, y * 1.005, z * 1.005, color="#88ddff", alpha=0.08, shade=False
        )

        for lat in range(-60, 90, 30):
            lat_r = math.radians(lat)
            lon_range = np.linspace(-180, 180, 100)
            x_line = []
            y_line = []
            z_line = []
            for lon in lon_range:
                lon_r = math.radians(lon)
                x_line.append(self.EARTH_RADIUS * 1.001 * math.cos(lat_r) * math.cos(lon_r))
                y_line.append(self.EARTH_RADIUS * 1.001 * math.cos(lat_r) * math.sin(lon_r))
                z_line.append(self.EARTH_RADIUS * 1.001 * math.sin(lat_r))
            self._ax.plot(x_line, y_line, z_line, "gray", alpha=0.3, linewidth=0.5)

        for lon in range(-150, 180, 30):
            lon_r = math.radians(lon)
            lat_range = np.linspace(-80, 80, 80)
            x_line = []
            y_line = []
            z_line = []
            for lat in lat_range:
                lat_r = math.radians(lat)
                x_line.append(self.EARTH_RADIUS * 1.001 * math.cos(lat_r) * math.cos(lon_r))
                y_line.append(self.EARTH_RADIUS * 1.001 * math.cos(lat_r) * math.sin(lon_r))
                z_line.append(self.EARTH_RADIUS * 1.001 * math.sin(lat_r))
            self._ax.plot(x_line, y_line, z_line, "gray", alpha=0.2, linewidth=0.5)

        n_stars = 500
        phi = np.random.uniform(0, 2 * np.pi, n_stars)
        theta = np.arccos(2 * np.random.uniform(0, 1, n_stars) - 1)
        r = 100 * self.EARTH_RADIUS
        x_stars = r * np.sin(theta) * np.cos(phi)
        y_stars = r * np.sin(theta) * np.sin(phi)
        z_stars = r * np.cos(theta)
        self._ax.scatter(x_stars, y_stars, z_stars, c="white", s=0.5, alpha=0.6)

        self._orbit_trail_x = []
        self._orbit_trail_y = []
        self._orbit_trail_z = []
        self._max_trail_points = 500

        (self._orbit_trail,) = self._ax.plot(
            [], [], [], "-", color="#00ff88", linewidth=4, alpha=0.9, label="Orbit"
        )

        self._satellite_label = self._ax.text(0, 0, 0, "CubeSat", color="white", fontsize=10)

        self._cube_lines = []
        for _ in range(12):
            (line,) = self._ax.plot(
                [], [], [], "-", color="#00ffff", linewidth=2, alpha=0.9, zorder=10
            )
            self._cube_lines.append(line)

        (self._satellite_x,) = self._ax.plot(
            [], [], [], "r-", linewidth=3.5, label="X (roll)", zorder=10
        )
        (self._satellite_y,) = self._ax.plot(
            [], [], [], "g-", linewidth=3.5, label="Y (pitch)", zorder=10
        )
        (self._satellite_z,) = self._ax.plot(
            [], [], [], "b-", linewidth=3.5, label="Z (yaw)", zorder=10
        )

        self._label_x = self._ax.text(0, 0, 0, "X+", color="red", fontsize=10, fontweight="bold")
        self._label_y = self._ax.text(0, 0, 0, "Y+", color="green", fontsize=10, fontweight="bold")
        self._label_z = self._ax.text(0, 0, 0, "Z+", color="blue", fontsize=10, fontweight="bold")

        (self._mag_vector,) = self._ax.plot(
            [], [], [], "c-", linewidth=3, alpha=0.95, label="B-field", zorder=10
        )
        (self._mtq_vector,) = self._ax.plot(
            [], [], [], "m-", linewidth=3, alpha=0.95, label="MTQ", zorder=10
        )
        (self._velocity_vector,) = self._ax.plot(
            [], [], [], "y-", linewidth=2, alpha=0.7, label="Velocity", zorder=10
        )

        self._ax.set_xlim([-30e6, 30e6])
        self._ax.set_ylim([-30e6, 30e6])
        self._ax.set_zlim([-30e6, 30e6])
        self._ax.set_xlabel("X (m)")
        self._ax.set_ylabel("Y (m)")
        self._ax.set_zlabel("Z (m)")
        self._ax.set_title("CubeSat HIL - 3D Visualization")

        self._ax.legend(loc="upper left", fontsize="small")

        plt.tight_layout()
        self._fig.canvas.draw()
        plt.draw()

    def _setup_key_events(self):
        """Setup keyboard event handlers for manual camera control."""

        def on_key(event):
            if event.key == "left":
                self._manual_azimuth -= 5
                self._manual_rotation = True
            elif event.key == "right":
                self._manual_azimuth += 5
                self._manual_rotation = True
            elif event.key == "up":
                self._manual_elevation = min(89, self._manual_elevation + 5)
                self._manual_rotation = True
            elif event.key == "down":
                self._manual_elevation = max(-89, self._manual_elevation - 5)
                self._manual_rotation = True
            elif event.key == "r":
                self._manual_rotation = False
                self._manual_elevation = 25
                self._manual_azimuth = 45
            elif event.key in ["+", "="]:
                self._camera_distance = max(self.EARTH_RADIUS * 0.5, self._camera_distance * 0.9)
            elif event.key == "-":
                self._camera_distance = min(self.EARTH_RADIUS * 100, self._camera_distance * 1.1)
            elif event.key == "0":
                self._camera_distance = 35e6
                self._manual_rotation = False

        self._fig.canvas.mpl_connect("key_press_event", on_key)

    def _calculate_orbital_elements(self, sat_pos: Tuple[float, float, float]):
        """Calculate and update orbital elements from position."""
        r = math.sqrt(sat_pos[0] ** 2 + sat_pos[1] ** 2 + sat_pos[2] ** 2)
        alt = r - self.EARTH_RADIUS

        if self._orbit_start_alt is None:
            self._orbit_start_alt = alt  # type: ignore[assignment]

        semi_major_axis = self.EARTH_RADIUS + alt
        if semi_major_axis > 0:
            self._kepler_period = 2 * math.pi * math.sqrt(semi_major_axis**3 / self.MU)

        v_orbit = math.sqrt(self.MU / r)

        self._orbital_elements.altitude = alt
        self._orbital_elements.period = self._kepler_period
        self._orbital_elements.velocity = v_orbit
        self._orbital_elements.semi_major_axis = semi_major_axis

        inclination = math.degrees(math.asin(abs(sat_pos[2]) / r)) if r > 0 else 0
        self._orbital_elements.inclination = inclination

    def _format_time(self, seconds: float) -> str:
        """Format time in seconds to human readable string."""
        if seconds < 60:
            return f"{seconds:.0f}s"
        elif seconds < 3600:
            return f"{seconds/60:.1f}min"
        elif seconds < 86400:
            return f"{seconds/3600:.1f}h"
        else:
            return f"{seconds/86400:.1f}d"

    def _latlonalt_to_eci(self, lat: float, lon: float, alt: float) -> Tuple[float, float, float]:
        """Convert lat/lon/alt to ECI coordinates."""
        r = self.EARTH_RADIUS + alt
        lat_rad = math.radians(lat)
        lon_rad = math.radians(lon)

        x = r * math.cos(lat_rad) * math.cos(lon_rad)
        y = r * math.cos(lat_rad) * math.sin(lon_rad)
        z = r * math.sin(lat_rad)

        return (x, y, z)

    def _euler_to_rotation_matrix(self, roll: float, pitch: float, yaw: float) -> np.ndarray:
        """Convert Euler angles to rotation matrix."""
        roll_r = math.radians(roll)
        pitch_r = math.radians(pitch)
        yaw_r = math.radians(yaw)

        R_roll = np.array(
            [
                [1, 0, 0],
                [0, math.cos(roll_r), -math.sin(roll_r)],
                [0, math.sin(roll_r), math.cos(roll_r)],
            ]
        )
        R_pitch = np.array(
            [
                [math.cos(pitch_r), 0, math.sin(pitch_r)],
                [0, 1, 0],
                [-math.sin(pitch_r), 0, math.cos(pitch_r)],
            ]
        )
        R_yaw = np.array(
            [
                [math.cos(yaw_r), -math.sin(yaw_r), 0],
                [math.sin(yaw_r), math.cos(yaw_r), 0],
                [0, 0, 1],
            ]
        )

        return R_yaw @ R_pitch @ R_roll

    def update(
        self,
        position: Tuple[float, float, float],
        quaternion: Optional[Tuple[float, float, float, float]] = None,
        euler_deg: Optional[Tuple[float, float, float]] = None,
        mtq_moment: Tuple[float, float, float] = (0, 0, 0),
        rw_speed: Tuple[float, float, float] = (0, 0, 0),
    ):
        """Update visualization with new data."""
        if not self._open or self._ax is None:
            return

        self._current_position = position
        lat, lon, alt = position

        if euler_deg is not None:
            roll, pitch, yaw = euler_deg
        else:
            roll, pitch, yaw = 0, 0, 0

        self._current_euler = (roll, pitch, yaw)

        sat_pos = self._latlonalt_to_eci(lat, lon, alt)

        self._orbit_trail_x.append(sat_pos[0])
        self._orbit_trail_y.append(sat_pos[1])
        self._orbit_trail_z.append(sat_pos[2])

        if len(self._orbit_trail_x) > self._max_trail_points:
            self._orbit_trail_x.pop(0)
            self._orbit_trail_y.pop(0)
            self._orbit_trail_z.pop(0)

        self._orbit_trail.set_data(np.array(self._orbit_trail_x), np.array(self._orbit_trail_y))
        self._orbit_trail.set_3d_properties(np.array(self._orbit_trail_z))

        R = self._euler_to_rotation_matrix(roll, pitch, yaw)

        axis_len = 350000
        x_axis = R @ np.array([axis_len, 0, 0])
        y_axis = R @ np.array([0, axis_len, 0])
        z_axis = R @ np.array([0, 0, axis_len])

        r_sat = math.sqrt(sat_pos[0] ** 2 + sat_pos[1] ** 2 + sat_pos[2] ** 2)
        base_cube_size = 500000
        cube_size = base_cube_size * (1 + (8e6 - r_sat) / 8e6 * 2)
        cube_size = max(300000, min(1500000, cube_size))

        half = cube_size / 2
        cube_vertices = np.array(
            [
                [-half, -half, -half],
                [half, -half, -half],
                [half, half, -half],
                [-half, half, -half],
                [-half, -half, half],
                [half, -half, half],
                [half, half, half],
                [-half, half, half],
            ]
        )
        rotated_vertices = (R @ cube_vertices.T).T + np.array(sat_pos)

        cube_edges = [
            (0, 1),
            (1, 2),
            (2, 3),
            (3, 0),
            (4, 5),
            (5, 6),
            (6, 7),
            (7, 4),
            (0, 4),
            (1, 5),
            (2, 6),
            (3, 7),
        ]

        for i, (start, end) in enumerate(cube_edges):
            self._cube_lines[i].set_data(
                [rotated_vertices[start, 0], rotated_vertices[end, 0]],
                [rotated_vertices[start, 1], rotated_vertices[end, 1]],
            )
            self._cube_lines[i].set_3d_properties(
                [rotated_vertices[start, 2], rotated_vertices[end, 2]]
            )

        mag_field = mtq_moment if mtq_moment != (0, 0, 0) else (24.5, -12.3, 45.1)
        mag_norm = math.sqrt(mag_field[0] ** 2 + mag_field[1] ** 2 + mag_field[2] ** 2)
        if mag_norm > 0:
            mag_len = 250000
            mag_vec = np.array(mag_field) / mag_norm * mag_len
            self._mag_vector.set_data(
                [sat_pos[0], sat_pos[0] + mag_vec[0]], [sat_pos[1], sat_pos[1] + mag_vec[1]]
            )
            self._mag_vector.set_3d_properties([sat_pos[2], sat_pos[2] + mag_vec[2]])

        if mtq_moment != (0, 0, 0):
            mtq_len = 300000
            mtq_vec = (
                np.array(mtq_moment)
                / max(abs(mtq_moment[0]), abs(mtq_moment[1]), abs(mtq_moment[2]), 1e-6)
                * mtq_len
            )
            self._mtq_vector.set_data(
                [sat_pos[0], sat_pos[0] + mtq_vec[0]], [sat_pos[1], sat_pos[1] + mtq_vec[1]]
            )
            self._mtq_vector.set_3d_properties([sat_pos[2], sat_pos[2] + mtq_vec[2]])
        else:
            self._mtq_vector.set_data([], [])
            self._mtq_vector.set_3d_properties([])

        vel_len = 150000
        vel_vec = np.array([0, vel_len, 0])
        self._velocity_vector.set_data(
            [sat_pos[0], sat_pos[0] + vel_vec[0]], [sat_pos[1], sat_pos[1] + vel_vec[1]]
        )
        self._velocity_vector.set_3d_properties([sat_pos[2], sat_pos[2] + vel_vec[2]])

        self._satellite_label._x = sat_pos[0] + 400000
        self._satellite_label._y = sat_pos[1]
        self._satellite_label._z = sat_pos[2]

        self._satellite_x.set_data(
            [sat_pos[0], sat_pos[0] + x_axis[0]], [sat_pos[1], sat_pos[1] + x_axis[1]]
        )
        self._satellite_x.set_3d_properties([sat_pos[2], sat_pos[2] + x_axis[2]])

        self._satellite_y.set_data(
            [sat_pos[0], sat_pos[0] + y_axis[0]], [sat_pos[1], sat_pos[1] + y_axis[1]]
        )
        self._satellite_y.set_3d_properties([sat_pos[2], sat_pos[2] + y_axis[2]])

        self._satellite_z.set_data(
            [sat_pos[0], sat_pos[0] + z_axis[0]], [sat_pos[1], sat_pos[1] + z_axis[1]]
        )
        self._satellite_z.set_3d_properties([sat_pos[2], sat_pos[2] + z_axis[2]])

        label_offset = 450000
        self._label_x._x = sat_pos[0] + x_axis[0] + label_offset * x_axis[0] / axis_len
        self._label_x._y = sat_pos[1] + x_axis[1] + label_offset * x_axis[1] / axis_len
        self._label_x._z = sat_pos[2] + x_axis[2] + label_offset * x_axis[2] / axis_len

        self._label_y._x = sat_pos[0] + y_axis[0] + label_offset * y_axis[0] / axis_len
        self._label_y._y = sat_pos[1] + y_axis[1] + label_offset * y_axis[1] / axis_len
        self._label_y._z = sat_pos[2] + y_axis[2] + label_offset * y_axis[2] / axis_len

        self._label_z._x = sat_pos[0] + z_axis[0] + label_offset * z_axis[0] / axis_len
        self._label_z._y = sat_pos[1] + z_axis[1] + label_offset * z_axis[1] / axis_len
        self._label_z._z = sat_pos[2] + z_axis[2] + label_offset * z_axis[2] / axis_len

        r = math.sqrt(sat_pos[0] ** 2 + sat_pos[1] ** 2 + sat_pos[2] ** 2)
        self._calculate_orbital_elements(sat_pos)

        cam_distance = r * 2.2

        sat_azimuth = math.degrees(math.atan2(sat_pos[1], sat_pos[0]))
        sat_elevation = math.degrees(math.asin(sat_pos[2] / r))

        cam_azimuth = sat_azimuth + 180
        cam_elevation = -sat_elevation * 0.5

        cam_x = r + cam_distance * math.cos(math.radians(cam_elevation)) * math.cos(
            math.radians(cam_azimuth)
        )
        cam_y = r + cam_distance * math.cos(math.radians(cam_elevation)) * math.sin(
            math.radians(cam_azimuth)
        )
        cam_z = cam_distance * math.sin(math.radians(cam_elevation))

        if self._manual_rotation:
            self._ax.view_init(elev=self._manual_elevation, azim=self._manual_azimuth)
        else:
            view_elev = max(10, min(80, 35))
            self._ax.view_init(elev=view_elev, azim=sat_azimuth)

        period_str = self._format_time(self._orbital_elements.period)
        vel_kms = self._orbital_elements.velocity / 1000

        title = (
            f"CubeSat HIL  |  "
            f"Lat: {lat:6.1f}°  Lon: {lon:7.1f}°  Alt: {alt/1000:6.0f}km  |  "
            f"Period: {period_str}  Vel: {vel_kms:.2f}km/s  Inc: {self._orbital_elements.inclination:.1f}°"
        )
        self._ax.set_title(title)

        hint_text = "Arrow keys: rotate | +/-: zoom | R: reset | 0: auto"
        if not hasattr(self, "_hint_text") or self._hint_text is None:
            self._hint_text = self._fig.text(0.02, 0.02, hint_text, fontsize=8, color="gray")

        self._fig.canvas.draw()
        plt.draw()
        self._fig.canvas.flush_events()

    def run(self):
        """Start the visualization loop."""
        if self._fig is None:
            self._init_plot()

        self._open = True
        plt.ion()
        plt.show(block=True)

    def close(self):
        """Close the visualizer."""
        self._open = False
        self._stop_event.set()
        if self._fig is not None:
            plt.close(self._fig)
            self._fig = None

    @property
    def is_open(self) -> bool:
        """Check if visualizer is open."""
        return self._open

    @property
    def is_recording(self) -> bool:
        """Check if recording."""
        return False

    def start_recording(self, filename: Optional[str] = None) -> str:
        """Start recording - not implemented for matplotlib."""
        raise NotImplementedError("Video recording not supported with matplotlib backend")

    def stop_recording(self):
        """Stop recording - not implemented for matplotlib."""
        pass

# mypy: ignore-errors
# Typing debt (optional GUI libs): tracked in docs/private/plan-remediacion-open-source.md (F2.7).
"""
3D Orbital Visualizer using Plotly/Dash.
Opens in browser with interactive 3D view.
"""

import json
import socket
import threading
import logging
import time
import math
from datetime import datetime, timezone
from typing import Optional, Dict, Any

try:
    import dash
    from dash import dcc, html
    from dash.dependencies import Input, Output, State
    import plotly.graph_objects as go
    import numpy as np

    DASH_AVAILABLE = True
except ImportError:
    DASH_AVAILABLE = False

import os


class OrbitalVisualizer3D:
    """3D orbital visualizer using Plotly/Dash."""

    EARTH_RADIUS = 6371.0
    ORBIT_ALTITUDE = 400.0

    # Default orbital params
    DEFAULT_INC = 51.6
    DEFAULT_RAAN = 235.0

    # Ground station location
    GS_LAT = -34.6
    GS_LON = -58.4

    EARTH_TEXTURE_URL = None  # Set dynamically in __init__

    def __init__(
        self, broker_host: str = "127.0.0.1", broker_port: int = 5555, viewer_port: int = 8050
    ):
        self.logger = logging.getLogger("orbital_visualizer_3d")
        self.broker_host = broker_host
        self.broker_port = broker_port
        self.viewer_port = viewer_port

        self._socket: Optional[socket.socket] = None
        self._running = False
        self._dash_app = None

        self._latitude = -34.6
        self._longitude = -58.4
        self._altitude = 400.0
        self._sim_time = 0.0
        self._obc_state = "BOOT"
        self._velocity = 7.6

        self._roll = 0.0
        self._pitch = 0.0
        self._yaw = 0.0

        # Orbital params (will be updated from propagator)
        self._orbital_inc = self.DEFAULT_INC
        self._orbital_raan = self.DEFAULT_RAAN

        self._sun_vector = (1, 0, 0)

        self._orbit_trail = []
        self._max_trail = 500

        self._camera_preset = None
        self._earth_cache = None

        self._lock = threading.Lock()

        # Load Earth texture image
        self.earth_image_path = os.path.join(os.path.dirname(__file__), "static/Earth.jpg")
        try:
            from PIL import Image

            img = Image.open(self.earth_image_path).convert("L")  # Convert to grayscale
            self.earth_image = np.array(img) / 255.0
        except Exception as e:
            self.logger.warning(f"Could not load Earth image: {e}")
            self.earth_image = None

        self.logger.info("Initializing 3D Orbital Visualizer")

    def connect(self) -> bool:
        """Connect to the message broker."""
        try:
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._socket.connect((self.broker_host, self.broker_port))
            self._socket.settimeout(0.1)

            self._send_message({"type": "REGISTER", "component_type": "orbital_visualizer_3d"})
            self._subscribe("orbital_propagator")
            self._subscribe("telemetry")

            self.logger.info(f"Connected to broker at {self.broker_host}:{self.broker_port}")
            return True
        except Exception as e:
            self.logger.warning(f"Could not connect to broker: {e}")
            return False

    def _send_message(self, msg: Dict[str, Any]) -> None:
        if self._socket:
            try:
                data = json.dumps(msg).encode() + b"\n"
                self._socket.sendall(data)
            except Exception:
                pass

    def _subscribe(self, topic: str) -> None:
        self._send_message({"type": "SUBSCRIBE", "topic": topic})

    def _receive_messages(self) -> None:
        buffer = b""
        while self._running:
            try:
                data = self._socket.recv(4096)
                if not data:
                    break
                buffer += data

                while b"\n" in buffer:
                    msg, buffer = buffer.split(b"\n", 1)
                    try:
                        parsed = json.loads(msg.decode())
                        self._process_message(parsed)
                    except Exception:
                        pass
            except socket.timeout:
                continue
            except Exception:
                time.sleep(0.1)

    def _send_heartbeat(self) -> None:
        """Send periodic heartbeats to broker to stay connected."""
        while self._running:
            try:
                self._send_message({"type": "HEARTBEAT"})
                time.sleep(25)  # Send every 25 seconds (broker TTL is 30)
            except Exception:
                time.sleep(5)

    def _process_message(self, msg: Dict[str, Any]) -> None:
        topic = msg.get("topic", "")

        with self._lock:
            if topic == "orbital_propagator":
                data = msg.get("data", msg)
                self._latitude = data.get("latitude", 0.0)
                self._longitude = data.get("longitude", 0.0)
                self._altitude = data.get("altitude", 400.0)
                vel = data.get("velocity", 7.6)
                self._velocity = vel if isinstance(vel, (int, float)) else 7.6
                self._sim_time = data.get("simulation_time", 0.0)

                self._roll = math.radians(data.get("roll", 0.0))
                self._pitch = math.radians(data.get("pitch", 0.0))
                self._yaw = math.radians(data.get("yaw", 0.0))

                self._sun_vector = self._calculate_sun_vector()

                inc = data.get("inclination")
                raan = data.get("raan")
                if inc is not None:
                    self._orbital_inc = inc
                if raan is not None:
                    self._orbital_raan = raan

                self._orbit_trail.append(
                    (self._latitude, self._longitude, self._altitude, self._sim_time)
                )
                if len(self._orbit_trail) > self._max_trail:
                    self._orbit_trail.pop(0)

            elif topic == "telemetry":
                data = msg.get("data", msg)
                self._obc_state = data.get("obc_state", "UNKNOWN")

                # Extract attitude from telemetry (comes from HIL)
                roll_data = data.get("roll", 0.0)
                pitch_data = data.get("pitch", 0.0)
                yaw_data = data.get("yaw", 0.0)
                if isinstance(roll_data, (int, float)):
                    self._roll = math.radians(roll_data)
                    self._pitch = math.radians(pitch_data)
                    self._yaw = math.radians(yaw_data)

    def _lat_lon_to_ecef(self, lat: float, lon: float, alt: float = 400.0) -> tuple:
        """Convert geodetic to ECEF 3D coordinates."""
        lat_rad = math.radians(lat)
        lon_rad = math.radians(lon)

        r = self.EARTH_RADIUS + alt

        x = r * math.cos(lat_rad) * math.cos(lon_rad)
        y = r * math.cos(lat_rad) * math.sin(lon_rad)
        z = r * math.sin(lat_rad)

        return (x, y, z)

    def _calculate_attitude_vector(
        self, sat_x: float, sat_y: float, sat_z: float, angle: float, axis: str
    ) -> tuple:
        """Calculate attitude vector in ECEF coordinates."""
        r = math.sqrt(sat_x**2 + sat_y**2 + sat_z**2)

        if r < 0.001:
            return (0, 0, 0)

        lat = math.asin(sat_z / r)
        lon = math.atan2(sat_y, sat_x)

        if axis == "x":
            local_vec = (math.cos(angle), 0, -math.sin(angle))
        elif axis == "y":
            local_vec = (0, math.cos(angle), 0)
        else:
            local_vec = (0, 0, math.cos(angle))

        cos_lat = math.cos(lat)
        sin_lat = math.sin(lat)
        cos_lon = math.cos(lon)
        sin_lon = math.sin(lon)

        ecef_x = local_vec[0] * cos_lat * cos_lon - local_vec[2] * sin_lat * cos_lon
        ecef_y = local_vec[0] * cos_lat * sin_lon - local_vec[2] * sin_lat * sin_lon
        ecef_z = local_vec[0] * sin_lat + local_vec[2] * cos_lat

        norm = math.sqrt(ecef_x**2 + ecef_y**2 + ecef_z**2)
        if norm > 0:
            ecef_x /= norm
            ecef_y /= norm
            ecef_z /= norm

        return (ecef_x, ecef_y, ecef_z)

    def _calculate_sun_vector(self) -> tuple:
        """Calculate Sun direction vector in ECI frame using simplified astronomical calculation."""
        now = datetime.now(timezone.utc)

        day_of_year = now.timetuple().tm_yday
        B = 2 * math.pi * (day_of_year - 1) / 365.0

        EclLong = (280.460 + 0.9856474 * day_of_year) % 360
        EclLong += 1.915 * math.sin(math.radians(B)) + 0.020 * math.sin(math.radians(2 * B))
        EclLong = math.radians(EclLong)

        EclObl = math.radians(23.439 - 0.0000004 * day_of_year)

        sun_x_eci = math.cos(EclLong)
        sun_y_eci = math.cos(EclObl) * math.sin(EclLong)
        sun_z_eci = math.sin(EclObl) * math.sin(EclLong)

        GMST = (
            280.46061837 + 360.98564736629 * (now.timestamp() / 86400.0 + 2440587.5 - 2451545.0)
        ) % 360
        GMST_rad = math.radians(GMST)

        sun_x_ecef = sun_x_eci * math.cos(GMST_rad) + sun_y_eci * math.sin(GMST_rad)
        sun_y_ecef = -sun_x_eci * math.sin(GMST_rad) + sun_y_eci * math.cos(GMST_rad)
        sun_z_ecef = sun_z_eci

        norm = math.sqrt(sun_x_ecef**2 + sun_y_ecef**2 + sun_z_ecef**2)
        if norm > 0:
            sun_x_ecef /= norm
            sun_y_ecef /= norm
            sun_z_ecef /= norm

        return (sun_x_ecef, sun_y_ecef, sun_z_ecef)

    def _create_textured_sphere(self, radius: float, rotation_angle: float = 0.0):
        """Create Earth with simple colored texture."""

        n_lat = 36
        n_lon = 72

        lat_vals = np.linspace(-90, 90, n_lat)
        lon_vals = np.linspace(-180, 180, n_lon)
        lat_mesh, lon_mesh = np.meshgrid(lat_vals, lon_vals, indexing="ij")

        lat_rad = np.radians(lat_mesh)
        lon_rad = np.radians(lon_mesh)

        x = radius * np.cos(lat_rad) * np.cos(lon_rad)
        y = radius * np.cos(lat_rad) * np.sin(lon_rad)
        z = radius * np.sin(lat_rad)

        # Apply rotation around z-axis
        cos_rot = np.cos(rotation_angle)
        sin_rot = np.sin(rotation_angle)
        x_rot = x * cos_rot - y * sin_rot
        y_rot = x * sin_rot + y * cos_rot
        z_rot = z

        color_values = np.zeros((n_lat, n_lon))

        if self.earth_image is not None:
            img_h, img_w = self.earth_image.shape
            for i in range(n_lat):
                for j in range(n_lon):
                    lat = lat_vals[i]
                    lon = lon_vals[j]
                    img_row = int(np.clip((90 - lat) / 180 * img_h, 0, img_h - 1))
                    img_col = int(np.clip((lon + 180) / 360 * img_w, 0, img_w - 1))
                    color_values[i, j] = self.earth_image[img_row, img_col]
        else:
            for i in range(n_lat):
                for j in range(n_lon):
                    lat = lat_vals[i]
                    lon = lon_vals[j]

                    if lat < -60:
                        color_values[i, j] = 0.95
                    elif lat > 60:
                        color_values[i, j] = 0.95
                    elif -30 < lat < 30:
                        if -130 < lon < -60 or -10 < lon < 40 or 35 < lon < 100:
                            color_values[i, j] = 0.35
                        else:
                            color_values[i, j] = 0.15
                    else:
                        if -180 < lon < 180:
                            color_values[i, j] = 0.5
                        else:
                            color_values[i, j] = 0.2

        colorscale = [
            [0.0, "#1a3a5c"],
            [0.2, "#256199"],
            [0.35, "#3d7a3d"],
            [0.5, "#528b4a"],
            [0.65, "#6ba35a"],
            [0.8, "#e8e8e8"],
            [1.0, "#ffffff"],
        ]

        trace = go.Surface(
            x=x_rot,
            y=y_rot,
            z=z_rot,
            surfacecolor=color_values,
            colorscale=colorscale,
            showscale=False,
            name="Earth",
            opacity=1.0,
        )

        return trace, x_rot.flatten(), y_rot.flatten(), z_rot.flatten()

    def _get_continent_type(self, lat: float, lon: float) -> tuple:
        """Get continent type for given coordinates."""
        lon_east = (lon + 180) % 360

        if lat < -60:
            return True, "antarctica"

        if 60 < lat and -60 < lon < -45:
            return True, "greenland"

        if -60 < lat < 60:
            if -170 < lon < -50:
                if lat > 15 or -80 < lat < 0:
                    return True, "americas"
                elif -20 < lat < 15 and lon > -100:
                    return True, "americas"

            if -20 < lat < 60:
                if -20 < lon < 55:
                    return True, "europe_africa"

            if 10 < lat < 80:
                if 60 < lon < 180:
                    return True, "asia"

            if -45 < lat < -10:
                if 110 < lon < 155:
                    return True, "australia"

        return False, None

    def _create_simple_earth(self, radius: float):
        """Create simple Earth if texture fails."""
        n_pts = 80
        theta = np.linspace(0, 2 * np.pi, n_pts)
        phi = np.linspace(0, np.pi, n_pts)
        theta, phi = np.meshgrid(theta, phi)

        x = radius * np.sin(phi) * np.cos(theta)
        y = radius * np.sin(phi) * np.sin(theta)
        z = radius * np.cos(phi)

        vertices = np.column_stack([x.flatten(), y.flatten(), z.flatten()])

        i_vals = []
        j_vals = []
        k_vals = []

        for i in range(n_pts - 1):
            for j in range(n_pts - 1):
                idx = i * n_pts + j
                i_vals.extend([idx, idx + 1, idx + n_pts])
                j_vals.extend([idx + 1, idx + n_pts + 1, idx + n_pts])
                k_vals.extend([idx + n_pts, idx, idx + 1])

        intensity = []
        lat_grid = 90 - np.degrees(phi)
        lon_grid = np.degrees(theta)

        for i in range(n_pts):
            for j in range(n_pts):
                lat = lat_grid[i, j]
                lon = lon_grid[i, j]
                is_land, _ = self._get_continent_type(lat, lon)
                intensity.append(0.3 if is_land else -0.5)

        mesh = go.Mesh3d(
            x=vertices[:, 0],
            y=vertices[:, 1],
            z=vertices[:, 2],
            i=i_vals,
            j=j_vals,
            k=k_vals,
            intensity=intensity,
            colorscale=[
                [0.0, "#1a4d7a"],
                [0.45, "#3498db"],
                [0.5, "#5d8a3e"],
                [0.7, "#4a7c3f"],
                [1.0, "#6b9a56"],
            ],
            showscale=False,
            name="Earth",
            hoverinfo="skip",
        )

        return mesh

    def _create_grid_lines(self):
        """Create latitude and longitude grid lines on Earth."""
        traces = []

        for lat in range(-80, 81, 20):
            lats = []
            lons = []
            for lon in range(0, 361, 5):
                lats.append(lat)
                lons.append(lon)

            x = [
                (self.EARTH_RADIUS + 1) * math.cos(math.radians(lat)) * math.cos(math.radians(lon))
                for lon in lons
            ]
            y = [
                (self.EARTH_RADIUS + 1) * math.cos(math.radians(lat)) * math.sin(math.radians(lon))
                for lon in lons
            ]
            z = [(self.EARTH_RADIUS + 1) * math.sin(math.radians(lat)) for _ in lons]

            traces.append(
                go.Scatter3d(
                    x=x,
                    y=y,
                    z=z,
                    mode="lines",
                    line=dict(color="rgba(100, 150, 255, 0.4)", width=1),
                    showlegend=False,
                    hoverinfo="skip",
                )
            )

        for lon in range(0, 361, 30):
            lats = []
            lons = []
            for lat in range(-90, 91, 5):
                lats.append(lat)
                lons.append(lon)

            x = [
                (self.EARTH_RADIUS + 1) * math.cos(math.radians(lat)) * math.cos(math.radians(lon))
                for lat in lats
            ]
            y = [
                (self.EARTH_RADIUS + 1) * math.cos(math.radians(lat)) * math.sin(math.radians(lon))
                for lat in lats
            ]
            z = [(self.EARTH_RADIUS + 1) * math.sin(math.radians(lat)) for lat in lats]

            traces.append(
                go.Scatter3d(
                    x=x,
                    y=y,
                    z=z,
                    mode="lines",
                    line=dict(color="rgba(100, 150, 255, 0.4)", width=1),
                    showlegend=False,
                    hoverinfo="skip",
                )
            )

        return traces

    def _create_ground_track(
        self, inclination: float, raan: float, altitude: float, rotation_angle: float = 0.0
    ) -> go.Scatter3d:
        """Create ground track projection on Earth's surface."""
        n_points = 360
        orbit_radius = self.EARTH_RADIUS + altitude

        lats = []
        lons = []

        for i in range(n_points):
            theta = 2 * math.pi * i / n_points

            x_peri = orbit_radius * math.cos(theta)
            y_peri = orbit_radius * math.sin(theta)
            z_peri = 0

            inc_rad = math.radians(inclination)
            raan_rad = math.radians(raan)

            x_inc = x_peri
            y_inc = y_peri * math.cos(inc_rad) - z_peri * math.sin(inc_rad)
            z_inc = y_peri * math.sin(inc_rad) + z_peri * math.cos(inc_rad)

            x_ecef = x_inc * math.cos(raan_rad) - y_inc * math.sin(raan_rad)
            y_ecef = x_inc * math.sin(raan_rad) + y_inc * math.cos(raan_rad)
            z_ecef = z_inc

            lat, lon, _ = self._ecef_to_geodetic((x_ecef, y_ecef, z_ecef))
            lats.append(lat)
            lons.append(lon)

        ecef_coords = [self._lat_lon_to_ecef(lat, lon, 0) for lat, lon in zip(lats, lons)]

        gx = []
        gy = []
        gz = []
        for c in ecef_coords:
            gx.append(c[0] * math.cos(rotation_angle) - c[1] * math.sin(rotation_angle))
            gy.append(c[0] * math.sin(rotation_angle) + c[1] * math.cos(rotation_angle))
            gz.append(c[2])

        return go.Scatter3d(
            x=gx,
            y=gy,
            z=gz,
            mode="lines",
            line=dict(color="#ff6600", width=2, dash="dot"),
            name="Ground Track",
            hoverinfo="skip",
        )

    def _ecef_to_geodetic(self, ecef: tuple) -> tuple:
        """Convert ECEF to geodetic (lat, lon, alt)."""
        a = 6378.137
        f = 1 / 298.257223563
        e2 = 2 * f - f * f

        x, y, z = ecef
        lon = math.degrees(math.atan2(y, x))
        p = math.sqrt(x * x + y * y)
        lat = math.atan2(z, p * (1 - e2))

        for _ in range(5):
            sin_lat = math.sin(lat)
            N = a / math.sqrt(1 - e2 * sin_lat * sin_lat)
            alt = p / math.cos(lat) - N
            lat = math.atan2(z, p * (1 - e2 * N / (N + alt)))

        lat = math.degrees(lat)
        return lat, lon, alt

    def _create_orbital_plane(self, inclination: float = 51.6, raan: float = 235.0):
        """Create orbital plane that passes over Argentina."""
        traces = []

        orbit_radius = self.EARTH_RADIUS + self.ORBIT_ALTITUDE

        for nu in range(0, 361, 5):
            nu_rad = math.radians(nu)

            x_peri = orbit_radius * math.cos(nu_rad)
            y_peri = orbit_radius * math.sin(nu_rad)
            z_peri = 0

            inc_rad = math.radians(inclination)
            raan_rad = math.radians(raan)

            x_eci = x_peri * math.cos(raan_rad) - y_peri * math.cos(inc_rad) * math.sin(raan_rad)
            y_eci = x_peri * math.sin(raan_rad) + y_peri * math.cos(inc_rad) * math.cos(raan_rad)
            z_eci = y_peri * math.sin(inc_rad)

            traces.append((x_eci, y_eci, z_eci))

        x_line = [t[0] for t in traces] + [traces[0][0]]
        y_line = [t[1] for t in traces] + [traces[0][1]]
        z_line = [t[2] for t in traces] + [traces[0][2]]

        return x_line, y_line, z_line

    def _create_figure(self, camera_eye=None) -> go.Figure:
        """Create the 3D figure."""
        with self._lock:
            lat = self._latitude
            lon = self._longitude
            alt = self._altitude
            sim_time = self._sim_time
            roll = self._roll
            pitch = self._pitch
            yaw = self._yaw
            sun_vec = self._sun_vector
            orbital_inc = self._orbital_inc
            orbital_raan = self._orbital_raan
            orbit_trail = list(self._orbit_trail)
            obc_state = self._obc_state
            velocity = self._velocity

        fig = go.Figure()

        # ECEF frame: Earth fixed, satellite orbits naturally.
        # No artificial Earth rotation to avoid speed mismatch with orbital motion.
        rotation_angle = 0.0

        earth_trace, _, _, _ = self._create_textured_sphere(self.EARTH_RADIUS, rotation_angle)
        fig.add_trace(earth_trace)

        n_atm = 40
        atm_theta = np.linspace(0, 2 * np.pi, n_atm)
        atm_phi = np.linspace(0, np.pi, n_atm)
        atm_theta, atm_phi = np.meshgrid(atm_theta, atm_phi)

        atm_r = self.EARTH_RADIUS * 1.01
        atm_x = atm_r * np.sin(atm_phi) * np.cos(atm_theta)
        atm_y = atm_r * np.sin(atm_phi) * np.sin(atm_theta)
        atm_z = atm_r * np.cos(atm_phi)

        fig.add_trace(
            go.Surface(
                x=atm_x,
                y=atm_y,
                z=atm_z,
                colorscale=[[0, "rgba(100,150,255,0.08)"], [1, "rgba(100,150,255,0.08)"]],
                showscale=False,
                name="Atmosphere",
                hoverinfo="skip",
            )
        )

        for g in self._create_grid_lines():
            fig.add_trace(g)

        # Predicted orbit path (green) - complete ellipse around Earth
        n_orbit_pts = 72
        orbit_alt = alt
        orbit_radius = self.EARTH_RADIUS + orbit_alt

        theta_orbit = np.linspace(0, 2 * np.pi, n_orbit_pts)

        inc_rad = math.radians(orbital_inc)
        raan_rad = math.radians(orbital_raan)

        x_orbit = []
        y_orbit = []
        z_orbit = []

        for theta in theta_orbit:
            x_peri = orbit_radius * math.cos(theta)
            y_peri = orbit_radius * math.sin(theta)
            z_peri = 0

            x_inc = x_peri
            y_inc = y_peri * math.cos(inc_rad) - z_peri * math.sin(inc_rad)
            z_inc = y_peri * math.sin(inc_rad) + z_peri * math.cos(inc_rad)

            x_ecef = x_inc * math.cos(raan_rad) - y_inc * math.sin(raan_rad)
            y_ecef = x_inc * math.sin(raan_rad) + y_inc * math.cos(raan_rad)
            z_ecef = z_inc

            x_orbit.append(x_ecef)
            y_orbit.append(y_ecef)
            z_orbit.append(z_ecef)

        # Predicted orbit path (ECEF frame)
        fig.add_trace(
            go.Scatter3d(
                x=list(x_orbit),
                y=list(y_orbit),
                z=list(z_orbit),
                mode="lines",
                line=dict(color="#00ff00", width=2, dash="dash"),
                name="Predicted Orbit",
                hoverinfo="skip",
            )
        )

        # Ground station marker (ECEF frame)
        gs_x, gs_y, gs_z = self._lat_lon_to_ecef(self.GS_LAT, self.GS_LON, 0)

        fig.add_trace(
            go.Scatter3d(
                x=[gs_x],
                y=[gs_y],
                z=[gs_z],
                mode="markers",
                marker=dict(size=8, color="#ff0000", symbol="diamond"),
                name="GS: Buenos Aires",
            )
        )

        # Satellite position (ECEF frame - fixed Earth, satellite orbits naturally)
        sat_x, sat_y, sat_z = self._lat_lon_to_ecef(lat, lon, alt)

        # Draw satellite trail (ECFE frame)
        if len(orbit_trail) > 1:
            trail_x = []
            trail_y = []
            trail_z = []
            for p in orbit_trail:
                px, py, pz = self._lat_lon_to_ecef(p[0], p[1], p[2])
                trail_x.append(px)
                trail_y.append(py)
                trail_z.append(pz)

            fig.add_trace(
                go.Scatter3d(
                    x=trail_x,
                    y=trail_y,
                    z=trail_z,
                    mode="lines+markers",
                    line=dict(color="cyan", width=2),
                    marker=dict(size=2, color="cyan"),
                    name="Trail",
                    hoverinfo="skip",
                )
            )

        Rx = np.array(
            [[1, 0, 0], [0, np.cos(roll), -np.sin(roll)], [0, np.sin(roll), np.cos(roll)]]
        )
        Ry = np.array(
            [[np.cos(pitch), 0, np.sin(pitch)], [0, 1, 0], [-np.sin(pitch), 0, np.cos(pitch)]]
        )
        Rz = np.array([[np.cos(yaw), -np.sin(yaw), 0], [np.sin(yaw), np.cos(yaw), 0], [0, 0, 1]])
        R = Rz @ Ry @ Rx

        size = 50

        cube_vertices = (
            np.array(
                [
                    [-1, -1, -1],
                    [1, -1, -1],
                    [1, 1, -1],
                    [-1, 1, -1],
                    [-1, -1, 1],
                    [1, -1, 1],
                    [1, 1, 1],
                    [-1, 1, 1],
                ]
            )
            * size
        )

        cube_rotated = (R @ cube_vertices.T).T
        cube_final = cube_rotated + np.array([sat_x, sat_y, sat_z])

        i = np.array(
            [
                0,
                0,
                0,
                0,
                1,
                1,
                1,
                1,
                2,
                2,
                2,
                2,
                3,
                3,
                3,
                3,
                4,
                4,
                4,
                4,
                5,
                5,
                5,
                5,
                6,
                6,
                6,
                6,
                7,
                7,
                7,
                7,
            ]
        )
        j = np.array(
            [
                1,
                2,
                3,
                4,
                2,
                3,
                5,
                6,
                3,
                4,
                5,
                7,
                4,
                5,
                6,
                7,
                5,
                6,
                7,
                0,
                6,
                7,
                0,
                1,
                7,
                0,
                1,
                2,
                0,
                1,
                2,
                3,
            ]
        )
        k = np.array(
            [
                2,
                3,
                0,
                1,
                3,
                1,
                6,
                7,
                4,
                5,
                6,
                7,
                5,
                6,
                7,
                0,
                6,
                7,
                0,
                1,
                7,
                0,
                1,
                2,
                0,
                1,
                2,
                3,
                1,
                2,
                3,
                4,
            ]
        )

        fig.add_trace(
            go.Mesh3d(
                x=cube_final[:, 0],
                y=cube_final[:, 1],
                z=cube_final[:, 2],
                i=i,
                j=j,
                k=k,
                color="gold",
                opacity=0.9,
                name="CubeSat",
                lighting=dict(
                    ambient=0.3,
                    diffuse=0.8,
                    specular=0.5,
                    fresnel=0.3,
                    vertexnormalsepsilon=1e-12,
                    facenormalsepsilon=1e-12,
                ),
                lightposition=dict(
                    x=sun_vec[0] * 10000, y=sun_vec[1] * 10000, z=sun_vec[2] * 10000
                ),
                hovertemplate=f"Lat: {lat:.2f}°<br>Lon: {lon:.2f}°<br>Alt: {alt:.1f} km<br>Roll: {math.degrees(roll):.1f}°<br>Pitch: {math.degrees(pitch):.1f}°<br>Yaw: {math.degrees(yaw):.1f}°",
            )
        )

        vector_scale = 500

        roll_vec = self._calculate_attitude_vector(sat_x, sat_y, sat_z, roll, "x")
        fig.add_trace(
            go.Scatter3d(
                x=[sat_x, sat_x + roll_vec[0] * vector_scale],
                y=[sat_y, sat_y + roll_vec[1] * vector_scale],
                z=[sat_z, sat_z + roll_vec[2] * vector_scale],
                mode="lines",
                line=dict(color="#ff4444", width=4),
                name="Roll",
                hoverinfo="skip",
            )
        )

        pitch_vec = self._calculate_attitude_vector(sat_x, sat_y, sat_z, pitch, "y")
        fig.add_trace(
            go.Scatter3d(
                x=[sat_x, sat_x + pitch_vec[0] * vector_scale],
                y=[sat_y, sat_y + pitch_vec[1] * vector_scale],
                z=[sat_z, sat_z + pitch_vec[2] * vector_scale],
                mode="lines",
                line=dict(color="#44ff44", width=4),
                name="Pitch",
                hoverinfo="skip",
            )
        )

        yaw_vec = self._calculate_attitude_vector(sat_x, sat_y, sat_z, yaw, "z")
        fig.add_trace(
            go.Scatter3d(
                x=[sat_x, sat_x + yaw_vec[0] * vector_scale],
                y=[sat_y, sat_y + yaw_vec[1] * vector_scale],
                z=[sat_z, sat_z + yaw_vec[2] * vector_scale],
                mode="lines",
                line=dict(color="#4444ff", width=4),
                name="Yaw",
                hoverinfo="skip",
            )
        )

        sun_end_x = sat_x + sun_vec[0] * 1500
        sun_end_y = sat_y + sun_vec[1] * 1500
        sun_end_z = sat_z + sun_vec[2] * 1500
        fig.add_trace(
            go.Scatter3d(
                x=[sat_x, sun_end_x],
                y=[sat_y, sun_end_y],
                z=[sat_z, sun_end_z],
                mode="lines",
                line=dict(color="#ffdd00", width=5),
                name="Sun",
                hoverinfo="skip",
            )
        )

        sun_dist = math.sqrt(
            (sun_end_x - sat_x) ** 2 + (sun_end_y - sat_y) ** 2 + (sun_end_z - sat_z) ** 2
        )
        ray_end_x = sat_x + sun_vec[0] * sun_dist * 3
        ray_end_y = sat_y + sun_vec[1] * sun_dist * 3
        ray_end_z = sat_z + sun_vec[2] * sun_dist * 3
        fig.add_trace(
            go.Scatter3d(
                x=[sun_end_x, ray_end_x],
                y=[sun_end_y, ray_end_y],
                z=[sun_end_z, ray_end_z],
                mode="lines",
                line=dict(color="rgba(255, 221, 0, 0.3)", width=3),
                name="Sun Ray",
                hoverinfo="skip",
            )
        )

        camera = dict(
            up=dict(x=0, y=0, z=1), center=dict(x=0, y=0, z=0), eye=dict(x=1.5, y=1.5, z=1.5)
        )

        if camera_eye is not None and isinstance(camera_eye, dict):
            camera["eye"] = camera_eye

        fig.update_layout(
            scene=dict(
                bgcolor="#020208",
                xaxis=dict(
                    showgrid=True, gridcolor="#1a1a3a", showbackground=False, showticklabels=False
                ),
                yaxis=dict(
                    showgrid=True, gridcolor="#1a1a3a", showbackground=False, showticklabels=False
                ),
                zaxis=dict(
                    showgrid=True, gridcolor="#1a1a3a", showbackground=False, showticklabels=False
                ),
                aspectmode="data",
                camera=camera,
                dragmode="orbit",
            ),
            paper_bgcolor="#050510",
            plot_bgcolor="#050510",
            font=dict(color="white", family="Arial"),
            title=dict(
                text="<b>CubeSat HIL</b> - 3D Orbital Tracker",
                x=0.5,
                font=dict(color="white", size=24),
            ),
            margin=dict(l=0, r=0, t=60, b=0),
            showlegend=True,
            legend=dict(
                x=0.02,
                y=0.98,
                bgcolor="rgba(0,0,0,0.7)",
                font=dict(color="white"),
                bordercolor="rgba(255,255,255,0.3)",
                borderwidth=1,
            ),
            hovermode="closest",
        )

        return fig

    def run(self) -> None:
        """Run the Dash server."""
        if not DASH_AVAILABLE:
            self.logger.error("Dash not installed. Run: pip install dash plotly")
            return

        if not self.connect():
            self.logger.error("Failed to connect to broker")
            return

        self._running = True

        # Start receive thread
        receive_thread = threading.Thread(target=self._receive_messages, daemon=True)
        receive_thread.start()

        # Start heartbeat thread to stay connected to broker
        heartbeat_thread = threading.Thread(target=self._send_heartbeat, daemon=True)
        heartbeat_thread.start()

        self._dash_app = dash.Dash(__name__)
        self._dash_app.title = "CubeSat HIL - 3D Orbital Tracker"
        self._dash_app.config.suppress_callback_exceptions = True

        self._dash_app.layout = html.Div(
            [
                html.Div(
                    [
                        html.Div(
                            [
                                html.H4(
                                    "🛰️ TELEMETRY",
                                    style={
                                        "color": "#ffcc00",
                                        "margin": "5px 0",
                                        "fontSize": "14px",
                                    },
                                ),
                                html.Div(
                                    id="telemetry-data",
                                    style={
                                        "color": "#ffffff",
                                        "fontFamily": "monospace",
                                        "fontSize": "12px",
                                    },
                                ),
                            ],
                            style={
                                "width": "20%",
                                "padding": "10px",
                                "backgroundColor": "rgba(0,20,40,0.9)",
                                "borderRadius": "8px",
                                "border": "1px solid rgba(0,150,255,0.3)",
                            },
                        ),
                        html.Div(
                            [
                                html.H4(
                                    "🌍 ORBITAL STATE",
                                    style={
                                        "color": "#00ff88",
                                        "margin": "5px 0",
                                        "fontSize": "14px",
                                    },
                                ),
                                html.Div(
                                    id="orbital-data",
                                    style={
                                        "color": "#ffffff",
                                        "fontFamily": "monospace",
                                        "fontSize": "12px",
                                    },
                                ),
                            ],
                            style={
                                "width": "20%",
                                "padding": "10px",
                                "backgroundColor": "rgba(0,20,40,0.9)",
                                "borderRadius": "8px",
                                "border": "1px solid rgba(0,150,255,0.3)",
                            },
                        ),
                        html.Div(
                            [
                                html.H4(
                                    "📊 STATUS",
                                    style={
                                        "color": "#ff8844",
                                        "margin": "5px 0",
                                        "fontSize": "14px",
                                    },
                                ),
                                html.Div(
                                    id="status-data",
                                    style={
                                        "color": "#ffffff",
                                        "fontFamily": "monospace",
                                        "fontSize": "12px",
                                    },
                                ),
                            ],
                            style={
                                "width": "20%",
                                "padding": "10px",
                                "backgroundColor": "rgba(0,20,40,0.9)",
                                "borderRadius": "8px",
                                "border": "1px solid rgba(0,150,255,0.3)",
                            },
                        ),
                        html.Div(
                            [
                                html.H4(
                                    "🎮 CAMERA",
                                    style={
                                        "color": "#aa88ff",
                                        "margin": "5px 0",
                                        "fontSize": "14px",
                                    },
                                ),
                                html.Div(
                                    [
                                        html.Button(
                                            "🌍 Top",
                                            id="btn-top",
                                            n_clicks=0,
                                            style={
                                                "margin": "2px",
                                                "padding": "5px 10px",
                                                "backgroundColor": "#1a3a5a",
                                                "color": "white",
                                                "border": "none",
                                                "borderRadius": "4px",
                                                "cursor": "pointer",
                                            },
                                        ),
                                        html.Button(
                                            "🌅 Side",
                                            id="btn-side",
                                            n_clicks=0,
                                            style={
                                                "margin": "2px",
                                                "padding": "5px 10px",
                                                "backgroundColor": "#1a3a5a",
                                                "color": "white",
                                                "border": "none",
                                                "borderRadius": "4px",
                                                "cursor": "pointer",
                                            },
                                        ),
                                        html.Button(
                                            "🔄 Reset",
                                            id="btn-reset",
                                            n_clicks=0,
                                            style={
                                                "margin": "2px",
                                                "padding": "5px 10px",
                                                "backgroundColor": "#3a1a3a",
                                                "color": "white",
                                                "border": "none",
                                                "borderRadius": "4px",
                                                "cursor": "pointer",
                                            },
                                        ),
                                    ]
                                ),
                                dcc.Interval(id="update-interval", interval=1000),
                                html.Div(id="camera-state", style={"display": "none"}),
                            ],
                            style={
                                "width": "20%",
                                "padding": "10px",
                                "backgroundColor": "rgba(0,20,40,0.9)",
                                "borderRadius": "8px",
                                "border": "1px solid rgba(0,150,255,0.3)",
                            },
                        ),
                        html.Div(
                            [
                                html.H4(
                                    "📍 GROUND STATION",
                                    style={
                                        "color": "#ff6666",
                                        "margin": "5px 0",
                                        "fontSize": "14px",
                                    },
                                ),
                                html.Div(
                                    [
                                        html.Span(
                                            "Buenos Aires, Argentina",
                                            style={
                                                "color": "#ffffff",
                                                "fontFamily": "monospace",
                                                "fontSize": "11px",
                                                "display": "block",
                                            },
                                        ),
                                        html.Span(
                                            "Lat: -34.6°  Lon: -58.4°",
                                            style={
                                                "color": "#aaaaaa",
                                                "fontFamily": "monospace",
                                                "fontSize": "10px",
                                                "display": "block",
                                            },
                                        ),
                                    ]
                                ),
                            ],
                            style={
                                "width": "20%",
                                "padding": "10px",
                                "backgroundColor": "rgba(0,20,40,0.9)",
                                "borderRadius": "8px",
                                "border": "1px solid rgba(0,150,255,0.3)",
                            },
                        ),
                    ],
                    style={"display": "flex", "gap": "10px", "marginBottom": "10px"},
                ),
                dcc.Graph(
                    id="3d-scene",
                    style={"height": "calc(80vh - 100px)"},
                    config={
                        "displayModeBar": True,
                        "modeBarButtonsToAdd": [
                            "orbitRotation",
                            "pan",
                            "zoomIn3d",
                            "zoomOut3d",
                            "resetCamera3d",
                        ],
                        "modeBarButtonsToRemove": ["lasso2d", "select2d"],
                    },
                ),
                html.Div(
                    [
                        html.Span("🟢 Orbit Path  ", style={"color": "#00ff00"}),
                        html.Span("🔵 Trail  ", style={"color": "#00ffff"}),
                        html.Span("⭐ CubeSat  ", style={"color": "#ffcc00"}),
                        html.Span("🟡 Sun Vector", style={"color": "#ffdd00"}),
                        html.Span(
                            f"   |   Broker: {self.broker_host}:{self.broker_port}",
                            style={"color": "#666666"},
                        ),
                    ],
                    style={
                        "textAlign": "center",
                        "padding": "8px",
                        "backgroundColor": "rgba(0,10,20,0.8)",
                        "fontSize": "11px",
                    },
                ),
            ],
            style={
                "backgroundColor": "#050510",
                "padding": "15px",
                "height": "100vh",
                "fontFamily": "Arial",
            },
        )

        @self._dash_app.callback(
            [
                Output("3d-scene", "figure"),
                Output("telemetry-data", "children"),
                Output("orbital-data", "children"),
                Output("status-data", "children"),
                Output("camera-state", "children"),
            ],
            [
                Input("update-interval", "n_intervals"),
                Input("btn-top", "n_clicks"),
                Input("btn-side", "n_clicks"),
                Input("btn-reset", "n_clicks"),
                Input("3d-scene", "relayoutData"),
            ],
            [State("camera-state", "children")],
            prevent_initial_call=False,
        )
        def update_display(n, top_clicks, side_clicks, reset_clicks, relayout_data, camera_state):
            with self._lock:
                lat = self._latitude
                lon = self._longitude
                alt = self._altitude
                sim_time = self._sim_time
                roll = self._roll
                pitch = self._pitch
                yaw = self._yaw
                sun_vec = self._sun_vector
                orbital_inc = self._orbital_inc
                orbital_raan = self._orbital_raan
                orbit_trail = list(self._orbit_trail)
                obc_state = self._obc_state
                velocity = self._velocity

            camera_eye = None

            if camera_state is not None and isinstance(camera_state, dict):
                camera_eye = camera_state

            if relayout_data and "scene.camera" in relayout_data:
                eye_data = relayout_data["scene.camera"].get("eye", None)
                if isinstance(eye_data, dict):
                    camera_eye = eye_data

            if top_clicks > 0:
                camera_eye = {"x": 0, "y": 0, "z": 2.5}
            elif side_clicks > 0:
                camera_eye = {"x": 2.0, "y": 0, "z": 0.5}
            elif reset_clicks > 0:
                camera_eye = {"x": 1.5, "y": 1.5, "z": 1.5}

            fig = self._create_figure(camera_eye)

            telemetry = [
                html.Div(f"State: {obc_state}"),
                html.Div(f"CPU: --"),
                html.Div(f"Temp: --"),
            ]

            orbital = [
                html.Div(f"Lat: {lat:+.2f}°"),
                html.Div(f"Lon: {lon:+.2f}°"),
                html.Div(f"Alt: {alt:.1f} km"),
                html.Div(f"Vel: {velocity:.2f} km/s"),
            ]

            state_color = (
                "#ff4444"
                if obc_state == "CRITICAL"
                else "#44ff44" if obc_state in ("NOMINAL", "NORMAL") else "#ffff44"
            )
            status = [
                html.Div(
                    [
                        html.Span("●", style={"color": state_color}),
                        html.Span(f" {obc_state}", style={"color": "#ffffff"}),
                    ]
                ),
                html.Div(html.Span(f"Time: {sim_time:.1f}s", style={"color": "#ffffff"})),
                html.Div(html.Span(f"GS: Buenos Aires", style={"color": "#aaaaaa"})),
            ]

            return fig, telemetry, orbital, status, camera_eye

        self.logger.info(f"Starting 3D Visualizer at http://127.0.0.1:{self.viewer_port}")
        print("\n" + "=" * 60)
        print("  CubeSat HIL - 3D Orbital Visualizer")
        print(f"  Open browser: http://127.0.0.1:{self.viewer_port}")
        print("  Camera: Drag to rotate, scroll to zoom")
        print("=" * 60 + "\n")

        self._dash_app.run(debug=False, host="127.0.0.1", port=self.viewer_port, use_reloader=False)

    def clear_trail(self) -> None:
        """Clear the orbit trail."""
        with self._lock:
            self._orbit_trail.clear()
        self.logger.info("Trail cleared")

    def stop(self) -> None:
        """Stop the visualizer."""
        self._running = False
        if self._socket:
            try:
                self._socket.close()
            except Exception:
                pass
        self.logger.info("Visualizer stopped")


def main():
    import argparse

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )

    parser = argparse.ArgumentParser(description="CubeSat 3D Orbital Visualizer")
    parser.add_argument("--broker-host", default="127.0.0.1")
    parser.add_argument("--broker-port", type=int, default=5555)
    args = parser.parse_args()

    visualizer = OrbitalVisualizer3D(broker_host=args.broker_host, broker_port=args.broker_port)

    try:
        visualizer.run()
    except KeyboardInterrupt:
        visualizer.stop()


if __name__ == "__main__":
    main()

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


class OrbitalVisualizer3D:
    """3D orbital visualizer using Plotly/Dash."""
    
    EARTH_RADIUS = 6371.0
    ORBIT_ALTITUDE = 400.0
    
    def __init__(self, broker_host: str = "127.0.0.1", broker_port: int = 5555):
        self.logger = logging.getLogger("orbital_visualizer_3d")
        self.broker_host = broker_host
        self.broker_port = broker_port
        
        self._socket: Optional[socket.socket] = None
        self._running = False
        self._dash_app = None
        
        self._latitude = -34.6
        self._longitude = -58.4
        self._altitude = 400.0
        self._sim_time = 0.0
        self._obc_state = "BOOT"
        self._velocity = 7.6
        
        self._orbit_trail = []
        self._max_trail = 500
        
        self._camera_preset = None
        
        self.logger.info("Initializing 3D Orbital Visualizer")
    
    def connect(self) -> bool:
        """Connect to the message broker."""
        try:
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._socket.connect((self.broker_host, self.broker_port))
            self._socket.settimeout(0.1)
            
            self._send_message({"type": "REGISTER", "component_type": "orbital_visualizer_3d"})
            self._subscribe("orbital_state")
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
    
    def _process_message(self, msg: Dict[str, Any]) -> None:
        topic = msg.get("topic", "")
        
        if topic == "orbital_state":
            data = msg.get("data", msg)
            self._latitude = data.get("latitude", 0.0)
            self._longitude = data.get("longitude", 0.0)
            self._altitude = data.get("altitude", 400.0)
            vel = data.get("velocity", 7.6)
            self._velocity = vel if isinstance(vel, (int, float)) else 7.6
            self._sim_time = data.get("simulation_time", 0.0)
            
            self._orbit_trail.append((self._latitude, self._longitude, self._altitude))
            if len(self._orbit_trail) > self._max_trail:
                self._orbit_trail.pop(0)
        
        elif topic == "telemetry":
            data = msg.get("data", msg)
            self._obc_state = data.get("obc_state", "UNKNOWN")
    
    def _lat_lon_to_ecef(self, lat: float, lon: float, alt: float = 400.0) -> tuple:
        """Convert geodetic to ECEF 3D coordinates."""
        lat_rad = math.radians(lat)
        lon_rad = math.radians(lon)
        
        r = self.EARTH_RADIUS + alt
        
        x = r * math.cos(lat_rad) * math.cos(lon_rad)
        y = r * math.cos(lat_rad) * math.sin(lon_rad)
        z = r * math.sin(lat_rad)
        
        return (x, y, z)
    
    def _create_earth_mesh(self, resolution: int = 60):
        """Create detailed Earth sphere mesh with grid."""
        theta = np.linspace(0, 2 * np.pi, resolution)
        phi = np.linspace(0, np.pi, resolution)
        theta, phi = np.meshgrid(theta, phi)
        
        x = self.EARTH_RADIUS * np.sin(phi) * np.cos(theta)
        y = self.EARTH_RADIUS * np.sin(phi) * np.sin(theta)
        z = self.EARTH_RADIUS * np.cos(phi)
        
        return x, y, z
    
    def _create_grid_lines(self):
        """Create latitude and longitude grid lines on Earth."""
        traces = []
        
        for lat in range(-80, 81, 20):
            lats = []
            lons = []
            for lon in range(0, 361, 5):
                lats.append(lat)
                lons.append(lon)
            
            x = [(self.EARTH_RADIUS + 1) * math.cos(math.radians(lat)) * math.cos(math.radians(lon)) for lon in lons]
            y = [(self.EARTH_RADIUS + 1) * math.cos(math.radians(lat)) * math.sin(math.radians(lon)) for lon in lons]
            z = [(self.EARTH_RADIUS + 1) * math.sin(math.radians(lat)) for _ in lons]
            
            traces.append(go.Scatter3d(
                x=x, y=y, z=z,
                mode='lines',
                line=dict(color='rgba(100, 150, 255, 0.3)', width=1),
                showlegend=False,
                hoverinfo='skip'
            ))
        
        for lon in range(0, 361, 30):
            lats = []
            lons = []
            for lat in range(-90, 91, 5):
                lats.append(lat)
                lons.append(lon)
            
            x = [(self.EARTH_RADIUS + 1) * math.cos(math.radians(lat)) * math.cos(math.radians(lon)) for lat in lats]
            y = [(self.EARTH_RADIUS + 1) * math.cos(math.radians(lat)) * math.sin(math.radians(lon)) for lat in lats]
            z = [(self.EARTH_RADIUS + 1) * math.sin(math.radians(lat)) for lat in lats]
            
            traces.append(go.Scatter3d(
                x=x, y=y, z=z,
                mode='lines',
                line=dict(color='rgba(100, 150, 255, 0.3)', width=1),
                showlegend=False,
                hoverinfo='skip'
            ))
        
        return traces
    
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
        fig = go.Figure()
        
        earth_x, earth_y, earth_z = self._create_earth_mesh()
        
        fig.add_trace(go.Surface(
            x=earth_x, y=earth_y, z=earth_z,
            colorscale=[[0, '#0a2a4a'], [0.3, '#1a4a7a'], [0.5, '#2a6a9a'], [0.7, '#1a4a7a'], [1, '#0a2a4a']],
            showscale=False,
            name='Earth',
            hoverinfo='skip'
        ))
        
        fig.add_trace(go.Surface(
            x=earth_x * 1.001, y=earth_y * 1.001, z=earth_z * 1.001,
            colorscale=[[0, 'rgba(0,50,100,0.3)'], [1, 'rgba(0,50,100,0.3)']],
            showscale=False,
            name='Atmosphere',
            hoverinfo='skip'
        ))
        
        for trace in self._create_grid_lines():
            fig.add_trace(trace)
        
        x_orbit, y_orbit, z_orbit = self._create_orbital_plane(inclination=51.6, raan=235.0)
        
        fig.add_trace(go.Scatter3d(
            x=x_orbit, y=y_orbit, z=z_orbit,
            mode='lines',
            line=dict(color='#00ff00', width=3),
            name='Orbit Path',
            hoverinfo='skip'
        ))
        
        if len(self._orbit_trail) > 1:
            trail_x = [self._lat_lon_to_ecef(p[0], p[1], p[2])[0] for p in self._orbit_trail]
            trail_y = [self._lat_lon_to_ecef(p[0], p[1], p[2])[1] for p in self._orbit_trail]
            trail_z = [self._lat_lon_to_ecef(p[0], p[1], p[2])[2] for p in self._orbit_trail]
            
            fig.add_trace(go.Scatter3d(
                x=trail_x, y=trail_y, z=trail_z,
                mode='lines+markers',
                line=dict(color='cyan', width=2),
                marker=dict(size=2, color='cyan'),
                name='Trail',
                hoverinfo='skip'
            ))
        
        sat_x, sat_y, sat_z = self._lat_lon_to_ecef(self._latitude, self._longitude, self._altitude)
        
        fig.add_trace(go.Scatter3d(
            x=[sat_x], y=[sat_y], z=[sat_z],
            mode='markers+text',
            marker=dict(size=12, color='gold', symbol='diamond', line=dict(color='white', width=2)),
            text=['CUBESAT'],
            textposition='top center',
            textfont=dict(color='white', size=12),
            name='Satellite',
            hovertemplate=f'Lat: {self._latitude:.2f}°<br>Lon: {self._longitude:.2f}°<br>Alt: {self._altitude:.1f} km'
        ))
        
        fig.add_trace(go.Scatter3d(
            x=[sat_x * 1.1], y=[sat_y * 1.1], z=[sat_z * 1.1],
            mode='markers',
            marker=dict(size=20, color='rgba(255,255,0,0.1)', symbol='circle'),
            showlegend=False,
            hoverinfo='skip'
        ))
        
        camera = dict(
            up=dict(x=0, y=0, z=1),
            center=dict(x=0, y=0, z=0),
            eye=dict(x=1.5, y=1.5, z=1.5)
        )
        
        if camera_eye is not None:
            camera['eye'] = camera_eye
        
        fig.update_layout(
            scene=dict(
                bgcolor='#020208',
                xaxis=dict(showgrid=True, gridcolor='#1a1a3a', showbackground=False, showticklabels=False),
                yaxis=dict(showgrid=True, gridcolor='#1a1a3a', showbackground=False, showticklabels=False),
                zaxis=dict(showgrid=True, gridcolor='#1a1a3a', showbackground=False, showticklabels=False),
                aspectmode='data',
                camera=camera,
                dragmode='orbit'
            ),
            paper_bgcolor='#050510',
            plot_bgcolor='#050510',
            font=dict(color='white', family='Arial'),
            title=dict(
                text='<b>CubeSat HIL</b> - 3D Orbital Tracker',
                x=0.5,
                font=dict(color='white', size=24)
            ),
            margin=dict(l=0, r=0, t=60, b=0),
            showlegend=True,
            legend=dict(x=0.02, y=0.98, bgcolor='rgba(0,0,0,0.7)', font=dict(color='white'), bordercolor='rgba(255,255,255,0.3)', borderwidth=1),
            hovermode='closest'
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
        
        receive_thread = threading.Thread(target=self._receive_messages, daemon=True)
        receive_thread.start()
        
        self._dash_app = dash.Dash(__name__)
        self._dash_app.title = "CubeSat HIL - 3D Orbital Tracker"
        self._dash_app.config.suppress_callback_exceptions = True
        
        self._dash_app.layout = html.Div([
            html.Div([
                html.Div([
                    html.H4("🛰️ TELEMETRY", style={'color': '#ffcc00', 'margin': '5px 0', 'fontSize': '14px'}),
                    html.Div(id='telemetry-data', style={'color': '#ffffff', 'fontFamily': 'monospace', 'fontSize': '12px'})
                ], style={'width': '20%', 'padding': '10px', 'backgroundColor': 'rgba(0,20,40,0.9)', 'borderRadius': '8px', 'border': '1px solid rgba(0,150,255,0.3)'}),
                
                html.Div([
                    html.H4("🌍 ORBITAL STATE", style={'color': '#00ff88', 'margin': '5px 0', 'fontSize': '14px'}),
                    html.Div(id='orbital-data', style={'color': '#ffffff', 'fontFamily': 'monospace', 'fontSize': '12px'})
                ], style={'width': '20%', 'padding': '10px', 'backgroundColor': 'rgba(0,20,40,0.9)', 'borderRadius': '8px', 'border': '1px solid rgba(0,150,255,0.3)'}),
                
                html.Div([
                    html.H4("📊 STATUS", style={'color': '#ff8844', 'margin': '5px 0', 'fontSize': '14px'}),
                    html.Div(id='status-data', style={'fontFamily': 'monospace', 'fontSize': '12px'})
                ], style={'width': '20%', 'padding': '10px', 'backgroundColor': 'rgba(0,20,40,0.9)', 'borderRadius': '8px', 'border': '1px solid rgba(0,150,255,0.3)'}),
                
                html.Div([
                    html.H4("🎮 CAMERA", style={'color': '#aa88ff', 'margin': '5px 0', 'fontSize': '14px'}),
                    html.Div([
                        html.Button('🌍 Top', id='btn-top', n_clicks=0, style={'margin': '2px', 'padding': '5px 10px', 'backgroundColor': '#1a3a5a', 'color': 'white', 'border': 'none', 'borderRadius': '4px', 'cursor': 'pointer'}),
                        html.Button('🌅 Side', id='btn-side', n_clicks=0, style={'margin': '2px', 'padding': '5px 10px', 'backgroundColor': '#1a3a5a', 'color': 'white', 'border': 'none', 'borderRadius': '4px', 'cursor': 'pointer'}),
                        html.Button('🔄 Reset', id='btn-reset', n_clicks=0, style={'margin': '2px', 'padding': '5px 10px', 'backgroundColor': '#3a1a3a', 'color': 'white', 'border': 'none', 'borderRadius': '4px', 'cursor': 'pointer'}),
                    ]),
                    dcc.Interval(id='update-interval', interval=1000),
                    html.Div(id='camera-state', style={'display': 'none'})
                ], style={'width': '20%', 'padding': '10px', 'backgroundColor': 'rgba(0,20,40,0.9)', 'borderRadius': '8px', 'border': '1px solid rgba(0,150,255,0.3)'}),
                
                html.Div([
                    html.H4("📍 GROUND STATION", style={'color': '#ff6666', 'margin': '5px 0', 'fontSize': '14px'}),
                    html.Div([
                        html.Span("Buenos Aires, Argentina", style={'color': '#ffffff', 'fontFamily': 'monospace', 'fontSize': '11px', 'display': 'block'}),
                        html.Span("Lat: -34.6°  Lon: -58.4°", style={'color': '#aaaaaa', 'fontFamily': 'monospace', 'fontSize': '10px', 'display': 'block'}),
                    ])
                ], style={'width': '20%', 'padding': '10px', 'backgroundColor': 'rgba(0,20,40,0.9)', 'borderRadius': '8px', 'border': '1px solid rgba(0,150,255,0.3)'}),
            ], style={'display': 'flex', 'gap': '10px', 'marginBottom': '10px'}),
            
            dcc.Graph(
                id='3d-scene',
                style={'height': 'calc(80vh - 100px)'},
                config={
                    'displayModeBar': True,
                    'modeBarButtonsToAdd': ['orbitRotation', 'pan', 'zoomIn3d', 'zoomOut3d', 'resetCamera3d'],
                    'modeBarButtonsToRemove': ['lasso2d', 'select2d']
                }
            ),
            
            html.Div([
                html.Span("🟢 Orbit Path  ", style={'color': '#00ff00'}),
                html.Span("🔵 Trail  ", style={'color': '#00ffff'}),
                html.Span("⭐ CubeSat  ", style={'color': '#ffcc00'}),
                html.Span("🔵 Earth Grid", style={'color': '#6699ff'}),
                html.Span(f"   |   Broker: {self.broker_host}:{self.broker_port}", style={'color': '#666666'}),
            ], style={'textAlign': 'center', 'padding': '8px', 'backgroundColor': 'rgba(0,10,20,0.8)', 'fontSize': '11px'}),
        ], style={'backgroundColor': '#050510', 'padding': '15px', 'height': '100vh', 'fontFamily': 'Arial'})
        
        @self._dash_app.callback(
            [Output('3d-scene', 'figure'),
             Output('telemetry-data', 'children'),
             Output('orbital-data', 'children'),
             Output('status-data', 'children'),
             Output('camera-state', 'children')],
            [Input('update-interval', 'n_intervals'),
             Input('btn-top', 'n_clicks'),
             Input('btn-side', 'n_clicks'),
             Input('btn-reset', 'n_clicks'),
             Input('3d-scene', 'relayoutData')],
            [State('camera-state', 'children')]
        )
        def update_display(n, top_clicks, side_clicks, reset_clicks, relayout_data, camera_state):
            camera_eye = None
            
            if camera_state is not None:
                camera_eye = camera_state
            
            if relayout_data and 'scene.camera' in relayout_data:
                camera_eye = relayout_data['scene.camera'].get('eye', None)
            
            if top_clicks > 0:
                camera_eye = {'x': 0, 'y': 0, 'z': 2.5}
            elif side_clicks > 0:
                camera_eye = {'x': 2.0, 'y': 0, 'z': 0.5}
            elif reset_clicks > 0:
                camera_eye = {'x': 1.5, 'y': 1.5, 'z': 1.5}
            
            fig = self._create_figure(camera_eye)
            
            telemetry = [
                html.Div(f"State: {self._obc_state}"),
                html.Div(f"CPU: --"),
                html.Div(f"Temp: --")
            ]
            
            orbital = [
                html.Div(f"Lat: {self._latitude:+.2f}°"),
                html.Div(f"Lon: {self._longitude:+.2f}°"),
                html.Div(f"Alt: {self._altitude:.1f} km"),
                html.Div(f"Vel: {self._velocity:.2f} km/s")
            ]
            
            state_color = '#ff4444' if self._obc_state == 'CRITICAL' else '#44ff44' if self._obc_state == 'NORMAL' else '#ffff44'
            status = [
                html.Div([html.Span("●", style={'color': state_color}), f" {self._obc_state}"]),
                html.Div(f"Time: {self._sim_time:.1f}s"),
                html.Div(f"Trail: {len(self._orbit_trail)} pts")
            ]
            
            return fig, telemetry, orbital, status, camera_eye
        
        self.logger.info("Starting 3D Visualizer at http://127.0.0.1:8050")
        print("\n" + "="*60)
        print("  CubeSat HIL - 3D Orbital Visualizer")
        print("  Open browser: http://127.0.0.1:8050")
        print("  Camera: Drag to rotate, scroll to zoom")
        print("="*60 + "\n")
        
        self._dash_app.run(debug=False, host='127.0.0.1', port=8050, use_reloader=False)
    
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
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    
    parser = argparse.ArgumentParser(description="CubeSat 3D Orbital Visualizer")
    parser.add_argument("--broker-host", default="127.0.0.1")
    parser.add_argument("--broker-port", type=int, default=5555)
    args = parser.parse_args()
    
    visualizer = OrbitalVisualizer3D(
        broker_host=args.broker_host,
        broker_port=args.broker_port
    )
    
    try:
        visualizer.run()
    except KeyboardInterrupt:
        visualizer.stop()


if __name__ == "__main__":
    main()

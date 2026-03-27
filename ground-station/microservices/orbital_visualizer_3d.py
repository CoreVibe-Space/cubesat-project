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
    from dash.dependencies import Input, Output
    import plotly.graph_objects as go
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
        
        self._latitude = 0.0
        self._longitude = 0.0
        self._altitude = 400.0
        self._sim_time = 0.0
        self._obc_state = "BOOT"
        self._velocity = 7.6
        
        self._orbit_trail = []
        self._max_trail = 500
        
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
    
    def _lat_lon_to_3d(self, lat: float, lon: float, alt: float = 400.0) -> tuple:
        """Convert geodetic to ECEF 3D coordinates."""
        lat_rad = math.radians(lat)
        lon_rad = math.radians(lon)
        
        r = self.EARTH_RADIUS + alt
        
        x = r * math.cos(lat_rad) * math.cos(lon_rad)
        y = r * math.cos(lat_rad) * math.sin(lon_rad)
        z = r * math.sin(lat_rad)
        
        return (x, y, z)
    
    def _create_figure(self) -> go.Figure:
        """Create the 3D figure."""
        fig = go.Figure()
        
        earth_x, earth_y, earth_z = self._create_earth_mesh()
        fig.add_trace(go.Surface(
            x=earth_x, y=earth_y, z=earth_z,
            colorscale=[[0, '#1a3a6e'], [0.5, '#2e5a9e'], [1, '#1a3a6e']],
            showscale=False,
            name='Earth'
        ))
        
        orbit_radius = self.EARTH_RADIUS + self.ORBIT_ALTITUDE
        orbit_theta = [math.radians(deg) for deg in range(0, 361, 5)]
        
        for inc in [0, 30, 60, 90, 120, 150]:
            orbit_x = []
            orbit_y = []
            orbit_z = []
            for theta in orbit_theta:
                x = orbit_radius * math.cos(theta)
                y = orbit_radius * math.sin(theta) * math.cos(math.radians(inc))
                z = orbit_radius * math.sin(theta) * math.sin(math.radians(inc))
                orbit_x.append(x)
                orbit_y.append(y)
                orbit_z.append(z)
            
            fig.add_trace(go.Scatter3d(
                x=orbit_x, y=orbit_y, z=orbit_z,
                mode='lines',
                line=dict(color='rgba(0, 255, 0, 0.3)', width=2),
                showlegend=False
            ))
        
        if len(self._orbit_trail) > 1:
            trail_x = [self._lat_lon_to_3d(p[0], p[1], p[2])[0] for p in self._orbit_trail]
            trail_y = [self._lat_lon_to_3d(p[0], p[1], p[2])[1] for p in self._orbit_trail]
            trail_z = [self._lat_lon_to_3d(p[0], p[1], p[2])[2] for p in self._orbit_trail]
            
            fig.add_trace(go.Scatter3d(
                x=trail_x, y=trail_y, z=trail_z,
                mode='lines',
                line=dict(color='cyan', width=3),
                name='Orbit Trail'
            ))
        
        sat_x, sat_y, sat_z = self._lat_lon_to_3d(self._latitude, self._longitude, self._altitude)
        fig.add_trace(go.Scatter3d(
            x=[sat_x], y=[sat_y], z=[sat_z],
            mode='markers+text',
            marker=dict(size=8, color='gold', symbol='diamond'),
            text=['CUBESAT'],
            textposition='top center',
            textfont=dict(color='white'),
            name='Satellite'
        ))
        
        fig.update_layout(
            scene=dict(
                bgcolor='#050520',
                xaxis=dict(showgrid=True, gridcolor='#1a1a3a', showbackground=True, backgroundcolor='#0a0a15'),
                yaxis=dict(showgrid=True, gridcolor='#1a1a3a', showbackground=True, backgroundcolor='#0a0a15'),
                zaxis=dict(showgrid=True, gridcolor='#1a1a3a', showbackground=True, backgroundcolor='#0a0a15'),
                aspectmode='data',
                camera=dict(
                    up=dict(x=0, y=0, z=1),
                    center=dict(x=0, y=0, z=0),
                    eye=dict(x=1.5, y=1.5, z=1.5)
                )
            ),
            paper_bgcolor='#050520',
            plot_bgcolor='#050520',
            font=dict(color='white'),
            title=dict(
                text='CubeSat HIL - 3D Orbital Tracker',
                x=0.5,
                font=dict(color='white', size=20)
            ),
            margin=dict(l=0, r=0, t=40, b=0),
            showlegend=True,
            legend=dict(x=0.02, y=0.98, bgcolor='rgba(0,0,0,0.5)', font=dict(color='white'))
        )
        
        return fig
    
    def _create_earth_mesh(self, resolution: int = 30):
        """Create Earth sphere mesh."""
        import numpy as np
        
        theta = np.linspace(0, 2 * np.pi, resolution)
        phi = np.linspace(0, np.pi, resolution)
        theta, phi = np.meshgrid(theta, phi)
        
        x = self.EARTH_RADIUS * np.sin(phi) * np.cos(theta)
        y = self.EARTH_RADIUS * np.sin(phi) * np.sin(theta)
        z = self.EARTH_RADIUS * np.cos(phi)
        
        return x, y, z
    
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
        
        self._dash_app.layout = html.Div([
            html.Div([
                html.Div([
                    html.H3("Telemetry", style={'color': 'white', 'margin': '5px'}),
                    html.Div(id='telemetry-data', style={'color': '#ffcc00', 'fontFamily': 'monospace'})
                ], style={'width': '25%', 'padding': '10px', 'backgroundColor': '#0a0a15', 'borderRadius': '5px'}),
                
                html.Div([
                    html.H3("Orbital State", style={'color': 'white', 'margin': '5px'}),
                    html.Div(id='orbital-data', style={'color': '#00ff00', 'fontFamily': 'monospace'})
                ], style={'width': '25%', 'padding': '10px', 'backgroundColor': '#0a0a15', 'borderRadius': '5px'}),
                
                html.Div([
                    html.H3("Status", style={'color': 'white', 'margin': '5px'}),
                    html.Div(id='status-data', style={'fontFamily': 'monospace'})
                ], style={'width': '25%', 'padding': '10px', 'backgroundColor': '#0a0a15', 'borderRadius': '5px'}),
                
                html.Div([
                    html.H3("Controls", style={'color': 'white', 'margin': '5px'}),
                    dcc.Interval(id='update-interval', interval=1000),
                    html.Button('Reset Camera', id='reset-camera', n_clicks=0, style={'margin': '5px'}),
                    html.Button('Top View', id='top-view', n_clicks=0, style={'margin': '5px'}),
                ], style={'width': '25%', 'padding': '10px', 'backgroundColor': '#0a0a15', 'borderRadius': '5px'}),
            ], style={'display': 'flex', 'gap': '10px', 'marginBottom': '10px'}),
            
            dcc.Graph(id='3d-scene', style={'height': '80vh'}),
            
            html.Div([
                html.Span(" GREEN: Orbit Path | CYAN: Trail | GOLD: CubeSat | BLUE: Earth ", 
                         style={'color': '#888888', 'fontSize': '12px'}),
                html.Span(f" | Broker: {self.broker_host}:{self.broker_port}", 
                         style={'color': '#666666', 'fontSize': '12px'})
            ], style={'textAlign': 'center', 'padding': '5px'})
        ], style={'backgroundColor': '#050520', 'padding': '10px', 'height': '100vh'})
        
        @self._dash_app.callback(
            [Output('3d-scene', 'figure'),
             Output('telemetry-data', 'children'),
             Output('orbital-data', 'children'),
             Output('status-data', 'children')],
            [Input('update-interval', 'n_intervals'),
             Input('reset-camera', 'n_clicks'),
             Input('top-view', 'n_clicks')]
        )
        def update_display(n, reset_clicks, top_clicks):
            fig = self._create_figure()
            
            if top_clicks > 0:
                fig.update_layout(scene_camera=dict(eye=dict(x=0, y=0, z=2.5)))
            elif reset_clicks > 0:
                fig.update_layout(scene_camera=dict(eye=dict(x=1.5, y=1.5, z=1.5)))
            
            telemetry = f"State: {self._obc_state}<br>CPU: Loading..."
            
            orbital = f"Lat: {self._latitude:.2f}°<br>Lon: {self._longitude:.2f}°<br>Alt: {self._altitude:.1f} km<br>Vel: {self._velocity:.2f} km/s"
            
            state_color = '#ff4444' if self._obc_state == 'CRITICAL' else '#44ff44' if self._obc_state == 'NORMAL' else '#ffff44'
            status = f"<span style='color: {state_color}'>● {self._obc_state}</span><br>Time: {self._sim_time:.1f}s<br>Trail: {len(self._orbit_trail)} pts"
            
            return fig, telemetry, orbital, status
        
        self.logger.info("Starting 3D Visualizer at http://127.0.0.1:8050")
        print("\n" + "="*60)
        print("  CubeSat HIL - 3D Orbital Visualizer")
        print("  Open browser: http://127.0.0.1:8050")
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

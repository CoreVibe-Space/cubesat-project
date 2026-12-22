"""Dashboard UI Package (Tier 3).

HTML/CSS/JS dashboard for real-time telemetry visualization.
Serves at / or /dashboard.

Panels:
1. Flight Mode - Current operational mode
2. Attitude 3D - Pitch/Roll/Yaw 3D indicator
3. Temperature - Temp/Humidity gauges
4. Power - Battery/Power status
5. GPS - Position/Satellites
6. Sun Sensors - Sun vector
7. Flags - System flags status
8. Telemetry Log - Recent packets

Dependencies:
    - HTML5 Canvas / CSS3
    - SocketIO client (optional, polling fallback)

Usage:
    Accessed via http://localhost:5000/
"""

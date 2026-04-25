/**
 * CubeSat Telemetry Dashboard JavaScript
 * 
 * Real-time telemetry visualization with SocketIO (with polling fallback).
 * Connects to /api/telemetry WebSocket endpoint.
 * 
 * Panels updated:
 * 1. Flight Mode
 * 2. Attitude 3D Indicator
 * 3. Temperature/Humidity Gauges
 * 4. Power Status
 * 5. GPS Position
 * 6. Sun Sensors
 * 7. System Flags
 * 8. Telemetry Log
 */

(function() {
    'use strict';

    // ========================================
    // Configuration
    // ========================================
    const CONFIG = {
        pollingInterval: 2000,        // Fallback polling interval (ms)
        reconnectInterval: 5000,      // Reconnection attempt interval (ms)
        maxLogEntries: 50,            // Max log entries to display
        attitudeScale: 50,           // Attitude visualization scale
    };

    // ========================================
    // State
    // ========================================
    const state = {
        connected: false,
        socketIO: null,
        useWebSocket: false,
        pollingTimer: null,
        lastTelemetry: null,
        packetsReceived: 0,
        packetsValid: 0,
        packetsErrors: 0,
        attitude: { pitch: 0, roll: 0, yaw: 0 },
    };

    // ========================================
    // Utility Functions
    // ========================================
    
    /**
     * Format timestamp from telemetry
     */
    function formatTime(timestamp) {
        if (!timestamp) return '--:--:--';
        const date = new Date(timestamp * 1000);
        return date.toLocaleTimeString('en-US', { 
            hour12: false, 
            hour: '2-digit', 
            minute: '2-digit', 
            second: '2-digit' 
        });
    }

    /**
     * Format GPS coordinate
     */
    function formatCoord(value, isLatitude) {
        if (value === undefined || value === null || value === 0) {
            return isLatitude ? '--.------' : '---.------';
        }
        return value.toFixed(6);
    }

    /**
     * Clamp value between min and max
     */
    function clamp(value, min, max) {
        return Math.min(Math.max(value, min), max);
    }

    /**
     * Map value from one range to another
     */
    function mapRange(value, inMin, inMax, outMin, outMax) {
        return ((value - inMin) * (outMax - outMin)) / (inMax - inMin) + outMin;
    }

    // ========================================
    // DOM Elements
    // ========================================
    const elements = {
        connectionStatus: document.getElementById('connectionStatus'),
        lastUpdate: document.getElementById('lastUpdate'),
        
        flightMode: document.getElementById('flightMode'),
        modeSubtitle: document.getElementById('modeSubtitle'),
        modeIndicator: document.getElementById('modeIndicator'),
        modeBoot: document.getElementById('modeBoot'),
        modeStandby: document.getElementById('modeStandby'),
        modeActive: document.getElementById('modeActive'),
        modeEmergency: document.getElementById('modeEmergency'),
        
        attitudeCanvas: document.getElementById('attitudeCanvas'),
        attitudeValue: document.getElementById('attitudeValue'),
        pitchValue: document.getElementById('pitchValue'),
        rollValue: document.getElementById('rollValue'),
        yawValue: document.getElementById('yawValue'),
        
        tempAvg: document.getElementById('tempAvg'),
        tempGaugeFill: document.getElementById('tempGaugeFill'),
        tempGaugeValue: document.getElementById('tempGaugeValue'),
        humidityGaugeFill: document.getElementById('humidityGaugeFill'),
        humidityGaugeValue: document.getElementById('humidityGaugeValue'),
        obcTemp: document.getElementById('obcTemp'),
        humidity: document.getElementById('humidity'),
        
        batteryFill: document.getElementById('batteryFill'),
        batteryText: document.getElementById('batteryText'),
        batteryPercent: document.getElementById('batteryPercent'),
        vbusVoltage: document.getElementById('vbusVoltage'),
        vbatVoltage: document.getElementById('vbatVoltage'),
        ibusCurrent: document.getElementById('ibusCurrent'),
        isolCurrent: document.getElementById('isolCurrent'),
        
        latitude: document.getElementById('latitude'),
        longitude: document.getElementById('longitude'),
        altitude: document.getElementById('altitude'),
        satCount: document.getElementById('satCount'),
        hdop: document.getElementById('hdop'),
        gpsFix: document.getElementById('gpsFix'),
        gpsFixType: document.getElementById('gpsFixType'),
        
        sunIntensity: document.getElementById('sunIntensity'),
        sunAngle: document.getElementById('sunAngle'),
        sunX: document.getElementById('sunX'),
        sunXNeg: document.getElementById('sunXNeg'),
        sunY: document.getElementById('sunY'),
        sunYNeg: document.getElementById('sunYNeg'),
        sunXValue: document.getElementById('sunXValue'),
        sunXNegValue: document.getElementById('sunXNegValue'),
        sunYValue: document.getElementById('sunYValue'),
        sunYNegValue: document.getElementById('sunYNegValue'),
        
        flagsGrid: document.getElementById('flagsGrid'),
        flagsSummary: document.getElementById('flagsSummary'),
        
        logContainer: document.getElementById('logContainer'),
        packetCount: document.getElementById('packetCount'),
        
        totalPackets: document.getElementById('totalPackets'),
        validPackets: document.getElementById('validPackets'),
        errorPackets: document.getElementById('errorPackets'),
    };

    // ========================================
    // Connection Management
    // ========================================
    
    function updateConnectionStatus(status) {
        elements.connectionStatus.className = 'connection-status ' + status;
        const statusText = elements.connectionStatus.querySelector('.status-text');
        if (status === 'connected') {
            statusText.textContent = 'Connected';
            state.connected = true;
        } else if (status === 'disconnected') {
            statusText.textContent = 'Disconnected';
            state.connected = false;
        } else {
            statusText.textContent = 'Connecting...';
        }
    }

    function initWebSocket() {
        // Try SocketIO first
        if (typeof io !== 'undefined') {
            try {
                state.socketIO = io('/', {
                    transports: ['websocket', 'polling'],
                    reconnection: true,
                    reconnectionDelay: CONFIG.reconnectInterval,
                });

                state.socketIO.on('connect', () => {
                    console.log('[Dashboard] SocketIO connected');
                    updateConnectionStatus('connected');
                    state.useWebSocket = true;
                    
                    // Request initial telemetry batch
                    state.socketIO.emit('request_telemetry');
                });

                state.socketIO.on('disconnect', () => {
                    console.log('[Dashboard] SocketIO disconnected');
                    updateConnectionStatus('disconnected');
                    state.useWebSocket = false;
                    startPollingFallback();
                });

                state.socketIO.on('telemetry', (data) => {
                    processTelemetry(data);
                });

                state.socketIO.on('telemetry_batch', (data) => {
                    console.log('[Dashboard] Received telemetry batch:', data.length);
                    data.forEach(processTelemetry);
                });

                return;
            } catch (e) {
                console.warn('[Dashboard] SocketIO connection failed:', e);
            }
        }
        
        // Fallback to polling
        console.log('[Dashboard] Falling back to HTTP polling');
        startPollingFallback();
    }

    function startPollingFallback() {
        if (state.pollingTimer) return;
        
        updateConnectionStatus('connecting');
        
        state.pollingTimer = setInterval(async () => {
            try {
                const response = await fetch('/api/telemetry');
                if (response.ok) {
                    const data = await response.json();
                    
                    if (!state.connected) {
                        updateConnectionStatus('connected');
                        // Clear old entries
                        elements.logContainer.innerHTML = '';
                    }
                    
                    // Process the latest entry
                    if (data.length > 0) {
                        const latest = data[data.length - 1];
                        processTelemetry(latest);
                        
                        // Add missing entries to log
                        const existingCount = elements.logContainer.children.length;
                        for (let i = Math.max(0, data.length - CONFIG.maxLogEntries - 1); i < data.length - 1; i++) {
                            if (existingCount < CONFIG.maxLogEntries) {
                                addLogEntry(data[i], false);
                            }
                        }
                    }
                }
            } catch (e) {
                console.error('[Dashboard] Polling error:', e);
                updateConnectionStatus('disconnected');
            }
        }, CONFIG.pollingInterval);
    }

    function stopPollingFallback() {
        if (state.pollingTimer) {
            clearInterval(state.pollingTimer);
            state.pollingTimer = null;
        }
    }

    // ========================================
    // Telemetry Processing
    // ========================================
    
    function processTelemetry(telemetry) {
        state.lastTelemetry = telemetry;
        state.packetsReceived++;
        if (telemetry.is_valid) {
            state.packetsValid++;
        } else {
            state.packetsErrors++;
        }

        // Update timestamp
        elements.lastUpdate.textContent = formatTime(telemetry.timestamp);

        // Update all panels
        updateFlightMode(telemetry);
        updateAttitude(telemetry);
        updateTemperature(telemetry);
        updatePower(telemetry);
        updateGPS(telemetry);
        updateSunSensors(telemetry);
        updateFlags(telemetry);
        updateLog(telemetry);
        updateMetrics();
    }

    // ========================================
    // Panel Updates
    // ========================================
    
    function updateFlightMode(telemetry) {
        const mode = telemetry.flight_mode || 0;
        const modes = ['BOOT', 'STANDBY', 'ACTIVE', 'EMERGENCY'];
        const subtitles = [
            'Initializing systems...',
            'Waiting for commands...',
            'Mission active',
            'ALERT: Emergency mode!'
        ];

        const modeName = modes[mode] || 'UNKNOWN';
        
        // Update main display
        elements.flightMode.textContent = modeName;
        elements.modeSubtitle.textContent = subtitles[mode] || '';
        elements.modeIndicator.textContent = modeName;

        // Update timeline
        const modeSteps = [
            elements.modeBoot,
            elements.modeStandby,
            elements.modeActive,
            elements.modeEmergency,
        ];

        modeSteps.forEach((step, index) => {
            step.classList.toggle('active', index === mode);
        });
    }

    function updateAttitude(telemetry) {
        const pitch = telemetry.pitch || 0;
        const roll = telemetry.roll || 0;
        const yaw = telemetry.yaw || 0;

        // Store for 3D visualization
        state.attitude = { pitch, roll, yaw };

        // Update text values
        elements.attitudeValue.textContent = `${pitch.toFixed(0)}°/${roll.toFixed(0)}°/${yaw.toFixed(0)}°`;
        elements.pitchValue.textContent = `${pitch.toFixed(1)}°`;
        elements.rollValue.textContent = `${roll.toFixed(1)}°`;
        elements.yawValue.textContent = `${yaw.toFixed(1)}°`;

        // Draw 3D indicator
        drawAttitudeIndicator();
    }

    function drawAttitudeIndicator() {
        const canvas = elements.attitudeCanvas;
        const ctx = canvas.getContext('2d');
        const width = canvas.width;
        const height = canvas.height;
        const centerX = width / 2;
        const centerY = height / 2;

        // Clear canvas
        ctx.clearRect(0, 0, width, height);

        // Convert angles to radians
        const pitchRad = (state.attitude.pitch * Math.PI) / 180;
        const rollRad = (state.attitude.roll * Math.PI) / 180;
        const yawRad = (state.attitude.yaw * Math.PI) / 180;

        const scale = CONFIG.attitudeScale;

        // Draw coordinate axes
        ctx.lineWidth = 2;
        
        // X axis (red)
        ctx.strokeStyle = '#ff5252';
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.lineTo(centerX + scale * Math.cos(yawRad), centerY + scale * Math.sin(yawRad));
        ctx.stroke();
        
        // Y axis (green)
        ctx.strokeStyle = '#00e676';
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.lineTo(centerX + scale * Math.cos(yawRad + 2 * Math.PI / 3), 
                  centerY + scale * Math.sin(yawRad + 2 * Math.PI / 3));
        ctx.stroke();
        
        // Z axis (blue)
        ctx.strokeStyle = '#00d4ff';
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.lineTo(centerX + scale * Math.cos(yawRad + 4 * Math.PI / 3), 
                  centerY + scale * Math.sin(yawRad + 4 * Math.PI / 3));
        ctx.stroke();

        // Draw reference circle
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.2)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.arc(centerX, centerY, scale * 0.7, 0, 2 * Math.PI);
        ctx.stroke();

        // Draw satellite body representation
        const size = 12;
        ctx.save();
        ctx.translate(centerX, centerY);
        ctx.rotate(rollRad);
        
        ctx.strokeStyle = '#00d4ff';
        ctx.lineWidth = 2;
        ctx.strokeRect(-size/2, -size/2, size, size);
        
        // Solar panels
        ctx.strokeRect(-size * 2, -size/3, size, size * 0.66);
        ctx.strokeRect(size, -size/3, size, size * 0.66);
        
        ctx.restore();
    }

    function updateTemperature(telemetry) {
        const temp = telemetry.obc_temp ?? telemetry.temperature ?? 0;
        const humidity = telemetry.humidity ?? 0;

        // Update average
        elements.tempAvg.textContent = `${temp.toFixed(1)}°C`;

        // Update gauges (arc from 0-100%)
        // Temperature gauge: -20°C to 80°C
        const tempPercent = clamp(mapRange(temp, -20, 80, 0, 100), 0, 100);
        const tempArc = (tempPercent / 100) * 157; // 157 = half circumference
        elements.tempGaugeFill.style.strokeDashoffset = 157 - tempArc;
        elements.tempGaugeValue.textContent = `${temp.toFixed(0)}°`;

        // Humidity gauge: 0-100%
        const humPercent = clamp(humidity, 0, 100);
        const humArc = (humPercent / 100) * 157;
        elements.humidityGaugeFill.style.strokeDashoffset = 157 - humArc;
        elements.humidityGaugeValue.textContent = `${humidity.toFixed(0)}%`;

        // Update readings
        elements.obcTemp.textContent = `${temp.toFixed(1)}°C`;
        elements.humidity.textContent = `${humidity.toFixed(1)}%`;
    }

    function updatePower(telemetry) {
        const vbus = telemetry.vbus_voltage ?? 0;
        const vbat = telemetry.vbat_voltage ?? 0;
        const ibus = telemetry.ibus_current ?? 0;
        const isol = telemetry.isol_current ?? 0;

        // Calculate battery percentage (assume 3.0V-4.2V range)
        const batteryPercent = clamp(mapRange(vbat, 3.0, 4.2, 0, 100), 0, 100);
        
        elements.batteryFill.style.width = `${batteryPercent}%`;
        elements.batteryText.textContent = `${batteryPercent.toFixed(0)}%`;
        elements.batteryPercent.textContent = `${batteryPercent.toFixed(0)}%`;

        elements.vbusVoltage.textContent = `${vbus.toFixed(2)} V`;
        elements.vbatVoltage.textContent = `${vbat.toFixed(2)} V`;
        elements.ibusCurrent.textContent = `${ibus.toFixed(0)} mA`;
        elements.isolCurrent.textContent = `${isol.toFixed(0)} mA`;
    }

    function updateGPS(telemetry) {
        const lat = telemetry.latitude ?? 0;
        const lon = telemetry.longitude ?? 0;
        const alt = telemetry.altitude ?? 0;
        const sats = telemetry.sat_count ?? 0;
        const hdop = telemetry.hdop ?? 0;
        const fix = telemetry.gps_fix ?? 0;

        const fixTypes = ['NO FIX', '2D FIX', '3D FIX'];
        const fixStr = fixTypes[fix] || 'NO FIX';

        elements.latitude.textContent = formatCoord(lat, true);
        elements.longitude.textContent = formatCoord(lon, false);
        elements.altitude.textContent = `${alt.toFixed(0)} m`;
        elements.satCount.textContent = sats;
        elements.hdop.textContent = hdop > 0 ? hdop.toFixed(1) : '--';
        elements.gpsFix.textContent = fixStr;
        elements.gpsFixType.textContent = fixStr;
    }

    function updateSunSensors(telemetry) {
        const sunX = telemetry.sun_x ?? 0;
        const sunXNeg = telemetry.sun_x_neg ?? 0;
        const sunY = telemetry.sun_y ?? 0;
        const sunYNeg = telemetry.sun_y_neg ?? 0;

        // Calculate total intensity
        const total = sunX + sunXNeg + sunY + sunYNeg;
        const maxPossible = 4000; // Theoretical max
        const intensity = clamp((total / maxPossible) * 100, 0, 100);
        
        elements.sunIntensity.textContent = `${intensity.toFixed(0)}%`;
        elements.sunAngle.textContent = `${total.toFixed(0)} units`;

        // Update sensor bars
        updateSensorBar(elements.sunX, sunX / 4095 * 100);
        updateSensorBar(elements.sunXNeg, sunXNeg / 4095 * 100);
        updateSensorBar(elements.sunY, sunY / 4095 * 100);
        updateSensorBar(elements.sunYNeg, sunYNeg / 4095 * 100);

        // Update values
        elements.sunXValue.textContent = sunX;
        elements.sunXNegValue.textContent = sunXNeg;
        elements.sunYValue.textContent = sunY;
        elements.sunYNegValue.textContent = sunYNeg;
    }

    function updateSensorBar(element, percent) {
        element.style.width = `${clamp(percent, 0, 100)}%`;
    }

    function updateFlags(telemetry) {
        // Define flags based on telemetry fields
        const flags = [
            { name: 'SAFE', active: telemetry.safe_mode },
            { name: 'COMM', active: telemetry.comm_active },
            { name: 'GPS', active: telemetry.gps_fix > 0 },
            { name: 'SOLAR', active: telemetry.isol_current > 100 },
            { name: 'BURN', active: telemetry.burning },
            { name: 'DEPLOY', active: telemetry.deployed },
        ];

        // Clear and rebuild flags grid
        elements.flagsGrid.innerHTML = '';

        let activeCount = 0;
        let warningCount = 0;
        let errorCount = 0;

        flags.forEach(flag => {
            const item = document.createElement('div');
            item.className = 'flag-item';

            if (flag.active) {
                item.classList.add('active');
                activeCount++;
            } else if (flag.active === false) {
                // False could be warning or normal depending on flag
                item.classList.add('warning');
                warningCount++;
            }

            item.innerHTML = `
                <span class="flag-name">${flag.name}</span>
                <span class="flag-state"></span>
            `;

            elements.flagsGrid.appendChild(item);
        });

        elements.flagsSummary.textContent = `${activeCount}/${warningCount}/${errorCount}`;
    }

    function updateLog(telemetry) {
        addLogEntry(telemetry, true);
    }

    function addLogEntry(telemetry, animate) {
        // Remove empty message if present
        const empty = elements.logContainer.querySelector('.log-empty');
        if (empty) empty.remove();

        const entry = document.createElement('div');
        entry.className = 'log-entry ' + (telemetry.is_valid ? 'valid' : 'invalid');
        
        const time = formatTime(telemetry.timestamp);
        entry.innerHTML = `
            <span class="log-time">${time}</span>
            <span class="log-data">${JSON.stringify(telemetry.raw_packet || telemetry).substring(0, 60)}...</span>
        `;

        elements.logContainer.insertBefore(entry, elements.logContainer.firstChild);

        // Limit entries
        while (elements.logContainer.children.length > CONFIG.maxLogEntries) {
            elements.logContainer.removeChild(elements.logContainer.lastChild);
        }

        elements.packetCount.textContent = `${state.packetsReceived} packets`;
    }

    function updateMetrics() {
        elements.totalPackets.textContent = state.packetsReceived;
        elements.validPackets.textContent = state.packetsValid;
        elements.errorPackets.textContent = state.packetsErrors;
    }

    // ========================================
    // Initialization
    // ========================================
    
    function init() {
        console.log('[Dashboard] Initializing telemetry dashboard');
        
        // Set initial state
        updateConnectionStatus('connecting');
        
        // Initialize WebSocket or polling
        initWebSocket();
        
        // Start attitude animation loop
        requestAnimationFrame(animateAttitude);
    }

    function animateAttitude() {
        // Smooth attitude updates
        drawAttitudeIndicator();
        requestAnimationFrame(animateAttitude);
    }

    // Start when DOM is ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

})();
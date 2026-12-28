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
        pollingInterval: 1000,        // Fallback polling interval (ms) - 1 second
        reconnectInterval: 5000,      // Reconnection attempt interval (ms)
        maxLogEntries: 50,            // Max log entries to display
        maxHistoryPoints: 50,        // Max points in chart history
        attitudeScale: 75,           // Attitude visualization scale (balanced: visible for ±3° changes, doesn't overflow)
        
        // Alert Thresholds
        alertTempWarningHigh: 30,     // °C
        alertTempWarningLow: -10,   // °C
        alertTempCriticalHigh: 40,   // °C
        alertTempCriticalLow: -20,   // °C
        alertVoltageWarning: 4.5,      // V (bus 5V regulado)
        alertVoltageCritical: 4.0,     // V (bus 5V crítico)
        alertBatteryWarning: 20,       // %
        alertBatteryCritical: 10,      // %
        alertBatteryVoltageWarning: 3.3,   // V (LiPo 1S LOW threshold)
        alertBatteryVoltageCritical: 3.0,  // V (LiPo 1S EMERGENCY threshold)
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
        lastResponseIndex: 0,     // Track how many responses we've already displayed
        packetsReceived: 0,
        packetsValid: 0,
        packetsErrors: 0,
        attitude: { pitch: 0, roll: 0, yaw: 0 },
        
        // History buffers for charts
        history: {
            temp: [],
            voltage: [],
            battery: [],
            pitch: [],
            roll: [],
            yaw: [],
            timestamps: [],
        },
        
        // Chart instances
        charts: {
            temp: null,
            voltage: null,
            attitude: null,
        },
    };

    // ========================================
    // Utility Functions
    // ========================================
    
    /**
     * Format timestamp from telemetry
     * Detects if value is Unix seconds or ms since boot
     * JS Date() always interprets as ms:
     * - Unix seconds (> 1e9): multiply by 1000
     * - ms since boot (< 1e9): use directly
     */
    function formatTime(timestamp, utcOffset = 0) {
        if (!timestamp) return '--:--:--';
        
        // Three cases:
        //   > 1e11 → Unix milliseconds (e.g., 1.7e12 in 2024) → use directly
        //   > 1e9  → Unix seconds (e.g., 1.7e9 in 2024) → multiply by 1000
        //   <= 1e9 → ms since boot (e.g., 12345678) → use directly
        const ms = (timestamp > 1e11) ? timestamp : (timestamp > 1e9) ? timestamp * 1000 : timestamp;
        
        const date = new Date(ms);
        
        // If RTC sends UTC, apply offset for local timezone
        if (utcOffset !== 0) {
            date.setHours(date.getHours() + utcOffset);
        }
        
        return date.toLocaleTimeString('en-US', { 
            hour12: false, 
            hour: '2-digit', 
            minute: '2-digit', 
            second: '2-digit' 
        }) + ' UTC';
    }

    /**
     * Format a Date in UTC as HH:MM:SS
     */
    function formatUTCTime(date) {
        return date.toLocaleTimeString('en-US', { 
            hour12: false, 
            hour: '2-digit', 
            minute: '2-digit', 
            second: '2-digit',
            timeZone: 'UTC'
        });
    }

    /**
     * Format a Date in local timezone as HH:MM:SS
     */
    function formatLocalTime(date) {
        return date.toLocaleTimeString('en-US', { 
            hour12: false, 
            hour: '2-digit', 
            minute: '2-digit', 
            second: '2-digit'
        });
    }

    /**
     * Start live UTC clock in the header center (updates every second)
     */
    function startUtcClock() {
        function tick() {
            if (elements.utcClock) {
                elements.utcClock.textContent = formatUTCTime(new Date());
            }
        }
        tick();
        setInterval(tick, 1000);
    }

    /**
     * Resolve telemetry timestamp to milliseconds since epoch
     */
    function resolveTimestampMs(timestamp) {
        if (!timestamp) return null;
        return (timestamp > 1e11) ? timestamp 
             : (timestamp > 1e9) ? timestamp * 1000 
             : timestamp;
    }

    /**
     * Update OBC timestamp (UTC) and local time in the header right
     */
    function updateTimestamps(telemetry) {
        if (!elements.obcTimestamp || !elements.localTimestamp) return;

        const ms = resolveTimestampMs(telemetry.timestamp);
        if (!ms) {
            elements.obcTimestamp.textContent = 'OBC --:--:--';
            elements.localTimestamp.textContent = 'Local --:--:--';
            return;
        }

        const date = new Date(ms);
        elements.obcTimestamp.textContent = `OBC ${formatUTCTime(date)}`;
        // Local time = operator's local time (browser), independent of OBC clock
        elements.localTimestamp.textContent = `Local ${formatLocalTime(new Date())}`;
    }

    /**
     * Format GPS coordinate
     */
    function formatCoord(value, isLatitude) {
        if (value === undefined || value === null || value === 0) {
            return isLatitude ? '--.------' : '---.------';
        }
        return formatNumber(value, 6);
    }

    /**
     * Format number with fixed decimals and forced dot separator
     * (Ensures consistent '.' even in environments with different locales)
     */
    function formatNumber(value, decimals = 1) {
        if (value === undefined || value === null || isNaN(value)) return '--';
        return value.toFixed(decimals).replace(',', '.');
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

    /**
     * Resolve battery state of charge (%) for the dashboard.
     * Prefer the real OBC measurement when the server provides one, then the
     * simulated battery SoC, then a voltage-based estimate for a 1S LiPo cell.
     */
    function resolveBatteryPercent(telemetry) {
        if (telemetry.obc_battery_soc !== undefined && telemetry.obc_battery_soc !== null) {
            const obcSoc = Number(telemetry.obc_battery_soc);
            if (Number.isFinite(obcSoc)) {
                return clamp(obcSoc, 0, 100);
            }
        }
        const batterySoc = Number(telemetry.battery_soc ?? 0);
        if (Number.isFinite(batterySoc) && batterySoc > 0) {
            return clamp(batterySoc, 0, 100);
        }
        const vbat = Number(
            telemetry.vbat_voltage ?? (telemetry.battery_mv ? telemetry.battery_mv / 1000 : 0)
        );
        if (Number.isFinite(vbat) && vbat >= 3.0 && vbat <= 4.2) {
            return clamp(mapRange(vbat, 3.0, 4.2, 0, 100), 0, 100);
        }
        return 0;
    }

    // ========================================
    // Chart Initialization
    // ========================================
    
    function initCharts() {
        // Custom chart styling
        const chartDefaults = {
            responsive: true,
            maintainAspectRatio: false,
            locale: 'en-US',
            animation: { duration: 400, easing: 'easeOutQuart' },
            plugins: {
                legend: {
                    display: true,
                    position: 'top',
                    align: 'center',
                    labels: {
                        color: '#64748b',
                        font: { family: "'JetBrains Mono', monospace", size: 9 },
                        boxWidth: 10,
                        padding: 8,
                        usePointStyle: true,
                        pointStyle: 'circle',
                    },
                },
            },
            scales: {
                x: {
                    display: true,
                    grid: { color: 'rgba(255,255,255,0.03)', drawBorder: false },
                    ticks: { 
                        color: '#4a5568', 
                        font: { size: 8 },
                        maxRotation: 0,
                        autoSkip: true,
                        maxTicksLimit: 6,
                    },
                },
                y: {
                    display: true,
                    grid: { color: 'rgba(255,255,255,0.03)', drawBorder: false },
                    ticks: { 
                        color: '#4a5568', 
                        font: { size: 8 },
                    },
                },
            },
            elements: {
                point: { radius: 0, hitRadius: 10, hoverRadius: 4 },
                line: { tension: 0.4, borderJoinStyle: 'round' },
            },
        };

        // Temperature Chart
        const tempCtx = document.getElementById('tempChart').getContext('2d');
        state.charts.temp = new Chart(tempCtx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: 'OBC Temp',
                    data: [],
                    borderColor: '#00d4ff',
                    backgroundColor: (ctx) => {
                        const gradient = ctx.chart.ctx.createLinearGradient(0, 0, 0, 100);
                        gradient.addColorStop(0, 'rgba(0, 212, 255, 0.25)');
                        gradient.addColorStop(1, 'rgba(0, 212, 255, 0)');
                        return gradient;
                    },
                    fill: true,
                    pointRadius: 0,
                    borderWidth: 2,
                }],
            },
            options: {
                ...chartDefaults,
                scales: {
                    ...chartDefaults.scales,
                    y: {
                        ...chartDefaults.scales.y,
                        min: -20,
                        max: 80,
                        grid: { color: 'rgba(255,255,255,0.02)' },
                    },
                },
            },
        });

        // Voltage Chart
        const voltageCtx = document.getElementById('voltageChart').getContext('2d');
        state.charts.voltage = new Chart(voltageCtx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    {
                        label: 'VBAT',
                        data: [],
                        borderColor: '#10b981',
                        backgroundColor: (ctx) => {
                            const gradient = ctx.chart.ctx.createLinearGradient(0, 0, 0, 100);
                            gradient.addColorStop(0, 'rgba(16, 185, 129, 0.2)');
                            gradient.addColorStop(1, 'rgba(16, 185, 129, 0)');
                            return gradient;
                        },
                        fill: true,
                        pointRadius: 0,
                        borderWidth: 2,
                    },
                    {
                        label: 'Battery',
                        data: [],
                        borderColor: '#f59e0b',
                        backgroundColor: 'transparent',
                        pointRadius: 0,
                        borderWidth: 2,
                        borderDash: [4, 3],
                        yAxisID: 'y1',
                    },
                ],
            },
            options: {
                ...chartDefaults,
                scales: {
                    x: chartDefaults.scales.x,
                    y: {
                        ...chartDefaults.scales.y,
                        min: 6,
                        max: 8,
                        position: 'left',
                        grid: { color: 'rgba(255,255,255,0.02)' },
                    },
                    y1: {
                        ...chartDefaults.scales.y,
                        min: 0,
                        max: 100,
                        position: 'right',
                        grid: { display: false },
                    },
                },
            },
        });

        // Attitude Chart
        const attitudeCtx = document.getElementById('attitudeChart').getContext('2d');
        state.charts.attitude = new Chart(attitudeCtx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    {
                        label: 'Roll',
                        data: [],
                        borderColor: '#22d3ee',
                        pointRadius: 0,
                        borderWidth: 1.5,
                    },
                    {
                        label: 'Pitch',
                        data: [],
                        borderColor: '#f472b6',
                        pointRadius: 0,
                        borderWidth: 1.5,
                    },
                    {
                        label: 'Yaw',
                        data: [],
                        borderColor: '#a78bfa',
                        pointRadius: 0,
                        borderWidth: 1.5,
                    },
                ],
            },
            options: {
                ...chartDefaults,
                scales: {
                    ...chartDefaults.scales,
                    y: {
                        ...chartDefaults.scales.y,
                        suggestedMin: -15,
                        suggestedMax: 15,
                        grid: { color: 'rgba(255,255,255,0.02)' },
                    },
                },
            },
        });
    }

    function updateCharts(telemetry) {
        const rawTs = telemetry.timestamp ?? telemetry.ts ?? Date.now() / 1000;
        // Three cases:
        //   > 1e11 → Unix milliseconds → use directly
        //   > 1e9  → Unix seconds → multiply by 1000
        //   <= 1e9 → ms since boot → use directly
        const ts = (rawTs > 1e11) ? rawTs : (rawTs > 1e9) ? rawTs * 1000 : rawTs;
        const date = new Date(ts);
        const timeStr = date.toLocaleTimeString('en-US', { 
            hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' 
        });

        // Temperature
        const temp = telemetry.obc_temp ?? telemetry.temperature ?? 0;
        addToHistory('temp', temp, timeStr);
        state.charts.temp.data.labels = [...state.history.timestamps];
        state.charts.temp.data.datasets[0].data = [...state.history.temp];
        state.charts.temp.update('none');

        // Voltage & Battery
        const vbat = telemetry.vbat_voltage ?? 0;
        const batteryPercent = resolveBatteryPercent(telemetry);
        addToHistory('voltage', vbat, timeStr);
        addToHistory('battery', batteryPercent, timeStr);
        state.charts.voltage.data.labels = [...state.history.timestamps];
        state.charts.voltage.data.datasets[0].data = [...state.history.voltage];
        state.charts.voltage.data.datasets[1].data = [...state.history.battery];
        state.charts.voltage.update('none');
        document.getElementById('voltageChartValue').textContent = `${formatNumber(vbat, 2)} V`;

        // Attitude
        const pitch = telemetry.pitch ?? telemetry.attitude_pitch ?? 0;
        const roll = telemetry.roll ?? telemetry.attitude_roll ?? 0;
        const yaw = telemetry.yaw ?? telemetry.attitude_yaw ?? 0;
        addToHistory('roll', roll, timeStr);
        addToHistory('pitch', pitch, timeStr);
        addToHistory('yaw', yaw, timeStr);
        state.charts.attitude.data.labels = [...state.history.timestamps];
        state.charts.attitude.data.datasets[0].data = [...state.history.roll];
        state.charts.attitude.data.datasets[1].data = [...state.history.pitch];
        state.charts.attitude.data.datasets[2].data = [...state.history.yaw];
        state.charts.attitude.update('none');
        document.getElementById('attitudeChartValue').textContent = 
            `${formatNumber(roll, 1)}°/${formatNumber(pitch, 1)}°/${formatNumber(yaw, 1)}°`;
    }

    function addToHistory(key, value, timeStr) {
        state.history[key].push(value);
        if (key === 'pitch') { // only add timestamp once
            state.history.timestamps.push(timeStr);
        }
        
        // Trim to max points
        const max = CONFIG.maxHistoryPoints;
        if (state.history[key].length > max) {
            state.history[key].shift();
            if (key === 'pitch' && state.history.timestamps.length > max) {
                state.history.timestamps.shift();
            }
        }
    }

    // ========================================
    // DOM Elements
    // ========================================
    const elements = {
        connectionStatus: document.getElementById('connectionStatus'),
        utcClock: document.getElementById('utcClock'),
        obcTimestamp: document.getElementById('obcTimestamp'),
        localTimestamp: document.getElementById('localTimestamp'),
        
        flightMode: document.getElementById('flightMode'),
        modeSubtitle: document.getElementById('modeSubtitle'),
        modeIndicator: document.getElementById('modeIndicator'),
        modeBoot: document.getElementById('modeBoot'),
        modeSafe: document.getElementById('modeSafe'),
        modeDetumble: document.getElementById('modeDetumble'),
        modeNominal: document.getElementById('modeNominal'),
        modeDiagnostic: document.getElementById('modeDiagnostic'),
        modePayload: document.getElementById('modePayload'),
        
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
        busPower: document.getElementById('busPower'),
        solarVoltage: document.getElementById('solarVoltage'),
        solarPower: document.getElementById('solarPower'),
        energyState: document.getElementById('energyState'),
        obcBatterySoc: document.getElementById('obcBatterySoc'),
        
        latitude: document.getElementById('latitude'),
        longitude: document.getElementById('longitude'),
        altitude: document.getElementById('altitude'),
        satCount: document.getElementById('satCount'),
        hdop: document.getElementById('hdop'),
        gpsFix: document.getElementById('gpsFix'),
        gpsFixType: document.getElementById('gpsFixType'),
        gpsSourceIndicator: document.getElementById('gpsSourceIndicator'),
        
        sunIntensity: document.getElementById('sunIntensity'),
        sunAngle: document.getElementById('sunAngle'),
        sunX: document.getElementById('sunX'),
        sunY: document.getElementById('sunY'),
        sunXValue: document.getElementById('sunXValue'),
        sunYValue: document.getElementById('sunYValue'),
        sunSvg: document.getElementById('sunSvg'),
        
        flagsGrid: document.getElementById('flagsGrid'),
        flagsSummary: document.getElementById('flagsSummary'),
        
        logContainer: document.getElementById('logContainer'),
        packetCount: document.getElementById('packetCount'),
        
        detailTimestamp: document.getElementById('detailTimestamp'),
        detailContent: document.getElementById('detailContent'),
        
        totalPackets: document.getElementById('totalPackets'),
        validPackets: document.getElementById('validPackets'),
        errorPackets: document.getElementById('errorPackets'),
    };
    
    let selectedLogEntry = null;
    let logEntriesData = [];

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
        // Use polling instead of WebSocket for stability
        // WebSocket was disconnecting frequently
        startPollingFallback();
    }

    function startPollingFallback() {
        if (state.pollingTimer) return;
        
        console.log('[Dashboard] Starting polling fallback');
        // Only show "connecting" if we're not already connected
        if (!state.connected) {
            updateConnectionStatus('connecting');
        }
        
        // Poll for telemetry and command responses
        state.pollingTimer = setInterval(async () => {
            try {
                // Poll for latest telemetry
                const response = await fetch('/api/latest');
                if (response.ok) {
                    const data = await response.json();
                    
                    console.log('[Dashboard] Received telemetry:', data.flight_mode, 'mode');
                    
                    if (!state.connected) {
                        updateConnectionStatus('connected');
                    }
                    
                    // Process single latest packet with GPS fallback
                    processTelemetry(data);
                } else {
                    console.error('[Dashboard] Failed to fetch telemetry:', response.status);
                }
                
                // Poll for command responses using ?since= for efficiency
                const respResponse = await fetch(`/api/responses?since=${state.lastResponseIndex}`);
                if (respResponse.ok) {
                    const newResponses = await respResponse.json();
                    
                    if (Array.isArray(newResponses) && newResponses.length > 0) {
                        // Got new responses, display them
                        newResponses.forEach(resp => {
                            addToCommandHistory(resp, 'received');
                        });
                        state.lastResponseIndex += newResponses.length;
                    }
                    // If empty array: nothing new, keep index as is (do NOT reset)
                }
            } catch (e) {
                console.error('[Dashboard] Polling error:', e.message);
                if (!state.connected) {
                    updateConnectionStatus('disconnected');
                }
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

        // Update OBC timestamp and local time
        updateTimestamps(telemetry);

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
        
        // Update charts
        if (state.charts.temp) {
            updateCharts(telemetry);
        }
        
        // Check alerts
        checkAlerts(telemetry);
    }

    // ========================================
    // Panel Updates
    // ========================================
    
    function updateFlightMode(telemetry) {
        const mode = telemetry.mission_phase ?? 0;
        // OBC flight modes: 0=BOOT, 1=SAFE, 2=DETUMBLE, 3=NOMINAL, 4=DIAGNOSTIC, 5=PAYLOAD
        const modes = ['BOOT', 'SAFE', 'DETUMBLE', 'NOMINAL', 'DIAGNOSTIC', 'PAYLOAD'];
        const subtitles = [
            'Initializing systems...',
            'Safe mode — minimal loads',
            'Detumbling — B-dot active',
            'Nominal — 3-axis control',
            'Diagnostic — ground command',
            'Payload operations active'
        ];
        const modeColors = [
            'var(--status-yellow)',
            'var(--status-red)',
            'var(--status-orange)',
            'var(--status-green)',
            'var(--accent-cyan)',
            'var(--accent-magenta)'
        ];

        const modeName = modes[mode] || 'UNKNOWN';
        
        // Update main display
        elements.flightMode.textContent = modeName;
        elements.modeSubtitle.textContent = subtitles[mode] || '';
        elements.modeIndicator.textContent = modeName;
        // Color the indicator badge to match the current mode
        if (mode >= 0 && mode < modeColors.length) {
            elements.modeIndicator.style.color = modeColors[mode];
            elements.modeIndicator.style.borderColor = modeColors[mode];
        }

        // Update timeline
        const modeSteps = [
            elements.modeBoot,
            elements.modeSafe,
            elements.modeDetumble,
            elements.modeNominal,
            elements.modeDiagnostic,
            elements.modePayload,
        ];

        modeSteps.forEach((step, index) => {
            step.classList.toggle('active', index === mode);
        });
    }

    function updateAttitude(telemetry) {
        const pitch = telemetry.pitch ?? telemetry.attitude_pitch ?? 0;
        const roll = telemetry.roll ?? telemetry.attitude_roll ?? 0;
        const yaw = telemetry.yaw ?? telemetry.attitude_yaw ?? 0;

        // Store for 3D visualization
        state.attitude = { pitch, roll, yaw };

        // Update text values (order: Roll, Pitch, Yaw)
        elements.attitudeValue.textContent = `${formatNumber(roll, 1)}°/${formatNumber(pitch, 1)}°/${formatNumber(yaw, 1)}°`;
        elements.rollValue.textContent = `${formatNumber(roll, 1)}°`;
        elements.pitchValue.textContent = `${formatNumber(pitch, 1)}°`;
        elements.yawValue.textContent = `${formatNumber(yaw, 1)}°`;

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
        const radius = Math.min(width, height) * 0.45;
        
        // Clear canvas
        ctx.clearRect(0, 0, width, height);
        
        // Convert angles to radians
        const pitchRad = (state.attitude.pitch * Math.PI) / 180;
        const rollRad = (state.attitude.roll * Math.PI) / 180;
        const yawRad = (state.attitude.yaw * Math.PI) / 180;
        
        // ========================================
        // 3D Rotation Matrix (Body to World)
        // ========================================
        // Full rotation matrix R = Rz(yaw) * Ry(pitch) * Rx(roll)
        const cosY = Math.cos(yawRad);
        const sinY = Math.sin(yawRad);
        const cosP = Math.cos(pitchRad);
        const sinP = Math.sin(pitchRad);
        const cosR = Math.cos(rollRad);
        const sinR = Math.sin(rollRad);
        
        const r11 = cosY * cosP;
        const r12 = cosY * sinP * sinR - sinY * cosR;
        const r13 = cosY * sinP * cosR + sinY * sinR;
        
        const r21 = sinY * cosP;
        const r22 = sinY * sinP * sinR + cosY * cosR;
        const r23 = sinY * sinP * cosR - cosY * sinR;
        
        const r31 = -sinP;
        const r32 = cosP * sinR;
        const r33 = cosP * cosR;
        
        // ========================================
        // DRAW 3D CUBE (Satellite) - ISOMETRIC VIEW
        // ========================================
        // We draw a proper 3D cube that rotates in 3D
        // Using isometric projection for better 3D perception
        
        const cubeSize = radius * 0.3;
        
        // Define cube vertices (before rotation)
        const vertices = [
            { x: -1, y: -1, z: -1 },  // 0: back-bottom-left
            { x:  1, y: -1, z: -1 },  // 1: back-bottom-right
            { x:  1, y:  1, z: -1 },  // 2: back-top-right
            { x: -1, y:  1, z: -1 },  // 3: back-top-left
            { x: -1, y: -1, z:  1 },  // 4: front-bottom-left
            { x:  1, y: -1, z:  1 },  // 5: front-bottom-right
            { x:  1, y:  1, z:  1 },  // 6: front-top-right
            { x: -1, y:  1, z:  1 },  // 7: front-top-left
        ];
        
        // Apply rotation matrix to each vertex
        const rotated = vertices.map(v => {
            return {
                x: r11 * v.x + r12 * v.y + r13 * v.z,
                y: r21 * v.x + r22 * v.y + r23 * v.z,
                z: r31 * v.x + r32 * v.y + r33 * v.z,
            };
        });
        
        // Isometric projection: (x, y, z) → (x - z, y - z/2) scaled
        const isoScale = cubeSize * 0.5;
        const projected = rotated.map(v => {
            return {
                x: centerX + (v.x - v.z) * isoScale,
                y: centerY + (v.y - v.z * 0.5) * isoScale,
            };
        });
        
        // Define cube faces (each face is 4 vertices)
        const faces = [
            { verts: [0, 1, 2, 3], color: 'rgba(0, 212, 255, 0.3)' },    // Back (Z-)
            { verts: [4, 5, 6, 7], color: 'rgba(0, 212, 255, 0.6)' },    // Front (Z+) - brightest
            { verts: [0, 4, 5, 1], color: 'rgba(0, 150, 200, 0.4)' },    // Bottom (Y-)
            { verts: [2, 3, 7, 6], color: 'rgba(0, 150, 200, 0.4)' },    // Top (Y+)
            { verts: [0, 3, 7, 4], color: 'rgba(0, 100, 180, 0.4)' },    // Left (X-)
            { verts: [1, 5, 6, 2], color: 'rgba(0, 100, 180, 0.4)' },    // Right (X+)
        ];
        
        // Draw cube faces (painter's algorithm: back to front based on z)
        const sortedFaces = faces.map((face, i) => {
            const avgZ = face.verts.reduce((sum, idx) => sum + rotated[idx].z, 0) / 4;
            return Object.assign({}, face, { avgZ: avgZ, index: i });
        }).sort((a, b) => a.avgZ - b.avgZ);  // Back faces first
        
        sortedFaces.forEach(face => {
            ctx.fillStyle = face.color;
            ctx.strokeStyle = '#00d4ff';
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.moveTo(projected[face.verts[0]].x, projected[face.verts[0]].y);
            ctx.lineTo(projected[face.verts[1]].x, projected[face.verts[1]].y);
            ctx.lineTo(projected[face.verts[2]].x, projected[face.verts[2]].y);
            ctx.lineTo(projected[face.verts[3]].x, projected[face.verts[3]].y);
            ctx.closePath();
            ctx.fill();
            ctx.stroke();
        });
        
        // ========================================
        // DRAW AXES (from center, outside the cube)
        // ========================================
        const axisLength = radius * 0.7;
        
        // X axis (red, forward) - the axis that points forward
        const xAxisEnd = {
            x: centerX + r11 * axisLength,
            y: centerY - r21 * axisLength,  // Invert Y for screen
        };
        ctx.strokeStyle = '#ff5252';
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.lineTo(xAxisEnd.x, xAxisEnd.y);
        ctx.stroke();
        
        // Y axis (green, left)
        const yAxisEnd = {
            x: centerX + r12 * axisLength,
            y: centerY - r22 * axisLength,
        };
        ctx.strokeStyle = '#00e676';
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.lineTo(yAxisEnd.x, yAxisEnd.y);
        ctx.stroke();
        
        // Z axis (blue, up)
        const zAxisEnd = {
            x: centerX + r13 * axisLength,
            y: centerY - r23 * axisLength,
        };
        ctx.strokeStyle = '#00d4ff';
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.lineTo(zAxisEnd.x, zAxisEnd.y);
        ctx.stroke();
        
        // Draw axis labels at the tips
        ctx.font = 'bold 12px Outfit, sans-serif';
        ctx.fillStyle = '#ff5252';
        ctx.fillText('X', xAxisEnd.x + 5, xAxisEnd.y);
        ctx.fillStyle = '#00e676';
        ctx.fillText('Y', yAxisEnd.x + 5, yAxisEnd.y);
        ctx.fillStyle = '#00d4ff';
        ctx.fillText('Z', zAxisEnd.x + 5, zAxisEnd.y);
    }

    function updateTemperature(telemetry) {
        const temp = telemetry.obc_temp ?? telemetry.temperature ?? 0;
        const humidity = telemetry.humidity ?? 0;

        // Update average
        elements.tempAvg.textContent = `${formatNumber(temp, 1)}°C`;

        // Update gauges (arc from 0-100%)
        // Temperature gauge: -20°C to 80°C
        const tempPercent = clamp(mapRange(temp, -20, 80, 0, 100), 0, 100);
        const tempArc = (tempPercent / 100) * 157; // 157 = half circumference
        elements.tempGaugeFill.style.strokeDashoffset = 157 - tempArc;
        elements.tempGaugeValue.textContent = `${formatNumber(temp, 0)}°`;

        // Humidity gauge: 0-100%
        const humPercent = clamp(humidity, 0, 100);
        const humArc = (humPercent / 100) * 157;
        elements.humidityGaugeFill.style.strokeDashoffset = 157 - humArc;
        elements.humidityGaugeValue.textContent = `${formatNumber(humPercent, 0)}%`;

        // Update readings
        elements.obcTemp.textContent = `${formatNumber(temp, 1)}°C`;
        elements.humidity.textContent = `${formatNumber(humidity, 1)}%`;
    }

    function updatePower(telemetry) {
        const vbus = telemetry.vbus_voltage ?? (telemetry.voltage ? telemetry.voltage / 1000 : 0);
        const vbat = telemetry.vbat_voltage ?? 0;
        const ibus = telemetry.ibus_current ?? telemetry.current ?? 0;
        const isol = telemetry.isol_current ?? 0;
        const pbus = telemetry.power_mw ?? telemetry.pbus_mw ?? 0;
        const solV = telemetry.solar_voltage_mv ? telemetry.solar_voltage_mv / 1000 : 0;
        const solP = telemetry.solar_power_mw ?? 0;

        // Battery SoC: prefer the real OBC charge, then simulated SoC, then voltage
        const batteryPercent = resolveBatteryPercent(telemetry);

        elements.batteryFill.style.width = `${batteryPercent}%`;
        elements.batteryText.textContent = `${formatNumber(batteryPercent, 0)}%`;
        elements.batteryPercent.textContent = `${formatNumber(batteryPercent, 0)}%`;

        elements.vbusVoltage.textContent = `${formatNumber(vbus, 2)} V`;
        elements.vbatVoltage.textContent = vbat > 0 ? `${formatNumber(vbat, 2)} V` : '-- V';
        elements.ibusCurrent.textContent = `${formatNumber(ibus, 0)} mA`;
        elements.isolCurrent.textContent = `${formatNumber(isol, 0)} mA`;
        elements.busPower.textContent = `${formatNumber(pbus, 0)} mW`;
        elements.solarVoltage.textContent = `${formatNumber(solV, 2)} V`;
        elements.solarPower.textContent = `${formatNumber(solP, 0)} mW`;

        // Energy state from flags[7:5]: 0=NOMINAL, 1=LOW, 2=CRITICAL, 3=EMERGENCY
        const rawFlags = telemetry.flags ?? 0;
        const energy = telemetry.energy_state ?? ((rawFlags >> 5) & 0x07);
        const energyLabels = ['NOMINAL', 'LOW', 'CRITICAL', 'EMRGNCY'];
        const energyColors = ['#10b981', '#f59e0b', '#fb923c', '#ef4444'];
        const energyLabel = energyLabels[energy] ?? 'UNKNOWN';
        const energyColor = energyColors[energy] ?? '#9ca8b8';
        elements.energyState.textContent = energyLabel;
        elements.energyState.style.color = energyColor;

        // OBC battery SoC: use real value if available, else estimate only from
        // a plausible 1S LiPo voltage (3.0-4.2 V).
        const vbatForSoc = telemetry.vbat_voltage ?? 0;
        const obcSoc = telemetry.obc_battery_soc ?? ((vbatForSoc >= 3.0 && vbatForSoc <= 4.2)
            ? clamp(mapRange(vbatForSoc, 3.0, 4.2, 0, 100), 0, 100)
            : 0);
        if (elements.obcBatterySoc) {
            if (obcSoc > 0) {
                elements.obcBatterySoc.textContent = `${formatNumber(obcSoc, 0)}%`;
            } else {
                elements.obcBatterySoc.textContent = '--%';
            }
        }
    }

    function updateGPS(telemetry) {
        // Check GPS source: "obc" = real hardware GPS, "propagator" = simulated fallback
        const gpsSource = telemetry.gps_source ?? telemetry.gs ?? 'obc';
        
        // Get GPS coordinates - use OBC GPS if valid, otherwise use propagator fallback
        let lat, lon, alt;
        if (gpsSource === 'propagator') {
            // Use propagator GPS for display when OBC GPS invalid
            lat = telemetry.gps_propagator_lat ?? telemetry.gp?.[0] ?? telemetry.latitude ?? telemetry.gps_lat ?? 0;
            lon = telemetry.gps_propagator_lon ?? telemetry.gp?.[1] ?? telemetry.longitude ?? telemetry.gps_lon ?? 0;
            alt = telemetry.gps_propagator_alt ?? telemetry.gp?.[2] ?? telemetry.altitude ?? telemetry.gps_alt ?? 0;
        } else {
            // Use real OBC GPS (primary)
            lat = telemetry.latitude ?? telemetry.gps_lat ?? 0;
            lon = telemetry.longitude ?? telemetry.gps_lon ?? 0;
            alt = telemetry.altitude ?? telemetry.gps_alt ?? 0;
        }
        
        const sats = telemetry.sat_count ?? telemetry.satellites ?? 0;
        const hdop = telemetry.hdop ?? 0;
        const fix = telemetry.gps_fix ?? telemetry.gps_valid ?? 0;
        
        const fixTypes = ['', '2D FIX', '3D FIX'];
        const fixStr = fixTypes[fix] || 'NO FIX';
        const simIndicator = gpsSource === 'propagator' ? ' [SIM]' : '';

        elements.latitude.textContent = formatCoord(lat, true);
        elements.longitude.textContent = formatCoord(lon, false);
        elements.altitude.textContent = `${formatNumber(alt, 0)} m`;
        elements.satCount.textContent = sats;
        elements.hdop.textContent = hdop > 0 ? formatNumber(hdop, 1) : '--';
        elements.gpsFix.textContent = fixStr + simIndicator;
        elements.gpsFixType.textContent = fixStr + simIndicator;
        
        // Update GPS source indicator
        if (elements.gpsSourceIndicator) {
            elements.gpsSourceIndicator.className = 'gps-source-indicator ' + gpsSource;
            elements.gpsSourceIndicator.textContent = gpsSource === 'propagator' ? 'SIM' : 'OBC';
        }
    }

    function updateSunSensors(telemetry) {
        // OBC sends: sx=0.91, sy=0.86 (0.0-1.0 normalized)
        // API sends: sun_sensor_x, sun_sensor_y
        const sunX = telemetry.sun_x ?? telemetry.sx ?? telemetry.sun_sensor_x ?? 0;
        const sunY = telemetry.sun_y ?? telemetry.sy ?? telemetry.sun_sensor_y ?? 0;
        
        // Calculate total intensity and display percentages
        const sunXPercent = (sunX * 100);
        const sunYPercent = (sunY * 100);
        const total = sunX + sunY;
        const intensity = clamp(total * 50, 0, 100);
        
        elements.sunIntensity.textContent = `${formatNumber(intensity, 0)}%`;
        elements.sunAngle.textContent = `${formatNumber(total * 100, 0)} units`;

        // Eclipse mode: when combined sun sensor reading is below cutoff,
        // the SVG icon switches from a sun to an eclipse (dark moon + corona ring).
        const ECLIPSE_CUTOFF = 0.1;  // total < 0.1 → eclipse (both sensors near zero)
        const isEclipse = total < ECLIPSE_CUTOFF;
        if (elements.sunSvg) {
            elements.sunSvg.classList.toggle('eclipse', isEclipse);
        }

        // Update sensor bars with color based on intensity
        // 0-30%: red (.low), 30-70%: yellow (.medium), 70-100%: green (.high)
        function getSunClass(percent) {
            if (percent < 30) return 'low';
            if (percent < 70) return 'medium';
            return 'high';
        }
        
        const sunColors = { low: '#ef4444', medium: '#f59e0b', high: '#10b981' };
        
        if (elements.sunX) {
            const sunXClass = getSunClass(sunXPercent);
            elements.sunX.classList.remove('low', 'medium', 'high');
            elements.sunX.classList.add(sunXClass);
            elements.sunX.style.width = `${sunXPercent}%`;
            elements.sunX.style.backgroundColor = sunColors[sunXClass];
            elements.sunX.style.boxShadow = `0 0 10px ${sunColors[sunXClass]}80`;
        }
        if (elements.sunY) {
            const sunYClass = getSunClass(sunYPercent);
            elements.sunY.classList.remove('low', 'medium', 'high');
            elements.sunY.classList.add(sunYClass);
            elements.sunY.style.width = `${sunYPercent}%`;
            elements.sunY.style.backgroundColor = sunColors[sunYClass];
            elements.sunY.style.boxShadow = `0 0 10px ${sunColors[sunYClass]}80`;
        }

        // Update values (show as percentage 0-100%)
        if (elements.sunXValue) elements.sunXValue.textContent = `${formatNumber(sunXPercent, 0)}%`;
        if (elements.sunYValue) elements.sunYValue.textContent = `${formatNumber(sunYPercent, 0)}%`;
    }

    function updateSensorBar(element, percent) {
        element.style.width = `${clamp(percent, 0, 100)}%`;
    }

    function updateFlags(telemetry) {
        // Flags byte from OBC firmware (telemetry_task.c):
        //   Bit 0: IMU_VALID      sensor valid
        //   Bit 1: TEMP_VALID     sensor valid
        //   Bit 2: HUMIDITY_VALID sensor valid
        //   Bit 3: LUX_VALID      sensor valid
        //   Bit 4: RTC_VALID      RTC data fresh
        //   Bits 7:5: energy_state (shown in Power panel)
        const rawFlags = telemetry.flags ?? 0;

        // Helper: check if a telemetry field has a real reading (non-default value)
        const hasData = (val) => val !== undefined && val !== null && val !== 0;

        // COMM = ground station heartbeat: true if we received valid telemetry
        // in the last 5 seconds (computed client-side, not from OBC flags byte).
        // Uses received_at (server receive time) when available; falls back to
        // telemetry.timestamp (which may be ms-since-boot from OBC JSON format).
        const now = Date.now() / 1000;
        const packetAge = now - (telemetry.received_at ?? telemetry.timestamp ?? now);
        const commActive = telemetry.is_valid && packetAge < 5;

        // Each flag is active if EITHER the OBC flags byte says so,
        // OR the telemetry data contains a real sensor reading (data-driven fallback).
        // This handles cases where the OBC flags byte isn't updated but data flows.
        const flags = [
            { name: 'IMU',   active: Boolean(rawFlags & 0x01) || hasData(telemetry.attitude_roll) || hasData(telemetry.roll) },
            { name: 'TEMP',  active: Boolean(rawFlags & 0x02) || hasData(telemetry.temperature) || hasData(telemetry.obc_temp) },
            { name: 'HUMID', active: Boolean(rawFlags & 0x04) || hasData(telemetry.humidity) },
            { name: 'LUX',   active: Boolean(rawFlags & 0x08) || (telemetry.lux ?? 0) > 0 },
            { name: 'RTC',   active: Boolean(rawFlags & 0x10) || (telemetry.timestamp ?? 0) > 1000000 },
            { name: 'COMM',  active: commActive },
            { name: 'GPS',   active: (telemetry.gps_fix ?? telemetry.gps_valid ?? 0) > 0 },
            { name: 'SOLAR', active: (telemetry.solar_power_mw || telemetry.isol_current || 0) > 50 },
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

        // Store telemetry data with index
        const entryData = {
            index: logEntriesData.length,
            telemetry: telemetry,
            timestamp: telemetry.timestamp
        };
        logEntriesData.push(entryData);

        const entry = document.createElement('div');
        entry.className = 'log-entry ' + (telemetry.is_valid ? 'valid' : 'invalid');
        
        const time = formatTime(telemetry.timestamp);
        entry.innerHTML = `
            <span class="log-time">${time}</span>
            <span class="log-data">${JSON.stringify(telemetry.raw_packet || telemetry).substring(0, 60)}...</span>
        `;
        
        // Click handler to show detail
        entry.addEventListener('click', () => {
            // Remove selected class from previous
            if (selectedLogEntry) {
                selectedLogEntry.classList.remove('selected');
            }
            entry.classList.add('selected');
            selectedLogEntry = entry;
            
            // Show detail
            updateDetailPanel(telemetry);
        });

        elements.logContainer.insertBefore(entry, elements.logContainer.firstChild);

        // Limit entries
        while (elements.logContainer.children.length > CONFIG.maxLogEntries) {
            elements.logContainer.removeChild(elements.logContainer.lastChild);
            logEntriesData.shift();
        }

        elements.packetCount.textContent = `${state.packetsReceived} packets`;
    }

    function updateDetailPanel(telemetry) {
        if (!elements.detailContent) return;
        
        const time = formatTime(telemetry.timestamp);
        if (elements.detailTimestamp) {
            elements.detailTimestamp.textContent = time;
        }
        
        const isValid = telemetry.is_valid !== false;
        
        let html = `
            <div class="detail-section">
                <div class="detail-section-title">Status</div>
                <div class="detail-row">
                    <span class="detail-key">Valid</span>
                    <span class="detail-value ${isValid ? 'valid' : 'invalid'}">${isValid ? 'YES' : 'NO'}</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">Timestamp</span>
                    <span class="detail-value">${time}</span>
                </div>
            </div>
        `;
        
        const mode = telemetry.mission_phase ?? 0;
        const modes = ['BOOT', 'SAFE', 'DETUMBLE', 'NOMINAL', 'DIAGNOSTIC', 'PAYLOAD'];
        html += `
            <div class="detail-section">
                <div class="detail-section-title">Flight Mode</div>
                <div class="detail-row">
                    <span class="detail-key">Mode</span>
                    <span class="detail-value">${modes[mode] || 'UNKNOWN'}</span>
                </div>
            </div>
        `;
        
        const pitch = telemetry.attitude_pitch ?? 0;
        const roll = telemetry.roll ?? telemetry.attitude_roll ?? 0;
        const yaw = telemetry.yaw ?? telemetry.attitude_yaw ?? 0;
        html += `
            <div class="detail-section">
                <div class="detail-section-title">Attitude</div>
                <div class="detail-row">
                    <span class="detail-key">Roll</span>
                    <span class="detail-value">${formatNumber(roll, 2)}°</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">Pitch</span>
                    <span class="detail-value">${formatNumber(pitch, 2)}°</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">Yaw</span>
                    <span class="detail-value">${formatNumber(yaw, 2)}°</span>
                </div>
            </div>
        `;
        
        const vbus = telemetry.vbus_voltage ?? (telemetry.voltage ? telemetry.voltage / 1000 : 0);
        const vbat = telemetry.vbat_voltage ?? 0;
        const ibus = telemetry.ibus_current ?? telemetry.current ?? 0;
        const isol = telemetry.isol_current ?? 0;
        const detailBatterySoc = telemetry.battery_soc ?? 0;
        const detailBatteryPct = detailBatterySoc > 0
            ? clamp(detailBatterySoc, 0, 100)
            : (vbat >= 3.0 && vbat <= 4.2
                ? clamp(mapRange(vbat, 3.0, 4.2, 0, 100), 0, 100)
                : 0);
        const detailObcSoc = telemetry.obc_battery_soc ?? 0;
        html += `
            <div class="detail-section">
                <div class="detail-section-title">Power</div>
                <div class="detail-row">
                    <span class="detail-key">VBUS</span>
                    <span class="detail-value">${formatNumber(vbus, 2)} V</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">VBAT</span>
                    <span class="detail-value">${vbat > 0 ? `${formatNumber(vbat, 2)} V` : '-- V'}</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">I BUS</span>
                    <span class="detail-value">${formatNumber(ibus, 0)} mA</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">I SOL</span>
                    <span class="detail-value">${formatNumber(isol, 0)} mA</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">Sim Bat</span>
                    <span class="detail-value">${formatNumber(detailBatteryPct, 0)}%</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">OBC Bat</span>
                    <span class="detail-value">${detailObcSoc > 0 ? formatNumber(detailObcSoc, 0) + '%' : '--%'}</span>
                </div>
            </div>
        `;
        
        const temp = telemetry.obc_temp ?? telemetry.temperature ?? 0;
        const humidity = telemetry.humidity ?? 0;
        html += `
            <div class="detail-section">
                <div class="detail-section-title">Temperature</div>
                <div class="detail-row">
                    <span class="detail-key">OBC Temp</span>
                    <span class="detail-value">${formatNumber(temp, 1)}°C</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">Humidity</span>
                    <span class="detail-value">${formatNumber(humidity, 1)}%</span>
                </div>
            </div>
        `;
        
        const lat = telemetry.gps_lat ?? telemetry.latitude ?? 0;
        const lon = telemetry.gps_lon ?? telemetry.longitude ?? 0;
        const alt = telemetry.gps_alt ?? telemetry.altitude ?? 0;
        const sats = telemetry.satellites ?? telemetry.sat_count ?? 0;
        const gpsValid = telemetry.gps_valid ?? telemetry.gps_fix ?? 0;
        html += `
            <div class="detail-section">
                <div class="detail-section-title">GPS</div>
                <div class="detail-row">
                    <span class="detail-key">Latitude</span>
                    <span class="detail-value">${formatCoord(lat, true)}</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">Longitude</span>
                    <span class="detail-value">${formatCoord(lon, false)}</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">Altitude</span>
                    <span class="detail-value">${formatNumber(alt, 0)} m</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">Satellites</span>
                    <span class="detail-value">${sats}</span>
                </div>
                <div class="detail-row">
                    <span class="detail-key">Fix</span>
                    <span class="detail-value">${gpsValid > 0 ? 'FIXED' : 'NO FIX'}</span>
                </div>
            </div>
        `;
        
        html += `
            <div class="detail-section">
                <div class="detail-section-title">Raw Data</div>
                <div class="detail-json">${JSON.stringify(telemetry, null, 2)}</div>
            </div>
        `;
        
        elements.detailContent.innerHTML = html;
    }

    function updateMetrics() {
        elements.totalPackets.textContent = state.packetsReceived;
        elements.validPackets.textContent = state.packetsValid;
        elements.errorPackets.textContent = state.packetsErrors;
    }

    // ========================================
    // Alert System
    // ========================================
    
    function checkAlerts(telemetry) {
        const temp = telemetry.obc_temp ?? telemetry.temperature ?? 0;
        const vbat = telemetry.vbat_voltage ?? 0;
        const batteryPercent = resolveBatteryPercent(telemetry);
        
        // Temperature alerts
        const tempPanel = document.querySelector('.temp-panel');
        tempPanel.classList.remove('alert-warning', 'alert-critical');
        if (temp > CONFIG.alertTempCriticalHigh || temp < CONFIG.alertTempCriticalLow) {
            tempPanel.classList.add('alert-critical');
        } else if (temp > CONFIG.alertTempWarningHigh || temp < CONFIG.alertTempWarningLow) {
            tempPanel.classList.add('alert-warning');
        }
        
        // Power/Battery alerts
        // Bus voltage (5V regulated) vs Battery voltage (LiPo 1S 3.0-4.2V)
        const powerPanel = document.querySelector('.power-panel');
        powerPanel.classList.remove('alert-warning', 'alert-critical');
        
        // Bus voltage alert (5V bus)
        const vbus = telemetry.vbus_voltage ?? (telemetry.voltage ? telemetry.voltage / 1000 : 0);
        if (vbus > 0 && vbus < CONFIG.alertVoltageCritical) {
            powerPanel.classList.add('alert-critical');
        } else if (vbus > 0 && vbus < CONFIG.alertVoltageWarning) {
            powerPanel.classList.add('alert-warning');
        }
        
        // Battery voltage alert (LiPo 1S 3.0-4.2V)
        // Use energy_state from OBC for most accurate alert, fall back to voltage
        const energy = telemetry.energy_state ?? ((telemetry.flags ?? 0) >> 5 & 0x07);
        if (energy >= 3 || (vbat > 0 && vbat < CONFIG.alertBatteryVoltageCritical)) {
            powerPanel.classList.add('alert-critical');
        } else if (energy >= 2 || (vbat > 0 && vbat < CONFIG.alertBatteryVoltageWarning)) {
            powerPanel.classList.add('alert-warning');
        }
        
        // Battery SoC alert (overrides to more severe if battery is critical)
        if (batteryPercent > 0) {
            if (batteryPercent < CONFIG.alertBatteryCritical) {
                powerPanel.classList.add('alert-critical');
            } else if (batteryPercent < CONFIG.alertBatteryWarning) {
                powerPanel.classList.add('alert-warning');
            }
        }
    }

    // ========================================
    // Initialization
    // ========================================
    
    function init() {
        console.log('[Dashboard] Initializing telemetry dashboard');
        
        // Set initial state
        updateConnectionStatus('connecting');
        
        // Initialize charts
        initCharts();
        
        // Start live UTC clock
        startUtcClock();
        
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

    // ========================================
    // Command Console
    // ========================================

    function initCommandConsole() {
        const input = document.getElementById('commandInput');
        const btn = document.getElementById('sendCommandBtn');
        const history = document.getElementById('commandHistory');
        const toggleBtn = document.getElementById('toggleConsoleBtn');
        const minimizeBtn = document.getElementById('minimizeConsoleBtn');
        const commandPanel = document.getElementById('commandPanel');
        const dashboard = document.querySelector('.dashboard');

        if (!input || !btn || !history) return;

        // Toggle logic
        const toggleConsole = () => {
            if (!commandPanel) return;
            commandPanel.classList.toggle('collapsed');
            if (dashboard) {
                dashboard.classList.toggle('console-expanded');
            }
        };

        if (toggleBtn) toggleBtn.addEventListener('click', toggleConsole);
        if (minimizeBtn) minimizeBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            toggleConsole();
        });
        
        // Clear console button
        const clearBtn = document.getElementById('clearConsoleBtn');
        if (clearBtn) {
            clearBtn.addEventListener('click', async (e) => {
                e.stopPropagation(); // Prevent triggering header click (minimize)
                
                // Save current connection state
                const wasConnected = state.connected;
                
                // Stop polling to prevent race conditions
                stopPollingFallback();
                
                try {
                    // Clear server-side responses
                    const delResp = await fetch('/api/responses', { method: 'DELETE' });
                    if (delResp.ok) {
                        console.log('[Dashboard] Server responses cleared');
                    }
                } catch (err) {
                    console.error('Failed to clear server responses:', err);
                }
                
                // Clear local display
                const history = document.getElementById('commandHistory');
                if (history) {
                    history.innerHTML = '';
                }
                
                // Reset all tracking variables
                state.lastResponseIndex = 0;
                state.lastResponse = null;
                lastReceivedText = null;
                
                // Add system message
                addToCommandHistory('Console cleared.', 'system');
                
                // Restart polling after a brief delay
                setTimeout(() => {
                    startPollingFallback();
                    // Restore connection state if we were connected
                    if (wasConnected) {
                        state.connected = true;
                        updateConnectionStatus('connected');
                    }
                }, 500);
            });
        }
        
        // Header toggle
        const header = commandPanel?.querySelector('.console-header');
        if (header) header.addEventListener('click', toggleConsole);

        btn.addEventListener('click', () => {
            const cmd = input.value.trim();
            if (cmd) {
                window.sendCommand(cmd);
                input.value = '';
            }
        });

        input.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                const cmd = input.value.trim();
                if (cmd) {
                    window.sendCommand(cmd);
                    input.value = '';
                }
            }
        });

        addToCommandHistory('System: Command link ready.', 'system');
    }

    window.sendCommand = async function(command) {
        const history = document.getElementById('commandHistory');
        if (!history) return;

        addToCommandHistory(command, 'sent');

        try {
            const response = await fetch('/api/command', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ command: command })
            });

            const result = await response.json();
            if (result.status === 'success') {
                // Success
            } else {
                addToCommandHistory(`Error: ${result.message}`, 'error');
            }
        } catch (error) {
            addToCommandHistory(`System Error: Failed to reach uplink`, 'error');
            console.error('Command failed:', error);
        }
    };

    let lastReceivedText = null; // Track last response text to avoid duplicates
    
    function addToCommandHistory(text, type) {
        const history = document.getElementById('commandHistory');
        if (!history) return;

        // For received responses, check if it's the same as last one (avoid duplicates)
        if (type === 'received') {
            if (text === lastReceivedText) {
                return; // Skip duplicate
            }
            lastReceivedText = text;
        } else {
            // Reset when new command is sent (so new responses are shown)
            lastReceivedText = null;
        }

        // Split by newlines to handle multi-line responses properly
        const lines = text.split('\n');
        const timestamp = new Date().toLocaleTimeString('en-US', { 
            hour12: false, 
            hour: '2-digit', 
            minute: '2-digit', 
            second: '2-digit' 
        });
        
        lines.forEach(t => {
            if (!t.trim() && lines.length > 1) return; // Skip empty lines in multi-line blocks
            
            const line = document.createElement('div');
            line.className = `cmd-line ${type}`;
            
            // Basic syntax highlighting for common OBC patterns
            if (type === 'received') {
                let html = t;
                html = html.replace(/\[(CMD|TLM|ERR|OK)\]/g, '<span class="cmd-tag">$1</span>');
                html = html.replace(/=(OK|true|1)/g, '=<span class="val-ok">$1</span>');
                html = html.replace(/=(ERR|false|0)/g, '=<span class="val-err">$1</span>');
                line.innerHTML = `<span class="cmd-time">[${timestamp}]</span> ${html}`;
            } else if (type === 'sent') {
                line.innerHTML = `<span class="cmd-time">[${timestamp}]</span> > ${t}`;
            } else {
                line.innerHTML = `<span class="cmd-time">[${timestamp}]</span> ${t}`;
            }
            
            history.appendChild(line);
        });

        // Scroll to bottom
        history.scrollTop = history.scrollHeight;

        // Limit history size (only count sent commands and system messages)
        const allEntries = history.querySelectorAll('.cmd-line');
        while (allEntries.length > 100) {
            history.removeChild(history.firstChild);
        }
    }

    // Start when DOM is ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => {
            init();
            initCommandConsole();
        });
    } else {
        init();
        initCommandConsole();
    }

})();
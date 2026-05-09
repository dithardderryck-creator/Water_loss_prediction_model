let isRunning = false;
let chartInstances = {};
let refreshInterval = null;

const soilDescriptions = {
    'sand': 'Sandy soil - Drains quickly, frequent watering needed.',
    'sandy_loam': 'Sandy loam - Balanced drainage with steady retention.',
    'loam': 'Loam - Ideal moisture balance for most plants.',
    'clay_loam': 'Clay loam - Strong retention and stable moisture.',
    'clay': 'Clay - High retention, slow draining.',
    'unknown': 'Waiting for data to identify the soil type.'
};

function showAlert(message, type = 'info') {
    const box = document.getElementById('alertBox');
    box.textContent = message;
    box.className = `alert alert-${type}`;
}

function initializeCharts() {
    const moistureCtx = document.getElementById('moistureChart')?.getContext('2d');
    if (moistureCtx) {
        chartInstances.moisture = new Chart(moistureCtx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: 'Soil Moisture (VWC)',
                    data: [],
                    borderColor: '#3ad1a9',
                    backgroundColor: 'rgba(58, 209, 169, 0.18)',
                    borderWidth: 3,
                    tension: 0.35,
                    fill: true,
                    pointRadius: 3,
                    pointBackgroundColor: '#ffffff',
                    pointBorderColor: '#3ad1a9'
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                },
                scales: {
                    x: {
                        grid: { display: false },
                        ticks: { color: '#93a9c5' }
                    },
                    y: {
                        beginAtZero: true,
                        max: 1,
                        grid: { color: 'rgba(255,255,255,0.08)' },
                        ticks: { color: '#93a9c5' }
                    }
                }
            }
        });
    }

    const waterLossCtx = document.getElementById('waterLossChart')?.getContext('2d');
    if (waterLossCtx) {
        chartInstances.waterLoss = new Chart(waterLossCtx, {
            type: 'bar',
            data: {
                labels: [],
                datasets: [{
                    label: 'Daily Water Loss (ml)',
                    data: [],
                    borderColor: '#4dabf7',
                    backgroundColor: 'rgba(77, 171, 247, 0.42)',
                    borderWidth: 2,
                    borderRadius: 8
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                },
                scales: {
                    x: {
                        grid: { display: false },
                        ticks: { color: '#93a9c5' }
                    },
                    y: {
                        beginAtZero: true,
                        grid: { color: 'rgba(255,255,255,0.08)' },
                        ticks: { color: '#93a9c5' }
                    }
                }
            }
        });
    }
}

function updateControlButtons() {
    const btnStart = document.getElementById('btnStart');
    const btnStop = document.getElementById('btnStop');

    if (isRunning) {
        btnStart.style.display = 'none';
        btnStop.style.display = 'inline-flex';
    } else {
        btnStart.style.display = 'inline-flex';
        btnStop.style.display = 'none';
    }
}

function formatSoilType(type) {
    const map = {
        'sand': 'Sand',
        'sandy_loam': 'Sandy Loam',
        'loam': 'Loam',
        'clay_loam': 'Clay Loam',
        'clay': 'Clay',
        'unknown': 'Unknown'
    };
    return map[type] || type;
}

function displayConfig(config) {
    const container = config.container || {};
    const location = config.location || {};
    const configDisplay = document.getElementById('configDisplay');
    configDisplay.innerHTML = `
        <div class="config-item"><span>Container diameter</span><strong>${container.diameter_cm ?? '--'} cm</strong></div>
        <div class="config-item"><span>Container height</span><strong>${container.height_cm ?? '--'} cm</strong></div>
        <div class="config-item"><span>Location</span><strong>${location.name ?? 'Unknown'}</strong></div>
        <div class="config-item"><span>Latitude</span><strong>${location.latitude ?? '--'}</strong></div>
        <div class="config-item"><span>Longitude</span><strong>${location.longitude ?? '--'}</strong></div>
    `;
}

function loadConfiguration() {
    fetch('/api/config')
        .then(response => response.json())
        .then(displayConfig)
        .catch(() => {
            const configDisplay = document.getElementById('configDisplay');
            configDisplay.innerHTML = '<div class="config-item"><strong>Configuration unavailable.</strong></div>';
        });
}

function updateStatusUI(status) {
    const statusIndicator = document.getElementById('statusIndicator');
    const modeIndicator = document.getElementById('modeIndicator');
    const arduinoStatus = document.getElementById('arduinoStatus');

    if (!status) {
        statusIndicator.className = 'status-pill offline';
        statusIndicator.textContent = 'Offline';
        return;
    }

    isRunning = status.is_running;
    updateControlButtons();

    statusIndicator.className = `status-pill ${status.is_running ? 'online' : 'offline'}`;
    statusIndicator.textContent = status.is_running ? 'Live' : 'Idle';
    modeIndicator.textContent = status.use_simulation ? 'Simulation' : 'Hardware';
    arduinoStatus.textContent = status.arduino_connected ? 'Connected' : 'Disconnected';
}

function refreshSystemStatus() {
    fetch('/api/status')
        .then(response => response.json())
        .then(updateStatusUI)
        .catch(() => {
            updateStatusUI(null);
        });
}

function updateCurrentReadings(data) {
    if (!data || !data.reading) {
        return;
    }

    const moisturePercent = data.reading.moisture_percent;
    const moistureGauge = document.getElementById('moistureGauge');
    document.getElementById('moisturePercent').textContent = `${moisturePercent}%`;
    document.getElementById('moistureValue').textContent = `${data.reading.vwc.toFixed(3)} VWC`;

    const gaugeLevel = Math.max(0, Math.min(100, moisturePercent));
    const gaugeColor = moisturePercent < 20 ? '#ff6e6e' : moisturePercent < 35 ? '#f6b55a' : '#3ad1a9';
    moistureGauge.style.setProperty('--gauge-value', gaugeLevel);
    moistureGauge.style.setProperty('--gauge-color', gaugeColor);

    if (data.prediction) {
        document.getElementById('waterLossValue').textContent = `${data.prediction.water_loss_ml_day.toFixed(1)} ml/day`;
        const daysValue = data.prediction.time_until_depleted_days;
        document.getElementById('daysToDeplete').textContent = daysValue > 0 ? `${daysValue.toFixed(1)} days` : 'Soon!';
    }

    const soilType = data.soil_type || 'unknown';
    document.getElementById('soilType').textContent = formatSoilType(soilType);
    document.getElementById('soilConfidence').textContent = `${Math.round((data.soil_confidence || 0) * 100)}%`;
    document.getElementById('soilDesc').textContent = soilDescriptions[soilType] || soilDescriptions['unknown'];

    if (data.timestamp) {
        document.getElementById('lastUpdate').textContent = new Date(data.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    }
}

function updateCharts(historyData) {
    if (!Array.isArray(historyData) || historyData.length === 0) {
        return;
    }

    const labels = historyData.map(item => {
        const date = new Date(item.timestamp);
        return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    });

    const moistureData = historyData.map(item => item.vwc);
    const waterLossData = historyData.map(item => item.water_loss_ml_day);

    if (chartInstances.moisture) {
        chartInstances.moisture.data.labels = labels;
        chartInstances.moisture.data.datasets[0].data = moistureData;
        chartInstances.moisture.update('none');
    }

    if (chartInstances.waterLoss) {
        chartInstances.waterLoss.data.labels = labels;
        chartInstances.waterLoss.data.datasets[0].data = waterLossData;
        chartInstances.waterLoss.update('none');
    }
}

function startMeasurements() {
    showAlert('Starting live monitoring...', 'info');

    fetch('/api/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ use_simulation: true, api_key: null })
    })
        .then(response => response.json())
        .then(data => {
            if (data.status === 'started' || data.status === 'already_running') {
                isRunning = true;
                updateControlButtons();
                refreshSystemStatus();
                showAlert('Live monitoring is active. Data updates every 2 seconds.', 'success');
            } else {
                showAlert('Unable to start monitoring. Please try again.', 'error');
            }
        })
        .catch(() => {
            showAlert('Server unavailable. Reload the page or restart the dashboard.', 'error');
        });
}

function stopMeasurements() {
    showAlert('Stopping the monitoring session...', 'info');

    fetch('/api/stop', { method: 'POST' })
        .then(response => response.json())
        .then(data => {
            if (data.status === 'stopped') {
                isRunning = false;
                updateControlButtons();
                refreshSystemStatus();
                showAlert('Monitoring stopped. You can start again anytime.', 'info');
            } else {
                showAlert('Unable to stop monitoring. Try again.', 'error');
            }
        })
        .catch(() => {
            showAlert('Unable to reach server. Refresh the page.', 'error');
        });
}

function updateDashboard() {
    refreshSystemStatus();

    if (!isRunning) {
        return;
    }

    fetch('/api/current')
        .then(response => response.json())
        .then(updateCurrentReadings)
        .catch(() => {
            showAlert('Could not refresh live measurements.', 'error');
        });

    fetch('/api/history?limit=60')
        .then(response => response.json())
        .then(result => updateCharts(result.data || []))
        .catch(() => {
            showAlert('Could not load historical trend data.', 'error');
        });
}

document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
        if (refreshInterval) clearInterval(refreshInterval);
    } else {
        if (!refreshInterval) refreshInterval = setInterval(updateDashboard, 2000);
    }
});

window.addEventListener('DOMContentLoaded', () => {
    initializeCharts();
    loadConfiguration();
    refreshSystemStatus();
    updateControlButtons();
    refreshInterval = setInterval(updateDashboard, 2000);
});

window.addEventListener('beforeunload', () => {
    if (refreshInterval) clearInterval(refreshInterval);
    if (isRunning) {
        fetch('/api/stop', { method: 'POST', keepalive: true });
    }
});

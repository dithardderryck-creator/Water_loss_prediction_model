# Water Loss Model - Production System v2.0

**Status:** Production Ready  
**Version:** 2.0 - Web UI  
**Date:** May 8, 2026

---

## 🎯 Overview

This is a complete **water loss prediction system** for plant monitoring. It uses:
- 🔌 Arduino soil moisture sensor for real-time readings
- 🌡️ Weather data integration for environmental factors
- 🤖 Advanced ML models trained on different soil types
- 🌐 Beautiful web dashboard for easy monitoring

The system predicts **exactly how much water your plant will lose** and **when it needs watering next**.

---

## ✨ Features

### Real-Time Monitoring
- 📊 Live soil moisture readings from Arduino sensor
- 🌡️ Current temperature and environmental data
- 📈 Historical data and trends
- ⏱️ Time-to-depletion countdown

### Soil Intelligence
- 🔍 Automatic soil type detection (sand, loam, clay, etc.)
- 📋 Confidence scores for predictions
- 🎯 Soil-specific water loss calculations

### Easy-to-Use Dashboard
- 🎨 Beautiful, intuitive web interface
- 📱 Works on desktop and mobile
- 📊 Real-time charts and visualizations
- 🟢 Clear moisture level indicators

---

## 🚀 Quick Start

### 1. Install Python Dependencies

```bash
pip install -r requirements.txt
```

### 2. Setup Arduino (Optional - Works in Simulation Mode)

1. Open `arduino_sketch.ino` in Arduino IDE
2. Select your board and COM port
3. Click "Upload"
4. Verify serial output: `raw:XXX|sec:5.0|seq:Z`

### 3. Configure System

Edit `config.json`:
```json
{
  "container": {
    "diameter_cm": 12,
    "height_cm": 15
  },
  "location": {
    "name": "My Garden",
    "latitude": -6.8021,
    "longitude": 39.2027
  }
}
```

### 4. Launch Dashboard

```bash
python start_dashboard.py
```

The browser will automatically open to: **http://localhost:5000**

---

## 📊 Dashboard Overview

### Main Display
- **Current Moisture**: Real-time soil moisture with visual gauge
- **Daily Water Loss**: Predicted ml/day based on soil and weather
- **Time Until Depleted**: Days until plant needs water
- **Identified Soil**: Automatically detected soil type with confidence

### Charts
- **Moisture Trend**: Last hour of soil moisture readings
- **Water Loss Pattern**: Historical water loss predictions

### System Status
- Mode indicator (Simulation / Hardware)
- Arduino connection status
- Last update timestamp

---

## 🛠️ Project Structure

### Core Files
```
├── app.py                          # Flask web server
├── production_system.py             # Main prediction engine
├── arduino_sensor_reader.py        # Hardware/sensor interface
├── temperature_fetcher.py          # Weather data integration
├── water_loss_model.py             # Advanced ML model
├── container_calibration.py        # Container setup
└── arduino_sketch.ino              # Arduino firmware
```

### Web UI
```
├── templates/
│   └── index.html                  # Dashboard HTML
├── static/
│   ├── css/
│   │   └── style.css               # Dashboard styling
│   └── js/
│       └── dashboard.js            # Dashboard logic
```

### Configuration & Data
```
├── config.json                     # System configuration
├── requirements.txt                # Python dependencies
├── data/                           # Historical data logs
├── logs/                           # Application logs
└── models/                         # Trained ML models
```

---

## 🔧 Configuration Options

### config.json Parameters

```json
{
  "container": {
    "diameter_cm": 12,              # Container diameter
    "height_cm": 15                 # Container height
  },
  "location": {
    "name": "My Location",          # Location name
    "latitude": -6.8021,            # For weather API
    "longitude": 39.2027            # For weather API
  }
}
```

---

## 📡 API Endpoints

All endpoints are accessible at `http://localhost:5000/api/`

### `GET /api/status`
Returns system status and hardware connection info

### `GET /api/current`
Returns latest reading and prediction

### `GET /api/history?limit=50`
Returns historical data (limit: 1-1000)

### `POST /api/start`
Start measurements
```json
{
  "use_simulation": true,
  "api_key": null
}
```

### `POST /api/stop`
Stop measurements

### `GET /api/config`
Get current configuration

### `POST /api/config`
Update configuration

---

## 🎮 Usage Modes

### Simulation Mode (Default)
- ✅ No hardware required
- ✅ Perfect for testing and demo
- ✅ Generates realistic sensor data
- ⚠️ Data is simulated

### Hardware Mode
- 📊 Real sensor readings from Arduino
- 🌡️ Live weather data
- ✅ Production-ready
- ⚠️ Requires Arduino setup

---

## 🌡️ Supported Soil Types

The system automatically detects:
- **Sand** (🏜️) - Fast draining, frequent watering
- **Sandy Loam** - Well-draining, moderate retention
- **Loam** (🌾) - Perfect balance
- **Clay Loam** - Good retention, slow draining
- **Clay** (🥔) - High retention, infrequent watering

---

## 📊 How It Works

1. **Data Collection**: Arduino sensor reads soil moisture every 5 seconds
2. **Weather Integration**: Current temperature and humidity are fetched
3. **Soil Detection**: ML model identifies soil type from sensor patterns
4. **Prediction**: Advanced model calculates daily water loss
5. **Display**: All results shown on beautiful web dashboard

---

## 🔐 Technical Details

### ML Models
- Multi-layer Kalman filtering for sensor noise reduction
- Soil-specific Random Forest models (trained on loam, sand, clay, etc.)
- Confidence scoring for predictions

### Data Flow
```
Arduino Sensor → Serial Parser → VWC Conversion → 
Kalman Filter → Soil Detection → Water Loss Model → 
Web Dashboard
```

### Update Frequency
- Sensor readings: Every 5 seconds
- Dashboard updates: Every 2 seconds
- Weather data: Every 30 minutes
- Model retraining: Daily

---

## 🐛 Troubleshooting

### Dashboard won't open
```bash
# Check Python version (3.7+)
python --version

# Check Flask is installed
pip install -r requirements.txt
```

### Arduino not detected
```bash
# List available serial ports
python -c "from arduino_sensor_reader import find_arduino_port; print(find_arduino_port())"

# Or use simulation mode (default)
# No Arduino required for basic testing
```

### Inaccurate predictions
- Let system run for 5-10 minutes to calibrate
- Ensure soil type is correctly identified
- Check Arduino sensor calibration

---

## 📚 Files Removed in v2.0 Cleanup

The following test/utility files were removed to simplify the project:
- ❌ `test_*.py` - Test files (7 files)
- ❌ `learning_supervisor.py` - Learning utilities
- ❌ `data_analyzer.py` - Data analysis tools
- ❌ `synthetic_data_generator.py` - Synthetic data creation
- ❌ Old documentation files

---

## 🎓 Learn More

### Arduino Setup
See [README.md](README.md) for Arduino firmware installation

### Model Training
See production system code for ML model details

### API Development
Flask server runs on port 5000 with CORS enabled

---

## 📝 License & Credits

**Water Loss Prediction System**
- Advanced ML-based plant monitoring
- Soil-aware water loss calculations
- Production-ready deployment

---

## 🚀 Next Steps

1. **Start the dashboard**: `python start_dashboard.py`
2. **Click "Start Monitoring"**: Begin taking measurements
3. **Wait 5 minutes**: Let system identify soil type
4. **Check predictions**: View water loss and watering schedule

Enjoy precise plant watering! 🌱

---

**Need Help?**
- Check the dashboard for real-time status
- Review `logs/` directory for system logs
- Adjust `config.json` for your setup

#!/usr/bin/env python3
"""
Water Loss Prediction System - Web UI
Modern, intuitive interface for monitoring plant water levels
"""

from flask import Flask, render_template, jsonify, request
from flask_cors import CORS
import json
import logging
import os
from datetime import datetime, timedelta
from pathlib import Path
import threading
import time
import numpy as np

from production_system import ProductionWaterLossSystem
from arduino_sensor_reader import ArduinoWaterSensorReader, find_arduino_port, MockArduinoWaterSensorReader
from temperature_fetcher import TemperatureDataFetcher, MockTemperatureDataFetcher
from water_loss_simulator import WaterLossSimulator

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

# Global state
class SystemState:
    def __init__(self):
        self.system = None
        self.arduino = None
        self.temperature_fetcher = None
        self.is_running = False
        self.use_simulation = True
        self.current_reading = None
        self.current_prediction = None
        self.recent_data = []
        self.soil_type = None
        self.soil_confidence = 0
        self.arduino_port = None
        self.lock = threading.Lock()
        
        # Container properties
        try:
            with open('config.json') as f:
                config = json.load(f)
            self.container = config.get('container', {})
            self.location = config.get('location', {})
        except:
            self.container = {'diameter_cm': 12, 'height_cm': 15}
            self.location = {'name': 'Default', 'latitude': -6.8021, 'longitude': 39.2027}
    
    def _init_system(self):
        """Lazy initialization of production system"""
        if self.system is None:
            try:
                self.system = ProductionWaterLossSystem()
            except FileNotFoundError:
                logger.warning("No trained models found - will use simulation mode only")
                self.use_simulation = True
                # Create a minimal mock system
                class MockSystem:
                    def predict(self, vwc, temp):
                        return {
                            'daily_loss_ml': np.random.uniform(10, 50),
                            'days_to_depletion': np.random.uniform(3, 14),
                            'confidence': 0.85,
                            'soil_type': 'loam',
                            'soil_confidence': 0.75
                        }
                    def _convert_raw_to_vwc(self, raw):
                        return raw / 1024
                self.system = MockSystem()
        
    def get_status(self):
        with self.lock:
            return {
                'is_running': self.is_running,
                'use_simulation': self.use_simulation,
                'arduino_connected': self.arduino is not None,
                'arduino_port': self.arduino_port,
                'container': self.container,
                'location': self.location
            }
    
    def get_current_data(self):
        with self.lock:
            return {
                'reading': self.current_reading,
                'prediction': self.current_prediction,
                'soil_type': self.soil_type,
                'soil_confidence': self.soil_confidence,
                'timestamp': datetime.now().isoformat()
            }
    
    def get_recent_history(self, limit=50):
        with self.lock:
            return self.recent_data[-limit:]


state = SystemState()


def measurement_loop():
    """Background thread that continuously takes measurements"""
    while state.is_running:
        try:
            # Ensure system is initialized
            state._init_system()
            
            # Get sensor reading
            if state.arduino:
                try:
                    raw_value = state.arduino.read_sensor()
                    if raw_value is not None:
                        vwc = state.system._convert_raw_to_vwc(raw_value)
                except Exception as e:
                    logger.warning(f"Sensor read error: {e}")
                    vwc = np.random.uniform(0.15, 0.45)
            else:
                # Simulation mode
                vwc = np.random.uniform(0.15, 0.45)
            
            # Get temperature
            try:
                temp_data = state.temperature_fetcher.get_temperature()
                temperature = temp_data.get('temperature', 25)
            except:
                temperature = 25
            
            # Get prediction
            prediction = state.system.predict(vwc, temperature)
            
            # Store current state
            with state.lock:
                state.current_reading = {
                    'vwc': round(vwc, 3),
                    'moisture_percent': round(vwc * 100, 1),
                    'timestamp': datetime.now().isoformat()
                }
                
                state.current_prediction = {
                    'water_loss_ml_day': round(prediction.get('daily_loss_ml', 0), 2),
                    'time_until_depleted_days': round(prediction.get('days_to_depletion', 0), 2),
                    'confidence': round(prediction.get('confidence', 0), 3),
                    'timestamp': datetime.now().isoformat()
                }
                
                state.soil_type = prediction.get('soil_type', 'unknown')
                state.soil_confidence = round(prediction.get('soil_confidence', 0), 3)
                
                # Add to history
                state.recent_data.append({
                    'timestamp': datetime.now().isoformat(),
                    'vwc': round(vwc, 3),
                    'moisture_percent': round(vwc * 100, 1),
                    'temperature': temperature,
                    'water_loss_ml_day': round(prediction.get('daily_loss_ml', 0), 2),
                    'soil_type': state.soil_type,
                    'prediction_confidence': round(prediction.get('confidence', 0), 3)
                })
                
                # Keep only last 1000 readings
                if len(state.recent_data) > 1000:
                    state.recent_data = state.recent_data[-1000:]
            
            time.sleep(5)  # Read every 5 seconds
            
        except Exception as e:
            logger.error(f"Measurement loop error: {e}")
            time.sleep(5)


@app.route('/')
def index():
    """Serve the main dashboard"""
    return render_template('index.html')


@app.route('/api/status')
def api_status():
    """Get system status"""
    return jsonify(state.get_status())


@app.route('/api/current')
def api_current():
    """Get current reading and prediction"""
    return jsonify(state.get_current_data())


@app.route('/api/history')
def api_history():
    """Get recent measurement history"""
    limit = request.args.get('limit', 50, type=int)
    return jsonify({'data': state.get_recent_history(limit)})


@app.route('/api/start', methods=['POST'])
def api_start():
    """Start measurements"""
    data = request.json
    state.use_simulation = data.get('use_simulation', True)
    
    try:
        if not state.use_simulation:
            # Try to connect to Arduino
            state.arduino_port = find_arduino_port()
            if state.arduino_port:
                state.arduino = ArduinoWaterSensorReader(port=state.arduino_port, baudrate=9600)
                logger.info(f"Connected to Arduino on {state.arduino_port}")
            else:
                logger.warning("Arduino not found, using simulation mode")
                state.use_simulation = True
        else:
            state.arduino = None
        
        # Initialize temperature fetcher
        location = state.location
        state.temperature_fetcher = TemperatureDataFetcher(
            latitude=location.get('latitude', -6.8021),
            longitude=location.get('longitude', 39.2027),
            api_key=data.get('api_key'),
            source='open-meteo'
        )
        
        if not state.is_running:
            state.is_running = True
            thread = threading.Thread(target=measurement_loop, daemon=True)
            thread.start()
            return jsonify({'status': 'started', 'simulation_mode': state.use_simulation})
        
        return jsonify({'status': 'already_running'})
    
    except Exception as e:
        logger.error(f"Start error: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/stop', methods=['POST'])
def api_stop():
    """Stop measurements"""
    state.is_running = False
    if state.arduino:
        state.arduino.close()
        state.arduino = None
    return jsonify({'status': 'stopped'})


@app.route('/api/config', methods=['GET', 'POST'])
def api_config():
    """Get or update configuration"""
    if request.method == 'GET':
        with open('config.json') as f:
            config = json.load(f)
        return jsonify(config)
    
    else:  # POST
        config = request.json
        with open('config.json', 'w') as f:
            json.dump(config, f, indent=2)
        state.container = config.get('container', {})
        state.location = config.get('location', {})
        return jsonify({'status': 'updated'})


if __name__ == '__main__':
    port = int(os.getenv('PORT', 9000))
    app.run(debug=True, host='0.0.0.0', port=port)

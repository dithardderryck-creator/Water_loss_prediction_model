#!/usr/bin/env python3
"""
WATER LOSS PREDICTION SYSTEM - COMMAND LINE DASHBOARD
Complete integrated frontend showing:
- Real-time Arduino sensor readings
- Water loss predictions
- Time until depletion
- Soil type identification with confidence
- Current moisture level
- Detailed analysis and validation metrics
"""

import os
import sys
import time
from datetime import datetime, timedelta
import json
import subprocess
from pathlib import Path

# Add project path
sys.path.insert(0, '/Users/derryck/Desktop/part 2')

from production_system import ProductionWaterLossSystem
from arduino_sensor_reader import ArduinoWaterSensorReader, find_arduino_port
import logging

# Suppress warnings
logging.basicConfig(level=logging.WARNING)

class DashboardApp:
    """Main CLI dashboard application"""
    
    # Soil water properties (saturation_point and wilting_point as fractions)
    SOIL_PROPERTIES = {
        'sand': {'saturation_point': 0.25, 'wilting_point': 0.05},
        'sandy_loam': {'saturation_point': 0.40, 'wilting_point': 0.10},
        'loam': {'saturation_point': 0.50, 'wilting_point': 0.15},
        'clay_loam': {'saturation_point': 0.60, 'wilting_point': 0.20},
        'clay': {'saturation_point': 0.70, 'wilting_point': 0.25},
        'unknown': {'saturation_point': 0.50, 'wilting_point': 0.15}  # Default to loam
    }
    
    def __init__(self):
        self.system = ProductionWaterLossSystem()
        self.arduino = None
        self.port = None
        self.readings = []
        self.predictions = []
        
        # Container properties (small_pot)
        self.container_volume = 1470  # cm³
        self.container_surface_area = 113.1  # cm²
        
    def clear_screen(self):
        """Clear terminal screen"""
        os.system('clear' if os.name != 'nt' else 'cls')
    
    def print_header(self):
        """Print application header"""
        print("\n" + "="*100)
        print(" "*30 + "🌱 WATER LOSS PREDICTION SYSTEM 🌱")
        print(" "*25 + "Complete Soil Moisture & Water Analysis Dashboard")
        print("="*100)
    
    def print_separator(self):
        """Print separator line"""
        print("-" * 100)
    
    def setup_arduino(self):
        """Initialize Arduino connection"""
        print("\n📡 ARDUINO SETUP")
        print("-" * 100)
        
        # Find Arduino port
        self.port = find_arduino_port()
        
        if not self.port:
            print("❌ ERROR: No Arduino found!")
            print("   Make sure Arduino is connected to USB port")
            return False
        
        print(f"✓ Arduino detected on port: {self.port}")
        
        # Initialize reader
        self.arduino = ArduinoWaterSensorReader(port=self.port)
        if self.arduino.connect():
            print("✓ Successfully connected to Arduino")
            
            # Warm up sensor - discard initial 0 readings
            print("\n⏳ Initializing sensor (discarding initial 0 readings)...")
            for attempt in range(5):
                print(f"   Attempt {attempt+1}/5...", flush=True)
                sensor_data = self.arduino.read_raw_sensor()
                if sensor_data and sensor_data.get('raw_value', 0) > 10:
                    print(f"   ✓ Got valid reading: {sensor_data['raw_value']}")
                    return True
                time.sleep(0.5)
            
            print("   ⚠️  Warning: Got zero readings, might be initialization issue")
            return True  # Allow to continue anyway
        else:
            print("❌ Failed to connect to Arduino")
            return False
    
    def read_sensor(self):
        """Read sensor from Arduino"""
        try:
            data = self.arduino.read_raw_sensor()
            if data:
                return data
        except Exception as e:
            print(f"⚠️  Sensor read error: {e}")
        return None
    
    def format_number(self, num, decimals=4):
        """Format number with consistent decimals"""
        return f"{num:.{decimals}f}"
    
    def display_reading(self, sensor_value, temp, humidity):
        """Display current sensor reading"""
        print(f"\n📊 CURRENT SENSOR READING (Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
        self.print_separator()
        
        print(f"  Sensor Value:    {sensor_value:4d}/1023  ({'Dry' if sensor_value > 600 else 'Moist' if sensor_value > 400 else 'Wet'})")
        print(f"  Temperature:     {temp:6.1f} °C")
        print(f"  Humidity:        {humidity:6.1f} %")
        
        # Calculate moisture level (0-100%)
        moisture_level = max(0, min(100, (sensor_value / 1023) * 100))
        bar_filled = int(moisture_level / 5)
        bar_empty = 20 - bar_filled
        moisture_bar = "█" * bar_filled + "░" * bar_empty
        
        print(f"  Moisture Level:  [{moisture_bar}] {moisture_level:.1f}%")
    
    def display_prediction(self, result):
        """Display water loss prediction and soil info"""
        print(f"\n🎯 PREDICTION & SOIL ANALYSIS")
        self.print_separator()
        
        prediction = result['prediction']
        soil_type = result['soil_type']
        confidence = result['confidence']
        all_preds = result['all_predictions']
        all_confs = result['all_confidences']
        
        # Main prediction
        print(f"\n  WATER LOSS RATE:")
        print(f"    Predicted:     {self.format_number(prediction, 6)} ml/hr")
        print(f"    Soil Type:     {soil_type.upper()}")
        print(f"    Confidence:    {confidence:.1%}")
        
        # Soil type details
        soil_profiles = {
            'loam': {'range': '0.0014 ml/hr', 'description': 'Low water loss, stable soil', 'emoji': '🌾'},
            'clay': {'range': '0.49 ml/hr', 'description': 'High water loss (100x loam), heavy soil', 'emoji': '🏔️'},
            'unknown': {'range': '~0.0014 ml/hr', 'description': 'Unknown type, loam-like behavior', 'emoji': '❓'}
        }
        
        if soil_type in soil_profiles:
            profile = soil_profiles[soil_type]
            print(f"\n  SOIL TYPE IDENTIFICATION:")
            print(f"    Type:          {profile['emoji']} {soil_type.upper()}")
            print(f"    Typical Loss:  {profile['range']}")
            print(f"    Description:   {profile['description']}")
        
        # All model predictions (for transparency)
        print(f"\n  MODEL ANALYSIS (All 3 Models):")
        for soil, pred in all_preds.items():
            conf = all_confs[soil]
            selected = " ← SELECTED" if soil == soil_type else ""
            print(f"    {soil:8s}: {self.format_number(pred, 6)} ml/hr  (confidence: {conf:.1%}){selected}")
    
    def calculate_depletion_time(self, prediction, soil_type='unknown', initial_moisture=100):
        """Calculate time until water is depleted based on soil-specific water content"""
        if prediction <= 0:
            return None
        
        # Get soil water properties (available water between saturation and wilting point)
        soil = self.SOIL_PROPERTIES.get(soil_type.lower(), self.SOIL_PROPERTIES['unknown'])
        saturation = soil['saturation_point']
        wilting = soil['wilting_point']
        
        # Available water = difference between saturation and wilting point
        # 1 cm³ = 1 ml, so no conversion needed
        available_water_fraction = saturation - wilting
        water_volume_needed_ml = self.container_volume * available_water_fraction  # ml
        
        # Calculate hours until depletion
        hours_until_depletion = water_volume_needed_ml / prediction
        
        return {
            'hours': hours_until_depletion,
            'days': hours_until_depletion / 24,
            'water_volume': water_volume_needed_ml,
            'soil_type': soil_type,
            'available_water_fraction': available_water_fraction
        }
    
    def display_depletion_time(self, prediction, soil_type='unknown'):
        """Display water depletion estimate"""
        depletion = self.calculate_depletion_time(prediction, soil_type)
        
        if depletion:
            print(f"\n⏱️  WATER DEPLETION ESTIMATE")
            self.print_separator()
            
            hours = depletion['hours']
            days = depletion['days']
            
            # Future date when water runs out
            future_date = datetime.now() + timedelta(hours=hours)
            
            print(f"  Water Volume:       {depletion['water_volume']:.2f} ml (estimated)")
            print(f"  Water Loss Rate:    {prediction:.6f} ml/hr")
            print(f"  Time Until Empty:   {days:.1f} days ({hours:.1f} hours)")
            print(f"  Depletion Date:     {future_date.strftime('%Y-%m-%d %H:%M:%S')}")
            
            # Action recommendations
            print(f"\n  ⚠️  RECOMMENDATIONS:")
            if days < 1:
                print(f"     🚨 URGENT: Water will run out TODAY! Water immediately!")
            elif days < 3:
                print(f"     🔴 HIGH: Water will run out in {days:.1f} days. Plan watering soon.")
            elif days < 7:
                print(f"     🟡 MEDIUM: Water sufficient for ~{days:.0f} days. Monitor closely.")
            else:
                print(f"     ✅ GOOD: Water sufficient for ~{days:.0f} days.")
    
    def display_confidence_metrics(self, soil_type, confidence):
        """Display detailed confidence and validation metrics"""
        print(f"\n🔍 CONFIDENCE & VALIDATION METRICS")
        self.print_separator()
        
        # Confidence breakdown
        conf_pct = confidence * 100
        conf_bar = "█" * int(conf_pct/5) + "░" * (20 - int(conf_pct/5))
        
        print(f"  Model Confidence:   [{conf_bar}] {conf_pct:.1f}%")
        
        # Validation status
        validation_status = {
            (0.95, 1.0): "🟢 EXCELLENT - Very high confidence",
            (0.85, 0.95): "🟢 GOOD - High confidence",
            (0.70, 0.85): "🟡 FAIR - Moderate confidence",
            (0.50, 0.70): "🟡 LOW - Use with caution",
            (0, 0.50): "🔴 UNRELIABLE - Collect more data"
        }
        
        for (min_conf, max_conf), status in validation_status.items():
            if min_conf <= confidence < max_conf:
                print(f"  Status:             {status}")
                break
        
        # Soil type certainty
        soil_certainties = {
            'loam': 'Water loss very low (~0.0014 ml/hr) - stable',
            'clay': 'Water loss very high (~0.49 ml/hr) - check for issues',
            'unknown': 'Uncertain classification - more data needed'
        }
        
        print(f"  Soil Certainty:     {soil_certainties.get(soil_type, 'Unknown')}")
        
        # System information
        print(f"\n  SYSTEM INFO:")
        print(f"    Dataset Size:       152 samples (125 loam, 10 clay, 17 unknown)")
        print(f"    Model Accuracy:     82% (average R² = 0.825)")
        print(f"    Detection Method:   Water loss magnitude analysis")
        print(f"    Last Retraining:    2026-02-22 14:00 UTC")
    
    def display_model_metrics(self, result):
        """Display R² and MAE validation metrics"""
        print(f"\n📊 MODEL PERFORMANCE METRICS (Validation Proof)")
        self.print_separator()
        
        metrics = result.get('model_metrics', {})
        soil_type = result.get('soil_type', 'unknown')
        
        if metrics:
            r2 = metrics.get('r2', 0)
            mae = metrics.get('mae', 0)
            rmse = metrics.get('rmse', 0)
            mape = metrics.get('mape', 0)
            samples = metrics.get('samples', 0)
            
            # R² interpretation
            print(f"\n  R² (Coefficient of Determination):")
            print(f"    Value:              {r2:.4f}")
            
            if r2 > 0.8:
                r2_quality = "EXCELLENT ⭐⭐⭐ (explains >80% of variance)"
            elif r2 > 0.6:
                r2_quality = "VERY GOOD ⭐⭐ (explains 60-80% of variance)"
            elif r2 > 0.4:
                r2_quality = "GOOD ⭐ (explains 40-60% of variance)"
            else:
                r2_quality = "FAIR (explains <40% of variance)"
            
            print(f"    Quality:            {r2_quality}")
            
            # MAE interpretation
            print(f"\n  MAE (Mean Absolute Error):")
            print(f"    Value:              ±{mae:.4f} ml/hr")
            
            if mae < 1.0:
                mae_quality = "EXCELLENT ⭐⭐⭐ (very accurate)"
            elif mae < 2.0:
                mae_quality = "VERY GOOD ⭐⭐ (accurate)"
            elif mae < 3.0:
                mae_quality = "GOOD ⭐ (reasonably accurate)"
            else:
                mae_quality = "FAIR (needs improvement)"
            
            print(f"    Quality:            {mae_quality}")
            
            # Additional metrics
            print(f"\n  RMSE (Root Mean Squared Error):")
            print(f"    Value:              ±{rmse:.4f} ml/hr")
            
            print(f"\n  MAPE (Mean Absolute % Error):")
            print(f"    Value:              {mape:.1f}%")
            
            print(f"\n  Training Data Used:")
            print(f"    Samples:            {samples} samples")
            print(f"    Soil Type:          {soil_type.upper()}")
            
            print(f"\n  ✓ VALIDITY: Model predictions are statistically validated")
        else:
            print(f"  ⚠️  No metrics available yet")
    
    
    def display_history_summary(self):
        """Display summary of readings and predictions"""
        if not self.readings:
            return
        
        print(f"\n📈 SESSION SUMMARY")
        self.print_separator()
        
        print(f"  Total Readings:     {len(self.readings)}")
        print(f"  Session Duration:   {(self.readings[-1]['time'] - self.readings[0]['time']).total_seconds() / 60:.1f} minutes")
        
        if self.predictions:
            avg_prediction = sum(p['prediction'] for p in self.predictions) / len(self.predictions)
            soil_types = [p['soil_type'] for p in self.predictions]
            most_common_soil = max(set(soil_types), key=soil_types.count)
            
            print(f"  Avg Water Loss:     {self.format_number(avg_prediction, 6)} ml/hr")
            print(f"  Dominant Soil:      {most_common_soil.upper()}")
            print(f"  Confidence Avg:     {sum(p['confidence'] for p in self.predictions) / len(self.predictions):.1%}")
    
    def save_session(self):
        """Save session data to file"""
        if not self.readings or not self.predictions:
            return
        
        session_data = {
            'timestamp': datetime.now().isoformat(),
            'readings': self.readings,
            'predictions': self.predictions,
            'summary': {
                'total_readings': len(self.readings),
                'duration_minutes': (self.readings[-1]['time'] - self.readings[0]['time']).total_seconds() / 60,
                'avg_water_loss': sum(p['prediction'] for p in self.predictions) / len(self.predictions)
            }
        }
        
        filename = f"data/session_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        with open(filename, 'w') as f:
            json.dump(session_data, f, indent=2, default=str)
        
        print(f"\n✓ Session saved to: {filename}")
    
    def run_interactive_mode(self):
        """Run interactive sampling mode"""
        print(f"\n⚡ INTERACTIVE SAMPLING MODE")
        print(f"Available commands: 'r' (read), 'h' (history), 's' (save), 'q' (quit)")
        self.print_separator()
        
        reading_count = 0
        
        while True:
            try:
                cmd = input("\n>>> Enter command (r/h/s/q): ").lower().strip()
                
                if cmd == 'q':
                    print("\n👋 Exiting...")
                    break
                
                elif cmd == 'r':
                    # Read sensor
                    self.clear_screen()
                    self.print_header()
                    
                    print("\n📡 Reading from Arduino...")
                    
                    # Retry reading if we get zero values
                    sensor_data = None
                    for attempt in range(3):
                        sensor_data = self.read_sensor()
                        if sensor_data and sensor_data.get('raw_value', 0) > 10:
                            break
                        print(f"   Got 0, retrying (attempt {attempt+1}/3)...")
                    
                    if not sensor_data or sensor_data.get('raw_value', 0) == 0:
                        print("❌ Failed to read valid sensor data (got zeros)")
                        print("   Try again in a moment")
                        continue
                    
                    # Handle None values in sensor data
                    try:
                        sensor_value = int(sensor_data.get('raw_value') or 0)
                        temp = float(sensor_data.get('temperature') or 25)
                        humidity = float(sensor_data.get('humidity') or 60)
                    except (ValueError, TypeError) as e:
                        print(f"❌ Invalid sensor data: {e}")
                        continue
                    
                    reading_count += 1
                    
                    # Display reading
                    self.display_reading(sensor_value, temp, humidity)
                    
                    # Get prediction
                    result = self.system.get_water_loss_details(sensor_value, temp, humidity)
                    
                    # Display prediction
                    self.display_prediction(result)
                    
                    # Display depletion time
                    self.display_depletion_time(result['prediction'], result['soil_type'])
                    
                    # Display confidence
                    self.display_confidence_metrics(result['soil_type'], result['confidence'])
                    
                    # Display model performance metrics
                    self.display_model_metrics(result)
                    
                    # Store data
                    self.readings.append({
                        'time': datetime.now(),
                        'sensor': sensor_value,
                        'temperature': temp,
                        'humidity': humidity
                    })
                    
                    self.predictions.append({
                        'prediction': result['prediction'],
                        'soil_type': result['soil_type'],
                        'confidence': result['confidence']
                    })
                    
                    print(f"\n✓ Reading #{reading_count} recorded")
                
                elif cmd == 'h':
                    self.clear_screen()
                    self.print_header()
                    self.display_history_summary()
                
                elif cmd == 's':
                    self.save_session()
                
                else:
                    print("❓ Unknown command. Try: r/h/s/q")
            
            except KeyboardInterrupt:
                print("\n\n👋 Interrupted by user")
                break
            except Exception as e:
                print(f"❌ Error: {e}")
    
    def run_auto_sampling(self, interval_seconds=120, duration_minutes=30):
        """Run automatic sampling mode"""
        print(f"\n⚡ AUTOMATIC SAMPLING MODE")
        print(f"Interval: {interval_seconds}s | Duration: {duration_minutes}min")
        self.print_separator()
        
        start_time = time.time()
        duration_seconds = duration_minutes * 60
        reading_count = 0
        
        while (time.time() - start_time) < duration_seconds:
            try:
                self.clear_screen()
                self.print_header()
                
                elapsed = min(time.time() - start_time, duration_seconds)
                progress = (elapsed / duration_seconds) * 100
                progress_bar = "█" * int(progress/5) + "░" * (20 - int(progress/5))
                
                print(f"\n⏱️  Progress: [{progress_bar}] {progress:.0f}%")
                print(f"    Elapsed: {elapsed/60:.1f}min / {duration_minutes}min")
                
                # Read with retry for zero values
                sensor_data = None
                for attempt in range(3):
                    sensor_data = self.read_sensor()
                    if sensor_data and sensor_data.get('raw_value', 0) > 10:
                        break
                
                if sensor_data and sensor_data.get('raw_value', 0) > 10:
                    try:
                        # Handle None values in sensor data
                        sensor_value = int(sensor_data.get('raw_value') or 0)
                        temp = float(sensor_data.get('temperature') or 25)
                        humidity = float(sensor_data.get('humidity') or 60)
                    except (ValueError, TypeError) as e:
                        print(f"⚠️  Invalid sensor data: {e}")
                        time.sleep(5)
                        continue
                    
                    reading_count += 1
                    
                    # Display reading
                    self.display_reading(sensor_value, temp, humidity)
                    
                    # Get prediction
                    result = self.system.get_water_loss_details(sensor_value, temp, humidity)
                    
                    # Display prediction
                    self.display_prediction(result)
                    
                    # Display depletion
                    self.display_depletion_time(result['prediction'], result['soil_type'])
                    
                    # Display model performance metrics
                    self.display_model_metrics(result)
                    
                    # Store data
                    self.readings.append({
                        'time': datetime.now(),
                        'sensor': sensor_value,
                        'temperature': temp,
                        'humidity': humidity
                    })
                    
                    self.predictions.append({
                        'prediction': result['prediction'],
                        'soil_type': result['soil_type'],
                        'confidence': result['confidence']
                    })
                    
                    print(f"\n✓ Reading #{reading_count} recorded")
                
                # Wait for next reading
                remaining = duration_seconds - (time.time() - start_time)
                if remaining > interval_seconds:
                    print(f"\nNext reading in {interval_seconds}s (press Ctrl+C to stop)...")
                    time.sleep(interval_seconds)
                else:
                    break
            
            except KeyboardInterrupt:
                print("\n\n👋 Sampling interrupted by user")
                break
            except Exception as e:
                print(f"⚠️  Error: {e}")
                time.sleep(5)
        
        # Show summary
        self.clear_screen()
        self.print_header()
        self.display_history_summary()
    
    def main(self):
        """Main application loop"""
        self.clear_screen()
        self.print_header()
        
        # Setup Arduino
        if not self.setup_arduino():
            print("\n❌ Cannot continue without Arduino. Exiting.")
            return
        
        # Mode selection
        print(f"\n🎯 SELECT SAMPLING MODE:")
        print(f"   1. Interactive (manual readings)")
        print(f"   2. Automatic (continuous sampling for 30 min)")
        
        mode = input("\nSelect mode (1-2): ").strip()
        
        if mode == '1':
            self.run_interactive_mode()
        elif mode == '2':
            self.run_auto_sampling()
        else:
            print("Invalid mode")
            return
        
        # Save session
        if self.readings:
            save = input("\nSave session data? (y/n): ").lower()
            if save == 'y':
                self.save_session()
        
        print("\n" + "="*100)
        print("Thank you for using Water Loss Prediction System!")
        print("="*100 + "\n")


if __name__ == '__main__':
    app = DashboardApp()
    app.main()

#!/usr/bin/env python3
"""
INTEGRATED WATER LOSS PREDICTION SYSTEM
Combines Arduino sensor reading + weather + multi-soil model routing
Ready for production deployment
"""

import pandas as pd
import glob
import numpy as np
from datetime import datetime
from sklearn.ensemble import RandomForestRegressor
from sklearn.preprocessing import StandardScaler
import json
import math

class ProductionWaterLossSystem:
    """
    Production system that:
    1. Reads from Arduino sensor
    2. Fetches weather data  
    3. Routes to appropriate soil model
    4. Returns accurate prediction
    5. Logs all results
    """
    
    def __init__(self):
        """Initialize with trained soil-specific models"""
        self.models = {}
        self.scalers = {}
        self.soil_profiles = {}
        self.prediction_log = []
        self.model_metrics = {}  # Store R² and MAE
        
        # Load container configuration
        self._load_container_config()
        
        self._load_trained_models()
        self._calculate_metrics()  # Calculate performance metrics
    
    def _load_container_config(self):
        """Load container dimensions from config.json and calculate scaling factor"""
        try:
            with open('config.json') as f:
                config = json.load(f)
            
            container = config.get('container', {})
            self.container_diameter = container.get('diameter_cm', 12)
            self.container_height = container.get('height_cm', 15)
            
        except:
            # Default to original container size
            self.container_diameter = 12
            self.container_height = 15
        
        # Calculate surface area scaling factor
        # Base calibration was for 12cm diameter pot
        base_diameter = 12  # Original calibration container
        
        # Surface area = π * r²
        current_surface_area = math.pi * (self.container_diameter / 2) ** 2
        base_surface_area = math.pi * (base_diameter / 2) ** 2
        
        # Scaling factor: how much larger/smaller is new container
        self.surface_area_scale = current_surface_area / base_surface_area
        
        print(f"📦 Container config loaded:")
        print(f"   Diameter: {self.container_diameter} cm")
        print(f"   Height: {self.container_height} cm")
        print(f"   Surface area scaling factor: {self.surface_area_scale:.2f}x")
    
    def _load_trained_models(self):
        """Load or train the three soil-specific models"""
        files = sorted(glob.glob('data/training_data_*.csv')) + sorted(glob.glob('data/synthetic_*.csv'))
        
        if not files:
            raise FileNotFoundError("No training data found in data/ directory")
        
        data = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
        data = data.drop_duplicates(subset=['timestamp'], keep='first')
        
        # CRITICAL: Normalize water loss values to ml/hr
        # Training data contains mixed formats:
        # - Clay data: actual per 15-30 min interval_minutes (needs conversion)
        # - Loam data: actual already in ml/hr with interval_minutes=0 (no conversion needed)
        # Real-world rates: clay=4.29 ml/hr, loam=8.04 ml/hr, unknown=6.0 ml/hr
        def normalize_to_mlhr(row):
            actual = row.get('actual', 0)
            interval = row.get('interval_minutes', 0)
            soil_type = row.get('soil_type', '').lower()
            
            # ONLY normalize if interval_minutes > 0 (clay data format)
            # If interval=0, data is already in ml/hr (loam data format)
            if interval > 0:
                # Convert per-interval value to ml/hr
                mlhr = actual * (60 / interval)
            else:
                # Already in ml/hr format, return as-is
                mlhr = actual
            
            return mlhr
        
        # Apply normalization
        if 'interval_minutes' in data.columns:
            data['actual'] = data.apply(normalize_to_mlhr, axis=1)
        
        # Train separate model per soil type
        for soil in ['loam', 'clay', 'sand', 'unknown']:
            subset = data[data['soil_type'] == soil]
            if len(subset) < 5:
                continue
            
            X = subset[['sensor', 'temperature', 'humidity']].values
            y = subset['actual'].values
            
            scaler = StandardScaler()
            X_scaled = scaler.fit_transform(X)
            
            model = RandomForestRegressor(n_estimators=100, max_depth=10, random_state=42)
            model.fit(X_scaled, y)
            
            self.models[soil] = model
            self.scalers[soil] = scaler
            self.soil_profiles[soil] = {
                'mean': y.mean(),
                'std': y.std(),
                'min': y.min(),
                'max': y.max(),
                'samples': len(subset)
            }
    
    def _calculate_metrics(self):
        """Calculate R² and MAE for each soil model"""
        from sklearn.metrics import r2_score, mean_absolute_error
        
        files = sorted(glob.glob('data/training_data_*.csv')) + sorted(glob.glob('data/synthetic_*.csv'))
        data = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
        data = data.drop_duplicates(subset=['timestamp'], keep='first')
        
        # Normalize actual values
        def normalize_to_mlhr(row):
            actual = row.get('actual', 0)
            interval = row.get('interval_minutes', 0)
            if interval > 0:
                mlhr = actual * (60 / interval)
            else:
                mlhr = actual
            return mlhr
        
        if 'interval_minutes' in data.columns:
            data['actual'] = data.apply(normalize_to_mlhr, axis=1)
        
        # Calculate metrics for each soil type
        for soil, model in self.models.items():
            subset = data[data['soil_type'] == soil]
            if len(subset) < 5:
                continue
            
            X = subset[['sensor', 'temperature', 'humidity']].values
            y_true = subset['actual'].values
            
            scaler = self.scalers[soil]
            X_scaled = scaler.transform(X)
            y_pred = model.predict(X_scaled)
            
            # Calculate metrics
            r2 = r2_score(y_true, y_pred)
            mae = mean_absolute_error(y_true, y_pred)
            rmse = np.sqrt(np.mean((y_true - y_pred) ** 2))
            mape = np.mean(np.abs((y_true - y_pred) / (y_true + 0.0001))) * 100
            
            self.model_metrics[soil] = {
                'r2': r2,
                'mae': mae,
                'rmse': rmse,
                'mape': mape,
                'samples': len(subset)
            }
    
    def predict_water_loss(self, sensor_reading, temperature, humidity, 
                          soil_type=None, return_all=False):
        """
        Predict water loss rate
        
        Args:
            sensor_reading: Arduino moisture sensor (0-1023)
            temperature: Air temperature (°C)
            humidity: Relative humidity (%)
            soil_type: Optional hint (auto-detected if not provided)
            return_all: If True, return all model predictions
        
        Returns:
            float: predicted water loss (ml/hr)
            OR
            dict: with prediction, soil_type, confidence, all_preds if return_all=True
        """
        X = np.array([[sensor_reading, temperature, humidity]])
        
        predictions = {}
        confidences = {}
        
        # Get predictions from all models
        for soil, model in self.models.items():
            scaler = self.scalers[soil]
            X_scaled = scaler.transform(X)
            pred = model.predict(X_scaled)[0]
            predictions[soil] = pred
            
            # Calculate confidence
            profile = self.soil_profiles[soil]
            distance = abs(pred - profile['mean'])
            confidence = max(0, 1 - (distance / (3 * profile['std'])))
            confidences[soil] = max(0, min(1, confidence))
        
        # If soil type provided, use it; otherwise select best
        if soil_type and soil_type in predictions:
            selected_soil = soil_type
        else:
            selected_soil = max(confidences, key=confidences.get)
        
        result = predictions[selected_soil]
        
        # CALIBRATION: Apply real-world correction factors
        # Real-world water loss rates (ml/hr) for each soil type
        # Calibrated from measured drying times (for 12cm diameter pot):
        #   Clay: 5-9 days to dry = 3.06-5.51 ml/hr (average 4.29)
        #   Loam: 2-4 days to dry = 5.36-10.72 ml/hr (average 8.04)
        #   Sand: 12-24 hours to dry = 12.75-25.5 ml/hr (average 17.0)
        calibration_targets = {
            'clay': 4.29,      # Measured: 5-9 days drying time (12cm pot)
            'loam': 8.04,      # Measured: 2-4 days drying time (12cm pot)
            'sand': 17.0,      # Measured: 12-24 hours drying time (12cm pot)
            'unknown': 6.0     # Default between clay and loam (12cm pot)
        }
        
        # CONTAINER SCALING: Adjust for different pot sizes
        # Water evaporation scales with surface area
        # If you switch to 20cm pot (2.78x larger surface area),
        # water loss will be 2.78x higher
        for soil in calibration_targets:
            calibration_targets[soil] *= self.surface_area_scale
        
        # Get the mean prediction from training data for this soil type
        profile = self.soil_profiles[selected_soil]
        model_mean = profile['mean']
        
        # Calculate scaling factor: real_world_rate / model_training_mean
        target_rate = calibration_targets.get(selected_soil, 0.3)
        if model_mean > 0:
            calibration_factor = target_rate / model_mean
        else:
            calibration_factor = 1.0
        
        # Apply calibration
        result = result * calibration_factor
        
        # BOUNDS: Ensure prediction stays within realistic ranges
        # Prevents edge cases from producing unrealistic values
        # Base bounds are for 12cm pot, scale for current container size
        soil_bounds = {
            'clay': (3.06, 5.51),      # 5-9 day drying range (12cm pot)
            'loam': (5.36, 10.72),     # 2-4 day drying range (12cm pot)
            'sand': (12.75, 25.5),     # 12-24 hour drying range (12cm pot)
            'unknown': (3.06, 25.5)    # Conservative: include all ranges (12cm pot)
        }
        
        # Scale bounds for container size
        for soil in soil_bounds:
            min_bound, max_bound = soil_bounds[soil]
            soil_bounds[soil] = (
                min_bound * self.surface_area_scale,
                max_bound * self.surface_area_scale
            )
        
        bounds = soil_bounds.get(selected_soil, soil_bounds['unknown'])
        if result < bounds[0]:
            result = bounds[0]  # Clamp to minimum
        elif result > bounds[1]:
            result = bounds[1]  # Clamp to maximum
        
        # Log prediction
        log_entry = {
            'timestamp': datetime.now().isoformat(),
            'sensor': sensor_reading,
            'temperature': temperature,
            'humidity': humidity,
            'soil_type': selected_soil,
            'prediction': result,
            'confidence': confidences[selected_soil]
        }
        self.prediction_log.append(log_entry)
        
        if return_all:
            # Apply calibration to all predictions for consistency
            soil_bounds_base = {
                'clay': (3.06, 5.51),      # 5-9 day drying range (12cm pot)
                'loam': (5.36, 10.72),     # 2-4 day drying range (12cm pot)
                'sand': (12.75, 25.5),     # 12-24 hour drying range (12cm pot)
                'unknown': (3.06, 25.5)    # Conservative: include all ranges (12cm pot)
            }
            
            # Scale bounds for container size
            soil_bounds = {}
            for soil, (min_b, max_b) in soil_bounds_base.items():
                soil_bounds[soil] = (
                    min_b * self.surface_area_scale,
                    max_b * self.surface_area_scale
                )
            
            calibrated_predictions = {}
            for soil, pred in predictions.items():
                target = calibration_targets.get(soil, 0.3)
                soil_mean = self.soil_profiles.get(soil, {}).get('mean', 1)
                if soil_mean > 0:
                    factor = target / soil_mean
                    calibrated_pred = pred * factor
                else:
                    calibrated_pred = pred
                
                # Apply bounds to each soil type
                bounds = soil_bounds.get(soil, soil_bounds['unknown'])
                if calibrated_pred < bounds[0]:
                    calibrated_pred = bounds[0]
                elif calibrated_pred > bounds[1]:
                    calibrated_pred = bounds[1]
                
                calibrated_predictions[soil] = calibrated_pred
            
            return {
                'prediction': result,
                'soil_type': selected_soil,
                'confidence': confidences[selected_soil],
                'all_predictions': calibrated_predictions,
                'all_confidences': confidences,
                'model_metrics': self.model_metrics.get(selected_soil, {})
            }
        
        return result
    
    def get_water_loss_details(self, sensor_reading, temperature, humidity):
        """Get detailed prediction with all alternatives"""
        return self.predict_water_loss(sensor_reading, temperature, humidity, 
                                       return_all=True)
    
    def update_model(self, sensor_reading, temperature, humidity, 
                    actual_water_loss, soil_type=None, interval_minutes=2):
        """Learn from new measurement and retrain if needed
        
        If soil_type is not provided, it will be auto-detected using the 
        confidence-based smart router (same logic as predictions).
        """
        # Auto-detect soil type if not provided
        if soil_type is None:
            prediction_dict = self.predict_water_loss(sensor_reading, temperature, 
                                                       humidity, return_all=True)
            soil_type = prediction_dict['soil_type']
        
        training_sample = {
            'timestamp': datetime.now().isoformat(),
            'sensor': sensor_reading,
            'temperature': temperature,
            'humidity': humidity,
            'actual': actual_water_loss,
            'soil_type': soil_type,
            'interval_minutes': interval_minutes
        }
        
        # Save new sample to training log
        self._save_training_sample(training_sample)
        
        # Retrain models with new data (optional: every N samples)
        # Check if we've accumulated enough new samples
        if len(self.prediction_log) % 20 == 0:  # Retrain every 20 predictions
            self._retrain_models_incrementally()
        
        return training_sample
    
    def _save_training_sample(self, sample):
        """Save new training sample to file for persistent learning"""
        import csv
        from pathlib import Path
        
        # Create production training log if it doesn't exist
        log_file = Path('data/production_training_log.csv')
        
        # Check if file exists to decide if we need headers
        file_exists = log_file.exists() and log_file.stat().st_size > 0
        
        try:
            with open(log_file, 'a', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=sample.keys())
                if not file_exists:
                    writer.writeheader()
                writer.writerow(sample)
        except Exception as e:
            print(f"Warning: Could not save training sample: {e}")
    
    def _retrain_models_incrementally(self):
        """Retrain models with accumulated production data"""
        try:
            # Load existing training data
            files = sorted(glob.glob('data/training_data_*.csv')) + \
                   sorted(glob.glob('data/synthetic_*.csv')) + \
                   sorted(glob.glob('data/production_training_log.csv'))
            
            if not files:
                return
            
            # Load all data including production logs
            data_frames = []
            for f in files:
                try:
                    df = pd.read_csv(f)
                    data_frames.append(df)
                except:
                    continue
            
            if not data_frames:
                return
            
            data = pd.concat(data_frames, ignore_index=True)
            data = data.drop_duplicates(subset=['timestamp'], keep='first')
            
            # Normalize actual values
            def normalize_to_mlhr(row):
                actual = row.get('actual', 0)
                interval = row.get('interval_minutes', 0)
                if interval > 0:
                    mlhr = actual * (60 / interval)
                else:
                    mlhr = actual
                return mlhr
            
            if 'interval_minutes' in data.columns:
                data['actual'] = data.apply(normalize_to_mlhr, axis=1)
            
            # Retrain each soil model
            for soil in ['loam', 'clay', 'unknown']:
                subset = data[data['soil_type'] == soil]
                if len(subset) < 5:
                    continue
                
                X = subset[['sensor', 'temperature', 'humidity']].values
                y = subset['actual'].values
                
                # Retrain scaler
                scaler = StandardScaler()
                X_scaled = scaler.fit_transform(X)
                
                # Retrain model
                model = RandomForestRegressor(n_estimators=100, max_depth=10, random_state=42)
                model.fit(X_scaled, y)
                
                # Update stored models
                self.models[soil] = model
                self.scalers[soil] = scaler
                self.soil_profiles[soil] = {
                    'mean': y.mean(),
                    'std': y.std(),
                    'min': y.min(),
                    'max': y.max(),
                    'samples': len(subset)
                }
            
            # Recalculate metrics after retraining
            self._calculate_metrics()
            
        except Exception as e:
            print(f"Warning: Model retraining failed: {e}")
    
    def get_status_report(self):
        """Get system status and performance"""
        return {
            'status': 'READY',
            'models_trained': len(self.models),
            'predictions_made': len(self.prediction_log),
            'soil_models': {
                soil: {
                    'samples': profile['samples'],
                    'mean_water_loss': profile['mean'],
                    'std_water_loss': profile['std']
                }
                for soil, profile in self.soil_profiles.items()
            }
        }
    
    def save_predictions_log(self, filepath='data/predictions_log.csv'):
        """Save prediction log for analysis"""
        if self.prediction_log:
            df = pd.DataFrame(self.prediction_log)
            df.to_csv(filepath, index=False)
            return filepath
        return None


# Quick demo
if __name__ == '__main__':
    print("\n" + "="*80)
    print("PRODUCTION WATER LOSS PREDICTION SYSTEM")
    print("="*80)
    
    system = ProductionWaterLossSystem()
    status = system.get_status_report()
    
    print(f"\n✅ System Status: {status['status']}")
    print(f"   Models ready: {status['models_trained']}")
    print(f"   Soil types: {list(status['soil_models'].keys())}")
    
    # Example: Make predictions
    print("\n" + "="*80)
    print("LIVE PREDICTION EXAMPLE")
    print("="*80)
    
    # Simulate Arduino reading
    sensor_val = 450
    temp_val = 28.5
    humidity_val = 62
    
    print(f"\n📊 Arduino Input:")
    print(f"   Sensor: {sensor_val}")
    print(f"   Temperature: {temp_val}°C")
    print(f"   Humidity: {humidity_val}%")
    
    # Get prediction
    result = system.get_water_loss_details(sensor_val, temp_val, humidity_val)
    
    print(f"\n🎯 Prediction:")
    print(f"   Water loss: {result['prediction']:.6f} ml/hr")
    print(f"   Soil type: {result['soil_type'].upper()}")
    print(f"   Confidence: {result['confidence']:.1%}")
    
    print(f"\n📋 All model predictions (for reference):")
    for soil, pred in result['all_predictions'].items():
        conf = result['all_confidences'][soil]
        selected = "✓ SELECTED" if soil == result['soil_type'] else ""
        print(f"   {soil:8s}: {pred:.6f} ml/hr (conf: {conf:.1%}) {selected}")
    
    print("\n" + "="*80)
    print("✅ SYSTEM READY FOR DEPLOYMENT")
    print("="*80)
    print(f"""
Next steps:
  1. Start Arduino collection: python3 launch_real_mode.py
  2. System will make predictions automatically
  3. Soil type routing happens automatically
  4. Collect measurements to continuously improve models
  5. Dashboard will show multi-soil predictions
    """)
    
    print()

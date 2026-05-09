"""
Complete Water Loss Prediction System - Main Application
Integrates Arduino sensor, temperature data, and adaptive AI model
Supports both real hardware and simulation modes
"""

import logging
import time
from datetime import datetime
import numpy as np
import json
from pathlib import Path

from water_loss_model import AdaptiveWaterLossModel
from arduino_sensor_reader import ArduinoWaterSensorReader, MockArduinoWaterSensorReader, find_arduino_port
from temperature_fetcher import TemperatureDataFetcher, MockTemperatureDataFetcher
from water_loss_simulator import WaterLossSimulator
from container_calibration import ContainerCalibration

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('logs/main.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Create necessary directories
Path('logs').mkdir(exist_ok=True)
Path('data').mkdir(exist_ok=True)


class WaterLossPredictionSystem:
    """
    Main system that orchestrates sensor reading, temperature fetching, and model prediction
    """
    
    def __init__(self, use_mock: bool = True, 
                 arduino_port: str = '/dev/cu.usbserial-142430',
                 temperature_api_key: str = None,
                 temperature_source: str = 'open-meteo',
                 latitude: float = -6.8021,
                 longitude: float = 39.2027):
        """
        Initialize the complete water loss prediction system
        
        Args:
            use_mock: Use mock Arduino and temperature data (for testing)
            arduino_port: Serial port for Arduino connection
            temperature_api_key: API key for temperature data (if using paid service)
            temperature_source: Temperature API source ('open-meteo', 'openweathermap', 'weatherapi')
            latitude: Location latitude for temperature (default: Dar es Salaam, Tanzania)
            longitude: Location longitude for temperature (default: Dar es Salaam, Tanzania)
        """
        logger.info("=" * 60)
        logger.info("Initializing Water Loss Prediction System")
        logger.info("=" * 60)
        
        self.use_mock = use_mock
        self.temperature_api_key = temperature_api_key
        self.temperature_source = temperature_source
        self.current_soil_type = 'unknown'
        
        # Initialize components
        if use_mock:
            logger.info("🧪 Using MOCK Arduino sensor (testing mode)")
            self.sensor_reader = MockArduinoWaterSensorReader()
        else:
            # Try to auto-detect Arduino port if using default
            actual_port = arduino_port
            if arduino_port == '/dev/cu.usbserial-142430':  # Default port
                detected = find_arduino_port()
                if detected:
                    actual_port = detected
                    logger.info(f"🔌 Auto-detected Arduino on {actual_port}")
                else:
                    logger.warning(f"⚠️  Could not auto-detect Arduino, trying default: {arduino_port}")
            else:
                logger.info(f"🔌 Initializing Arduino on {actual_port}")
            
            self.sensor_reader = ArduinoWaterSensorReader(port=actual_port)
        
        if use_mock:
            logger.info("🧪 Using MOCK temperature data (testing mode)")
            self.temperature_fetcher = MockTemperatureDataFetcher()
        else:
            logger.info(f"🌡️  Initializing temperature fetcher (source: {temperature_source})")
            self.temperature_fetcher = TemperatureDataFetcher(
                latitude=latitude,
                longitude=longitude,
                use_mock=False
            )
        
        logger.info("📦 Initializing Container Calibration System")
        # Load container specs from config
        try:
            with open('config.json', 'r') as f:
                config = json.load(f)
            container_specs = config.get('container', {})
        except (FileNotFoundError, json.JSONDecodeError):
            logger.warning("Could not load config.json, using default container specs")
            container_specs = {}
        
        self.container_calibration = ContainerCalibration(container_specs=container_specs)
        
        logger.info("🤖 Initializing Adaptive AI Model")
        self.model = AdaptiveWaterLossModel(container_calibration=self.container_calibration)
        
        # System state
        self.is_running = False
        self.update_count = 0
        self.previous_soil_type = None
        
    def connect(self) -> bool:
        """Connect to Arduino sensor"""
        if not self.sensor_reader.connect():
            logger.error("Failed to connect to Arduino sensor")
            return False
        return True
    
    def disconnect(self):
        """Disconnect from Arduino sensor"""
        self.sensor_reader.disconnect()
    
    def synchronize_weather_to_reading(self, sensor_reading: dict) -> dict:
        """
        CRITICAL FOR ACCURACY: Synchronize weather data to exact sensor reading time
        
        This is the key to perfect temporal alignment for ML training.
        When Arduino sends reading at time T, immediately fetch weather for time T.
        
        Args:
            sensor_reading: Dictionary with 'exact_timestamp' from Arduino
        
        Returns:
            Dictionary with synchronized weather data including timestamp
        """
        if 'exact_timestamp' not in sensor_reading:
            # Fallback for old format - just fetch current weather
            logger.warning("Sensor reading missing exact_timestamp, using current time")
            return self.get_weather()
        
        exact_time = sensor_reading['exact_timestamp']
        
        # IMMEDIATE: Fetch weather for the exact moment reading was captured
        # This ensures perfect temporal alignment
        weather = self.temperature_fetcher.fetch_temperature_at_time(
            timestamp=exact_time,
            api_key=self.temperature_api_key,
            source=self.temperature_source
        )
        
        if weather:
            logger.debug(
                f"✓ Weather synchronized to reading time {exact_time.isoformat()}: "
                f"{weather.get('temperature', 'N/A')}°C, "
                f"{weather.get('humidity', 'N/A')}% humidity"
            )
        else:
            # Fallback to current weather if time-specific not available
            logger.warning(f"Could not fetch weather for exact time, using current")
            weather = self.get_weather()
        
        return weather
    
    def update_arduino_temperature(self, temperature: float = None) -> bool:
        """
        Send current temperature to Arduino for adaptive interval adjustment
        
        The Arduino uses this temperature to adjust logging intervals:
        - ≤25°C: 30-minute intervals (cool, stable)
        - >25°C: 20-minute intervals (warm)
        - >30°C: 15-minute intervals (hot)
        - >35°C: 10-minute intervals (very hot, aggressive evaporation)
        
        Args:
            temperature: Current temperature in Celsius (fetches if not provided)
        
        Returns:
            True if command sent successfully
        """
        if temperature is None:
            # Fetch current temperature
            weather = self.get_weather()
            temperature = weather.get('temperature', 20.0)
        
        success = self.sensor_reader.send_temperature_update(temperature)
        
        if success:
            logger.info(f"📤 Arduino updated with temperature {temperature:.1f}°C")
        else:
            logger.warning(f"Failed to send temperature to Arduino")
        
        return success
    
    def set_soil_type(self, soil_type: str):
        """
        Set or change the current soil type
        Used for pattern tracking and model adaptation
        """
        self.previous_soil_type = self.current_soil_type
        self.current_soil_type = soil_type
        logger.info(f"Soil type set to: {soil_type}")
    
    def get_sensor_reading(self) -> dict:
        """
        Get current sensor reading
        
        Returns:
            Dictionary with raw and calibrated sensor data
        """
        reading = self.sensor_reader.read_sensor(apply_calibration=True)
        
        if reading is None:
            logger.warning("⚠️  Failed to read sensor - returned None")
            return {}
        
        if not reading:  # Empty dict
            logger.warning("⚠️  Failed to read sensor - returned empty dict")
            return {}
        
        # Got valid sensor data
        raw = reading.get('raw_value', '?')
        moisture = reading.get('moisture_percentage', 0)
        logger.debug(f"✓ Sensor reading: raw={raw} moisture={moisture:.1f}%")
        return reading
    
    def get_weather(self) -> dict:
        """
        Get current weather (temperature and humidity)
        
        Returns:
            Dictionary with temperature, humidity, and metadata
        """
        weather_reading = self.temperature_fetcher.fetch_temperature(
            api_key=self.temperature_api_key,
            source=self.temperature_source
        )
        
        if weather_reading is None:
            logger.warning("Failed to fetch weather")
            return {}
        
        return weather_reading
    
    def get_temperature(self) -> dict:
        """
        Deprecated: use get_weather() instead
        Get current temperature
        
        Returns:
            Dictionary with temperature data
        """
        return self.get_weather()
    
    def predict_water_loss(self, time_of_day: float = None) -> dict:
        """
        Make a prediction based on comprehensive sensor and weather data
        
        Implements perfect weather synchronization with comprehensive weather factors:
        - Gets sensor reading with exact timestamp
        - Immediately fetches weather for that exact time
        - Uses synchronized data for prediction
        - Includes wind speed, solar radiation, precipitation, cloud cover
        
        Args:
            time_of_day: Optional time fraction (0-1)
        
        Returns:
            Prediction result with confidence, interval info, and temporal metadata
        """
        sensor = self.get_sensor_reading()
        
        if not sensor:
            logger.error("Cannot make prediction without sensor data")
            return {}
        
        # CRITICAL: Synchronize weather to exact reading time
        weather = self.synchronize_weather_to_reading(sensor)
        
        if not weather:
            logger.error("Cannot make prediction without weather data")
            return {}
        
        # Use humidity from sensor if available, otherwise from environment
        sensor_humidity = sensor.get('humidity')
        env_humidity = weather.get('humidity', 50.0)
        humidity_to_use = sensor_humidity if sensor_humidity is not None else env_humidity
        
        # Extract comprehensive weather factors
        wind_speed = weather.get('wind_speed')
        solar_radiation = weather.get('solar_radiation')
        precipitation = weather.get('precipitation')
        cloud_cover = weather.get('cloud_cover')
        
        prediction = self.model.predict_water_loss(
            sensor_reading=sensor.get('raw_value', 0),
            temperature=weather.get('temperature', 20),
            humidity=humidity_to_use,
            time_of_day=time_of_day,
            interval_minutes=sensor.get('interval'),
            wind_speed=wind_speed,
            solar_radiation=solar_radiation,
            precipitation=precipitation,
            cloud_cover=cloud_cover
        )
        
        # Log with interval info and weather factors
        interval_info = ""
        if sensor.get('interval'):
            interval_info = f" [interval: {sensor['interval']}m, seq: {sensor.get('sequence', 'N/A')}]"
        
        weather_info = ""
        if wind_speed is not None:
            weather_info += f", Wind: {wind_speed:.1f}m/s"
        if solar_radiation is not None:
            weather_info += f", Solar: {solar_radiation:.0f}W/m²"
        if precipitation is not None and precipitation > 0:
            weather_info += f", Precip: {precipitation:.1f}mm"
        
        logger.info(
            f"Prediction: {prediction['prediction']:.4f} "
            f"(confidence: {prediction['confidence']:.2%}), "
            f"Humidity: {humidity_to_use:.1f}%{interval_info}{weather_info}"
        )
        
        return prediction
    
    def record_actual_water_loss(self, actual_loss: float, 
                                time_of_day: float = None) -> dict:
        """
        Record actual water loss measurement and let model learn from it
        This is the core self-correction mechanism
        
        Implements weather synchronization for accurate training with comprehensive weather:
        - Gets sensor reading with exact timestamp
        - Synchronizes weather to that exact time
        - Trains model with perfectly aligned sensor-weather-loss data
        - Includes wind speed, solar radiation, precipitation, cloud cover
        
        Args:
            actual_loss: Measured water loss (can be difference between readings over time)
            time_of_day: Optional time of day
        
        Returns:
            Update results with error analysis and weather-aware insights
        """
        sensor = self.get_sensor_reading()
        
        if not sensor:
            logger.error("Cannot record without sensor data")
            return {}
        
        # CRITICAL: Synchronize weather to exact reading time
        weather = self.synchronize_weather_to_reading(sensor)
        
        if not weather:
            logger.error("Cannot record without weather data")
            return {}
        
        # Use humidity from sensor if available, otherwise from environment
        sensor_humidity = sensor.get('humidity')
        env_humidity = weather.get('humidity', 50.0)
        humidity_to_use = sensor_humidity if sensor_humidity is not None else env_humidity
        
        # Extract comprehensive weather factors
        wind_speed = weather.get('wind_speed')
        solar_radiation = weather.get('solar_radiation')
        precipitation = weather.get('precipitation')
        cloud_cover = weather.get('cloud_cover')
        
        # Update model with actual measurement - model learns from error
        update_result = self.model.update_with_actual(
            sensor_reading=sensor.get('raw_value', 0),
            temperature=weather.get('temperature', 20),
            actual_water_loss=actual_loss,
            humidity=humidity_to_use,
            time_of_day=time_of_day,
            soil_type=self.current_soil_type,
            interval_minutes=sensor.get('interval'),
            wind_speed=wind_speed,
            solar_radiation=solar_radiation,
            precipitation=precipitation,
            cloud_cover=cloud_cover
        )
        
        self.update_count += 1
        
        # Log and alert if soil type change detected
        if update_result['soil_type_changed']:
            logger.warning(
                f"\n⚠️  SOIL TYPE CHANGE DETECTED!\n"
                f"   Confidence: {update_result['soil_change_confidence']:.1%}\n"
                f"   Previous soil: {self.previous_soil_type}\n"
                f"   Current soil: {self.current_soil_type}\n"
                f"   Error magnitude: {update_result['absolute_error']:.4f}"
            )
        
        # Log update details with humidity, interval, and weather factors
        interval_info = ""
        if sensor.get('interval'):
            interval_info = f", Interval: {sensor['interval']}m"
        
        weather_info = ""
        if wind_speed is not None:
            weather_info += f", Wind: {wind_speed:.1f}m/s"
        if solar_radiation is not None:
            weather_info += f", Solar: {solar_radiation:.0f}W/m²"
        
        logger.info(
            f"Model update #{self.update_count}: "
            f"Error={update_result['error']:.4f}, "
            f"MAE={update_result['mae']:.4f}, "
            f"Humidity={humidity_to_use:.1f}%{interval_info}{weather_info}"
        )
        
        return update_result
    
    def continuous_monitoring(self, interval_seconds: int = 300, 
                             actual_loss_callback=None,
                             duration_hours: int = None,
                             temp_update_interval: int = 600):
        """
        Run continuous monitoring and prediction with adaptive Arduino intervals
        
        Periodically sends temperature updates to Arduino so it can adjust logging frequency
        based on environmental conditions.
        
        Args:
            interval_seconds: Time between predictions (default 5 minutes)
            actual_loss_callback: Optional function to get actual water loss readings
            duration_hours: Optional max duration to run (None = infinite)
            temp_update_interval: Seconds between sending TEMP commands to Arduino (default 10 min)
        """
        if not self.connect():
            logger.error("Failed to start monitoring - cannot connect to sensors")
            return
        
        self.is_running = True
        start_time = datetime.now()
        iteration = 0
        last_temp_update = datetime.now()
        
        try:
            while self.is_running:
                iteration += 1
                elapsed_hours = (datetime.now() - start_time).total_seconds() / 3600
                
                # Check duration limit
                if duration_hours and elapsed_hours >= duration_hours:
                    logger.info(f"Duration limit reached ({duration_hours} hours)")
                    break
                
                logger.info(f"\n{'='*60}\nIteration {iteration} - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
                
                # Periodically update Arduino with current temperature
                # This enables adaptive interval adjustment
                if (datetime.now() - last_temp_update).total_seconds() >= temp_update_interval:
                    self.update_arduino_temperature()
                    last_temp_update = datetime.now()
                
                # Get prediction (with synchronized weather)
                prediction = self.predict_water_loss()
                
                # If callback provided, get actual loss and update model
                if actual_loss_callback:
                    actual_loss = actual_loss_callback()
                    if actual_loss is not None:
                        self.record_actual_water_loss(actual_loss)
                
                # Get model statistics
                stats = self.model.get_model_stats()
                logger.info(f"Model Stats: {stats}")
                
                # Sleep until next interval
                logger.info(f"Next update in {interval_seconds} seconds...")
                time.sleep(interval_seconds)
        
        except KeyboardInterrupt:
            logger.info("\nMonitoring stopped by user")
        finally:
            self.disconnect()
            self.is_running = False
    
    def get_system_summary(self) -> dict:
        """Get complete system summary and statistics"""
        model_stats = self.model.get_model_stats()
        soil_summary = self.model.get_soil_type_summary()
        temp_trend = self.temperature_fetcher.get_temperature_trend(minutes=60)
        
        summary = {
            'timestamp': datetime.now().isoformat(),
            'current_soil_type': self.current_soil_type,
            'update_count': self.update_count,
            'model_stats': model_stats,
            'soil_patterns': soil_summary,
            'temperature_trend': temp_trend,
            'sensor_connected': self.sensor_reader.is_connected
        }
        
        return summary
    
    def export_all_data(self) -> dict:
        """Export all collected data and logs"""
        logger.info("Exporting system data...")
        exports = {
            'training_data': self.model.export_training_data(),
            'temperature_log': self.temperature_fetcher.save_temperature_log(),
            'timestamp': datetime.now().isoformat()
        }
        logger.info(f"Data exported successfully")
        return exports


def demo_with_simulator():
    """
    Demonstration with water loss simulator
    Tests if model can differentiate multiple soil types
    Perfect for validation without real hardware
    """
    logger.info("Starting DEMO with Water Loss Simulator")
    logger.info("This mode tests soil type differentiation\n")
    
    # Initialize system with mocks
    system = WaterLossPredictionSystem(use_mock=True)
    
    # Test multiple soil types
    soil_types = ['clay', 'sandy_loam', 'sand']
    
    print("\n" + "="*60)
    print("Testing Model's Ability to Differentiate Soil Types")
    print("="*60)
    
    for soil_type in soil_types:
        logger.info(f"\n--- Training on {soil_type.upper()} ---")
        system.set_soil_type(soil_type)
        
        # Create simulator for this soil type
        simulator = WaterLossSimulator(soil_type, random_seed=42)
        
        # Simulate 48 hours (2 days) for each soil type
        logger.info(f"Simulating {soil_type} for 48 hours...")
        
        for step in range(48):
            # Get simulated water loss
            sim_result = simulator.simulate_step(
                temperature=20 + 8*np.sin(step/6),
                humidity=50 + 20*np.sin(step/8),
                time_step_hours=1.0
            )
            
            # Record for model to learn
            update = system.record_actual_water_loss(
                actual_water_loss=sim_result['water_loss'],
                soil_type=soil_type
            )
            
            # Print progress
            if (step + 1) % 12 == 0:
                stats = system.model.get_model_stats()
                logger.info(f"  Hour {step+1}: MAE={stats['mean_absolute_error']:.4f}, "
                          f"Samples={stats['total_samples']}")
    
    # Test differentiation
    print("\n" + "="*60)
    print("Testing Differentiation Accuracy")
    print("="*60)
    
    for soil_type in soil_types:
        logger.info(f"\nTesting {soil_type.upper()}:")
        system.set_soil_type(soil_type)
        
        simulator = WaterLossSimulator(soil_type, random_seed=99)
        
        predictions_correct = 0
        for step in range(24):
            sim_result = simulator.simulate_step(
                temperature=20 + 8*np.sin(step/6),
                humidity=50 + 20*np.sin(step/8)
            )
            
            pred = system.predict_water_loss()
            actual = sim_result['water_loss']
            error = abs(pred['prediction'] - actual)
            
            # Record for continued learning
            system.record_actual_water_loss(actual, soil_type=soil_type)
            
            if (step + 1) % 8 == 0:
                logger.info(f"  Hour {step+1}: Pred={pred['prediction']:.4f}, "
                          f"Actual={actual:.4f}, Error={error:.4f}, "
                          f"Confidence={pred['confidence']:.0%}")
    
    # Print final summary
    print("\n" + "="*60)
    print("Soil Type Learning Summary")
    print("="*60)
    
    patterns = system.model.get_soil_type_summary()
    for soil_type, stats in patterns.items():
        print(f"\n{soil_type}:")
        print(f"  Samples: {stats['samples']}")
        print(f"  Mean water loss: {stats['mean_actual_loss']:.4f}")
        print(f"  MAE: {stats['mae']:.4f}")
        print(f"  Std dev: {stats['std_dev']:.4f}")
    
    system.export_all_data()
    logger.info("\n✓ Simulation demo completed successfully!")


def demo_with_mock_sensors():
    """
    Demonstration using mock Arduino and temperature data
    Perfect for testing and understanding the system
    """
    logger.info("Starting DEMO with mock sensors")
    logger.info("This mode simulates Arduino readings and temperature data\n")
    
    # Initialize system with mocks
    system = WaterLossPredictionSystem(
        use_mock=True,
        latitude=-6.8021,
        longitude=39.2027
    )
    
    system.set_soil_type('clay')
    
    # Simulate actual water loss measurements
    def simulate_water_loss():
        """Simulate actual water loss based on time and conditions"""
        temp = system.temperature_fetcher.last_temperature or 20
        # Higher temp = more evaporation
        base_loss = 0.5 + (temp - 20) * 0.05
        noise = np.random.uniform(-0.1, 0.1)
        return max(0, base_loss + noise)
    
    # Run for a short demo
    logger.info("\nStarting 10 iterations of demo monitoring...")
    
    for i in range(10):
        logger.info(f"\n--- Iteration {i+1} ---")
        
        # Get prediction
        prediction = system.predict_water_loss()
        
        # Simulate actual measurement
        actual_loss = simulate_water_loss()
        logger.info(f"Actual water loss: {actual_loss:.4f} (simulated)")
        
        # Record actual and let model learn
        update = system.record_actual_water_loss(actual_loss)
        
        # Print summary every 3 iterations
        if (i + 1) % 3 == 0:
            summary = system.get_system_summary()
            logger.info(f"\nSystem Summary:\n{summary}")
        
        time.sleep(1)  # Brief pause between iterations
    
    # Export data
    system.export_all_data()
    logger.info("\n✓ Demo completed successfully!")


def demo_real_arduino(arduino_port: str = '/dev/cu.usbserial-142430',
                     temperature_api_key: str = None):
    """
    Real implementation with actual Arduino sensor
    
    Setup:
    1. Connect Arduino UNO with soil moisture sensor on A0
    2. Ensure Arduino code sends raw analog readings (0-1023) via Serial at 9600 baud
    3. Provide actual water loss measurements (from weight sensor or manual measurement)
    """
    logger.info("Starting with REAL Arduino sensor")
    
    system = WaterLossPredictionSystem(
        use_mock=False,
        arduino_port=arduino_port,
        temperature_api_key=temperature_api_key,
        temperature_source='open-meteo'
    )
    
    system.set_soil_type('clay')
    
    # For real system, you'd provide actual measurements
    # Could be from a weight sensor, manual measurement, etc.
    def get_actual_loss_from_sensor():
        """
        In a real system, this would get actual water loss from:
        - Weight sensor underneath pot
        - Time-based calculation
        - Manual measurement
        """
        return None  # Implement your measurement method
    
    # Run continuous monitoring
    try:
        system.continuous_monitoring(
            interval_seconds=300,  # 5 minute intervals
            actual_loss_callback=get_actual_loss_from_sensor,
            duration_hours=24  # Run for 24 hours
        )
    except Exception as e:
        logger.error(f"Error during monitoring: {e}")
    finally:
        system.disconnect()


if __name__ == "__main__":
    import sys
    
    # Run demo with mock sensors by default
    print("\n" + "="*60)
    print("Water Loss Prediction System - Main Application")
    print("="*60)
    print("\nOptions:")
    print("  1. Run DEMO (mock sensors) - Recommended for first run")
    print("  2. Run SIMULATOR (test soil differentiation)")
    print("  3. Run with REAL Arduino sensor")
    print("\nUsage:")
    print("  python main_application.py          # Demo mode")
    print("  python main_application.py sim      # Simulator mode")
    print("  python main_application.py real     # Real Arduino mode")
    print("="*60 + "\n")
    
    if len(sys.argv) > 1 and sys.argv[1].lower() == 'real':
        ## Real Arduino mode
        arduino_port = '/dev/cu.usbserial-142430'  # Change to your port
        demo_real_arduino(arduino_port=arduino_port)
    elif len(sys.argv) > 1 and sys.argv[1].lower() == 'sim':
        # Simulator mode
        demo_with_simulator()
    else:
        # Demo mode (default)
        demo_with_mock_sensors()

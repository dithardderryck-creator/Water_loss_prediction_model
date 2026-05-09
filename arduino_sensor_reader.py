"""
Arduino UNO Water Sensor Reader
Handles serial communication with Arduino for soil moisture sensor readings
"""

import serial
import serial.tools.list_ports
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Tuple, List
import time

logger = logging.getLogger(__name__)


def find_arduino_port() -> Optional[str]:
    """
    Auto-detect Arduino port by checking all available serial ports
    Looks for common Arduino port patterns
    
    Returns:
        Port name if found, None otherwise
    """
    ports = serial.tools.list_ports.comports()
    
    arduino_patterns = [
        'usbmodem',  # Mac
        'usbserial',  # Mac/Linux
        'cu.usbserial',  # Mac
        'cu.usbmodem',  # Mac
        'ttyUSB',  # Linux
        'COM',  # Windows
    ]
    
    for port in ports:
        port_name = port.device.lower()
        for pattern in arduino_patterns:
            if pattern in port_name:
                logger.info(f"🔍 Found Arduino on: {port.device}")
                return port.device
    
    return None


class ArduinoWaterSensorReader:
    """
    Reads soil moisture sensor data from Arduino UNO
    
    Expected Arduino setup:
    - Analog pin A0: Soil moisture sensor
    - Serial communication at 9600 baud
    """
    
    def __init__(self, port: str = '/dev/cu.usbserial-142430', 
                 baudrate: int = 9600, 
                 timeout: float = 2.0,
                 calibration_dry: int = 1023,
                 calibration_wet: int = 300):
        """
        Initialize Arduino sensor reader
        
        Args:
            port: Serial port (e.g., 'COM3' on Windows, '/dev/cu.usbserial-*' on Mac)
            baudrate: Serial communication speed (typically 9600)
            timeout: Serial read timeout in seconds
            calibration_dry: Raw value when soil is completely dry
            calibration_wet: Raw value when soil is fully saturated
        """
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.calibration_dry = calibration_dry
        self.calibration_wet = calibration_wet
        
        self.serial_connection = None
        self.is_connected = False
        self.last_reading = None
        self.last_reading_time = None
        self.reading_history = []
        
    def connect(self) -> bool:
        """Establish connection to Arduino"""
        try:
            self.serial_connection = serial.Serial(
                self.port, 
                self.baudrate, 
                timeout=self.timeout
            )
            # Wait for Arduino to initialize
            time.sleep(2)
            
            # Flush the input buffer to skip Arduino header lines that are sent on connection
            # The header includes lines with "====", "Soil", "Base", "Adapts", "Protected", "Format"
            logger.debug("Flushing Arduino header lines...")
            
            # Read lines until we find actual sensor data (line with "moisture:")
            header_lines_skipped = 0
            max_header_lines = 20  # Safety limit
            
            while header_lines_skipped < max_header_lines:
                line = self.serial_connection.readline().decode('utf-8', errors='ignore').strip()
                
                # Actual data lines contain "moisture:" 
                if 'moisture:' in line:
                    # This is a data line, we found the end of headers
                    logger.debug(f"Found first data line: {line[:60]}")
                    # We've consumed this line, but we can't put it back
                    # So we accept losing this first reading (happens only on initial connection)
                    break
                else:
                    # This is a header line to skip
                    logger.debug(f"Skipped header: {line[:50] if line else '(empty)'}")
                    header_lines_skipped += 1
            
            self.is_connected = True
            logger.info(f"✓ Connected to Arduino on {self.port} (skipped {header_lines_skipped} header lines)")
            return True
        except Exception as e:
            logger.error(f"✗ Failed to connect to Arduino: {e}")
            self.is_connected = False
            return False
    
    def disconnect(self):
        """Close connection to Arduino"""
        if self.serial_connection and self.is_connected:
            self.serial_connection.close()
            self.is_connected = False
            logger.info("Disconnected from Arduino")
    
    def read_raw_sensor(self) -> Optional[Dict]:
        """
        Read raw sensor value from Arduino (0-1023) and metadata
        
        Handles multiple formats:
        - New format: "moisture:650|interval:30|sequence:1" (adaptive logging)
        - Old format: "650,65.5" (moisture,humidity)  
        - Legacy format: "650" (moisture only)
        
        Returns:
            Dictionary with:
            - raw_value: sensor reading (0-1023)
            - interval: logging interval in minutes (only in new format)
            - sequence: reading sequence number (only in new format)
            - humidity: temperature-fetched humidity (None from Arduino now)
            Or None if read fails
        """
        if not self.is_connected:
            logger.error("Arduino not connected")
            return None
        
        try:
            # Keep reading until we get actual data (not header/empty lines)
            max_retries = 10  # Prevent infinite loops
            for attempt in range(max_retries):
                # Use readline with timeout - blocks until data available or timeout
                # This ensures we wait for Arduino data properly
                line = self.serial_connection.readline().decode('utf-8', errors='ignore').strip()
                
                # Skip empty lines and Arduino header/status lines
                if not line or '=' in line or 'Soil' in line or 'Base' in line or 'Adapts' in line or 'Protected' in line or 'Format' in line:
                    logger.debug(f"Skipped non-data line (attempt {attempt+1}): {line[:40] if line else '(empty)'}")
                    continue  # Try again instead of returning None
                
                logger.debug(f"Arduino raw input: {line[:80]}")
                
                # NEW/OLD FORMAT: Handles both "moisture:650|interval:30|sequence:1" and "raw:650|sec:5.0|seq:1"
                if '|' in line and (':' in line):
                    # Check if it's either old format (moisture:) or new format (raw:)
                    if 'moisture:' in line or 'raw:' in line:
                        try:
                            parts = line.split('|')
                            data = {}
                            interval_seconds = None
                            
                            for part in parts:
                                if ':' in part:
                                    key, value = part.split(':', 1)
                                    key = key.strip()
                                    value = value.strip()
                                    
                                    # Handle sensor reading (either "moisture:" or "raw:")
                                    if key in ('moisture', 'raw') and value.isdigit():
                                        data['raw_value'] = int(value)
                                    
                                    # Handle interval in seconds (new format "sec:")
                                    elif key == 'sec':
                                        try:
                                            interval_seconds = float(value)
                                            data['interval'] = interval_seconds
                                        except ValueError:
                                            data['interval'] = None
                                    
                                    # Handle interval in minutes (old format "interval:")
                                    elif key == 'interval':
                                        try:
                                            if '.' in value:
                                                data['interval'] = float(value)
                                            else:
                                                data['interval'] = int(value) if value.isdigit() else None
                                        except ValueError:
                                            data['interval'] = None
                                    
                                    # Handle sequence counter (either "sequence:" or "seq:")
                                    elif key in ('sequence', 'seq') and value.isdigit():
                                        data['sequence'] = int(value)
                            
                            # Validate we got at least the sensor reading
                            if 'raw_value' in data:
                                data['humidity'] = None  # No DHT sensor
                                logger.info(f"✓ Got sensor: {data['raw_value']} (attempt {attempt+1})")
                                return data
                        except Exception as e:
                            logger.warning(f"Failed to parse sensor format '{line}': {e}")
                
                # OLD FORMAT: "650,65.5" (moisture,humidity)
                elif ',' in line:
                    parts = line.split(',')
                    if len(parts) == 2 and parts[0].isdigit():
                        data = {
                            'raw_value': int(parts[0]),
                            'interval': None,
                            'sequence': None,
                            'humidity': None
                        }
                        try:
                            humidity = float(parts[1]) if parts[1] != '-1' else None
                            if humidity is not None:
                                data['humidity'] = humidity
                        except ValueError:
                            pass
                        logger.info(f"✓ Got sensor: {data['raw_value']} (old format)")
                        return data
                
                # LEGACY FORMAT: "650" (moisture only)
                elif line.isdigit():
                    data = {
                        'raw_value': int(line),
                        'interval': None,
                        'sequence': None,
                        'humidity': None
                    }
                    logger.info(f"✓ Got sensor: {data['raw_value']} (legacy format)")
                    return data
            
            # If we exhausted retries, return None
            logger.warning(f"❌ Failed to read valid sensor data after {max_retries} attempts")
            return None
        except Exception as e:
            logger.error(f"Error reading from Arduino: {e}")
            return None
    
    def read_sensor(self, apply_calibration: bool = True) -> Optional[Dict]:
        """
        Read sensor value and apply calibration
        
        Args:
            apply_calibration: If True, convert to percentage (0-100)
        
        Returns:
            Dictionary with raw value, calibrated percentage, humidity, interval, timestamp
            
        New fields for adaptive logging:
            - interval: int, minutes between readings (from Arduino)
            - sequence: int, reading sequence number (from Arduino)
            - exact_timestamp: datetime when reading was captured
        """
        sensor_data = self.read_raw_sensor()
        
        if sensor_data is None:
            return None
        
        raw_value = sensor_data['raw_value']
        humidity = sensor_data.get('humidity')
        interval = sensor_data.get('interval')
        sequence = sensor_data.get('sequence')
        
        # CRITICAL FOR WEATHER SYNC: Capture exact timestamp
        self.last_reading = raw_value
        self.last_reading_time = datetime.now()
        
        reading_data = {
            'raw_value': raw_value,
            'timestamp': self.last_reading_time.isoformat(),
            'unix_timestamp': self.last_reading_time.timestamp(),
            'exact_timestamp': self.last_reading_time  # For immediate weather fetch
        }
        
        # Add adaptive logging info if available
        if interval is not None:
            reading_data['interval'] = interval
        if sequence is not None:
            reading_data['sequence'] = sequence
        
        # Add humidity if available
        if humidity is not None:
            reading_data['humidity'] = humidity
        
        if apply_calibration:
            # Convert raw value to percentage (0-100%)
            # Dry = high value (1023), Wet = low value (300)
            percentage = ((self.calibration_dry - raw_value) / 
                         (self.calibration_dry - self.calibration_wet)) * 100
            percentage = max(0, min(100, percentage))  # Clamp to 0-100
            reading_data['moisture_percentage'] = percentage
        
        self.reading_history.append(reading_data)
        return reading_data
    
    def get_water_loss_rate(self, time_window_minutes: int = 5) -> Optional[float]:
        """
        Calculate water loss rate based on recent readings
        
        Args:
            time_window_minutes: Time window for calculating rate
        
        Returns:
            Rate of water loss (percentage per minute) or None
        """
        if len(self.reading_history) < 2:
            return None
        
        current_time = self.reading_history[-1]['unix_timestamp']
        time_threshold = current_time - (time_window_minutes * 60)
        
        # Find readings within time window
        window_readings = [
            r for r in self.reading_history 
            if r['unix_timestamp'] >= time_threshold and 'moisture_percentage' in r
        ]
        
        if len(window_readings) < 2:
            return None
        
        first_reading = window_readings[0]['moisture_percentage']
        last_reading = window_readings[-1]['moisture_percentage']
        time_diff_minutes = (window_readings[-1]['unix_timestamp'] - 
                            window_readings[0]['unix_timestamp']) / 60
        
        if time_diff_minutes == 0:
            return 0.0
        
        water_loss = first_reading - last_reading
        rate = water_loss / time_diff_minutes
        
        return rate
    
    def get_average_reading(self, sample_count: int = 5) -> Optional[Dict]:
        """
        Get average of last N readings to reduce noise
        
        Args:
            sample_count: Number of readings to average
        
        Returns:
            Average reading data
        """
        if len(self.reading_history) < sample_count:
            return None
        
        recent = self.reading_history[-sample_count:]
        avg_raw = np.mean([r['raw_value'] for r in recent])
        
        result = {
            'avg_raw': avg_raw,
            'samples': sample_count,
            'timestamp': datetime.now().isoformat()
        }
        
        if 'moisture_percentage' in recent[0]:
            avg_percentage = np.mean([r['moisture_percentage'] for r in recent])
            result['avg_moisture_percentage'] = avg_percentage
        
        return result
    
    def send_command(self, command: str) -> bool:
        """
        Send a command to Arduino
        
        Supported commands:
        - "TEMP:25" - Set ambient temperature for adaptive interval adjustment
        - "STATUS" - Request Arduino status
        - "RESET" - Reset Arduino sequence counter
        
        Args:
            command: Command string without newline
            
        Returns:
            True if sent successfully, False otherwise
        """
        if not self.is_connected:
            logger.error("Arduino not connected - cannot send command")
            return False
        
        try:
            # Ensure command has newline for Arduino to process
            if not command.endswith('\n'):
                command += '\n'
            
            self.serial_connection.write(command.encode('utf-8'))
            self.serial_connection.flush()
            
            logger.info(f"✓ Command sent to Arduino: {command.strip()}")
            return True
        except Exception as e:
            logger.error(f"✗ Failed to send command to Arduino: {e}")
            return False
    
    def send_temperature_update(self, temperature: float) -> bool:
        """
        Send current temperature to Arduino for adaptive interval adjustment
        
        Args:
            temperature: Current ambient temperature in Celsius
            
        Returns:
            True if sent successfully
        """
        temp_int = int(round(temperature))
        command = f"TEMP:{temp_int}"
        return self.send_command(command)
    
    def calibrate_sensor(self, dry_reading: int = None, wet_reading: int = None):
        """
        Update sensor calibration values
        
        Args:
            dry_reading: Raw value when soil is completely dry
            wet_reading: Raw value when soil is fully saturated
        """
        if dry_reading is not None:
            self.calibration_dry = dry_reading
        if wet_reading is not None:
            self.calibration_wet = wet_reading
        
        logger.info(f"Sensor recalibrated - Dry: {self.calibration_dry}, Wet: {self.calibration_wet}")
    
    def get_reading_history(self) -> list:
        """Get all reading history"""
        return self.reading_history.copy()
    
    def clear_history(self):
        """Clear reading history"""
        self.reading_history = []
        logger.info("Reading history cleared")


# For testing without Arduino
class MockArduinoWaterSensorReader(ArduinoWaterSensorReader):
    """Mock Arduino reader for testing - simulates sensor readings"""
    
    def __init__(self):
        super().__init__()
        self.is_connected = True
        self.mock_value = 500
        self.trend = -5  # Gradual decrease to simulate water loss
        
    def connect(self) -> bool:
        logger.info("Connected to MOCK Arduino (testing mode)")
        self.is_connected = True
        return True
    
    def read_raw_sensor(self) -> Optional[Dict]:
        """Simulate sensor readings with new adaptive format"""
        import random
        # Add some noise and trend
        self.mock_value += self.trend + random.uniform(-10, 10)
        self.mock_value = max(250, min(1000, self.mock_value))  # Keep in range
        
        # Simulate humidity from API (not sensor)
        simulated_humidity = 50 + random.uniform(-15, 15)
        simulated_humidity = max(0, min(100, simulated_humidity))
        
        # Simulate adaptive interval (30, 20, 15, or 10 minutes)
        interval = random.choice([30, 20, 15, 10])
        sequence = getattr(self, 'sequence', 1)
        self.sequence = sequence + 1
        
        time.sleep(0.1)  # Simulate read delay
        
        return {
            'raw_value': int(self.mock_value),
            'interval': interval,
            'sequence': sequence,
            'humidity': simulated_humidity
        }
    
    def disconnect(self):
        logger.info("Disconnected from MOCK Arduino")
        self.is_connected = False


# Import numpy for averaging
import numpy as np

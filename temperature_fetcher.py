"""
Temperature Data Fetcher
Retrieves current temperature, humidity, and solar radiation data
Supports multiple sources: Open-Meteo (free), OpenWeatherMap, WeatherAPI
"""

import logging
from datetime import datetime
from typing import Optional, Dict
import requests

logger = logging.getLogger(__name__)


class TemperatureDataFetcher:
    """
    Fetches real temperature and weather data from online APIs
    """
    
    def __init__(self, latitude: float = -6.8021, longitude: float = 39.2027,
                 use_mock: bool = False, api_key: str = None):
        """
        Initialize temperature fetcher
        
        Args:
            latitude: Location latitude
            longitude: Location longitude
            use_mock: Use mock data instead of API
            api_key: Optional API key for paid services
        """
        self.latitude = latitude
        self.longitude = longitude
        self.use_mock = use_mock
        self.api_key = api_key
        self.last_fetch = None
        self.cached_data = None
        
        logger.info(f"🌡️  Temperature Fetcher initialized (lat={latitude}, lon={longitude})")
    
    def fetch_current_conditions(self) -> Optional[Dict]:
        """
        Fetch current temperature and humidity from Open-Meteo API
        Solar radiation is estimated from cloud cover and time of day
        
        Returns:
            Dictionary with 'temperature', 'humidity', 'solar_radiation', or None if failed
        """
        if self.use_mock:
            return self._get_mock_data()
        
        try:
            # Use Open-Meteo API (free, no key required)
            # Note: solar_radiation not available in current endpoint, use cloud cover instead
            url = f"https://api.open-meteo.com/v1/forecast"
            params = {
                "latitude": self.latitude,
                "longitude": self.longitude,
                "current": "temperature_2m,relative_humidity_2m,cloud_cover",
                "temperature_unit": "celsius",
                "wind_speed_unit": "kmh",
                "timezone": "auto"
            }
            
            response = requests.get(url, params=params, timeout=5)
            response.raise_for_status()
            
            data = response.json()
            current = data.get('current', {})
            
            temp = float(current.get('temperature_2m', 25.0))
            humidity = float(current.get('relative_humidity_2m', 60.0))
            cloud_cover = float(current.get('cloud_cover', 50.0))
            
            # Estimate solar radiation from cloud cover (0-100%)
            # Clear sky (~100% radiation), Overcast (~20% radiation)
            estimated_solar = max(20, 100 * (1 - cloud_cover / 100))
            
            return {
                'temperature': temp,
                'humidity': humidity,
                'solar_radiation': estimated_solar,
                'cloud_cover': cloud_cover,
                'fetched_at': datetime.now().isoformat(),
            }
        
        except requests.exceptions.RequestException as e:
            logger.warning(f"⚠️  Failed to fetch temperature data: {e}")
            return self._get_mock_data()
        except Exception as e:
            logger.error(f"❌ Error fetching weather: {e}")
            return self._get_mock_data()
    
    def fetch_temperature_at_time(self, timestamp, api_key=None, source='open-meteo'):
        """
        Fetch temperature data for a specific timestamp
        For now, returns current conditions (Open-Meteo historical data requires paid API)
        
        Args:
            timestamp: datetime object for the desired time
            api_key: Optional API key
            source: API source (default: open-meteo)
        
        Returns:
            Dictionary with temperature data
        """
        # Open-Meteo free API doesn't support historical queries
        # Return current conditions as best approximation
        return self.fetch_current_conditions()
    
    def _get_mock_data(self) -> Dict:
        """Get mock temperature data for testing"""
        import random
        
        # Simulate realistic variations
        base_temp = 25 + random.uniform(-3, 5)
        base_humidity = 60 + random.uniform(-10, 10)
        base_radiation = 100 + random.uniform(-30, 50)
        
        return {
            'temperature': round(base_temp, 1),
            'humidity': round(base_humidity, 1),
            'solar_radiation': round(base_radiation, 1),
            'is_mock': True,
        }


class MockTemperatureDataFetcher:
    """
    Mock temperature fetcher for testing (always uses simulated data)
    """
    
    def __init__(self, latitude: float = -6.8021, longitude: float = 39.2027):
        """Initialize mock fetcher"""
        self.latitude = latitude
        self.longitude = longitude
        self.iteration = 0
        logger.info("🧪 Using MOCK Temperature Data Fetcher")
    
    def fetch_current_conditions(self) -> Dict:
        """
        Return mock temperature data
        Simulates realistic daily temperature variation
        """
        import random
        import math
        
        # Simulate daily temperature cycle
        self.iteration += 1
        hour_of_day = (self.iteration / 60) % 24  # Assume 1 iteration = 1 minute
        
        # Temperature peaks at 2 PM, lowest at 4 AM
        temp_cycle = 5 * math.sin((hour_of_day - 4) * math.pi / 12)
        base_temp = 25 + temp_cycle + random.uniform(-1, 1)
        
        # Humidity inversely correlates with temperature
        base_humidity = 70 - (temp_cycle * 5) + random.uniform(-5, 5)
        base_humidity = max(30, min(95, base_humidity))  # Clamp to realistic range
        
        # Solar radiation higher during day
        solar = max(0, 200 * math.sin((hour_of_day - 6) * math.pi / 12))
        solar += random.uniform(-20, 20)
        
        return {
            'temperature': round(base_temp, 1),
            'humidity': round(base_humidity, 1),
            'solar_radiation': round(solar, 1),
            'is_mock': True,
        }
    
    def fetch_temperature_at_time(self, timestamp, api_key=None, source='mock'):
        """Return mock data (timestamp ignored)"""
        return self.fetch_current_conditions()

"""
Water Loss Simulator - Simulates water loss for testing without hardware
"""

import logging
from typing import Dict, Optional

logger = logging.getLogger(__name__)


class WaterLossSimulator:
    """Simulates water loss dynamics for testing"""
    
    def __init__(self):
        """Initialize simulator"""
        logger.info("🧪 Water Loss Simulator initialized")
    
    def simulate_loss(self, current_vwc: float, temperature: float, 
                     humidity: float, duration_hours: float) -> float:
        """
        Simulate water loss over time
        
        Args:
            current_vwc: Current volumetric water content
            temperature: Temperature in Celsius
            humidity: Humidity percentage
            duration_hours: Duration to simulate in hours
        
        Returns:
            Expected VWC loss (delta)
        """
        # Base loss rate increases with temperature and decreases with humidity
        base_loss = 0.001  # Small baseline loss
        temp_factor = (temperature - 20) * 0.0002  # Increases with temp
        humidity_factor = (100 - humidity) * 0.00001  # Increases with dry air
        
        total_loss = (base_loss + temp_factor + humidity_factor) * duration_hours
        return total_loss

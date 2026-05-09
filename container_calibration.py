"""
Container Calibration - Handles container-specific water volume calculations
"""

import logging
from typing import Dict, Optional

logger = logging.getLogger(__name__)


class ContainerCalibration:
    """
    Handles calibration for different container sizes and shapes
    Converts VWC (volumetric water content) to actual volume
    """
    
    def __init__(self, name: str = "default", volume_liters: float = 10):
        """
        Initialize container calibration
        
        Args:
            name: Container name/identifier
            volume_liters: Total volume of container in liters
        """
        self.name = name
        self.volume_liters = volume_liters
        self.diameter_cm = 12  # Default
        self.height_cm = 15    # Default
        
        logger.info(f"📦 Container Calibration initialized: {name} ({volume_liters}L)")
    
    def vwc_to_volume(self, vwc: float) -> float:
        """
        Convert VWC to actual water volume
        
        Args:
            vwc: Volumetric Water Content (0-1)
        
        Returns:
            Water volume in liters
        """
        return vwc * self.volume_liters
    
    def volume_to_vwc(self, volume_liters: float) -> float:
        """
        Convert water volume to VWC
        
        Args:
            volume_liters: Water volume in liters
        
        Returns:
            Volumetric Water Content (0-1)
        """
        if self.volume_liters == 0:
            return 0
        return volume_liters / self.volume_liters
    
    def get_container_info(self) -> Dict:
        """Get container specifications"""
        return {
            'name': self.name,
            'volume_liters': self.volume_liters,
            'diameter_cm': self.diameter_cm,
            'height_cm': self.height_cm,
        }

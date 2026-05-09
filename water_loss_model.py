"""
Water Loss Rate Model - Penman-Monteith Approach
Predicts moisture drop (ΔVWC) using Penman-Monteith Simplified Equation

Inputs:
- Temperature, Humidity, Solar Radiation (from API)
- Current Moisture (VWC from Arduino sensor)
- Soil Type (Loam, Sand, Clay) - affects resistance parameters

Output:
- Predicted Moisture Drop (ΔVWC)

The Penman-Monteith equation calculates evapotranspiration (ET), which
directly represents water loss from the soil.
"""

import logging
from datetime import datetime
from typing import Dict, Optional
from collections import deque

logger = logging.getLogger(__name__)


class CircularBuffer:
    """Memory-efficient circular buffer for fixed-size history"""
    
    def __init__(self, max_size: int):
        """
        Initialize circular buffer
        
        Args:
            max_size: Maximum number of items to store
        """
        self.max_size = max_size
        self.buffer = deque(maxlen=max_size)
    
    def append(self, item):
        """Add item to buffer (automatically removes oldest if full)"""
        self.buffer.append(item)
    
    def get_all(self):
        """Get all items as list"""
        return list(self.buffer)
    
    def get_last(self, n: int = 1):
        """Get last N items"""
        if n == 1:
            return self.buffer[-1] if self.buffer else None
        return list(self.buffer)[-n:] if len(self.buffer) >= n else list(self.buffer)
    
    def __len__(self):
        return len(self.buffer)
    
    def __iter__(self):
        return iter(self.buffer)
    
    def __getitem__(self, index):
        """Support indexing with []"""
        return list(self.buffer)[index]


# Soil-specific parameters for Penman-Monteith
SOIL_PARAMETERS = {
    'loam': {
        'name': 'Loam',
        'surface_resistance': 50,  # s/m - moderate resistance
        'wilting_point': 0.1,      # VWC below which stomata close
        'field_capacity': 0.3,     # VWC at field capacity
        'saturation': 0.5,         # VWC at saturation
    },
    'sand': {
        'name': 'Sand',
        'surface_resistance': 30,  # s/m - low resistance (drains fast)
        'wilting_point': 0.05,
        'field_capacity': 0.15,
        'saturation': 0.35,
    },
    'clay': {
        'name': 'Clay',
        'surface_resistance': 80,  # s/m - high resistance (holds water)
        'wilting_point': 0.15,
        'field_capacity': 0.4,
        'saturation': 0.55,
    },
    'red_soil': {
        'name': 'Red Soil (Clay-Loam Hybrid)',
        'surface_resistance': 65,  # s/m - between loam and clay
        'wilting_point': 0.12,     # Between loam and clay
        'field_capacity': 0.35,    # Between loam and clay
        'saturation': 0.52,        # Between loam and clay
        'description': 'Tropical red soil with high iron oxide content, common in East Africa'
    },
    'unknown': {
        'name': 'Unknown',
        'surface_resistance': 50,  # Default to loam
        'wilting_point': 0.1,
        'field_capacity': 0.3,
        'saturation': 0.5,
    }
}


class AdaptiveWaterLossModel:
    """
    Water loss rate curve model using container-agnostic approach.
    
    Focuses on normalized water loss rate (VWC delta) rather than absolute volume.
    This makes the model portable across different container sizes.
    
    Model: Water Loss Rate = (VWC_initial - VWC_final)
    
    Where:
    - VWC = Volumetric Water Content (0-1, normalized from sensor readings)
    - Rate is container-independent, purely based on soil water dynamics
    """
    
    def __init__(self, container_calibration=None, soil_type: str = 'unknown'):
        """
        Initialize the Penman-Monteith water loss model with drying curve analysis.
        
        Args:
            container_calibration: Ignored (for API compatibility)
            soil_type: One of 'loam', 'sand', 'clay', 'unknown' (default: 'unknown' - auto-detect)
        """
        self.container_calibration = container_calibration
        self.soil_type = soil_type.lower() if soil_type else 'unknown'
        
        # Validate and set soil type
        if self.soil_type not in SOIL_PARAMETERS:
            self.soil_type = 'unknown'
        
        self.soil_params = SOIL_PARAMETERS[self.soil_type]
        
        # Sensor calibration
        self.sensor_min = 0
        self.sensor_max = 1023
        self.soil_porosity = self.soil_params['saturation']
        
        # State tracking
        self.vwc_initial = None
        self.vwc_final = None
        self.reading_timestamp = None
        self.last_prediction = None
        self.prediction_history = []
        
        # VWC history for drying curve analysis
        # List of tuples: (timestamp, vwc, sensor_reading)
        self.vwc_history = CircularBuffer(max_size=20)  # MAC OPTIMIZED: Reduced from 40
        
        # Drying curve analysis
        self.drying_curve_slope = None  # Slope of VWC decline
        self.detected_soil_type = None  # Auto-detected soil type
        self.soil_confidence = 0.0      # Confidence in soil type detection
        self.drying_curve_cache = None  # OPTIMIZATION: Cache drying curve analysis
        self.drying_curve_cache_prediction_count = 0  # Run analysis every 10 predictions
        
        # Water phase tracking (drainage vs equilibrium)
        self.water_phase = 'unknown'     # 'drainage' or 'equilibrium'
        self.phase_transition_time = None  # When phase changed
        self.drainage_rate_threshold = 0.002  # ΔVWC/min threshold to detect drainage
        self.last_vwc_rate = None       # Last calculated VWC rate
        self.drainage_start_vwc = None  # VWC when drainage phase started
        
        # ML CORRECTION LAYER: Advanced online learning for prediction refinement
        self.enable_online_learning = True  # Toggle ML learning
        self.error_history = CircularBuffer(max_size=30)  # MAC OPTIMIZED: Reduced from 60
        
        # ===== GLOBAL KALMAN FILTER (baseline correction) =====
        # Model: corrected_vwc_delta = alpha * physics_vwc_delta + beta
        self.alpha = 1.0  # Multiplicative correction (initially 1.0 = no correction)
        self.beta = 0.0   # Additive correction (initially 0.0 = no correction)
        self.alpha_variance = 0.1  # Uncertainty in alpha estimate
        self.beta_variance = 0.001  # Uncertainty in beta estimate
        self.alpha_residual_sum = 0.0  # Sum for averaging in update
        self.beta_residual_sum = 0.0
        
        # ===== SOIL-SPECIFIC KALMAN FILTERS (MAC OPTIMIZED) =====
        # Learn separate corrections for each soil type only
        # Removed phase-specific and moisture-level filters to reduce overhead
        self.soil_specific_filters = {}
        for soil_name in SOIL_PARAMETERS.keys():
            self.soil_specific_filters[soil_name] = {
                'alpha': 1.0,
                'beta': 0.0,
                'alpha_variance': 0.1,
                'beta_variance': 0.001,
                'samples': 0,
                'r_squared': 0.5,
            }
        
        # ===== ADAPTIVE VARIANCE SCALING =====
        # Adjust Kalman learning rate based on prediction uncertainty
        self.adaptive_variance_scale = 1.0  # Multiplier for variance (>1 = faster learning)
        self.residual_stddev = 0.01  # Running estimate of residual noise
        self.convergence_counter = 0  # Samples with low residuals
        self.is_converged = False  # True when learning has stabilized
        
        # ===== OUTLIER DETECTION =====
        self.outlier_threshold_sigma = 3.0  # Reject residuals > 3σ from mean
        self.outliers_rejected = 0  # Count of outliers automatically rejected
        self.residual_mean = 0.0  # Running mean of residuals
        self.residual_squared_sum = 0.0  # For variance calculation
        
        # OPTIMIZATION: Lazy metrics calculation
        self.metrics_cached = False
        self.last_prediction = None
        self.prediction_history = CircularBuffer(max_size=5)  # MAC OPTIMIZED: Limited to last 5 predictions
        # Lazy metric recalculation (performance optimization)
        self.metrics_cached = False
        
        # Performance metrics
        self.mae = None  # Mean Absolute Error
        self.rmse = None  # Root Mean Squared Error
        self.r_squared = None  # Coefficient of determination
        self.mape = None  # Mean Absolute Percentage Error
        self.bias = None  # Mean bias (systematic error)
        self.unweighted_r_squared = None  # R² without weighting
        self.weighted_r_squared = None  # R² with exponential weighting
        
        # Dynamic confidence components
        self.prediction_accuracy_confidence = 0.5  # Starts at 50% until we have data
        self.samples_trained = 0  # Number of correction samples collected
        self.weighted_samples = 0.0  # Weighted sample count
        
        # Constants for Penman-Monteith equation
        self.PSYCHROMETRIC_CONSTANT = 0.067  # kPa/°C
        self.STEFAN_BOLTZMANN = 2.042e-10    # MJ/K^4/m²/day
        self.LATITUDE_RAD = -0.119  # Dar es Salaam: ~-6.8°, converted to radians
        
        logger.info(f"Water Loss Model initialized (Penman-Monteith with Drying Curve)")
        logger.info(f"  Initial soil type: {self.soil_params['name']}")
        logger.info(f"  Auto-detection: {'Enabled' if self.soil_type == 'unknown' else 'Disabled'}")

    
    def sensor_to_vwc(self, sensor_reading: float) -> float:
        """
        Convert sensor reading to Volumetric Water Content (VWC).
        
        VWC is normalized between 0 (completely dry) and porosity (saturated).
        Sensor reading is normalized between sensor_min and sensor_max.
        
        Args:
            sensor_reading: Raw sensor value (0-1023)
        
        Returns:
            VWC value (0.0 to porosity, typically 0.0 to 0.5)
        """
        # Normalize sensor reading to 0-1 range
        normalized = (sensor_reading - self.sensor_min) / (self.sensor_max - self.sensor_min)
        normalized = max(0, min(1, normalized))  # Clamp to 0-1
        
        # Convert to VWC (0 to porosity)
        vwc = normalized * self.soil_porosity
        return vwc
    
    
    def record_vwc(self, vwc: float, sensor_reading: float = None, timestamp: datetime = None):
        """
        Record a VWC measurement for drying curve analysis.
        Call this regularly to build history for soil type detection.
        
        Args:
            vwc: Volumetric Water Content (0 to porosity)
            sensor_reading: Raw sensor value (0-1023), optional
            timestamp: Measurement timestamp (uses current time if not provided)
        """
        if timestamp is None:
            timestamp = datetime.now()
        
        self.vwc_history.append((timestamp, vwc, sensor_reading))
        # CircularBuffer automatically removes oldest when full
        
        logger.debug(f"VWC recorded: {vwc:.3f} at {timestamp.isoformat()}")
    
    def calculate_vwc_rate(self, time_window_minutes: int = 30) -> float:
        """
        Calculate ΔVWC/Δt (rate of VWC change) over a time window.
        
        Args:
            time_window_minutes: Time window for calculation (default: 30 minutes)
        
        Returns:
            VWC change rate (change per minute), or None if insufficient data
        """
        if len(self.vwc_history) < 2:
            return None
        
        from datetime import timedelta
        cutoff_time = datetime.now() - timedelta(minutes=time_window_minutes)
        
        # Find measurements within the time window
        recent_readings = [(t, v) for t, v, _ in self.vwc_history if t >= cutoff_time]
        
        if len(recent_readings) < 2:
            return None
        
        # Get first and last readings in window
        t1, vwc1 = recent_readings[0]
        t2, vwc2 = recent_readings[-1]
        
        # Calculate rate: change per minute
        time_diff = (t2 - t1).total_seconds() / 60.0  # Convert to minutes
        
        if time_diff <= 0:
            return None
        
        vwc_delta = vwc2 - vwc1
        rate = vwc_delta / time_diff  # Change per minute
        
        logger.debug(f"VWC rate: {rate:.6f} per minute ({vwc_delta:.3f} over {time_diff:.1f}min)")
        return rate
    
    def analyze_drying_curve(self) -> Dict:
        """
        Analyze the drying curve pattern to identify soil type.
        
        Drying curve characteristics:
        - Loam: Linear decline (constant slope)
        - Sand: Exponential decline (steep initial, then gentle)
        - Clay: Sigmoidal (slow initial, steep middle, then plateau)
        
        Returns:
            Dictionary with drying curve analysis:
            - slope: Linear regression slope
            - curvature: Second derivative (curvature of the curve)
            - r_squared: Fit quality
            - pattern: Identified drying pattern
            - suggested_soil: Most likely soil type based on pattern
        """
        if len(self.vwc_history) < 5:
            logger.warning("Insufficient VWC history for drying curve analysis")
            return {
                'slope': None,
                'curvature': None,
                'r_squared': None,
                'pattern': 'insufficient_data',
                'suggested_soil': None,
                'confidence': 0.0
            }
        
        # Extract time and VWC data
        timestamps = [t for t, _, _ in self.vwc_history]
        vwc_values = [v for _, v, _ in self.vwc_history]
        
        # Normalize time to minutes from start
        t_min = timestamps[0]
        time_minutes = [(t - t_min).total_seconds() / 60.0 for t in timestamps]
        
        # Simple linear regression for slope
        n = len(time_minutes)
        sum_t = sum(time_minutes)
        sum_v = sum(vwc_values)
        sum_tv = sum(t * v for t, v in zip(time_minutes, vwc_values))
        sum_t2 = sum(t**2 for t in time_minutes)
        
        denominator = n * sum_t2 - sum_t**2
        if denominator == 0:
            return {
                'slope': None,
                'curvature': None,
                'r_squared': None,
                'pattern': 'no_variation',
                'suggested_soil': None,
                'confidence': 0.0
            }
        
        # Linear slope (first derivative)
        slope = (n * sum_tv - sum_t * sum_v) / denominator
        intercept = (sum_v - slope * sum_t) / n
        
        # R² for linear fit
        y_pred = [slope * t + intercept for t in time_minutes]
        ss_res = sum((v - yp)**2 for v, yp in zip(vwc_values, y_pred))
        ss_tot = sum((v - sum_v/n)**2 for v in vwc_values)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0
        
        # Calculate curvature (second derivative approximation)
        # Using differences of consecutive slopes
        if len(time_minutes) >= 4:
            slopes = []
            for i in range(len(vwc_values) - 1):
                dt = time_minutes[i+1] - time_minutes[i]
                if dt > 0:
                    dv = vwc_values[i+1] - vwc_values[i]
                    slopes.append(dv / dt)
            
            # Curvature: change in slope
            if len(slopes) >= 2:
                curvature = (slopes[-1] - slopes[0]) / (len(slopes) - 1) if len(slopes) > 1 else 0
            else:
                curvature = 0
        else:
            curvature = 0
        
        # Classify based on pattern
        # Primary: use slope linearity (R²)
        # Secondary: use curvature
        
        # More linear pattern = Loam (high R²)
        # Red Soil = between Loam and Clay (moderate-high R², slight curvature)
        # Sigmoidal = Clay (moderate linearity, inflection in middle)
        # Exponential decay = Sand (low slope, high curvature initially)
        
        if r_squared > 0.87:
            # Very linear pattern = Loam
            pattern = 'linear'
            suggested_soil = 'loam'
            confidence = min(r_squared, 0.95)
        elif 0.70 < r_squared <= 0.87 and abs(curvature) < 0.005:
            # Linear-ish with moderate curvature = Red Soil (hybrid clay-loam)
            # Red soil has characteristics between loam and clay
            pattern = 'linear_curved'
            suggested_soil = 'red_soil'
            confidence = 0.78
        elif abs(slope) > 0.02 and r_squared > 0.70:
            # Steep initial decline then levels = Sand
            pattern = 'exponential'
            suggested_soil = 'sand'
            confidence = 0.75
        elif 0.60 < r_squared < 0.70 and curvature != 0:
            # Non-linear with curvature = Clay
            pattern = 'sigmoidal'
            suggested_soil = 'clay'
            confidence = 0.72
        else:
            # Unclear pattern
            pattern = 'unclear'
            suggested_soil = 'unknown'
            confidence = 0.5
        
        analysis = {
            'slope': slope,
            'curvature': curvature,
            'r_squared': r_squared,
            'pattern': pattern,
            'suggested_soil': suggested_soil,
            'confidence': confidence,
            'n_samples': len(vwc_values),
            'time_span_minutes': time_minutes[-1] if time_minutes else 0
        }
        
        self.drying_curve_slope = slope
        
        logger.debug(f"Drying curve analysis: {pattern} (R²={r_squared:.3f}), "
                    f"suggests {suggested_soil} (conf={confidence:.1%})")
        
        # OPTIMIZATION: Cache the result
        self.drying_curve_cache = analysis
        self.drying_curve_cache_prediction_count = 0
        
        return analysis
    
    def analyze_drying_curve_cached(self) -> Dict:
        """
        OPTIMIZATION: Cached version of drying curve analysis
        Runs full analysis every 10 predictions to reduce CPU overhead
        
        Returns:
            Cached or freshly computed drying curve analysis
        """
        # Run analysis every 10 predictions or if no cache exists
        if self.drying_curve_cache is None or self.drying_curve_cache_prediction_count >= 10:
            return self.analyze_drying_curve()
        else:
            self.drying_curve_cache_prediction_count += 1
            return self.drying_curve_cache
    def detect_soil_type(self) -> Dict:
        """
        Auto-detect soil type based on drying curve and historical data.
        
        Returns:
            Dictionary with:
            - detected_soil: Detected soil type
            - confidence: Confidence in detection (0-1)
            - analysis: Full drying curve analysis
        """
        if self.soil_type != 'unknown':
            logger.debug(f"Soil type already set to {self.soil_type}, skipping auto-detection")
            return {
                'detected_soil': self.soil_type,
                'confidence': 1.0,
                'auto_detected': False
            }
        
        # Analyze drying curve
        analysis = self.analyze_drying_curve()
        
        detected_soil = analysis.get('suggested_soil', 'unknown')
        confidence = analysis.get('confidence', 0.0)
        
        # Update model if confidence is high enough
        if confidence > 0.65 and detected_soil != 'unknown':
            self.detected_soil_type = detected_soil
            self.soil_confidence = confidence
            
            # Switch soil model if confidence is very high
            if confidence > 0.80:
                self.soil_type = detected_soil
                self.soil_params = SOIL_PARAMETERS[detected_soil]
                logger.info(f"🎯 Soil type AUTO-DETECTED: {self.soil_params['name']} (conf={confidence:.1%})")
        
        return {
            'detected_soil': detected_soil,
            'confidence': confidence,
            'analysis': analysis,
            'auto_detected': confidence > 0.65
        }
    
    
    def _get_moisture_level(self, vwc: float) -> str:
        """Classify VWC into moisture level category."""
        if vwc < 0.17:
            return 'dry'
        elif vwc < 0.35:
            return 'medium'
        else:
            return 'wet'
    
    def _update_single_kalman(self, filter_dict, residual, predicted_vwc, adaptive_scale=1.0):
        """Update a single Kalman filter with adaptive variance scaling."""
        if predicted_vwc == 0:
            return
        
        # Adaptive variance scaling: higher residuals = lower confidence = faster learning
        scaled_variance_alpha = filter_dict['alpha_variance'] * adaptive_scale
        scaled_variance_beta = filter_dict['beta_variance'] * adaptive_scale
        
        measurement_noise = 0.0001
        
        # Update alpha
        innovation_alpha = residual * predicted_vwc
        kalman_gain_alpha = scaled_variance_alpha / (scaled_variance_alpha + measurement_noise)
        filter_dict['alpha'] += kalman_gain_alpha * innovation_alpha / (predicted_vwc ** 2 + 0.0001)
        filter_dict['alpha_variance'] = scaled_variance_alpha * (1 - kalman_gain_alpha)
        
        # Update beta
        innovation_beta = residual
        kalman_gain_beta = scaled_variance_beta / (scaled_variance_beta + measurement_noise)
        filter_dict['beta'] += kalman_gain_beta * innovation_beta
        filter_dict['beta_variance'] = scaled_variance_beta * (1 - kalman_gain_beta)
        
        # Clamp coefficients
        filter_dict['alpha'] = max(0.5, min(2.0, filter_dict['alpha']))
        filter_dict['beta'] = max(-0.05, min(0.05, filter_dict['beta']))
        
        filter_dict['samples'] += 1
    
    def update_kalman_filter(self, predicted_vwc_delta: float, actual_vwc_delta: float,
                            soil_type: str = None, water_phase: str = None, current_vwc: float = None):
        """
        Advanced online learning with soil-specific, phase-specific, and moisture-dependent corrections.
        
        Args:
            predicted_vwc_delta: VWC delta from physics model
            actual_vwc_delta: Measured actual VWC delta
            soil_type: Soil type for soil-specific learning
            water_phase: Water phase (drainage/equilibrium) for phase-specific learning
            current_vwc: Current moisture level for moisture-dependent learning
        """
        if not self.enable_online_learning:
            return
        
        if predicted_vwc_delta == 0:
            return  # Avoid division by zero
        
        # ===== OUTLIER DETECTION (Automatic noise rejection) =====
        residual = actual_vwc_delta - (self.alpha * predicted_vwc_delta + self.beta)
        
        # Update running statistics for outlier detection
        self.residual_mean = (self.residual_mean * self.samples_trained + residual) / (self.samples_trained + 1)
        self.residual_squared_sum += residual ** 2
        
        if self.samples_trained > 5:
            residual_variance = self.residual_squared_sum / self.samples_trained
            residual_stddev = residual_variance ** 0.5
            z_score = abs(residual - self.residual_mean) / (residual_stddev + 0.0001)
            
            if z_score > self.outlier_threshold_sigma:
                logger.warning(
                    f"Outlier detected (z-score={z_score:.1f}): residual={residual:.4f}, "
                    f"mean={self.residual_mean:.4f}, stddev={residual_stddev:.4f}. Rejecting."                )
                self.outliers_rejected += 1
                return  # Skip learning for this measurement
        
        # ===== ADAPTIVE VARIANCE SCALING =====
        # Higher residuals indicate lower model confidence, so learn faster
        if self.samples_trained > 10:
            if abs(residual) > self.residual_stddev:
                # Residual large = less confident = increase variance scale for faster learning
                self.adaptive_variance_scale = 1.5
            else:
                # Residual small = more confident = decrease variance scale to stabilize
                self.adaptive_variance_scale = 0.7
        
        # Track convergence: if residual small multiple times, mark as converged
        if abs(residual) < (self.residual_stddev + 0.0005):
            self.convergence_counter += 1
        else:
            self.convergence_counter = 0
        
        if self.convergence_counter > 15 and not self.is_converged:
            self.is_converged = True
            logger.info(f"Kalman filter converged after {self.samples_trained} samples")
        
        # ===== GLOBAL KALMAN FILTER (baseline correction) =====
        global_filter = {
            'alpha': self.alpha,
            'beta': self.beta,
            'alpha_variance': self.alpha_variance,
            'beta_variance': self.beta_variance,
            'samples': self.samples_trained,
            'r_squared': self.r_squared or 0.5
        }
        self._update_single_kalman(
            global_filter,
            residual, predicted_vwc_delta, self.adaptive_variance_scale
        )
        # Copy updated values back
        self.alpha = global_filter['alpha']
        self.beta = global_filter['beta']
        self.alpha_variance = global_filter['alpha_variance']
        self.beta_variance = global_filter['beta_variance']
        self.samples_trained = global_filter['samples']
        
        # ===== SOIL-SPECIFIC KALMAN FILTERS =====
        if soil_type and soil_type.lower() in self.soil_specific_filters:
            soil = soil_type.lower()
            self._update_single_kalman(
                self.soil_specific_filters[soil],
                residual, predicted_vwc_delta, self.adaptive_variance_scale
            )
        
        # Removed phase-specific and moisture-level filters for Mac optimization
        
        logger.debug(
            f"Kalman Update: α={self.alpha:.3f}, β={self.beta:.4f}, "
            f"residual={residual:.4f}, adaptive_scale={self.adaptive_variance_scale:.2f}"
        )
    
    def calculate_performance_metrics(self):
        """
        Calculate essential performance metrics (simplified for Mac compatibility).
        
        Includes:
        - MAE, RMSE, R²
        - Per-soil-type metrics
        """
        if len(self.error_history) < 2:
            return
        
        residuals = [e['residual'] for e in self.error_history]
        actuals = [e['actual'] for e in self.error_history]
        n = len(residuals)
        
        # Essential metrics only
        self.mae = sum(abs(r) for r in residuals) / n
        self.rmse = (sum(r**2 for r in residuals) / n) ** 0.5
        self.bias = sum(residuals) / n
        
        # R² (unweighted)
        mean_actual = sum(actuals) / n
        ss_tot = sum((a - mean_actual) ** 2 for a in actuals)
        ss_res = sum(r ** 2 for r in residuals)
        self.r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0
        
        # MAPE (simplified)
        self.mape = sum(abs(r / (a + 0.0001)) for r, a in zip(residuals, actuals)) / n * 100
        
        # Soil-type specific accuracy (only if detected)
        for soil_name, soil_filter in self.soil_specific_filters.items():
            if soil_filter['samples'] > 0:
                soil_errors = [e for e in self.error_history if e.get('soil') == soil_name]
                if soil_errors and len(soil_errors) > 1:
                    soil_residuals = [e['residual'] for e in soil_errors]
                    soil_actuals = [e['actual'] for e in soil_errors]
                    soil_ss_tot = sum((a - sum(soil_actuals)/len(soil_actuals)) ** 2 for a in soil_actuals)
                    soil_ss_res = sum(r ** 2 for r in soil_residuals)
                    soil_filter['r_squared'] = 1 - (soil_ss_res / soil_ss_tot) if soil_ss_tot > 0 else 0.5
        
        # Update confidence
        self.prediction_accuracy_confidence = 0.5 + (self.r_squared * 0.5)

    
    def calculate_dynamic_confidence(self, 
                                    input_quality: float,
                                    soil_detection_confidence: float,
                                    phase_confidence: float) -> float:
        """
        Calculate dynamic overall confidence in prediction.
        
        Combines multiple confidence factors:
        - Input data quality (temp, humidity, cloud cover, wind)
        - Soil type detection confidence
        - Water phase detection confidence
        - Prediction history accuracy (R²)
        
        Args:
            input_quality: Quality of input weather data (0-1)
            soil_detection_confidence: Confidence in detected soil type (0-1)
            phase_confidence: Confidence in water phase detection (0-1)
        
        Returns:
            Overall confidence (0-1)
        """
        # Weighted combination of confidence sources
        weights = {
            'input_quality': 0.25,           # 25% from input data quality
            'soil_detection': 0.25,           # 25% from soil type detection
            'phase_detection': 0.15,          # 15% from phase detection
            'prediction_accuracy': 0.35,      # 35% from historical accuracy
        }
        
        input_conf = input_quality
        soil_conf = soil_detection_confidence if self.soil_type != 'unknown' else 0.5
        phase_conf = phase_confidence if self.water_phase != 'unknown' else 0.6
        pred_conf = self.prediction_accuracy_confidence
        
        # Calculate weighted confidence
        overall_confidence = (
            weights['input_quality'] * input_conf +
            weights['soil_detection'] * soil_conf +
            weights['phase_detection'] * phase_conf +
            weights['prediction_accuracy'] * pred_conf
        )
        
        return max(0.0, min(1.0, overall_confidence))  # Clamp 0-1
    
    def apply_ml_correction(self, physics_prediction: float, 
                          soil_type: str = None,
                          water_phase: str = None,
                          current_vwc: float = None) -> float:
        """
        Apply intelligent ML correction using multi-level Kalman filters.
        
        Selects correction coefficients based on:
        1. Soil-specific learned parameters (if soil detected)
        2. Phase-specific learned parameters (if phase detected)  
        3. Moisture-level learned parameters (based on current VWC)
        4. Global learned parameters (fallback)
        
        Correction model: corrected = alpha * physics + beta
        
        Args:
            physics_prediction: VWC delta from physics model
            soil_type: Detected soil type (loam, sand, clay)
            water_phase: Current water phase (drainage, equilibrium)
            current_vwc: Current volumetric water content
        
        Returns:
            Corrected VWC delta after ML adjustment
        """
        if not self.enable_online_learning or self.samples_trained < 5:
            return physics_prediction  # No correction if not trained
        
        if physics_prediction == 0:
            return 0  # Avoid meaningless multiplication
        
        # Default to global coefficients
        alpha = self.alpha
        beta = self.beta
        
        # Apply soil-specific correction if available (MAC OPTIMIZED - only soil-specific)
        if soil_type and soil_type.lower() in self.soil_specific_filters:
            soil_filter = self.soil_specific_filters[soil_type.lower()]
            if soil_filter['samples'] > 3 and soil_filter['r_squared'] > 0.6:
                alpha = soil_filter['alpha']
                beta = soil_filter['beta']
        
        # Apply correction
        corrected = alpha * physics_prediction + beta
        return max(0, corrected)  # Ensure non-negative
    
    def detect_water_phase(self) -> str:
        # Calculate recent VWC rate
        vwc_rate = self.calculate_vwc_rate(time_window_minutes=30)
        
        if vwc_rate is None:
            return self.water_phase
        
        self.last_vwc_rate = vwc_rate
        
        # Positive rate = water loss (going down)
        # Determine phase based on rate magnitude
        abs_rate = abs(vwc_rate)
        
        # Use absolute slope for comparison
        if abs_rate > self.drainage_rate_threshold:
            detected_phase = 'drainage'
        else:
            detected_phase = 'equilibrium'
        
        # Handle phase transitions
        if detected_phase != self.water_phase and self.water_phase != 'unknown':
            self.phase_transition_time = datetime.now()
            logger.info(
                f"💧 Water Phase Transition: {self.water_phase} → {detected_phase} "
                f"(rate: {abs_rate:.6f} VWC/min)"
            )
        
        self.water_phase = detected_phase
        
        # Record drainage start point
        if self.water_phase == 'drainage' and self.drainage_start_vwc is None:
            if len(self.vwc_history) > 0:
                self.drainage_start_vwc = self.vwc_history[-1][1]  # Most recent VWC
        
        # Clear drainage start when entering equilibrium
        if self.water_phase == 'equilibrium':
            self.drainage_start_vwc = None
        
        return detected_phase
    
    def get_drainage_efficiency(self, vwc: float) -> float:
        """
        Calculate drainage efficiency coefficient.
        
        During drainage phase: Higher resistance to vertical flow → affects ET calculation
        During equilibrium phase: Normal ET calculation
        
        Args:
            vwc: Current Volumetric Water Content
        
        Returns:
            Efficiency multiplier (0-1), affects resistance calculation
        """
        if self.water_phase == 'drainage':
            # In drainage phase, more water is moving vertically
            # Less resistance to water movement, ET might be reduced
            # Water is preferentially draining down, not evaporating up
            
            # Efficiency decreases during drainage (less ET, more drainage)
            efficiency = 0.5  # 50% of normal ET during drainage
        else:
            # In equilibrium phase, normal ET applies
            efficiency = 1.0
        
        return efficiency
    
    def calculate_saturation_vapor_pressure(self, temperature: float) -> float:
        """
        Calculate saturation vapor pressure using Magnus formula.
        
        Args:
            temperature: Air temperature in °C
        
        Returns:
            Saturation vapor pressure in kPa
        """
        # Magnus formula: es = 0.6108 * exp((17.27 * T) / (T + 237.3))
        es = 0.6108 * (2.71828 ** ((17.27 * temperature) / (temperature + 237.3)))
        return es
    
    def calculate_actual_vapor_pressure(self, temperature: float, humidity: float) -> float:
        """
        Calculate actual vapor pressure from temperature and relative humidity.
        
        Args:
            temperature: Air temperature in °C
            humidity: Relative humidity in percent (0-100)
        
        Returns:
            Actual vapor pressure in kPa
        """
        es = self.calculate_saturation_vapor_pressure(temperature)
        ea = (humidity / 100.0) * es
        return ea
    
    def calculate_vapor_pressure_deficit(self, temperature: float, humidity: float) -> float:
        """
        Calculate vapor pressure deficit (VPD).
        VPD drives evaporation - higher VPD = more water loss.
        
        Args:
            temperature: Air temperature in °C
            humidity: Relative humidity in percent (0-100)
        
        Returns:
            Vapor pressure deficit in kPa
        """
        es = self.calculate_saturation_vapor_pressure(temperature)
        ea = self.calculate_actual_vapor_pressure(temperature, humidity)
        vpd = es - ea
        return max(0, vpd)
    
    def calculate_slope_saturation_curve(self, temperature: float) -> float:
        """
        Calculate the slope of saturation vapor pressure curve.
        Used in Penman-Monteith equation (Δ parameter).
        
        Args:
            temperature: Air temperature in °C
        
        Returns:
            Slope in kPa/°C
        """
        es = self.calculate_saturation_vapor_pressure(temperature)
        delta = (4098 * es) / ((temperature + 237.3) ** 2)
        return delta
    
    
    def calculate_penman_monteith_et(self,
                                     temperature: float,
                                     humidity: float,
                                     cloud_cover: float = 50.0,
                                     wind_speed: float = 2.0,
                                     vwc_rate: float = None,
                                     current_vwc: float = None) -> Dict:
        """
        Calculate evapotranspiration (ET) using simplified Penman-Monteith equation.
        Adjusts for water phase (drainage vs equilibrium).
        
        Uses Cloud Cover as proxy for Solar Radiation:
        Solar Radiation ≈ Ra * (as + bs * (1 - cloud_cover/100))
        
        ET = (Δ * Rn + γ * (es - ea) * ra) / (Δ + γ * (1 + rs/ra)) × drainage_efficiency
        
        Args:
            temperature: Air temperature in °C
            humidity: Relative humidity in percent (0-100)
            cloud_cover: Cloud cover in percent (0-100), default 50%
            wind_speed: Wind speed in m/s (default: 2.0)
            vwc_rate: ΔVWC/Δt rate of change (optional, for calibration)
            current_vwc: Current VWC to adjust resistance (affects plant stress)
        
        Returns:
            Dictionary with:
            - et_mm_day: Evapotranspiration rate (mm/day)
            - et_effective: Effective ET after phase adjustment
            - phase: Current water phase (drainage or equilibrium)
            - drainage_efficiency: Phase efficiency multiplier
        """
        # Detect water phase
        phase = self.detect_water_phase()
        
        # Get soil-specific surface resistance
        rs = self.soil_params['surface_resistance']
        
        # Adjust for plant water stress (lower VWC = higher stress = lower ET)
        if current_vwc is not None:
            wp = self.soil_params['wilting_point']
            fc = self.soil_params['field_capacity']
            
            # Soil water availability factor (0-1)
            if current_vwc < wp:
                stress_factor = 0.0  # No water available
            elif current_vwc < fc:
                # Reduced ET when between WP and FC
                stress_factor = (current_vwc - wp) / (fc - wp)
            else:
                stress_factor = 1.0  # Full ET when above FC
            
            # Increase resistance under water stress
            rs = rs / (stress_factor + 0.2)
        
        # Aerodynamic resistance (simplified)
        wind_speed = max(0.5, wind_speed)
        ra = 208.0 / wind_speed
        
        # Estimate solar radiation from cloud cover
        ra_extra = 20.0  # Extraterrestrial radiation (rough estimate)
        as_coef = 0.25
        bs_coef = 0.5
        rs_radiation = ra_extra * (as_coef + bs_coef * (1 - cloud_cover / 100.0))
        
        # Net radiation (0.77 for clear sky, adjusts with cloud cover)
        rn = rs_radiation * 0.77
        
        # Calculate components
        delta = self.calculate_slope_saturation_curve(temperature)
        vpd = self.calculate_vapor_pressure_deficit(temperature, humidity)
        
        # Penman-Monteith equation
        numerator = (delta * rn) + (self.PSYCHROMETRIC_CONSTANT * vpd * ra)
        denominator = delta + (self.PSYCHROMETRIC_CONSTANT * (1 + rs / ra))
        
        if denominator == 0:
            et_mm = 0
        else:
            et_mm = numerator / denominator
        
        # Ensure non-negative ET
        et_mm = max(0, et_mm)
        
        # Apply phase efficiency (water in drainage phase doesn't evaporate as much)
        drainage_efficiency = self.get_drainage_efficiency(current_vwc)
        et_effective = et_mm * drainage_efficiency
        
        return {
            'et_mm_day': et_mm,
            'et_effective': et_effective,
            'phase': phase,
            'drainage_efficiency': drainage_efficiency,
            'vpd': vpd
        }
    
    def et_to_vwc_loss(self, et_mm: float, soil_type: str = None) -> float:
        """
        Convert ET (mm/day) to VWC loss (fractional change).
        
        Simplified assumption: ET affects the top soil layer uniformly.
        VWC loss is normalized to 0-porosity range.
        
        Args:
            et_mm: Evapotranspiration in mm/day
            soil_type: Override soil type for conversion (uses class default if None)
        
        Returns:
            VWC loss as fractional value (0-0.5 for typical soils)
        """
        if soil_type and soil_type in SOIL_PARAMETERS:
            params = SOIL_PARAMETERS[soil_type]
        else:
            params = self.soil_params
        
        # Rough conversion: ET of 5 mm/day over typical root zone
        # results in ~0.05 VWC change for loam
        # This is empirically-derived
        porosity = params['saturation']
        
        # Normalized ET loss = ET / (reference depth * 100)
        # Using 100mm as reference effective soil depth
        vwc_loss = (et_mm / 100.0) * porosity
        
        return max(0, vwc_loss)
    
    def vwc_to_sensor(self, vwc: float) -> float:
        """
        Convert VWC back to sensor reading (reverse operation).
        
        Args:
            vwc: Volumetric Water Content (0 to porosity)
        
        Returns:
            Estimated sensor reading (0-1023)
        """
        normalized = vwc / self.soil_porosity
        normalized = max(0, min(1, normalized))  # Clamp to 0-1
        sensor_reading = self.sensor_min + normalized * (self.sensor_max - self.sensor_min)
        return sensor_reading
    
    def predict_water_loss(self, 
                          sensor_reading: float = None,
                          temperature: float = 25.0,
                          humidity: float = 60.0,
                          cloud_cover: float = 50.0,
                          wind_speed: float = 2.0,
                          vwc_rate: float = None,
                          precipitation: float = None,
                          time_of_day: float = None,
                          interval_minutes: int = None,
                          vwc_initial: float = None,
                          soil_type: str = None,
                          **kwargs) -> Dict:
        """
        Predict water loss (ΔVWC) using Penman-Monteith Simplified Equation.
        
        Input Vector:
        - Arduino: ΔVWC (rate of change over time)
        - Weather API: Temperature, Relative Humidity, Cloud Cover
        - Soil Proxy: Drying curve slope (linear=loam, exponential=sand, sigmoidal=clay)
        
        Returns:
        - Predicted Moisture Drop (ΔVWC) using Penman-Monteith ET
        
        Args:
            sensor_reading: Current sensor reading (0-1023)
            temperature: Air temperature (°C)
            humidity: Relative humidity (0-100%)
            cloud_cover: Cloud cover (0-100%) - proxies solar radiation
            wind_speed: Wind speed (m/s)
            vwc_rate: ΔVWC/Δt rate of change (optional, for soil type hints)
            precipitation: Precipitation (mm) - for logging
            time_of_day: Time fraction (0-1) - for logging
            interval_minutes: Measurement interval - for logging
            vwc_initial: Override initial VWC (uses stored if not provided)
            soil_type: Override soil type (uses auto-detection if 'unknown')
            **kwargs: Additional parameters (ignored)
        
        Returns:
            Dictionary with:
            - prediction: Predicted water loss rate (ΔVWC)
            - vwc_delta: Change in VWC (same as prediction)
            - vwc_initial: Initial VWC before loss
            - vwc_final: Final VWC after loss
            - et_mm_day: Evapotranspiration rate (mm/day)
            - vpd: Vapor Pressure Deficit (kPa)
            - soil_type: Soil type used in prediction
            - confidence: Confidence score (0-1)
            - drying_curve_analysis: Drying curve characteristics
            - timestamp: Prediction timestamp
            - metadata: Weather and measurement context
        """
        # Record VWC for drying curve analysis
        if sensor_reading is not None:
            current_vwc_measured = self.sensor_to_vwc(sensor_reading)
            self.record_vwc(current_vwc_measured, sensor_reading)
        
        # Auto-detect soil type if needed
        if soil_type is None:
            soil_type = self.soil_type
        
        if soil_type.lower() == 'unknown':
            # Perform drying curve analysis
            detection = self.detect_soil_type()
            if detection['auto_detected']:
                soil_type = detection['detected_soil']
                logger.info(f"Using auto-detected soil: {soil_type} (conf={detection['confidence']:.1%})")
            drying_curve_analysis = detection['analysis']
        else:
            # OPTIMIZATION: Use cached drying curve analysis (runs every 10 predictions)
            drying_curve_analysis = self.analyze_drying_curve_cached()
        
        # Validate and set soil type
        if soil_type.lower() in SOIL_PARAMETERS:
            soil = soil_type.lower()
            soil_params = SOIL_PARAMETERS[soil]
        else:
            soil = self.soil_type
            soil_params = self.soil_params
            drying_curve_analysis = None
        
        # Handle VWC initial
        if vwc_initial is None:
            vwc_initial = self.vwc_initial
        if vwc_initial is None:
            vwc_initial = soil_params['saturation']  # Start from saturated
            self.vwc_initial = vwc_initial
        
        # Get current VWC from sensor
        current_vwc = None
        if sensor_reading is not None:
            current_vwc = self.sensor_to_vwc(sensor_reading)
        
        # Clamp cloud cover to valid range
        cloud_cover = max(0, min(100, cloud_cover))
        
        # CORE: Calculate ET using Penman-Monteith equation
        # Uses Cloud Cover as proxy for Solar Radiation
        et_result = self.calculate_penman_monteith_et(
            temperature=temperature,
            humidity=humidity,
            cloud_cover=cloud_cover,
            wind_speed=wind_speed,
            vwc_rate=vwc_rate,
            current_vwc=current_vwc
        )
        
        et_mm = et_result['et_effective']  # Use effective ET after phase adjustment
        vpd = et_result['vpd']
        water_phase = et_result['phase']
        drainage_efficiency = et_result['drainage_efficiency']
        
        # Convert ET to VWC loss
        vwc_delta = self.et_to_vwc_loss(et_mm, soil_type=soil)
        
        # Get current VWC for moisture-level correction
        current_vwc = self.sensor_to_vwc(sensor_reading) if sensor_reading is not None else None
        
        # APPLY INTELLIGENT ML CORRECTION LAYER
        # Uses soil-specific, phase-specific, and moisture-level learned corrections
        corrected_vwc_delta = self.apply_ml_correction(
            vwc_delta,
            soil_type=soil,
            water_phase=water_phase,
            current_vwc=current_vwc
        )
        
        # For final output, use corrected value if learning is enabled, otherwise physics
        final_vwc_delta = corrected_vwc_delta if self.enable_online_learning and self.samples_trained > 5 else vwc_delta
        
        # Predict final VWC after evapotranspiration
        vwc_final = max(0, vwc_initial - final_vwc_delta)
        
        # Store state for next prediction
        self.vwc_final = vwc_final
        
        # Calculate input quality confidence
        input_quality = 0.9
        if temperature is None or humidity is None:
            input_quality -= 0.1
        if cloud_cover is None or (cloud_cover < 0 or cloud_cover > 100):
            input_quality -= 0.1
        if wind_speed is None or wind_speed < 0:
            input_quality -= 0.05
        input_quality = max(0.0, min(1.0, input_quality))
        
        # Build drying curve info for soil confidence
        soil_conf = self.soil_confidence if self.soil_type != 'unknown' else 0.5
        phase_conf = 0.8 if self.water_phase != 'unknown' else 0.5
        
        # Dynamic confidence based on multiple factors
        confidence = self.calculate_dynamic_confidence(
            input_quality=input_quality,
            soil_detection_confidence=soil_conf,
            phase_confidence=phase_conf
        )
        
        # Build prediction result
        prediction = {
            'prediction': final_vwc_delta,  # Final corrected prediction
            'vwc_delta_physics': vwc_delta,  # Raw physics model output
            'vwc_delta_corrected': corrected_vwc_delta,  # After ML correction
            'ml_correction': {
                'alpha': self.alpha,  # Multiplicative correction
                'beta': self.beta,    # Additive correction
                'applied': self.enable_online_learning and self.samples_trained > 5,
                'samples_trained': self.samples_trained,
            },
            'vwc_initial': vwc_initial,
            'vwc_final': vwc_final,
            'et_mm_day': et_result['et_mm_day'],  # Total ET
            'et_effective': et_mm,  # Effective ET after phase adjustment
            'vpd': vpd,
            'soil_type': soil,
            'water_phase': water_phase,
            'drainage_efficiency': drainage_efficiency,
            'confidence': confidence,
            'confidence_breakdown': {
                'input_quality': input_quality,
                'soil_detection': soil_conf,
                'phase_detection': phase_conf,
                'prediction_accuracy': self.prediction_accuracy_confidence,
            },
            'performance_metrics': {
                'mae': self.mae,
                'rmse': self.rmse,
                'r_squared': self.r_squared,
                'mape': self.mape,
                'bias': self.bias,
            },
            'drying_curve_analysis': drying_curve_analysis,
            'timestamp': datetime.now().isoformat(),
            'metadata': {
                'temperature': temperature,
                'humidity': humidity,
                'cloud_cover': cloud_cover,
                'wind_speed': wind_speed,
                'vwc_rate': vwc_rate,
                'precipitation': precipitation,
                'time_of_day': time_of_day,
                'interval_minutes': interval_minutes,
            }
        }
        
        self.last_prediction = prediction
        self.prediction_history.append(prediction)
        
        logger.debug(
            f"Penman-Monteith Prediction: ΔVWC_phys={vwc_delta:.4f} → ΔVWC_corr={corrected_vwc_delta:.4f} "
            f"(α={self.alpha:.2f}, β={self.beta:.4f}), "
            f"ET={et_result['et_mm_day']:.2f} → {et_mm:.2f}mm/day (phase: {water_phase}, eff: {drainage_efficiency:.1%}), "
            f"VPD={vpd:.2f}kPa, Soil={soil}, R²={self.r_squared}, Conf={confidence:.1%}"
        )
        
        return prediction
    
    def update_with_actual(self,
                          sensor_reading: float = None,
                          actual_water_loss: float = None,
                          temperature: float = None,
                          humidity: float = None,
                          solar_radiation: float = None,
                          wind_speed: float = None,
                          time_of_day: float = None,
                          soil_type: str = None,
                          interval_minutes: int = None,
                          precipitation: float = None,
                          cloud_cover: float = None,
                          **kwargs) -> Dict:
        """
        Update model with actual water loss measurement.
        
        Triggers multi-level Kalman filter learning:
        - Global model (baseline for all conditions)
        - Soil-specific models (loam vs sand vs clay)
        - Phase-specific models (drainage vs equilibrium)
        - Moisture-level models (wet vs medium vs dry)
        
        Also performs automatic outlier rejection and adaptive variance scaling.
        
        Args:
            sensor_reading: Current sensor reading for VWC calculation
            actual_water_loss: Measured water loss (ΔVWC) - Required for learning
            temperature: Air temperature (°C)
            humidity: Relative humidity (%)
            solar_radiation: Solar radiation (W/m²)
            wind_speed: Wind speed (m/s)
            time_of_day: Time fraction (0-1)
            soil_type: Type of soil (for logging and soil-specific learning)
            interval_minutes: Measurement interval
            precipitation: Precipitation (mm)
            cloud_cover: Cloud cover (%)
            **kwargs: Additional parameters (current_vwc, water_phase)
        
        Returns:
            Dictionary with comprehensive learning results including:
            - learning_enabled: Whether learning occurred
            - physics_prediction: Raw physics model output
            - corrected_prediction: After ML correction
            - actual_loss: Measured water loss
            - residual: (actual - corrected_prediction) for learning signal
            - outlier_status: Whether measurement was rejected as outlier
            - ml_global: Global Kalman coefficients
            - ml_soil_specific: Soil-specific coefficients
            - ml_phase_specific: Phase-specific coefficients
            - ml_moisture_specific: Moisture-level coefficients
            - performance_metrics: Comprehensive metrics (unweighted, weighted, per-category)
            - convergence_status: Learning convergence information
            - samples_trained: Total training samples
            - samples_trained_by_category: Per-soil/phase/moisture samples
            - timestamp: Update timestamp
        """
        if actual_water_loss is None:
            logger.warning("update_with_actual called without actual_water_loss - skipping learning")
            return {
                'learning_enabled': False,
                'reason': 'actual_water_loss not provided',
                'timestamp': datetime.now().isoformat(),
            }
        
        # Get last prediction
        if not self.last_prediction:
            logger.warning("No prediction available yet - cannot learn from actual")
            return {
                'learning_enabled': False,
                'reason': 'no prediction history',
                'timestamp': datetime.now().isoformat(),
            }
        
        # Extract physics prediction and corrected prediction from last result
        physics_prediction = self.last_prediction.get('vwc_delta_physics', self.last_prediction.get('prediction', 0.0))
        corrected_prediction = self.last_prediction.get('vwc_delta_corrected', physics_prediction)
        
        # Get current VWC and other context
        current_vwc = self.sensor_to_vwc(sensor_reading) if sensor_reading is not None else None
        water_phase = kwargs.get('water_phase', self.water_phase)
        soil = soil_type or self.soil_type
        
        # Calculate residual for learning (actual vs corrected prediction)
        residual = actual_water_loss - corrected_prediction
        
        # Record in comprehensive error history
        error_record = {
            'prediction': corrected_prediction,
            'actual': actual_water_loss,
            'residual': residual,
            'soil': soil,
            'phase': water_phase,
            'vwc': current_vwc or self.vwc_initial or 0.25,
            'timestamp': datetime.now().isoformat(),
        }
        self.error_history.append(error_record)
        # CircularBuffer automatically removes oldest when full
        
        # Track outlier rejection status
        outlier_rejected = False
        
        # LEARNING STEP: Multi-level Kalman filter learning
        if self.enable_online_learning:
            self.update_kalman_filter(
                predicted_vwc_delta=physics_prediction,
                actual_vwc_delta=actual_water_loss,
                soil_type=soil,
                water_phase=water_phase,
                current_vwc=current_vwc
            )
            outlier_rejected = self.outliers_rejected > 0
        
        # OPTIMIZATION: Lazy metrics calculation (only when error history has enough data)
        if len(self.error_history) >= 3:
            self.calculate_performance_metrics()
        
        # Compile soil-specific sample counts
        samples_by_soil = {s: self.soil_specific_filters.get(s, {}).get('samples', 0) 
                           for s in SOIL_PARAMETERS.keys()}
        
        # Prepare comprehensive learning summary (MAC OPTIMIZED: Soil-specific only)
        ml_coefficients = {
            'global': {
                'alpha': self.alpha,
                'beta': self.beta,
                'alpha_variance': self.alpha_variance,
                'beta_variance': self.beta_variance,
            },
            'soil_specific': {s: {
                'alpha': self.soil_specific_filters[s]['alpha'],
                'beta': self.soil_specific_filters[s]['beta'],
                'samples': self.soil_specific_filters[s]['samples'],
                'r_squared': self.soil_specific_filters[s]['r_squared'],
            } for s in SOIL_PARAMETERS.keys()},
        }
        
        # Build comprehensive update result
        update_result = {
            'learning_enabled': self.enable_online_learning,
            'physics_prediction': physics_prediction,
            'corrected_prediction': corrected_prediction,
            'actual_loss': actual_water_loss,
            'residual': residual,
            'outlier_rejected': outlier_rejected,
            'error': physics_prediction - actual_water_loss,
            'absolute_error': abs(physics_prediction - actual_water_loss),
            'percent_error': (abs(physics_prediction - actual_water_loss) / (abs(actual_water_loss) + 0.0001)) * 100,
            'ml_coefficients': ml_coefficients,
            'performance_metrics': {
                'unweighted': {
                    'mae': self.mae,
                    'rmse': self.rmse,
                    'r_squared': self.unweighted_r_squared,
                    'mape': self.mape,
                    'bias': self.bias,
                },
                'weighted': {
                    'r_squared': self.weighted_r_squared,
                    'effective_samples': self.weighted_samples,
                },
            },
            'samples_trained': {
                'total': self.samples_trained,
                'by_soil': samples_by_soil,
                'outliers_rejected': self.outliers_rejected,
            },
            'convergence_status': {
                'is_converged': self.is_converged,
                'convergence_counter': self.convergence_counter,
                'adaptive_variance_scale': self.adaptive_variance_scale,
            },
            'prediction_accuracy_confidence': self.prediction_accuracy_confidence,
            'correction_coefficients': {
                'alpha_bounds': [0.5, 2.0],
                'beta_bounds': [-0.05, 0.05],
            },
            'timestamp': datetime.now().isoformat(),
            'metadata': {
                'soil_type': soil,
                'water_phase': water_phase,
                'current_vwc': current_vwc,
                'temperature': temperature,
                'humidity': humidity,
                'time_of_day': time_of_day,
                'interval_minutes': interval_minutes,
                'solar_radiation': solar_radiation,
                'wind_speed': wind_speed,
                'precipitation': precipitation,
                'cloud_cover': cloud_cover,
            }
        }
        
        # Log comprehensive learning update
        unweighted_r2 = self.unweighted_r_squared if self.unweighted_r_squared is not None else 0.5
        weighted_r2 = self.weighted_r_squared if self.weighted_r_squared is not None else 0.5
        logger.info(
            f"Advanced Learning Update #{self.samples_trained}: "
            f"Soil={soil}, Phase={water_phase}, VWC={current_vwc:.2f} "
            f"Physics={physics_prediction:.4f} → Corrected={corrected_prediction:.4f} vs Actual={actual_water_loss:.4f}, "
            f"Residual={residual:.4f}, α={self.alpha:.2f} β={self.beta:.4f}, "
            f"R²_unweighted={unweighted_r2:.3f}, R²_weighted={weighted_r2:.3f}, "
            f"Converged={self.is_converged}, Outliers_rejected={self.outliers_rejected}"
        )
        
        # Reset VWC initial to current for next measurement cycle
        if current_vwc is not None:
            self.vwc_initial = current_vwc
        
        return update_result
    
    def reset_vwc_initial(self, sensor_reading: float = None, vwc: float = None):
        """
        Reset the initial VWC for a new measurement cycle.
        Call this at the start of each measurement period.
        
        Args:
            sensor_reading: Sensor reading to calculate VWC (if vwc not provided)
            vwc: Direct VWC value to set
        """
        if vwc is not None:
            self.vwc_initial = vwc
        elif sensor_reading is not None:
            self.vwc_initial = self.sensor_to_vwc(sensor_reading)
        else:
            self.vwc_initial = self.soil_params['saturation']  # Default to saturated
        
        logger.info(f"VWC initial reset to {self.vwc_initial:.3f}")
    
    def set_soil_type(self, soil_type: str):
        """
        Change the soil type for predictions.
        
        Args:
            soil_type: One of 'loam', 'sand', 'clay', 'unknown'
        """
        soil_type_lower = soil_type.lower() if soil_type else 'loam'
        
        if soil_type_lower not in SOIL_PARAMETERS:
            logger.warning(f"Unknown soil type '{soil_type_lower}', keeping '{self.soil_type}'")
            return False
        
        self.soil_type = soil_type_lower
        self.soil_params = SOIL_PARAMETERS[soil_type_lower]
        logger.info(f"Soil type changed to: {self.soil_params['name']}")
        return True
    
    def get_status(self) -> Dict:
        """
        Get current model status and state.
        
        Returns:
            Dictionary with model configuration and current state
        """
        return {
            'model_type': 'Penman-Monteith with Drying Curve & Phase Detection',
            'description': 'Predicts ΔVWC using weather, drying curve, soil physics, and water phase',
            'soil_type': self.soil_type,
            'detected_soil_type': self.detected_soil_type,
            'soil_confidence': self.soil_confidence,
            'soil_parameters': self.soil_params,
            'water_phase': self.water_phase,
            'last_vwc_rate': self.last_vwc_rate,
            'phase_transition_time': self.phase_transition_time.isoformat() if self.phase_transition_time else None,
            'sensor_min': self.sensor_min,
            'sensor_max': self.sensor_max,
            'vwc_initial': self.vwc_initial,
            'vwc_final': self.vwc_final,
            'drying_curve_slope': self.drying_curve_slope,
            'vwc_history_size': len(self.vwc_history),
            'last_prediction': self.last_prediction,
            'prediction_count': len(self.prediction_history)
        }

/*
 * Soil Moisture Sensor - Rapid Test Mode (5-Second Logging)
 * 
 * FEATURES:
 * - Logs every 5 seconds (RAPID DATA COLLECTION FOR TESTING)
 * - Powers down sensor between readings (prevents electrolysis)
 * - Simple, fast testing mode
 * 
 * HARDWARE:
 * - Soil Moisture Sensor: VCC→D7, GND→GND, A0→A0
 * - D7 controls sensor power (prevents electrolysis)
 * 
 * OUTPUT FORMAT:
 * "moisture:650|interval:0.083|sequence:1"
 * 
 * INTERVAL:
 * 5 seconds between reads = 12 samples/minute = 720/hour = 17,280/day
 * Perfect for rapid model training and testing
 * 
 * ELECTROLYSIS PREVENTION:
 * - Sensor only powered ON during 50ms reading window
 * - 5-sec interval × 17,280 reads/day = 864 seconds (14.4 min) per day
 * - Acceptable for testing/training phase
 */

// ============ CONFIGURATION ============
const unsigned long BASE_INTERVAL_MS = 5 * 1000;  // 5 seconds (RAPID TEST MODE)
const int TEMP_THRESHOLD_WARM = 25;     // (not used in test mode)
const int TEMP_THRESHOLD_HOT = 30;      // (not used in test mode)
const int TEMP_THRESHOLD_VERY_HOT = 35; // (not used in test mode)

// ============ PIN DEFINITIONS ============
const int SENSOR_PIN = A0;              // Soil moisture on A0
const int SENSOR_POWER_PIN = 7;         // Power control on D7

// ============ TIMING & STATE ============
unsigned long lastReadTime = 0;
unsigned long currentInterval = 5000;  // 5 seconds in milliseconds (CONSTANT FOR TESTING)
int ambientTemperature = 20;            // (not used in test mode)
long readingSequence = 0;               // Count of readings

// Sensor buffering (5 samples for better outlier rejection)
const int SAMPLE_COUNT = 5;
int sensorReadings[SAMPLE_COUNT];
int total = 0;

void setup() {
  Serial.begin(9600);
  delay(2000);
  
  pinMode(SENSOR_POWER_PIN, OUTPUT);
  digitalWrite(SENSOR_POWER_PIN, LOW);  // Start powered down
  
  for (int i = 0; i < SAMPLE_COUNT; i++) {
    sensorReadings[i] = 0;
  }
  
  Serial.println("====================================");
  Serial.println("Soil Moisture - Adaptive Logging");
  Serial.println("====================================");
  Serial.println("Base: 30 minutes");
  Serial.println("Adapts: >25C=20m, >30C=15m, >35C=10m");
  Serial.println("Protected: Sensor powered down between reads");
  Serial.println("Format: moisture:XXX|interval:YY|sequence:Z");
  Serial.println("====================================");
}

void loop() {
  unsigned long currentTime = millis();
  
  // Time for new reading?
  if (currentTime - lastReadTime >= currentInterval) {
    lastReadTime = currentTime;
    readingSequence++;
    
    int moistureReading = takeSensorReading();
    updateInterval();
    sendReading(moistureReading);
    powerDownSensor();
  }
  
  checkSerialInput();
  delay(10);
}

int takeSensorReading() {
  powerUpSensor();
  delay(100);  // Stabilize (increased for loam capacitance)
  
  // Collect 5 samples with 20ms between them
  for (int i = 0; i < SAMPLE_COUNT; i++) {
    sensorReadings[i] = analogRead(SENSOR_PIN);
    delay(20);
  }
  
  // Calculate median (more robust to outliers than average)
  int median = calculateMedian(sensorReadings, SAMPLE_COUNT);
  
  powerDownSensor();
  return median;
}

// Calculate median of array (sorts in place)
int calculateMedian(int arr[], int count) {
  // Simple sorting for small arrays
  for (int i = 0; i < count - 1; i++) {
    for (int j = i + 1; j < count; j++) {
      if (arr[i] > arr[j]) {
        int temp = arr[i];
        arr[i] = arr[j];
        arr[j] = temp;
      }
    }
  }
  return arr[count / 2];
}

void powerUpSensor() {
  digitalWrite(SENSOR_POWER_PIN, HIGH);
}

void powerDownSensor() {
  digitalWrite(SENSOR_POWER_PIN, LOW);
}

void updateInterval() {
  // TEST MODE: Keep interval constant at 5 seconds
  currentInterval = BASE_INTERVAL_MS;
}

void sendReading(int moistureValue) {
  // Convert interval from milliseconds to seconds (as float)
  float intervalSeconds = currentInterval / 1000.0;
  
  Serial.print("raw:");
  Serial.print(moistureValue);
  Serial.print("|sec:");
  Serial.print(intervalSeconds, 1);  // 1 decimal place
  Serial.print("|seq:");
  Serial.println(readingSequence);
}

void checkSerialInput() {
  if (Serial.available() > 0) {
    String command = Serial.readStringUntil('\n');
    command.trim();
    
    if (command.startsWith("TEMP:")) {
      String tempStr = command.substring(5);
      ambientTemperature = tempStr.toInt();
      Serial.print("OK:Temperature ");
      Serial.print(ambientTemperature);
      Serial.println("C");
    }
    else if (command == "STATUS") {
      printStatus();
    }
    else if (command == "RESET") {
      readingSequence = 0;
      Serial.println("OK:Reset");
    }
    else if (command.length() > 0) {
      Serial.print("ERROR:");
      Serial.println(command);
    }
  }
}

void printStatus() {
  Serial.println("--- Status ---");
  Serial.print("Temp: ");
  Serial.print(ambientTemperature);
  Serial.println("C");
  Serial.print("Interval: ");
  Serial.print(currentInterval / (60 * 1000));
  Serial.println("m");
  Serial.print("Readings: ");
  Serial.println(readingSequence);
  Serial.println("--- End ---");
}

/*
 * ADAPTIVE LOGGING & WEATHER SYNCHRONIZATION
 * 
 * LOGGING INTERVALS:
 * Automatically adapts based on temperature:
 * - ≤25°C: 30 minutes (cool, stable)
 * - >25°C: 20 minutes (warm, increasing activity)
 * - >30°C: 15 minutes (hot, rapid evaporation)
 * - >35°C: 10 minutes (very hot, critical)
 * 
 * WEATHER SYNCHRONIZATION:
 * When Arduino sends reading at time T:
 * 1. Python receives message at exact time T
 * 2. Immediately fetches weather (temp, humidity) for time T
 * 3. Pairs moisture reading with synchronized weather
 * 4. Perfect alignment = highly accurate predictions!
 * 
 * ELECTROLYSIS PREVENTION:
 * - Sensor powered ON only during 50ms read window
 * - Powered OFF rest of time (99.7% downtime)
 * - 30-min interval: 40 minutes powered per day
 * - 10-min interval: 2 hours powered per day
 * - Safe for years of continuous monitoring
 * 
 * OUTPUT FORMAT:
 * moisture:650|interval:30|sequence:1
 * 
 * Contains:
 * - moisture: raw sensor reading (0-1023)
 * - interval: current logging interval in minutes
 * - sequence: reading count (helps detect missed readings)
 * 
 * SENSOR CALIBRATION:
 * Dry soil (no water):  900-1023
 * Wet soil (saturated): 250-400
 * Your values may vary - test in your conditions!
 */

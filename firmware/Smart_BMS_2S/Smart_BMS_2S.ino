#include <Wire.h>
#include <math.h>
#include <Adafruit_ADS1X15.h>
#include <Adafruit_INA219.h>

// ============================================================================
// Smart BMS 2S Firmware (ESP32 + ADS1115 + INA219 + 10k NTC + Relay + Bleed)
// Software validation pass: every sensor is validated individually. A missing chip
// or failed current calibration latches immediately. All other faults (limits, bad
// readings) latch after FAULT_DEBOUNCE_SAMPLES consecutive bad samples
// (3 x 100 ms = about 300 ms). The relay opens only once a fault is latched.
// ============================================================================

// --- Pin Definitions ---
const int RELAY_PIN       = 26; // HIGH = closed, LOW = open (fail-safe default open)
const int RESET_BTN_PIN   = 27; // Active LOW reset button (with internal pullup)
const int BAL_CELL1_PIN   = 32; // Opto-isolated bleed switch for Cell 1
const int BAL_CELL2_PIN   = 33; // Opto-isolated bleed switch for Cell 2
const int NTC1_PIN        = 34; // 10k NTC thermistor 1 (ADC1)
const int NTC2_PIN        = 35; // 10k NTC thermistor 2 (ADC1)

// --- I2C addresses (library defaults; change if you moved the address pins) ---
const uint8_t ADS_ADDR    = 0x48;
const uint8_t INA_ADDR    = 0x40;

// --- Calibration & Pack Constants (PLACEHOLDERS: replace with measured values) ---
const float K1 = 2.0f;          // Tap 1 divider ratio (calibrate with multimeter)
const float K2 = 4.0f;          // Tap 2 divider ratio (calibrate with multimeter)
const float Q_AH = 2.5f;        // Measured pack capacity in Ah (0.2C test)

// --- Protection Thresholds (Typical Li-ion NMC) ---
const float OV_LIMIT      = 4.25f;  // Over-voltage (V)
const float UV_LIMIT      = 3.00f;  // Under-voltage (V)
const float OC_LIMIT      = 2.00f;  // Over-current (A)
const float OT_LIMIT      = 55.0f;  // Over-temperature (degC)
const float UT_LIMIT      = 0.0f;   // Under-temperature (degC)
const float V_HYST        = 0.05f;  // 50 mV hysteresis for fault reset
const int   FAULT_DEBOUNCE_SAMPLES = 3; // consecutive bad samples before latching (3 x 100 ms)

// --- Sensor plausibility windows (outside these = sensor fault, not a limit fault) ---
const float V_SENSE_MIN   = 0.5f;
const float V_SENSE_MAX   = 5.5f;
const float T_SENSE_MIN   = -40.0f;
const float T_SENSE_MAX   = 125.0f;
const float I_SENSE_MAX   = 10.0f;
const int16_t ADS_SAT_RAW = 32767;  // ADS1115 full-scale = input saturated

// --- Current offset calibration limits ---
const int   CAL_SAMPLES       = 20;
const float CAL_MAX_SPREAD_A  = 0.02f; // max - min across samples
const float CAL_MAX_OFFSET_A  = 0.05f; // |mean| above this is not a believable zero offset

// --- Passive Balancing Thresholds ---
const float BAL_DIFF_V    = 0.030f; // 30 mV spread threshold
const float BAL_MIN_V     = 3.90f;  // Only balance above 3.90 V while charging

// --- NTC Thermistor Constants ---
const float NTC_R_FIXED   = 10000.0f;
const float NTC_R0        = 10000.0f;
const float NTC_T0_K      = 298.15f; // 25 degC in Kelvin
const float NTC_BETA      = 3950.0f;

// --- Placeholder OCV-SoC Table (NMC) ---
const int OCV_LEN = 11;
const float SOC_PTS[OCV_LEN] = {0.00f, 0.10f, 0.20f, 0.30f, 0.40f, 0.50f, 0.60f, 0.70f, 0.80f, 0.90f, 1.00f};
const float OCV_PTS[OCV_LEN] = {3.00f, 3.45f, 3.55f, 3.63f, 3.70f, 3.76f, 3.82f, 3.90f, 3.98f, 4.06f, 4.18f};

// --- Fault Flag Bits (sent in CSV column 6) ---
// 0: OV, 1: UV, 2: OC, 3: OT, 4: UT, 5: Balancing active, 6: Sensor fault
const uint8_t FLAG_OV     = (1 << 0);
const uint8_t FLAG_UV     = (1 << 1);
const uint8_t FLAG_OC     = (1 << 2);
const uint8_t FLAG_OT     = (1 << 3);
const uint8_t FLAG_UT     = (1 << 4);
const uint8_t FLAG_BAL    = (1 << 5);
const uint8_t FLAG_SENSOR = (1 << 6);

// --- Detailed sensor fault mask (serial diagnostics only, not in the CSV) ---
const uint8_t SF_ADS = (1 << 0);
const uint8_t SF_INA = (1 << 1);
const uint8_t SF_V1  = (1 << 2);
const uint8_t SF_V2  = (1 << 3);
const uint8_t SF_T1  = (1 << 4);
const uint8_t SF_T2  = (1 << 5);
const uint8_t SF_CUR = (1 << 6);
const uint8_t SF_CAL = (1 << 7);
const char* const SF_NAMES[8] = {"ADS1115", "INA219", "CELL1_V", "CELL2_V",
                                 "NTC1", "NTC2", "CURRENT", "CURRENT_CAL"};

// Finite stand-in printed for an invalid reading so every CSV row stays 7 numeric
// fields (the PC logger drops rows containing nan). Flag bit 6 marks the row as bad.
const float INVALID_VALUE = -99.0f;

Adafruit_ADS1115 ads;
Adafruit_INA219 ina219;

bool adsOk = false;           // initialised AND still answering on I2C
bool inaOk = false;           // initialised AND still answering on I2C
bool currentCalValid = false; // zero-current offset calibration accepted
bool armed = false;           // relay may close only after one fully valid sample
bool faultLatched = false;
uint8_t faultFlags = 0;
int badSampleCount = 0;
uint8_t pendingFaultFlags = 0;
uint8_t sampleFlags = 0;      // faults seen in THIS sample (not latched)

float currentOffsetA = 0.0f;
float socCC = 0.5f;
unsigned long lastSampleMs = 0;
const unsigned long SAMPLE_INTERVAL_MS = 100; // 10 Hz

// ---------------------------------------------------------------- validation
bool validVoltage(float v) { return isfinite(v) && v >= V_SENSE_MIN && v <= V_SENSE_MAX; }
bool validTemp(float t)    { return isfinite(t) && t > T_SENSE_MIN && t < T_SENSE_MAX; }
bool validCurrent(float i) { return isfinite(i) && fabsf(i) <= I_SENSE_MAX; }

bool i2cPresent(uint8_t addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

uint8_t sensorFaultMask(float v1, float v2, float iA, float t1, float t2) {
  uint8_t m = 0;
  if (!adsOk)           m |= SF_ADS;
  if (!inaOk)           m |= SF_INA;
  if (!currentCalValid) m |= SF_CAL;
  if (!validVoltage(v1)) m |= SF_V1;
  if (!validVoltage(v2)) m |= SF_V2;
  if (!validTemp(t1))    m |= SF_T1;
  if (!validTemp(t2))    m |= SF_T2;
  if (!validCurrent(iA)) m |= SF_CUR;
  return m;
}

// Prints only when the set of failed sensors changes. Lines start with '#', so the
// CSV logger counts them as non-data lines and skips them.
void reportSensorFaults(uint8_t m) {
  static uint8_t last = 0;
  if (m == last) return;
  last = m;
  if (m == 0) {
    Serial.println("# SENSORS OK");
    return;
  }
  Serial.print("# SENSOR FAULT:");
  for (int i = 0; i < 8; i++) {
    if (m & (1 << i)) {
      Serial.print(' ');
      Serial.print(SF_NAMES[i]);
    }
  }
  Serial.println();
}

// ---------------------------------------------------------------- sensor reads
float readTap(uint8_t ch, float k) {
  int16_t raw = ads.readADC_SingleEnded(ch);
  if (raw >= ADS_SAT_RAW) return NAN;  // input saturated
  return ads.computeVolts(raw) * k;
}

float readNTCTempC(int pin) {
  int raw = analogRead(pin);
  if (raw <= 0 || raw >= 4095) return NAN;  // open or shorted thermistor
  float vRatio = (4095.0f / (float)raw) - 1.0f;
  float rNTC = NTC_R_FIXED / vRatio;
  float invT = (1.0f / NTC_T0_K) + (1.0f / NTC_BETA) * log(rNTC / NTC_R0);
  return (1.0f / invT) - 273.15f;
}

float lookupSoCFromOCV(float v) {
  if (v <= OCV_PTS[0]) return SOC_PTS[0];
  if (v >= OCV_PTS[OCV_LEN - 1]) return SOC_PTS[OCV_LEN - 1];
  for (int i = 0; i < OCV_LEN - 1; i++) {
    if (v >= OCV_PTS[i] && v <= OCV_PTS[i + 1]) {
      float t = (v - OCV_PTS[i]) / (OCV_PTS[i + 1] - OCV_PTS[i]);
      return SOC_PTS[i] + t * (SOC_PTS[i + 1] - SOC_PTS[i]);
    }
  }
  return 0.5f;
}

// Zero-current offset. Rejects the result if the samples are noisy or the mean is
// implausibly large (current flowing during startup), instead of trusting it.
void calibrateCurrentOffset() {
  float sum = 0.0f, lo = 1e9f, hi = -1e9f;
  for (int i = 0; i < CAL_SAMPLES; i++) {
    float a = ina219.getCurrent_mA() / 1000.0f;
    sum += a;
    lo = fminf(lo, a);
    hi = fmaxf(hi, a);
    delay(10);
  }
  float mean = sum / (float)CAL_SAMPLES;
  if (!isfinite(mean) || (hi - lo) > CAL_MAX_SPREAD_A || fabsf(mean) > CAL_MAX_OFFSET_A) {
    currentCalValid = false;
    currentOffsetA = 0.0f;
    Serial.print("# CURRENT CAL FAILED: mean=");
    Serial.print(mean, 4);
    Serial.print(" A, spread=");
    Serial.print(hi - lo, 4);
    Serial.println(" A (load connected or sensor noisy; reboot with no load)");
  } else {
    currentOffsetA = mean;
    currentCalValid = true;
  }
}

// ---------------------------------------------------------------- protection
void checkProtection(float v1, float v2, float iA, float t1, float t2) {
  uint8_t sm = sensorFaultMask(v1, v2, iA, t1, t2);
  reportSensorFaults(sm);

  uint8_t f = 0;
  if (sm) f |= FLAG_SENSOR;

  // Limits are checked on every valid reading individually, so one failed sensor
  // never hides a real over/under condition on the others.
  if (validVoltage(v1)) {
    if (v1 > OV_LIMIT) f |= FLAG_OV;
    if (v1 < UV_LIMIT) f |= FLAG_UV;
  }
  if (validVoltage(v2)) {
    if (v2 > OV_LIMIT) f |= FLAG_OV;
    if (v2 < UV_LIMIT) f |= FLAG_UV;
  }
  if (validCurrent(iA) && fabsf(iA) > OC_LIMIT) f |= FLAG_OC;
  if (validTemp(t1)) {
    if (t1 > OT_LIMIT) f |= FLAG_OT;
    if (t1 < UT_LIMIT) f |= FLAG_UT;
  }
  if (validTemp(t2)) {
    if (t2 > OT_LIMIT) f |= FLAG_OT;
    if (t2 < UT_LIMIT) f |= FLAG_UT;
  }

  sampleFlags = f;
  if (!armed && f == 0) armed = true;

  // Structural sensor faults (chip gone, calibration invalid) latch immediately.
  // Everything else needs FAULT_DEBOUNCE_SAMPLES consecutive bad samples.
  const uint8_t SF_STRUCTURAL = SF_ADS | SF_INA | SF_CAL;
  if (f != 0) {
    badSampleCount++;
    pendingFaultFlags |= f;
  } else {
    badSampleCount = 0;
    pendingFaultFlags = 0;
  }

  if ((sm & SF_STRUCTURAL) ||
      badSampleCount >= FAULT_DEBOUNCE_SAMPLES) {
    faultLatched = true;
    faultFlags |= pendingFaultFlags;
  }
  // Reset button (active LOW). Requires every sensor healthy AND all readings
  // back inside the hysteresis margins.
  if (faultLatched && armed && digitalRead(RESET_BTN_PIN) == LOW) {
    bool safeToReset = (sm == 0) &&
                       (v1 <= (OV_LIMIT - V_HYST)) && (v2 <= (OV_LIMIT - V_HYST)) &&
                       (v1 >= (UV_LIMIT + V_HYST)) && (v2 >= (UV_LIMIT + V_HYST)) &&
                       (fabsf(iA) <= (OC_LIMIT * 0.9f)) &&
                       (t1 <= (OT_LIMIT - 2.0f)) && (t2 <= (OT_LIMIT - 2.0f)) &&
                       (t1 >= (UT_LIMIT + 2.0f)) && (t2 >= (UT_LIMIT + 2.0f));
    if (safeToReset) {
      faultLatched = false;
      pendingFaultFlags = 0;
      faultFlags = 0;
      badSampleCount = 0;
    }
  }

  // Relay closes only when armed (one fully valid sample seen) and no latched fault.
  digitalWrite(RELAY_PIN, (faultLatched || !armed) ? LOW : HIGH);
}

void updateBalancing(float v1, float v2, float iA) {
  bool bal1 = false;
  bool bal2 = false;
  bool dataOk = validVoltage(v1) && validVoltage(v2) && validCurrent(iA);

  // Balance only with valid data, during charging (iA < -0.05 A), above BAL_MIN_V, no fault
  if (!faultLatched && dataOk && iA < -0.05f) {
    float vmin = fminf(v1, v2);
    if ((v1 - vmin) > BAL_DIFF_V && v1 > BAL_MIN_V) bal1 = true;
    if ((v2 - vmin) > BAL_DIFF_V && v2 > BAL_MIN_V) bal2 = true;
  }

  digitalWrite(BAL_CELL1_PIN, bal1 ? HIGH : LOW);
  digitalWrite(BAL_CELL2_PIN, bal2 ? HIGH : LOW);

  if (bal1 || bal2) faultFlags |= FLAG_BAL;
  else faultFlags &= ~FLAG_BAL;
}

void printField(float x, int digits) {
  Serial.print(isfinite(x) ? x : INVALID_VALUE, digits);
}

// ---------------------------------------------------------------- setup / loop
void setup() {
  Serial.begin(115200);
  Wire.begin();

  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, LOW); // Fail-safe: open until first valid check

  pinMode(RESET_BTN_PIN, INPUT_PULLUP);
  pinMode(BAL_CELL1_PIN, OUTPUT);
  pinMode(BAL_CELL2_PIN, OUTPUT);
  digitalWrite(BAL_CELL1_PIN, LOW);
  digitalWrite(BAL_CELL2_PIN, LOW);

  adsOk = ads.begin();
  if (adsOk) ads.setGain(GAIN_ONE);

  inaOk = ina219.begin();
  // The relay is still open here, so the current should be ~0 unless something
  // bypasses it; calibrateCurrentOffset() rejects the result if it is not.
  if (inaOk) calibrateCurrentOffset();

  if (!adsOk || !inaOk || !currentCalValid) {
    faultLatched = true;
    faultFlags |= FLAG_SENSOR;
  }

  // Initialise SoC from OCV of the lowest cell, only if both readings are valid
  if (adsOk) {
    float v1 = readTap(0, K1);
    float v2 = readTap(1, K2) - v1;
    if (validVoltage(v1) && validVoltage(v2)) socCC = lookupSoCFromOCV(fminf(v1, v2));
  }

  lastSampleMs = millis();
}

void loop() {
  unsigned long now = millis();
  if (now - lastSampleMs < SAMPLE_INTERVAL_MS) return;

  float dt = (now - lastSampleMs) / 1000.0f;
  lastSampleMs = now;

  // Sticky: once a chip stops answering it stays failed until reboot, because a
  // power-cycled chip loses its gain/calibration settings and would read wrong.
  if (adsOk && !i2cPresent(ADS_ADDR)) adsOk = false;
  if (inaOk && !i2cPresent(INA_ADDR)) inaOk = false;

  float v1 = NAN, v2 = NAN, iA = NAN;
  if (adsOk) {
    v1 = readTap(0, K1);
    v2 = readTap(1, K2) - v1;
  }
  // Sign convention: discharge positive, charge negative
  if (inaOk) iA = (ina219.getCurrent_mA() / 1000.0f) - currentOffsetA;

  float t1 = readNTCTempC(NTC1_PIN);
  float t2 = readNTCTempC(NTC2_PIN);

  checkProtection(v1, v2, iA, t1, t2);
  updateBalancing(v1, v2, iA);

  if (!faultLatched && validCurrent(iA)) {
    socCC = socCC - (iA * dt) / (3600.0f * Q_AH);
    if (socCC < 0.0f) socCC = 0.0f;
    if (socCC > 1.0f) socCC = 1.0f;
  }

  // Temperature column: hottest VALID sensor (bit 6 in flags says if either failed)
  float tOut = NAN;
  if (validTemp(t1) && validTemp(t2)) tOut = fmaxf(t1, t2);
  else if (validTemp(t1))             tOut = t1;
  else if (validTemp(t2))             tOut = t2;

  // 10 Hz CSV: ms,v1,v2,current,temp,flags,soc_cc
  Serial.print(now);
  Serial.print(',');
  printField(validVoltage(v1) ? v1 : NAN, 3);
  Serial.print(',');
  printField(validVoltage(v2) ? v2 : NAN, 3);
  Serial.print(',');
  printField(validCurrent(iA) ? iA : NAN, 3);
  Serial.print(',');
  printField(tOut, 2);
  Serial.print(',');
  Serial.print(faultFlags | (sampleFlags & FLAG_SENSOR));  // bit 6 set on the first bad row
  Serial.print(',');
  Serial.println(socCC * 100.0f, 2);
}
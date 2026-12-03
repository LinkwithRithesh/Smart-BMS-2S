# Smart BMS 2S — Software Architecture

## 1. Overview

The **Smart Battery Management System (Smart BMS)** is designed for a 2-series-cell (2S) lithium-ion battery pack. It combines **ESP32-based embedded firmware** with **Python-based software** for battery monitoring, fault simulation, State of Charge (SoC) estimation, State of Health (SoH) analysis, and data visualization.

The architecture is divided into two main layers:
- **Embedded Firmware:** Runs on the ESP32 for real-time sensing, protection, and telemetry.
- **PC Software & Analytics:** Runs in Python for logging, simulation, state estimation, and visualization.

---

## 2. System Architecture

```text
             BATTERY MONITORING
                     |
          +----------+----------+
          |                     |
      Cell Voltage          Temperature
      Measurement           Measurement
          |                     |
       ADS1115              NTC Sensors
          |                     |
          +----------+----------+
                     |
                   ESP32
                     |
          +----------+----------+
          |                     |
     Current Sensor       Protection Logic
       INA219              Fault Detection
          |                Relay Control
          |                Balancing Control
          |                     |
          +----------+----------+
                     |
                USB Serial (115200 baud)
                     |
                CSV Logger
                     |
          +----------+----------+
          |                     |
      SoC Estimation        Dashboard
       (EKF & CC)         Visualization
          |
       SoH / RUL
       Analysis
          |
       Results &
   Performance Evaluation
```

> [!NOTE]
> This is a conceptual software architecture, not a verified physical wiring diagram.

---

## 3. Embedded Firmware

- **Platform:** ESP32
- **Development Environment:** Arduino IDE

### Responsibilities
- Read individual cell voltages via ADS1115.
- Measure pack current via INA219.
- Monitor cell temperatures via NTC thermistors.
- Detect abnormal operating conditions and manage fault flags/protection states.
- Control relay and cell-balancing outputs.
- Transmit telemetry over USB serial.

### Sensors & Interfaces

| Component | Purpose |
| :--- | :--- |
| **ESP32** | Main controller |
| **ADS1115** | Cell voltage measurement interface |
| **INA219** | Current measurement |
| **NTC sensors** | Temperature measurement |
| **Relay control** | Protection output |
| **Balancing controls** | Cell balancing output |

### Fault Detection

The firmware monitors for:
- Overvoltage & Undervoltage
- Overcurrent
- Overtemperature & Undertemperature
- Balancing status
- Sensor faults

Fault flags are transmitted as part of the serial telemetry.

---

## 4. Communication and Data Logging

The ESP32 transmits telemetry over **USB Serial at 115200 baud**. The Python logger receives and stores this data in CSV format using the following fields:

| Field | Description |
| :--- | :--- |
| `ms` | Timestamp in milliseconds |
| `v1` | Cell 1 voltage |
| `v2` | Cell 2 voltage |
| `current` | Measured current |
| `temp` | Temperature |
| `flags` | Fault status bitmask |
| `soc_cc` | Coulomb-counting SoC |

---

## 5. State of Charge (SoC) Estimation

Two SoC estimation approaches are implemented and compared under simulated operating conditions:

- **Coulomb Counting:** Estimates battery SoC by integrating measured current over time.
- **Extended Kalman Filter (EKF):** Estimates SoC using a 1-RC equivalent-circuit model and voltage measurements (`soc/ekf.py`).

---

## 6. State of Health (SoH) and Remaining Useful Life (RUL)

SoH and RUL analysis uses the **NASA Battery Ageing Datasets** (`B0005`, `B0006`, `B0007`, `B0018`), stored locally and excluded from Git.

Implemented baseline machine-learning models include **Linear Regression** and **Multi-Layer Perceptron (MLP)**:
- `soh/soh_baseline.py`
- `soh/soh_rul_pipeline.py`
- `soh/soh_rul_pipeline_baseline.py`

---

## 7. Dashboard and Visualization

The Python dashboard provides graphical monitoring of battery telemetry:
1. Individual cell voltages
2. State of Charge (SoC)
3. Battery current
4. Temperature and fault flags

**Implementation files:** `dashboard/logger.py`, `dashboard/dashboard.py`

---

## 8. Fault Simulation and Testing

The software fault simulator evaluates protection logic against overvoltage, undervoltage, overcurrent, overtemperature, undertemperature, sensor faults, and balancing conditions.

The combined test runner executes fault simulator tests, battery simulation, and relay-trip verification:

```powershell
python run_all_tests.py
```

---

## 9. Software Dependencies

Install the required Python packages:

```powershell
pip install -r requirements.txt
```

---

## 10. Current Validation Status

| Feature | Validation Status |
| :--- | :--- |
| **ESP32 firmware** | Compilation verified |
| **Fault simulator** | 27/27 software tests passed |
| **Battery simulation** | Successful |
| **Relay simulation** | Post-trip checks passed |
| **EKF & Coulomb Counting** | Simulation evaluated |
| **Dashboard** | Successfully executed |
| **SoH / RUL pipeline** | Offline dataset evaluation completed |
| **Physical hardware** | Not yet validated |

---

## 11. Limitations

- Physical hardware testing has not yet been completed.
- Sensor calibration values require hardware validation.
- Protection thresholds require validation against actual cell specifications.
- Simulation results do not establish real-world battery accuracy.
- SoH and RUL results are based on offline datasets.

---

## 12. Conclusion

The software architecture combines embedded battery monitoring, protection logic, SoC estimation, SoH/RUL analysis, fault simulation, and visualization—providing a foundation for future hardware integration and experimental validation.

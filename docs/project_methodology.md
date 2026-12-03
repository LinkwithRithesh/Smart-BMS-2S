# Smart BMS 2S — Project Methodology

## 1. Project Overview

The **Smart Battery Management System (Smart BMS)** is designed for a two-cell series (2S) lithium-ion battery configuration. It combines embedded firmware, battery-state estimation, fault simulation, data logging, and visualization across two major parts:

1. **ESP32-based embedded firmware**
2. **Python-based simulation and analytics software**

---

## 2. System Development Approach

### Stage 1 — System Architecture
- Define 2S battery monitoring requirements.
- Identify voltage, current, and temperature monitoring functions.
- Define fault conditions and protection-control logic.
- Separate embedded firmware from PC-based analytics.

### Stage 2 — Embedded Firmware
- Develop ESP32 firmware.
- Integrate ADS1115 voltage measurement and INA219 current measurement interfaces.
- Implement NTC temperature measurement calculations.
- Implement fault detection, fault-latching logic, relay control, and cell-balancing signals.
- Define serial telemetry output.

### Stage 3 — Battery Simulation
- Implement a first-order equivalent-circuit battery model.
- Generate simulated voltage, current, and temperature data.
- Model relay behavior during fault conditions and export results to CSV.

### Stage 4 — State of Charge (SoC) Estimation
- Implement **Coulomb Counting** and **Extended Kalman Filter (EKF)**.
- Compare estimated SoC values against simulated reference values.

### Stage 5 — State of Health (SoH) and Remaining Useful Life (RUL)
- Process NASA battery aging datasets and extract capacity information.
- Estimate SoH and develop baseline regression models to evaluate RUL predictions.
- *Note: NASA dataset experiments are offline software experiments, separate from live ESP32 measurements.*

### Stage 6 — Fault Simulation
- Verify software behavior for overvoltage, undervoltage, overcurrent, overtemperature, undertemperature, and relay/reset conditions.
- The automated test suite currently reports **27/27 passing fault tests**.

### Stage 7 — Data Logging and Dashboard
- Receive serial telemetry in Python and store measurements in CSV format.
- Visualize cell voltages, SoC estimates, current, temperature, and fault flags.

---

## 3. Software Tools and Technologies

| Tool / Technology | Purpose |
| :--- | :--- |
| **Arduino IDE** | ESP32 firmware development |
| **C++** | Embedded firmware |
| **Python 3** | Simulation and analytics |
| **NumPy** | Numerical calculations |
| **Pandas** | Data processing |
| **Matplotlib** | Graphs and visualization |
| **OpenCV** | Not used in the current Smart BMS workflow |
| **NASA Battery Dataset** | Offline battery aging experiments |
| **Git & GitHub** | Version control and project hosting |

---

## 4. Testing and Validation

| Test | Result |
| :--- | :--- |
| **ESP32 firmware compilation** | Successful |
| **Fault simulator** | 27/27 tests passed |
| **Battery simulation** | Successful |
| **Relay simulation checks** | Passed |
| **EKF & Coulomb Counting comparison** | Completed |
| **Dashboard visualization** | Completed |
| **SoH & RUL offline experiment** | Completed |

---

## 5. Current Limitations

- No physical battery hardware has been validated.
- Firmware compilation does not prove that the circuit works.
- Sensor calibration has not been verified against physical measurements.
- Protection thresholds are provisional and require engineering validation.
- Simulation results depend on the assumptions of the battery model.
- NASA dataset results do not establish performance on a physical battery pack.

---

## 6. Future Work

1. Complete circuit and interface design review.
2. Review component ratings and protection requirements.
3. Conduct supervised laboratory validation using approved equipment.
4. Calibrate voltage, current, and temperature measurements.
5. Compare physical measurements with simulation outputs.
6. Evaluate protection behavior under controlled test conditions.
7. Improve SoC, SoH, and RUL estimation using validated experimental data.

---

## 7. Conclusion

The project provides an integrated software prototype consisting of ESP32 firmware, battery simulation, fault testing, SoC estimation, offline SoH/RUL analysis, CSV logging, and a dashboard. The next major phase is supervised hardware validation.

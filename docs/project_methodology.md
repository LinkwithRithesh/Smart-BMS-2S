\# Smart BMS 2S — Project Methodology



\## 1. Project Overview



The Smart Battery Management System (Smart BMS) is designed for a two-cell series (2S) battery configuration.



The project combines embedded firmware, battery-state estimation, fault simulation, data logging, and visualization.



The current implementation is divided into two major parts:



1\. ESP32-based embedded firmware.

2\. Python-based simulation and analytics software.



\## 2. System Development Approach



Development follows these stages:



\### Stage 1 — System Architecture



\- Define the 2S battery monitoring requirements.

\- Identify voltage, current, and temperature monitoring functions.

\- Define fault conditions and protection-control logic.

\- Separate embedded firmware from PC-based analytics.



\### Stage 2 — Embedded Firmware



\- Develop ESP32 firmware.

\- Integrate ADS1115 voltage measurement interface.

\- Integrate INA219 current measurement interface.

\- Implement NTC temperature measurement calculations.

\- Implement fault detection and fault-latching logic.

\- Implement relay and cell-balancing control signals.

\- Define serial telemetry output.



\### Stage 3 — Battery Simulation



\- Implement a first-order equivalent-circuit battery model.

\- Generate simulated voltage, current, and temperature data.

\- Model relay behavior during fault conditions.

\- Export simulation results to CSV.



\### Stage 4 — State of Charge Estimation



Two SoC estimation approaches are implemented:



\- Coulomb Counting.

\- Extended Kalman Filter (EKF).



Their estimated SoC values are compared with the simulated reference values.



\### Stage 5 — State of Health and Remaining Useful Life



\- Process NASA battery aging datasets.

\- Extract battery capacity information.

\- Estimate State of Health (SoH).

\- Develop baseline regression models.

\- Evaluate Remaining Useful Life (RUL) predictions.



The NASA dataset experiments are offline software experiments and are separate from live ESP32 measurements.



\### Stage 6 — Fault Simulation



The fault simulator checks software behavior for conditions including:



\- Overvoltage.

\- Undervoltage.

\- Overcurrent.

\- Overtemperature.

\- Undertemperature.

\- Relay and reset conditions.



The automated test suite currently reports 27 successful fault tests.



\### Stage 7 — Data Logging and Dashboard



\- Receive serial telemetry using Python.

\- Store measurements in CSV format.

\- Visualize cell voltages.

\- Display SoC estimates.

\- Plot current and temperature.

\- Display fault information.



\## 3. Software Tools and Technologies



| Tool / Technology | Purpose |

|---|---|

| Arduino IDE | ESP32 firmware development |

| C++ | Embedded firmware |

| Python 3 | Simulation and analytics |

| NumPy | Numerical calculations |

| Pandas | Data processing |

| Matplotlib | Graphs and visualization |

| OpenCV | Not used in the current Smart BMS workflow |

| NASA battery dataset | Offline battery aging experiments |

| Git and GitHub | Version control and project hosting |



\## 4. Testing and Validation



The following software checks have been completed:



| Test | Result |

|---|---|

| ESP32 firmware compilation | Successful |

| Fault simulator | 27/27 tests passed |

| Battery simulation | Successful |

| Relay simulation checks | Passed |

| EKF and Coulomb Counting comparison | Completed |

| Dashboard visualization | Completed |

| SoH and RUL offline experiment | Completed |



\## 5. Current Limitations



\- No physical battery hardware has been validated.

\- Firmware compilation does not prove that the circuit works.

\- Sensor calibration has not been verified against physical measurements.

\- Protection thresholds are provisional and require engineering validation.

\- Simulation results depend on the assumptions of the battery model.

\- NASA dataset results do not establish performance on a physical battery pack.



\## 6. Future Work



1\. Complete circuit and interface design review.

2\. Review component ratings and protection requirements.

3\. Conduct supervised laboratory validation using approved equipment.

4\. Calibrate voltage, current, and temperature measurements.

5\. Compare physical measurements with simulation outputs.

6\. Evaluate protection behavior under controlled test conditions.

7\. Improve SoC, SoH, and RUL estimation using validated experimental data.



\## 7. Conclusion



The project currently provides an integrated software prototype consisting of ESP32 firmware, battery simulation, fault testing, SoC estimation, offline SoH/RUL analysis, CSV logging, and a dashboard.



The next major development phase is supervised hardware validation. The current results should be treated as software and simulation validation, not proof of battery protection performance.


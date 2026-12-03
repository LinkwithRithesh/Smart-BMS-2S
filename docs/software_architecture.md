\# Smart BMS 2S – Software Architecture



\## 1. Overview



The Smart Battery Management System (Smart BMS) is designed for a 2-series-cell lithium-ion battery pack.



The system combines ESP32-based firmware with Python-based software for battery monitoring, fault simulation, State of Charge (SoC) estimation, State of Health (SoH) analysis, and data visualization.



The software architecture is divided into two main parts:



\- Embedded firmware running on the ESP32.

\- Python-based monitoring and battery analytics running on a computer.



\## 2. System Architecture



```text

&#x20;            BATTERY MONITORING

&#x20;                    |

&#x20;         +----------+----------+

&#x20;         |                     |

&#x20;     Cell Voltage          Temperature

&#x20;     Measurement           Measurement

&#x20;         |                     |

&#x20;      ADS1115                NTC Sensors

&#x20;         |                     |

&#x20;         +----------+----------+

&#x20;                    |

&#x20;                 ESP32

&#x20;                    |

&#x20;         +----------+----------+

&#x20;         |                     |

&#x20;    Current Sensor       Protection Logic

&#x20;      INA219              Fault Detection

&#x20;         |                     |

&#x20;         |                Relay Control

&#x20;         |                Balancing Control

&#x20;         |                     |

&#x20;         +----------+----------+

&#x20;                    |

&#x20;               USB Serial

&#x20;                    |

&#x20;               CSV Logger

&#x20;                    |

&#x20;         +----------+----------+

&#x20;         |                     |

&#x20;     SoC Estimation        Dashboard

&#x20;      EKF and CC           Visualization

&#x20;         |

&#x20;      SoH / RUL

&#x20;      Analysis

&#x20;         |

&#x20;      Results and

&#x20;      Performance Evaluation

```



\*This is a conceptual software architecture, not a verified physical wiring diagram.\*



\## 3. Embedded Firmware



\*\*Platform:\*\* ESP32



\*\*Development environment:\*\* Arduino IDE



The firmware is responsible for:



\- Reading individual cell voltages through ADS1115.

\- Measuring current using INA219.

\- Monitoring temperature using NTC sensors.

\- Detecting abnormal operating conditions.

\- Managing fault flags and protection states.

\- Controlling relay and balancing outputs.

\- Transmitting telemetry through USB serial communication.



\### Sensors and interfaces



| Component | Purpose |

|---|---|

| ESP32 | Main controller |

| ADS1115 | Cell voltage measurement interface |

| INA219 | Current measurement |

| NTC sensors | Temperature measurement |

| Relay control | Protection output |

| Balancing controls | Cell balancing output |



\### Fault detection



The firmware includes monitoring for:



\- Overvoltage

\- Undervoltage

\- Overcurrent

\- Overtemperature

\- Undertemperature

\- Balancing status

\- Sensor faults



Fault flags are transmitted as part of the serial telemetry.



\## 4. Communication and Data Logging



The ESP32 transmits telemetry through USB serial communication at 115200 baud.



The Python logger receives and stores the telemetry in CSV format.



The project uses the following CSV fields:



| Field | Description |

|---|---|

| `ms` | Timestamp in milliseconds |

| `v1` | Cell 1 voltage |

| `v2` | Cell 2 voltage |

| `current` | Measured current |

| `temp` | Temperature |

| `flags` | Fault status bitmask |

| `soc\_cc` | Coulomb-counting SoC |



\## 5. State of Charge Estimation



The project implements two SoC estimation approaches.



\### Coulomb Counting



Coulomb Counting estimates battery SoC by integrating the measured current over time.



\### Extended Kalman Filter



The Extended Kalman Filter (EKF) estimates SoC using a battery equivalent-circuit model and voltage measurements.



The project compares EKF and Coulomb Counting performance under simulated operating conditions.



Implementation: `soc/ekf.py`



\## 6. State of Health and Remaining Useful Life



The SoH and RUL analysis uses NASA battery aging datasets.



Datasets used:



\- B0005

\- B0006

\- B0007

\- B0018



The project includes baseline machine-learning models for battery capacity estimation and RUL evaluation.



Implemented approaches include Linear Regression and Multi-Layer Perceptron (MLP).



Implementation files:



\- `soh/soh\_baseline.py`

\- `soh/soh\_rul\_pipeline.py`

\- `soh/soh\_rul\_pipeline\_baseline.py`



The NASA datasets are stored locally and are not included in the Git repository.



\## 7. Dashboard and Visualization



The Python dashboard provides graphical monitoring of battery telemetry.



It visualizes:



1\. Individual cell voltages.

2\. State of Charge.

3\. Battery current.

4\. Temperature and fault flags.



Implementation files:



\- `dashboard/logger.py`

\- `dashboard/dashboard.py`



\## 8. Fault Simulation and Testing



The project includes a software fault simulator to evaluate protection logic.



Simulated conditions include overvoltage, undervoltage, overcurrent, overtemperature, undertemperature, sensor faults, and balancing conditions.



The test runner executes:



\- Fault simulator tests.

\- Battery simulation.

\- Relay trip verification.



Run the combined software tests using:



```powershell

python run\_all\_tests.py

```



\## 9. Software Dependencies



Install the required Python packages using:



```powershell

pip install -r requirements.txt

```



\## 10. Current Validation Status



| Feature | Validation status |

|---|---|

| ESP32 firmware | Compilation verified |

| Fault simulator | 27/27 software tests passed |

| Battery simulation | Successful |

| Relay simulation | Post-trip checks passed |

| EKF and Coulomb Counting | Simulation evaluated |

| Dashboard | Successfully executed |

| SoH/RUL pipeline | Offline dataset evaluation completed |

| Physical hardware | Not yet validated |



\## 11. Limitations



\- Physical hardware testing has not yet been completed.

\- Sensor calibration values require hardware validation.

\- Protection thresholds require validation against the actual battery specifications.

\- Simulation results do not establish real-world battery accuracy.

\- SoH and RUL results are based on offline datasets.



\## 12. Conclusion



The software architecture combines embedded battery monitoring, protection logic, SoC estimation, SoH/RUL analysis, fault simulation, and visualization.



The design provides a foundation for future hardware integration and experimental validation of the Smart BMS 2S prototype.


# Smart BMS Prototype — 2S Li-ion

An ESP32-based 2S Battery Management System prototype with Python-based simulation, monitoring, State of Charge (SoC) estimation, and State of Health (SoH) / Remaining Useful Life (RUL) analysis.

## Project Features

### Firmware
- ESP32-based firmware.
- ADS1115 cell-voltage measurement.
- INA219 current measurement.
- NTC temperature monitoring.
- Overvoltage and undervoltage protection logic.
- Overcurrent and temperature fault detection.
- Fault latching and reset conditions.
- Cell-balancing control logic.
- Serial telemetry output at 10 Hz.

### Software
- 1-RC Equivalent Circuit Model (ECM).
- Extended Kalman Filter (EKF) for SoC estimation.
- Coulomb-counting comparison.
- Python fault simulator.
- Relay-disconnection simulation.
- CSV logger and Matplotlib dashboard.
- Linear Regression baseline for SoH/RUL analysis.

### Dataset
NASA battery ageing datasets used:
- B0005
- B0006
- B0007
- B0018

NASA dataset files are not included in this repository. Obtain them separately and place them inside `data/nasa/`.

## Repository Structure

```text
Smart-BMS-2S/
├── firmware/
├── soc/
├── soh/
├── dashboard/
├── data/
│   └── sim_run.csv
├── results/
├── simulate_bms.py
├── fault_simulator.py
├── run_all_tests.py
├── requirements.txt
└── README.md
```

## Software Setup

Python 3.11 is used for development.

Install dependencies:

```powershell
pip install -r requirements.txt
```

Run the combined software tests:

```powershell
python run_all_tests.py
```

Run the dashboard:

```powershell
python dashboard/dashboard.py data/sim_run.csv
```

Run the battery simulation:

```powershell
python simulate_bms.py
```

Run the fault simulator independently:

```powershell
python fault_simulator.py
```

## Current Software Validation

- Fault simulator: 27/27 tests passed.
- Relay-disconnection checks: passed.
- Post-trip current verification: passed.
- Overcurrent fault-latch verification: passed.
- EKF and Coulomb-counting simulation: completed.
- SoH/RUL Linear Regression baseline: completed.

## Important Limitations

- Firmware compilation has been verified using the ESP32 Arduino core.
- Hardware operation and physical battery protection have not yet been validated.
- Simulation accuracy does not establish real-battery estimation accuracy.
- Protection thresholds and sensor calibration require validation against the selected cell specifications and hardware.
- NASA dataset results are offline experimental results, not live battery predictions.

This is an educational engineering prototype, not a certified battery protection system.
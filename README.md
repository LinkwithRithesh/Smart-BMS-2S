# Smart BMS Prototype — 2S Li-ion

An **ESP32-based 2S Battery Management System (BMS)** prototype featuring embedded protection firmware, Python-based battery simulation, **State of Charge (SoC)** estimation, and **State of Health (SoH) / Remaining Useful Life (RUL)** analysis.

> [!WARNING]
> **Educational Prototype:** This project is an educational engineering prototype, **not** a certified battery protection system. Hardware operation and physical battery protection have not yet been validated.

---

## Table of Contents

- [Features](#features)
- [Repository Structure](#repository-structure)
- [Software Setup & Usage](#software-setup--usage)
- [Validation Status](#validation-status)
- [Important Limitations](#important-limitations)

---

## Features

### Firmware (ESP32)
- **Cell Voltage & Current Sensing:** ADS1115 for cell-voltage measurement and INA219 for current measurement.
- **Thermal Monitoring:** NTC thermistor temperature sensing.
- **Protection Logic:** Overvoltage, undervoltage, overcurrent, and temperature fault detection.
- **Fault Handling:** Fault latching and reset conditions.
- **Cell Balancing:** Active/passive cell-balancing control logic.
- **Telemetry:** Serial telemetry output at `10 Hz`.

### Software & Simulation (Python)
- **Battery Modeling:** 1-RC Equivalent Circuit Model (ECM).
- **SoC Estimation:** Extended Kalman Filter (EKF) with Coulomb-counting comparison.
- **Fault & Relay Simulation:** Python fault simulator with relay-disconnection simulation.
- **Visualization & Logging:** CSV data logger and Matplotlib dashboard.
- **SoH / RUL Analysis:** Linear Regression baseline using NASA battery ageing datasets.

### Dataset
Uses the **NASA Battery Ageing Datasets**: `B0005`, `B0006`, `B0007`, and `B0018`.

> [!NOTE]
> NASA dataset files are not included in this repository. Obtain them separately and place them inside `data/nasa/`.

---

## Repository Structure

```text
Smart-BMS-2S/
├── firmware/           # ESP32 Arduino firmware
├── soc/                # SoC estimation (EKF & Coulomb counting)
├── soh/                # SoH & RUL analysis (Linear Regression baseline)
├── dashboard/          # Matplotlib telemetry & simulation dashboard
├── data/
│   └── sim_run.csv     # Sample simulation output
├── results/            # Generated plots and analysis outputs
├── simulate_bms.py     # Main battery simulation script
├── fault_simulator.py  # Standalone fault & relay-trip simulator
├── run_all_tests.py    # Combined software test suite
├── requirements.txt    # Python dependencies
└── README.md
```

---

## Software Setup & Usage

Developed with **Python 3.11**.

### 1. Install Dependencies

```powershell
pip install -r requirements.txt
```

### 2. Run Commands

| Task | Command |
| :--- | :--- |
| **Run all software tests** | `python run_all_tests.py` |
| **Run battery simulation** | `python simulate_bms.py` |
| **Run fault simulator** | `python fault_simulator.py` |
| **Launch dashboard** | `python dashboard/dashboard.py data/sim_run.csv` |

---

## Validation Status

| Component | Status | Notes |
| :--- | :--- | :--- |
| **Fault Simulator** | Passed | 27/27 tests passed |
| **Relay-Disconnection Checks** | Passed | Verified |
| **Post-Trip Current Verification** | Passed | Verified |
| **Overcurrent Fault-Latch** | Passed | Verified |
| **EKF & Coulomb Counting** | Completed | Simulation verified |
| **SoH / RUL Baseline** | Completed | Linear Regression on NASA dataset |

---

## Important Limitations

- **Firmware:** Compilation has been verified using the ESP32 Arduino core, but physical hardware operation has not been tested.
- **Simulation vs. Reality:** Simulation accuracy does not establish real-battery estimation accuracy.
- **Calibration:** Protection thresholds and sensor calibration must be validated against your selected cell specifications and hardware.
- **SoH/RUL:** NASA dataset results are offline experimental benchmarks, not live battery predictions.

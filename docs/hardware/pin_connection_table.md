# Smart BMS 2S — Firmware Pin and Interface Table

## 1. Purpose

This document records the GPIO assignments, sensor interfaces, and signal definitions declared in the ESP32 firmware.

> [!IMPORTANT]
> These are **firmware-defined assignments**, not confirmation of physical wiring, electrical compatibility, or hardware validation. The circuit and connections must be independently reviewed before hardware implementation.

---

## 2. ESP32 GPIO Assignments

| Function | ESP32 GPIO | Firmware Constant | Configuration / Description |
| :--- | :---: | :--- | :--- |
| **Relay control** | GPIO 26 | `RELAY_PIN` | Output; `HIGH` = closed, `LOW` = open |
| **Reset button** | GPIO 27 | `RESET_BTN_PIN` | Input with internal pull-up; active `LOW` |
| **Cell 1 balance control** | GPIO 32 | `BAL_CELL1_PIN` | Output control signal |
| **Cell 2 balance control** | GPIO 33 | `BAL_CELL2_PIN` | Output control signal |
| **NTC 1 temperature input** | GPIO 34 | `NTC1_PIN` | ADC1 input |
| **NTC 2 temperature input** | GPIO 35 | `NTC2_PIN` | ADC1 input |

---

## 3. External Sensor Interfaces

I²C is initialized using `Wire.begin()`.

| Module | Interface | Address | Firmware Purpose |
| :--- | :--- | :---: | :--- |
| **ADS1115** | I²C | `0x48` | Cell voltage measurements |
| **INA219** | I²C | `0x40` | Current measurement |

### ADS1115 Channel Assignments

| ADS1115 Channel | Firmware Call | Measurement |
| :--- | :--- | :--- |
| **A0** | `readTap(0, K1)` | Cell 1 voltage (`V1`) |
| **A1** | `readTap(1, K2)` | Total 2-cell pack voltage |

Cell 2 voltage is calculated in firmware:

```text
V2 = Total Pack Voltage - V1
```

> [!NOTE]
> Voltage calibration constants (`K1`, `K2`) are defined in the firmware and require hardware calibration before practical use.

---

## 4. Temperature Measurement

The firmware declares two 10 kΩ NTC thermistors:
- **NTC 1:** ESP32 GPIO 34
- **NTC 2:** ESP32 GPIO 35

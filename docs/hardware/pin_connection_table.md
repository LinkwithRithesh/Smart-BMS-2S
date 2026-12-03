\# Smart BMS 2S — Firmware Pin and Interface Table



\## 1. Purpose



This document records the GPIO assignments, sensor interfaces, and signal definitions declared in the ESP32 firmware.



\*\*Important:\*\* These are firmware-defined assignments. They are not confirmation of physical wiring, electrical compatibility, or hardware validation. The circuit and connections must be independently reviewed before hardware implementation.



\## 2. ESP32 GPIO assignments



| Function | ESP32 GPIO | Firmware constant | Configuration / description |

|---|---:|---|---|

| Relay control | GPIO 26 | `RELAY\_PIN` | Output; HIGH = closed, LOW = open |

| Reset button | GPIO 27 | `RESET\_BTN\_PIN` | Input with internal pull-up; active LOW |

| Cell 1 balance control | GPIO 32 | `BAL\_CELL1\_PIN` | Output control signal |

| Cell 2 balance control | GPIO 33 | `BAL\_CELL2\_PIN` | Output control signal |

| NTC 1 temperature input | GPIO 34 | `NTC1\_PIN` | ADC1 input |

| NTC 2 temperature input | GPIO 35 | `NTC2\_PIN` | ADC1 input |



\## 3. External sensor interfaces



| Module | Interface | Address / channel | Firmware purpose |

|---|---|---|---|

| ADS1115 | I²C | `0x48` | Cell voltage measurements |

| INA219 | I²C | `0x40` | Current measurement |



I²C is initialized using `Wire.begin()`.



\### ADS1115 channel assignments



| ADS1115 channel | Firmware call | Measurement |

|---|---|---|

| A0 | `readTap(0, K1)` | Cell 1 voltage |

| A1 | `readTap(1, K2)` | Total 2-cell voltage |



Cell 2 voltage is calculated in firmware:



`V2 = Total Pack Voltage - V1`



The voltage calibration constants are defined in the firmware and require hardware calibration before practical use.



\## 4. Temperature measurement



The firmware declares two 10 kΩ NTC thermistors:



\- NTC 1: ESP32 GPIO 34

\- NTC 2: ESP32 GPIO 35



The temperature calculation


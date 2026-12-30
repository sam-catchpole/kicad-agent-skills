# MCU Pin-Mux Guidelines

Reference guide for planning grounded, hardware-optimal MCU pin assignments before schematic capture.

## 1. Allocation Order
Assign pins strictly in order of decreasing constraint:
1. **Power, Ground & Analog Reference:** `VDD`, `IOVDD`, `DVDD`, `GND`, `AGND`, `VREF`, `EP`.
2. **Mandatory Bring-Up & Debug:** `RUN`/`RESET`, `BOOTSEL`, `SWDIO`/`SWCLK`, crystal `XIN`/`XOUT`, and `USB_D+`/`USB_D-`.
3. **Constrained Analog Inputs:** `ADC` pins (fewest alternate choices on most MCUs).
4. **Hardware Serial Buses:** `I2C`, `SPI`, and `UART` — keeping each bus's pins on the **same** hardware instance.
5. **Hardware `PWM` / Timers:** Gate drives, fans, backlights, and audio.
6. **General-Purpose `GPIO`:** Enable flags, faults, LEDs, and buttons grouped by physical package side.

## 2. Hardware-First vs. PIO / Bit-Bang Rule
- Never consume a PIO state machine or software bit-bang for `I2C`, `SPI`, `UART`, `PWM`, or `ADC` when a compatible hardware peripheral pin is free.
- Only set `allow_pio_override: true` when no free hardware pin can serve the signal (or floorplan constraints force it), and record the exact rationale in `notes`.

## 3. Bus Instance Coherence
- Signals sharing a `bus_group` (e.g., `I2C1` or `SPI0`) must resolve to the same hardware instance prefix (`I2C1_SDA` + `I2C1_SCL`, never `I2C0_SDA` + `I2C1_SCL`).

## 4. Strapping & Boot-Sensitive Pins
- When reusing a strapping pin, record the required external pull-up/pull-down state at reset in `notes` so downstream schematic review verifies boot safety.

## 5. Physical Package-Side Grouping
- Map each board subsystem to its nearest MCU package side (`LEFT`, `BOTTOM`, `RIGHT`, `TOP`) in `preferred_sides`.
- Avoid placing a signal on the opposite package side (`LEFT`↔`RIGHT`, `TOP`↔`BOTTOM`) when a compatible pin is free on the preferred side.

## 6. Voltage Domain & Abs-Max Ratings
- Verify `signal_max_v <= abs_max_v` for every pin using the stricter (lower) value between `components/_index/pinouts.csv` and `mcu-capabilities.json`.
- Watch for `3.6 V`-max pins on `3.3 V` MCUs receiving `5 V` logic without level shifting or dividers.

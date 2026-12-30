---
name: pcb-mcu-pinmux
description: >
  Plans and verifies MCU/controller pin assignments (pinmux.json, PINMUX.md,
  pinmux-audit.json) against grounded datasheet pinouts
  (components/_index/pinouts.csv) and MCU alternate-function tables
  (mcu-capabilities.json) before schematic capture. Enforces hardware-native
  peripheral selection (I2C, SPI, UART, PWM, ADC), peripheral bus instance
  coherence, boot/strapping/reset pin reservations, abs-max pin voltage limits,
  and physical package-side grouping (LEFT/BOTTOM/RIGHT/TOP). Use when assigning
  MCU pins, resolving pin conflicts, or optimizing pinouts to eliminate
  cross-package trace routing. Do not use for partitioning schematic sheets
  (pcb-sheet-architecture), parsing vendor PDFs (pcb-datasheet-ingest),
  verifying LCSC stock (pcb-lcsc-verify), stamping BOM properties
  (pcb-sch-stamp-bom), checking footprints (pcb-footprint-verify), or auditing
  finished schematics (pcb-schematic-qa).
license: MIT
compatibility: Requires Python 3.10+.
metadata:
  suite: pcb-hardware
  version: "0.1.0"
  role: planning
  stage: stage-0-pre-schematic
---

# PCB MCU Pin-Mux

## Overview & Preconditions
Produces a grounded, hardware-optimal MCU pin assignment (`pinmux.json`, `PINMUX.md`, `pinmux-audit.json`) **before** schematic capture so hardware peripherals (`I2C`, `SPI`, `UART`, `PWM`, `ADC`) are never bypassed, boot/strapping pins are never hijacked, and GPIOs are grouped by physical package side to minimize cross-routing.

- **Required inputs:** `components/_index/pinouts.csv` (containing the target MCU), `DESIGN_SPEC.md`, and `mcu-capabilities.json` (alternate functions and package side). Optional `sheet-plan.json` for cross-sheet net completeness checks.
- **Prerequisite state:** Target MCU must exist in `components/_index/pinouts.csv`. If missing, stop and run `pcb-datasheet-ingest` first — never invent pinouts from memory.
- **Out of scope:** Strictly read-only on `.kicad_sch`, `.kicad_pcb`, and `components/`. Defer sheet partitioning to `pcb-sheet-architecture`, PDF parsing to `pcb-datasheet-ingest`, LCSC checks to `pcb-lcsc-verify`, BOM stamping to `pcb-sch-stamp-bom`, footprints to `pcb-footprint-verify`, and finished schematic audits to `pcb-schematic-qa`.

## Inputs, Outputs & Contract

| Direction | Artifact / Path | Format / Schema | Acceptance Condition |
| :--- | :--- | :--- | :--- |
| Input | `components/_index/pinouts.csv` | CSV (from `pcb-datasheet-ingest`) | Contains target MCU MPN (or alias) |
| Input | `mcu-capabilities.json` | JSON (`assets/mcu-capabilities.schema.json`) | Per-pin side, domain, abs-max, `alt_functions[]` |
| Input | `sheet-plan.json` (optional) | JSON | Checks MCU cross-sheet net completeness |
| Output | `pinmux.json` | JSON (`assets/pinmux.schema.json`) | Verified pin-to-net assignment |
| Output | `PINMUX.md` | Markdown | Side-grouped table for schematic capture |
| Output | `pinmux-audit.json` | JSON | `status == "PASS"`, `fail_count == 0` |

## Workflow
Run commands from the PCB project root so generated files land in the project; `<skill_dir>` is the directory containing this `SKILL.md`.
Copy this checklist into the working response and check off each step only after verifying its result:

- [ ] 1. **Verify grounded MCU inputs:** Confirm `components/_index/pinouts.csv` contains the target MCU. If missing and you are auditing an existing `pinmux.json`, still run Step 5 (`verify_pinmux.py`) to record `MCU_NOT_IN_PINOUTS` in `pinmux-audit.json`, then halt and instruct the user to run `pcb-datasheet-ingest` (never edit `pinouts.csv` or invent pinouts from memory). Read the project's `DESIGN_SPEC.md` (and optional `sheet-plan.json`) alongside this skill's bundled `references/pinmux-guidelines.md`.
- [ ] 2. **Build/verify `mcu-capabilities.json`:** Extract per-pin physical `side` (`LEFT`/`BOTTOM`/`RIGHT`/`TOP`/`EP`/`BGA`), `domain`, `abs_max_v`, `is_reserved`, `is_strapping`, and `alt_functions[]` from the vendor datasheet PDF and `<MPN>_pinout.png` matching `assets/mcu-capabilities.schema.json`.
- [ ] 3. **Reserve mandatory system pins & define `preferred_sides`:** Lock `RUN`/`RESET`, `BOOTSEL`, `SWDIO`/`SWCLK`, `XIN`/`XOUT`, and `USB` pins first, and map each subsystem/sheet to its target MCU package side.
- [ ] 4. **Author `pinmux.json`:** Assign hardware-native peripherals first (`I2C` SDA/SCL on the same `I2Cx` instance, `SPI` on the same `SPIx`, `UART` on the same `UARTx`, `ADC` on ADC-capable pins), then group remaining GPIOs onto their subsystem's `preferred_side`. Never silently drop a signal from `DESIGN_SPEC.md`.
- [ ] 5. **Run deterministic verifier verbatim:**
  `python3 <skill_dir>/scripts/verify_pinmux.py --pinmux pinmux.json --capabilities mcu-capabilities.json --pinouts components/_index/pinouts.csv [--sheet-plan sheet-plan.json --mcu-sheet-id <id>] --emit-md PINMUX.md --out-report pinmux-audit.json`
- [ ] 6. **Resolve all `FAIL`/`WARN` findings & close the loop:** Fix every `FAIL` (`MCU_NOT_IN_PINOUTS`, `PIN_NOT_IN_DATASHEET`, `PIN_NAME_MISMATCH`, `DUPLICATE_PIN_ASSIGNMENT`, `RESERVED_PIN_CONFLICT`, `MISSING_SYSTEM_PIN`, `INVALID_HW_FUNCTION`, `HW_PERIPHERAL_BYPASSED`, `BUS_INSTANCE_MISMATCH`, `NON_ADC_PIN`, `ABS_MAX_EXCEEDED`, `SIDE_MISMATCH`, `UNASSIGNED_SIGNAL`, `MISSING_SHEET_NET`) and triage every `WARN` (`STRAPPING_PIN_WARNING`, `CROSS_PACKAGE_ROUTING`, `PIO_OVERRIDE_USED`) until `fail_count == 0`, then hand off `pinmux.json` and `PINMUX.md` for schematic capture.

## Decision Rules & Constraints
- **Hardware-first over PIO/bit-bang:** Never assign `I2C`, `SPI`, `UART`, `PWM`, or `ADC` to a `GPIO`/`PIO` pin while a compatible hardware peripheral pin is free (unless explicitly justified with `allow_pio_override: true` and `notes`).
- **Bus instance coherence:** Every signal sharing a `bus_group` must use the same hardware peripheral instance (for example, `I2C1_SDA` + `I2C1_SCL`, never `I2C0_SDA` + `I2C1_SCL`).
- **Calibrated freedom:** High freedom when optimizing side-grouping trade-offs; low freedom when running `verify_pinmux.py` (run verbatim; never bypass datasheet grounding).

## Error Handling & Safety
- **Safety notice:** Strictly read-only on `.kicad_sch`, `.kicad_pcb`, and `components/`. Writes only `PINMUX.md` and `pinmux-audit.json` (plus user-approved `pinmux.json` / `mcu-capabilities.json`).
- **Missing MCU in `pinouts.csv`:** If auditing an existing `pinmux.json`, run `verify_pinmux.py` to record `MCU_NOT_IN_PINOUTS` in `pinmux-audit.json`, then halt and instruct the user to run `pcb-datasheet-ingest` first. Do not edit `pinouts.csv` or fabricate pin numbers or alternate functions from memory.

## Examples & Resources
- `assets/mcu-capabilities.schema.json` — JSON Schema contract for `mcu-capabilities.json`.
- `assets/pinmux.schema.json` — JSON Schema contract for `pinmux.json`.
- `references/pinmux-guidelines.md` — Allocation order, bus coherence, strapping safety, side-grouping, and abs-max rules.
- `examples/rp2354b-mini.capabilities.json` — Worked 16-pin QFN capabilities slice.
- `examples/rp2354b-mini.pinmux.json` — Worked clean pin-mux passing with `0` FAIL / `0` WARN.
- `scripts/verify_pinmux.py` — Deterministic pin-mux, grounding, bus, abs-max, and side-grouping verifier.

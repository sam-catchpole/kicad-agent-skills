# Sheet Partitioning & Cross-Sheet Net Rules

Reference guide for planning multi-sheet KiCad 9/10 schematics before capture begins.

## 1. Sheet Partitioning Heuristics
- Partition by **functional and electrical domain**, not arbitrary part count:
  - Input connectors, reverse-polarity protection, ORing, ESD, and housekeeping rails
  - High-current switching converters (one sheet per major power stage or grouped symmetric channels)
  - Low-noise analog, LDOs, voltage references, and precision current sense
  - MCU, clock/reset/boot, comms transceivers, and user interface connectors
- Keep **tightly coupled loops** on the same sheet: feedback dividers stay with their controller IC, gate drivers stay with their MOSFETs, and current-sense Kelvin pairs stay with their amplifier.
- Avoid putting unrelated high-`di/dt` switching stages on the same sheet as sensitive analog conditioning unless clearly separated into distinct zones.

## 2. Paper Size & Component Density Budgets
Count **every** part that will be wired in-circuit (including decoupling capacitors, pull-up resistors, ESD diodes, test points, and jumpers) when estimating sheet density:

| Paper | Recommended Target (`WARN` above) | Hard Ceiling (`FAIL` above) | Typical Use |
| :---: | :---: | :---: | :--- |
| `A4` | `45` components | `60` components | Small single-block sub-sheets (LDO pair, input filter) |
| `A3` | `90` components | `120` components | Power stages, multi-channel bucks, MCU + UI |
| `A2` | `160` components | `200` components | Dense SoC/FPGA blocks (split if possible) |

Reserve **`20–30%` open whitespace** around every IC for in-circuit decoupling, pull-ups, and test points added during review so later edits never create bottom-of-sheet label corrals.

## 3. Root Sheet Roles
- **`top_level_block_diagram` (recommended for ≥4 sheets):** The root sheet holds only sheet boxes, hierarchical pins, and block-level power/signal interconnections. Reviewers can read the entire system architecture on Page 1.
- **`mcu_plus_hierarchy`:** Acceptable for smaller MCU-centric boards where the root sheet holds the MCU/UI alongside sub-sheet boxes for power or analog blocks.

## 4. Net-Scope Decision Table

| Scope | KiCad Primitive | When Allowed | Never Use For |
| :--- | :--- | :--- | :--- |
| Local | Direct orthogonal wire | All adjacent/local connections within a circuit block | Skipping across crowded unrelated blocks |
| Same-sheet | Local net `label` | Long same-sheet runs or bus readability | Disconnecting passives/decoupling from their IC |
| Rail | Power symbol (`+3V3`, `GND`, `PGND`, `AGND`) | Power rails and declared ground domains | Signal/control lines |
| Cross-sheet (preferred) | `hierarchical_label` + sheet pin | Inter-sheet signals, buses, and analog sense lines | Single-sheet nets |
| Cross-sheet (budgeted) | `global_label` | Only when `cross_sheet_style == "hybrid_power_globals"` and explicitly listed in `sheet-plan.json` | Ad-hoc labels, decoupling corrals, or undocumented nets |

## 5. Ground Domain Partitioning
- Declare every ground domain (`GND`, `PGND`, `AGND`, `CHASSIS_GND`) in `sheet-plan.json` **before** capture begins.
- Keep switching return (`PGND`) and quiet analog return (`AGND`) separate across sheets until they meet at a single declared `star_tie_sheet` (with a net-tie or `0 Ω` jumper `star_tie_ref`).
- Every non-primary ground domain must declare a valid `star_tie_sheet` so grounding is explicit rather than accidental.

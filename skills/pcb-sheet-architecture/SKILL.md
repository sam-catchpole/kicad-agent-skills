---
name: pcb-sheet-architecture
description: >
  Plans and scaffolds a multi-sheet KiCad 9/10 hierarchical schematic
  architecture (sheet-plan.json, SHEET_ARCHITECTURE.md, initial assertions.json,
  and optional UUID-safe .kicad_sch stubs) from a hardware specification before
  schematic capture begins. Use when partitioning subsystems into sheets, sizing
  sheet papers and component density budgets, defining cross-sheet net scope
  (hierarchical_label vs. power symbols vs. budgeted global_label), or
  separating PGND/AGND/GND ground domains. Do not use for writing a product
  specification from scratch, parsing vendor PDFs (pcb-datasheet-ingest),
  verifying LCSC stock (pcb-lcsc-verify), stamping BOM properties
  (pcb-sch-stamp-bom), verifying footprints (pcb-footprint-verify), or auditing
  finished schematics (pcb-schematic-qa).
license: MIT
compatibility: Requires Python 3.10+. Optional KiCad 9/10 CLI (kicad-cli) to verify scaffolded .kicad_sch files.
metadata:
  suite: pcb-hardware
  version: "0.1.0"
  role: architecture
  stage: stage-0-pre-schematic
---

# PCB Sheet Architecture

## Overview & Preconditions
Transforms a finished hardware specification (`DESIGN_SPEC.md`) into a validated multi-sheet KiCad 9/10 hierarchy plan (`sheet-plan.json`), human-reviewable interface contract (`SHEET_ARCHITECTURE.md`), seed netlist assertions (`assertions.json`), and optional UUID-safe `.kicad_sch` stubs **before** schematic capture starts.

- **Required inputs:** `DESIGN_SPEC.md` (or an approved subsystem/rail breakdown). Optional existing `sheet-plan.json` when iterating on an architecture.
- **Prerequisite state:** Planning and validation are strictly read-only. Writing `.kicad_sch` stubs requires explicit user approval and the `--apply` flag.
- **Out of scope:** Does not author product requirements from scratch, download/parse datasheets (`pcb-datasheet-ingest`), verify distributor stock (`pcb-lcsc-verify`), stamp BOM fields (`pcb-sch-stamp-bom`), verify footprints (`pcb-footprint-verify`), or audit finished schematics (`pcb-schematic-qa`).

## Inputs, Outputs & Contract

| Direction | Artifact / Path | Format / Schema | Acceptance Condition |
| :--- | :--- | :--- | :--- |
| Input | `DESIGN_SPEC.md` (or subsystem list) | Markdown | Subsystems, rails, and interfaces identified |
| Output | `sheet-plan.json` | JSON (`assets/sheet-plan.schema.json`) | `validate_sheet_plan.py` exits `0` (`fail_count == 0`) |
| Output | `SHEET_ARCHITECTURE.md` | Markdown | Generated from validated `sheet-plan.json` |
| Output | `assertions.json` | JSON | Compatible with `pcb-schematic-qa --assertions` |
| Output (gated) | `<root.kicad_sch>` + sub-sheets | KiCad 10 S-expr | Written only with `--apply` after user approval |

## Workflow
Run commands from the PCB project root so generated files land in the project; `<skill_dir>` is the directory containing this `SKILL.md`.
Copy this checklist into the working response and check off each step only after verifying its result:

- [ ] 1. **Inventory subsystems & power/ground domains:** Read the project's `DESIGN_SPEC.md` alongside this skill's bundled `references/sheet-partitioning-rules.md`. Partition functional blocks into sheets within recommended density budgets (`A4 <= 45`, `A3 <= 90`, `A2 <= 160` components) and choose `root_role` (`top_level_block_diagram` vs. `mcu_plus_hierarchy`) and `cross_sheet_style` (`hierarchical_pins` preferred over `hybrid_power_globals`).
- [ ] 2. **Author `sheet-plan.json`:** Define every sheet (`id`, `page`, `sheet_name`, `sheet_file`, `paper`, `estimated_components`, `subsystems`, `ground_domains`), every ground domain + `star_tie_sheet`, every cross-sheet net (`kind`, `scope`, `source_sheet`, `target_sheets`, `direction`), and any critical `initial_assertions`.
- [ ] 3. **Validate plan & emit docs verbatim:**
  `python3 <skill_dir>/scripts/validate_sheet_plan.py --plan sheet-plan.json --emit-md SHEET_ARCHITECTURE.md --emit-assertions assertions.json --out-report sheet-plan-audit.json`
- [ ] 4. **Review & resolve all `FAIL`/`WARN` findings with the user:** Fix over-density sheets, single-sheet fake globals, missing `PGND`/`AGND` star-tie declarations, or forbidden global labels before proceeding.
- [ ] 5. **Preview scaffold (`--dry-run`, default):**
  `python3 <skill_dir>/scripts/scaffold_hierarchy.py --plan sheet-plan.json --out-dir <project_dir>`
- [ ] 6. **Apply scaffold only after explicit user approval:**
  `python3 <skill_dir>/scripts/scaffold_hierarchy.py --plan sheet-plan.json --out-dir <project_dir> --apply`
  Confirm generated stubs parse cleanly (`kicad-cli sch export netlist`) and note that stub hierarchical pins/labels are intentionally unwired until capture begins.

## Decision Rules & Constraints
- Prefer `hierarchical_pins` over `hybrid_power_globals`; never put single-sheet nets in `cross_sheet_nets`.
- Power and ground rails use KiCad power symbols (or explicit hierarchical power ports), not ad-hoc `global_label` strings.
- Every non-primary ground domain (`PGND`, `AGND`) must declare a single `star_tie_sheet` before capture starts.
- **Calibrated freedom:** Use high freedom when partitioning subsystems from the spec; use low freedom when running `validate_sheet_plan.py` and `scaffold_hierarchy.py` (run verbatim; never hand-craft root/sub-sheet UUIDs).

## Error Handling & Safety
- `scaffold_hierarchy.py` runs in `--dry-run` mode by default and refuses to overwrite existing `.kicad_sch` files without `--force`.
- Scaffolding is blocked automatically if `validate_sheet_plan.py` reports any `FAIL`.
- Never silently drop a subsystem from `DESIGN_SPEC.md` to fit a smaller paper size; split the sheet or step up from `A4` to `A3` instead.

## Examples & Resources
- `assets/sheet-plan.schema.json` — JSON Schema contract for `sheet-plan.json`.
- `references/sheet-partitioning-rules.md` — Sheet partitioning heuristics, density budgets, net-scope table, and ground-domain rules.
- `examples/generic-sensor-node.sheet-plan.json` — Worked 3-sheet mixed-signal sensor node plan.
- `scripts/validate_sheet_plan.py` — Deterministic validator and Markdown/assertions generator.
- `scripts/scaffold_hierarchy.py` — Dry-run-first KiCad 10 hierarchical schematic stub generator with unique UUIDs.

# PCB Hardware Engineering Invariants

These rules apply across every PCB design, schematic, simulation, BOM, and layout task in this repository. Keep individual `SKILL.md` files focused on task procedures; do not duplicate these invariants inside skills.

## 1. Ground Truth Over Memory
- Never guess IC pinouts, package variants, absolute-maximum ratings, UVLO thresholds, or distributor part numbers (`LCSC`, MPN, stock) from memory.
- Cite a verified file or tool output for every pin assignment, rating, and part mapping (`components/_index/*.csv`, `components/<MPN>/datasheet.json`, local vendor PDF, or live JLCPCB/LCSC SQLite query).
- When a vendor PDF or live database is missing, stop and inform the user instead of inventing a value.

## 2. Spec Preservation & Approval Gates
- Treat `DESIGN_SPEC.md` (or other user-defined specification document) as the source of truth for voltage ranges, current limits, rail counts, and component targets.
- Never silently drop a requirement (for example, reducing rail count, removing an external crystal, or lowering voltage headroom) during optimization or pin-budget checks; present the trade-off and obtain explicit user approval first.
- Update the spec document whenever an approved design change modifies a locked requirement.

## 3. Schematic Hygiene & Cross-Sheet Wiring
- Wire components directly in-circuit with orthogonal wires on a standard imperial KiCad schematic grid (`1.27 mm` / `50 mil` default; `2.54 mm` / `100 mil` or `0.635 mm` / `25 mil` fine sub-grid only where dense symbol pin pitch requires it — never arbitrary metric/off-grid coordinates) inside sheet borders, preserving left-to-right signal flow.
- Never drop newly added components (decoupling caps, pull-ups, RC filters, ESD diodes, MOSFET stages, test points) into detached label corrals; tap them directly onto the circuit wires they serve.
- Use the narrowest net scope that fits:
  1. **Direct wire** for all adjacent/local connections within a circuit block.
  2. **Local net `label`** only for long same-sheet runs or bus readability (never as a substitute for wiring passives to their IC).
  3. **Power symbols** (`+3V3`, `GND`, `PGND`, `AGND`, etc.) for power and ground rails, keeping `PGND` and `AGND` explicitly separated until their single star-tie point.
  4. **`hierarchical_label` + sheet pins** (preferred) or an explicitly budgeted **`global_label` contract** (defined in `sheet-plan.json`) for inter-sheet signals — never invent ad-hoc `global_label` names across sheets.
- Never treat `0` ERC errors alone as functional sign-off. Triage dangling-wire and off-grid warnings (`unconnected_wire_endpoint`, `endpoint_off_grid`, `wire_dangling`, `label_dangling`) to `0`, and verify netlist topology for critical parts.

## 4. Mutation Safety & File Integrity
- Before modifying `.kicad_sch`, `.kicad_pcb`, `.kicad_sym`, `.kicad_mod`, or `.gitignore`, confirm a clean git state or backup exists and obtain user approval for irreversible or repo-wide edits.
- Never add blanket `*.pdf` rules to `.gitignore`; ignore only specific oversized component PDF paths after explicit user consent.
- Never run unrequested `git commit`, `git push`, or destructive deletions.

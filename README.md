# kicad-agent-skills

Open-source **Agent Skills** (`agentskills.io`) for **KiCad 9/10** hardware and PCB engineering — built with deterministic Python scripts, JSON schemas, and file-based contracts.

Designed to work cleanly across **Google Antigravity**, **Claude Code**, and **OpenAI Codex**.

| Agent | Skills Path | Always-On Rules Path |
| :--- | :--- | :--- |
| **Google Antigravity** | `.agents/skills/<skill>/` | `.agents/rules/pcb-invariants.md` |
| **OpenAI Codex** | `.agents/skills/<skill>/` | `AGENTS.md` (managed block) |
| **Claude Code** | `.claude/skills/<skill>/` | `.claude/rules/pcb-invariants.md` *(or reference from `CLAUDE.md`)* |

---

## Batch 1 — Pre-Schematic Stack

Every skill is read-only by default (mutating actions are dry-run-first and require explicit approval) and can run standalone or in topological order before drawing a single schematic wire.

| Order | Skill / Rule | Purpose | Key Inputs | Key Outputs |
| :---: | :--- | :--- | :--- | :--- |
| Always-on | [`rules/pcb-invariants.md`](./rules/pcb-invariants.md) | Cross-cutting rules: ground truth over memory, spec preservation, schematic hygiene, and mutation safety | Loaded every turn | Guardrails across all tasks |
| 1 | [`pcb-lcsc-verify`](./skills/pcb-lcsc-verify/SKILL.md) | Read-only live JLCPCB/LCSC SQLite lookup & BOM check (stock, price, Basic/Extended tier, package, value) | Candidate CSV/queries or `.kicad_sch` | `bom-verified.csv`, `lcsc-audit.json` |
| 2a | [`pcb-datasheet-ingest`](./skills/pcb-datasheet-ingest/SKILL.md) | Parse each vendor PDF **once** into structured JSON, cropped reference PNGs, and compact CSV indexes | Vendor PDF / `bom-verified.csv` | `components/<MPN>/`, `_index/{ic_summary,pinouts}.csv` |
| 2b | [`pcb-sheet-architecture`](./skills/pcb-sheet-architecture/SKILL.md) | Plan multi-sheet KiCad hierarchy, density budgets, net scopes, ground domains, and UUID-safe `.kicad_sch` stubs | `DESIGN_SPEC.md` | `sheet-plan.json`, `SHEET_ARCHITECTURE.md`, `assertions.json` |
| 3 | [`pcb-mcu-pinmux`](./skills/pcb-mcu-pinmux/SKILL.md) | Assign hardware-native MCU peripherals, check bus coherence & abs-max voltages, and group pins by physical side | `_index/pinouts.csv`, `mcu-capabilities.json` | `pinmux.json`, `PINMUX.md`, `pinmux-audit.json` |

```mermaid
flowchart TD
    RULE["rules/pcb-invariants.md"] -.-> SPEC["DESIGN_SPEC.md"]
    SPEC --> LCSC["1. pcb-lcsc-verify<br/>Live stock and Datasheet_URL"]
    SPEC --> ARCH["2b. pcb-sheet-architecture<br/>sheet-plan.json and stubs"]
    LCSC -.->|"optional bom-verified.csv"| ING["2a. pcb-datasheet-ingest<br/>components/MPN and _index CSVs"]
    SPEC --> ING
    ING --> PIN["3. pcb-mcu-pinmux<br/>pinmux.json and PINMUX.md"]
    ARCH -.->|"optional sheet-plan.json"| PIN
    PIN --> SCH["Schematic Capture in KiCad"]
    ARCH --> SCH
```

> **Coming Next:** Follow-on batches will add schematic QA beyond ERC, power/thermal sizing, KiCad library fetching, transactional BOM stamping, and footprint/courtyard verification.

---

## Why Custom Project Files?

1. **Context & token hygiene:** Parsing a 100-page PDF once into `datasheet.json` and `_index/*.csv` lets downstream steps query exact pinouts and ratings in a handful of tokens.
2. **Session-safe handoffs:** Chat history resets across fresh conversations and subagents; schema-validated files on disk act as explicit, cycle-free contracts between skills.
3. **Deterministic gates before mutating KiCad:** KiCad files do not store live LCSC stock, MCU alternate-function tables, exposed-pad rules, or sheet density budgets. Checking plain JSON/CSV files catches defects *before* editing a single `.kicad_sch`.

---

## Prerequisites

- **Python `3.10+`**
- **KiCad 9 or 10 CLI (`kicad-cli`)** on `PATH` (used for schematic/netlist checks)
- **`PyMuPDF`** (`pip install pymupdf`) — or `pdftoppm` + `Pillow` — for rendering and cropping datasheet PDFs
- **Local JLCPCB/LCSC SQLite catalog** (choose one):
  - **Portable fallback (no MCP required):** `CDFER/jlcpcb-parts-database` downloaded once with `lcsc_db.py --update-cdfer`
  - **Optional MCP:** `Konnect-EDA` MCP (`~/.konnect/jlcpcb.db`)

---

## Installation & Setup

Clone the repository:

```bash
git clone https://github.com/sam-catchpole/kicad-agent-skills.git
cd kicad-agent-skills
```

### Option A — Quick Install Script (Dry-Run First)

```bash
# Preview changes (no files written)
./install.sh --target antigravity --project /path/to/your-kicad-project

# Apply for your agent: antigravity | claude | codex | all
./install.sh --target antigravity --project /path/to/your-kicad-project --apply
```

### Option B — Manual Copy

- **Google Antigravity**
  - Copy `skills/*` → `<project>/.agents/skills/`
  - Copy `rules/pcb-invariants.md` → `<project>/.agents/rules/pcb-invariants.md`
- **OpenAI Codex**
  - Copy `skills/*` → `<project>/.agents/skills/`
  - Paste `rules/pcb-invariants.md` into `<project>/AGENTS.md`
- **Claude Code**
  - Copy `skills/*` → `<project>/.claude/skills/`
  - Copy `rules/pcb-invariants.md` → `<project>/.claude/rules/pcb-invariants.md` *(older versions: reference it from `CLAUDE.md`)*
- Copy `templates/pcb-suite.config.template.json` → `<project>/pcb-suite.config.json`

### One-Time LCSC Database Download

```bash
python3 <project-skills-dir>/pcb-lcsc-verify/scripts/lcsc_db.py --update-cdfer
```

---

## Quick Start (Pre-Schematic Workflow)

1. Write your requirements in `DESIGN_SPEC.md` (voltage ranges, currents, rail counts, BOM targets).
2. Run **`pcb-lcsc-verify`** on candidate parts to verify live stock, Basic/Extended tier, and `Datasheet_URL`.
3. Run **`pcb-datasheet-ingest`** (for each key IC) and **`pcb-sheet-architecture`** (in parallel from `DESIGN_SPEC.md`).
4. Run **`pcb-mcu-pinmux`** against `components/_index/pinouts.csv` to lock hardware-native peripheral pins and physical package sides.
5. Start KiCad schematic capture using `sheet-plan.json`, `PINMUX.md`, and `components/<MPN>/images/*_typical_circuit.png`.

### Suggested `.gitignore` Snippet for Your KiCad Project

```gitignore
.cache/
__pycache__/
*.pyc
.DS_Store
```

*(Keep `components/<MPN>/datasheet.json` and `_index/*.csv` committed; `pcb-datasheet-ingest` will ask before adding any individual oversized PDF path to `.gitignore`.)*

---

## License & Disclaimer

Released under the [MIT License](./LICENSE).

These skills automate deterministic checks and structured documentation, but they do **not** replace electrical engineering review, simulation, or physical bench testing. Always verify safety-critical circuits, absolute-maximum ratings, and PCB fabrication outputs before ordering hardware.

---
name: pcb-lcsc-verify
description: >
  Verifies LCSC/JLCPCB part numbers, MPNs, electrical values, packages, stock
  levels, and Basic/Extended tiers against a local JLCPCB SQLite catalog
  (Konnect-EDA MCP or CDFER/jlcpcb-parts-database fallback) and outputs a
  read-only verified BOM (bom-verified.csv) and audit report (lcsc-audit.json).
  Use when checking part availability, validating a BOM before ordering, or
  selecting real in-stock LCSC components. Do not use for parsing vendor PDF
  datasheets (pcb-datasheet-ingest), stamping properties into KiCad schematics
  (pcb-sch-stamp-bom), or auditing KiCad footprints (pcb-footprint-verify).
license: MIT
compatibility: Requires Python 3.10+, sqlite3 (stdlib), optional kicad-cli (KiCad 9/10) for --sch scanning, and either Konnect-EDA MCP (~/.konnect/jlcpcb.db) or network access once to download CDFER/jlcpcb-parts-database.
metadata:
  suite: pcb-hardware
  version: "0.1.0"
  role: verification
  stage: stage-0-and-2-sourcing
---

# PCB LCSC Verify

## Overview & Preconditions
Performs **read-only** anti-hallucination verification of LCSC part numbers and BOM rows against a local JLCPCB/LCSC SQLite database, emitting `bom-verified.csv` (with `Datasheet_URL` and comma-separated designators) and `lcsc-audit.json`.

This skill has **two cycle-free entry points**:
- **Pre-schematic part selection:** Use `--lookup`, `--search`, or `--bom <candidates.csv>` to check live stock/pricing and optionally emit `bom-verified.csv` with `Datasheet_URL` for `pcb-datasheet-ingest`.
- **Post-schematic BOM audit:** Use `--sch <root.kicad_sch>` before `pcb-sch-stamp-bom` to audit every populated symbol read-only.

- **Required inputs:** Candidate C-numbers, search queries, or a BOM CSV (e.g., `BOM_JLCPCB.csv`), plus `pcb-suite.config.json`.
- **Prerequisite state:** A local JLCPCB SQLite database (`~/.konnect/jlcpcb.db` or `~/.cache/pcb-suite/jlcpcb-parts.db`). If missing, pause and offer the user Konnect-EDA MCP setup or the `CDFER/jlcpcb-parts-database` fallback.
- **Out of scope:** Strictly read-only on `.kicad_sch` and `.kicad_pcb`. Defer datasheet PDF parsing to `pcb-datasheet-ingest`, schematic property stamping to `pcb-sch-stamp-bom`, and footprint/pitch checks to `pcb-footprint-verify`.

## Inputs, Outputs & Contract

| Direction | Artifact / Path | Format / Schema | Acceptance Condition |
| :--- | :--- | :--- | :--- |
| Input | `pcb-suite.config.json` | JSON | Contains `lcsc_db_backend`, `lcsc_db_ttl_days`, `bom_designator_delimiter` |
| Input | Local SQLite DB | `~/.konnect/jlcpcb.db` or `~/.cache/pcb-suite/jlcpcb-parts.db` | Exists and within `lcsc_db_ttl_days` (or refresh declined by user) |
| Input | `<root.kicad_sch>` or `<BOM.csv>` | KiCad 9/10 schematic or CSV | Exports internal BOM via `kicad-cli --exclude-dnp` or reads CSV directly |
| Output | `bom-verified.csv` | CSV | Verified `LCSC`, `Manufacturer`, `Part No`, `JLCPCB_Type`, `Stock`, `Datasheet_URL` |
| Output | `lcsc-audit.json` | JSON (`assets/lcsc-audit.schema.json`) | `summary.fail_count == 0` before handoff |

## Workflow
Run commands from the PCB project root so generated files land in the project; `<skill_dir>` is the directory containing this `SKILL.md`.
Copy this checklist into the working response and check off each step only after verifying its result:

- [ ] 1. **Load project config:** Read `pcb-suite.config.json` (keys: `lcsc_db_backend`, `lcsc_db_ttl_days`, `bom_designator_delimiter`). Default TTL is `7` days during design (`1` day right before ordering).
- [ ] 2. **Check database presence & freshness:** Run `python3 <skill_dir>/scripts/lcsc_db.py --status --ttl-days <ttl>`.
  - If **missing**, read `references/backend-setup.md` and ask the user to choose:
    - **(a) Install Konnect-EDA MCP:** Preview `bash <skill_dir>/scripts/install_konnect_mcp.sh --dry-run` first; run only with explicit user approval, then invoke `download_jlcpcb_database`.
    - **(b) Fallback to `CDFER/jlcpcb-parts-database`:** Run `python3 <skill_dir>/scripts/lcsc_db.py --update-cdfer`.
    Save the chosen backend (`konnect_mcp` or `cdfer`) in `pcb-suite.config.json`.
  - If **stale** (`age_days > ttl`), report the DB age and ask whether to refresh before continuing.
- [ ] 3. **Run deterministic lookup or BOM audit verbatim:**
  - Lookup / search: `python3 <skill_dir>/scripts/verify_bom.py --db <db_path> --lookup C14663` (or `--search "<query>" --basic-only`)
  - Scan KiCad schematic directly (read-only): `python3 <skill_dir>/scripts/verify_bom.py --db <db_path> --sch <root.kicad_sch> --out-bom bom-verified.csv --out-audit lcsc-audit.json --min-stock 50`
  - Standalone BOM CSV audit: `python3 <skill_dir>/scripts/verify_bom.py --db <db_path> --bom <BOM.csv> --out-bom bom-verified.csv --out-audit lcsc-audit.json --min-stock 50`
- [ ] 4. **Review `lcsc-audit.json` findings:** Inspect every `FAIL` and `WARN` (`TBD_UNRESOLVED`, `NOT_FOUND`, `OUT_OF_STOCK`, `LOW_STOCK`, `DUPLICATE_DESIGNATOR`, `CATEGORY_MISMATCH`, `VALUE_MISMATCH`, `PACKAGE_MISMATCH`). See `examples/sample-lcsc-audit.json` for output shape.
- [ ] 5. **Close the feedback loop:** Never guess replacement C-numbers from memory. Use `verify_bom.py --search` to find real in-stock candidates (preferring `Basic` or `Preferred`), obtain user confirmation on any electrical/package swap, update the source BOM, and re-run Step 3.
- [ ] 6. **Hand off:** Confirm `summary.fail_count == 0` in `lcsc-audit.json` (or document explicit user-approved `Manual` rows), then hand off `bom-verified.csv` to `pcb-sch-stamp-bom` (to stamp `.kicad_sch`) or `pcb-datasheet-ingest` (to fetch PDFs via `Datasheet_URL`).

## Decision Rules & Constraints
- **Zero memory recall:** Every `LCSC` C-number, MPN, stock count, and `Basic`/`Extended` tier reported to the user must come verbatim from `verify_bom.py` SQLite output.
- **Read-only boundary:** Do not mutate `.kicad_sch`, `.kicad_pcb`, or `.kicad_sym` files inside this skill.
- **Calibrated freedom:** Use medium freedom when recommending replacement parts from search results; use low freedom for `scripts/lcsc_db.py` and `scripts/verify_bom.py` (run verbatim).
- **Human checkpoints:** Pause for user approval before (1) installing Konnect-EDA MCP, and (2) accepting any part substitution.

## Error Handling & Safety
- **Safety notice:** `verify_bom.py` opens the SQLite catalog strictly read-only (`mode=ro`) and never alters KiCad design files. `install_konnect_mcp.sh` defaults to `--dry-run`.
- **Unrecognized DB schema:** If `verify_bom.py` cannot detect the C-number/MPN/stock columns, halt and print the table schema reported by the script instead of guessing mappings.
- **Network / download failure:** If `CDFER` download fails or returns a non-SQLite file, leave any existing cached DB intact and report the error cleanly.

## Examples & Resources
- `assets/lcsc-audit.schema.json` — JSON Schema contract for `lcsc-audit.json`.
- `references/backend-setup.md` — Read when setting up or refreshing Konnect-EDA MCP vs. `CDFER/jlcpcb-parts-database`.
- `examples/sample-lcsc-audit.json` — Worked audit output catching real historical LCSC bugs.
- `scripts/lcsc_db.py` — Checks DB presence/freshness and optionally updates the `CDFER` SQLite cache.
- `scripts/install_konnect_mcp.sh` — Dry-run-first helper for installing/configuring Konnect-EDA MCP.
- `scripts/verify_bom.py` — Read-only SQLite lookup, search, and full BOM semantic verifier.

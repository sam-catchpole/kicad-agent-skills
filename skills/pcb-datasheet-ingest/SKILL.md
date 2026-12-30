---
name: pcb-datasheet-ingest
description: >
  Parses vendor component PDF datasheets once into a validated per-component
  dossier under components/<MPN>/ containing datasheet.json, cropped reference
  images (pinout, typical circuit, PCB layout, package drawing), and compiled
  low-token master CSV indexes (ic_summary.csv, pinouts.csv). Use when adding a
  new IC or component datasheet, extracting pinouts, application circuits,
  recommended PCB layouts, or building the reusable component database. Do not
  use for LCSC stock or BOM verification (pcb-lcsc-verify), stamping KiCad
  schematic symbol properties (pcb-sch-stamp-bom), or auditing KiCad footprints
  (pcb-footprint-verify).
license: MIT
compatibility: Requires Python 3.10+, git, and PyMuPDF (fitz) or poppler (pdftoppm) with Pillow for PDF rendering and cropping.
metadata:
  suite: pcb-hardware
  version: "0.1.0"
  role: ingestion
  stage: stage-0-grounding
---

# PCB Datasheet Ingest

## Overview & Preconditions
Converts a vendor component PDF datasheet into a single, reusable, validated folder (`components/<MPN>/`) and rebuilds the project's low-token CSV indexes (`components/_index/ic_summary.csv` and `components/_index/pinouts.csv`) so downstream skills never need to re-parse full PDFs.

- **Required inputs:** Either a target `MPN` (with optional local PDF/URL), a `bom-verified.csv`, **or** a root KiCad schematic (`<root.kicad_sch>`) scanned read-only with `scripts/fetch_datasheet.py --scan-sch`; plus `pcb-suite.config.json`.
- **Prerequisite state:** `python3` (3.10+) and either `PyMuPDF` (`fitz`) or `pdftoppm` + `Pillow` must be installed. If neither renderer is available, stop and report the missing dependency.
- **Out of scope:** Do not query LCSC stock/pricing (`pcb-lcsc-verify`), edit `.kicad_sch` files (`pcb-sch-stamp-bom`), or audit `.kicad_mod` footprints (`pcb-footprint-verify`).

## Inputs, Outputs & Contract

| Direction | Artifact / Path | Format / Schema | Acceptance Condition |
| :--- | :--- | :--- | :--- |
| Input | `pcb-suite.config.json` | JSON (`assets/pcb-suite.config.template.json`) | All required keys present |
| Input | `<source-pdf>` | Vendor PDF | Readable PDF with `total_pages >= 1` |
| Output | `components/<MPN>/<MPN>.pdf` | Vendor PDF copy/download | Valid `%PDF-` header; if `> pdf_max_commit_mb`, `.gitignore` checked with consent |
| Output | `components/<MPN>/images/<MPN>_pinout.png` | PNG (`>= 200 DPI`) | Non-empty cropped pinout diagram/table |
| Output | `components/<MPN>/images/<MPN>_typical_circuit.png` | PNG (`>= 200 DPI`) | Non-empty crop or `status: "not_in_datasheet"` |
| Output | `components/<MPN>/images/<MPN>_pcb_layout.png` | PNG (`>= 200 DPI`) | Non-empty crop or `status: "not_in_datasheet"` |
| Output | `components/<MPN>/images/<MPN>_package_drawing.png` | PNG (`>= 200 DPI`) | Non-empty crop or `status: "not_in_datasheet"` |
| Output | `components/<MPN>/datasheet.json` | JSON (`assets/component.schema.json`) | Passes `scripts/validate_and_index.py` |
| Output | `components/_index/ic_summary.csv` | CSV (1 row per IC) | Deterministically rebuilt, sorted by `mpn` |
| Output | `components/_index/pinouts.csv` | CSV (1 row per pin) | Deterministically rebuilt, sorted by `mpn, pin` |

## Workflow
Run commands from the PCB project root so generated files land in the project; `<skill_dir>` is the directory containing this `SKILL.md`.
Copy this checklist into the working response and check off each step only after verifying its result:

- [ ] 1. **Load or initialize project config:** Run `python3 <skill_dir>/scripts/config_helper.py --config pcb-suite.config.json`. If any required key is missing (`components_dir`, `pdf_max_commit_mb`, `datasheet_link_mode`), ask the user once and persist choices with `--set key=value`. Defaults: `components_dir="components"`, `pdf_max_commit_mb=20`, `datasheet_link_mode="relative_with_url_fallback"`.
- [ ] 2. **Discover missing parts (if starting from a schematic) & fetch/stage `<MPN>.pdf`:**
  - If ingesting from a KiCad project, run `python3 <skill_dir>/scripts/fetch_datasheet.py --scan-sch <root.kicad_sch> --components-dir <components_dir>` to list which non-passive parts are already ingested vs. missing (add `--include-passives` only when requested).
  - For each target `MPN`, run `python3 <skill_dir>/scripts/fetch_datasheet.py --mpn <MPN> --components-dir <components_dir> [--local-pdf <path>] [--url <url>]` (checks existing `<MPN>.pdf` → `datasheets/` → optional `bom-verified.csv` → optional local JLCPCB SQLite DB → explicit URL). If `status` is `manual_download_required` (missing URL or HTML/CAPTCHA block), halt and ask the user to download the PDF into `<components_dir>/<MPN>/<MPN>.pdf`. Once staged, run `python3 <skill_dir>/scripts/render_pdf_pages.py --inspect <components_dir>/<MPN>/<MPN>.pdf --max-mb <pdf_max_commit_mb>`. If `exceeds_limit` is `true` and `gitignored` is `false`, **pause and ask the user for permission** before appending `<components_dir>/<MPN>/<MPN>.pdf` to `.gitignore`. Never add a blanket `*.pdf` pattern.
- [ ] 3. **Locate target pages directly:** Read the PDF's Table of Contents and relevant sections directly (no brittle keyword-only scripts) to identify exact 1-indexed page numbers for: (a) pinout diagram, (b) pin-functions table, (c) typical application circuit, (d) recommended PCB layout, and (e) package outline / land-pattern drawing.
- [ ] 4. **Load conditional guidance:** If the datasheet covers multiple packages, variant suffixes (e.g., `A/B/C`, `DBV/DRL`), an exposed thermal pad (`EP`), or QFN/BGA alphanumeric pins, read `references/extraction-guidelines.md`.
- [ ] 5. **Render & crop reference images:** Run `python3 <skill_dir>/scripts/render_pdf_pages.py --pdf <pdf> --page <N> --out <components_dir>/<MPN>/images/<MPN>_<name>.png --dpi 200 [--crop x0,y0,x1,y1]` for `pinout`, `typical_circuit`, `pcb_layout`, and `package_drawing`. Visually inspect each saved PNG to confirm labels, pin numbers, and traces are legible. If a figure truly does not exist in the datasheet (e.g., a simple 2-pin diode with no layout example), record `status: "not_in_datasheet"`.
- [ ] 6. **Cross-reference pinout diagram vs. table:** Compare every pin from the visual **pinout diagram** (`<MPN>_pinout.png`) against the **pin-functions table** for the exact target `package_variant`. If *any* mismatch, missing pin, or package ambiguity appears, **halt immediately and prompt the user** showing both readings and exact page numbers. Do not resolve discrepancies silently.
- [ ] 7. **Write `datasheet.json`:** Populate `<components_dir>/<MPN>/datasheet.json` matching `assets/component.schema.json` (read `examples/tlv62569dbvr.datasheet.json` if needed for shape). Record any base-part `aliases` (e.g., `["TLV62569", "TLV62569DBV"]`) so downstream joins work regardless of skill order. Set `datasheet_link` according to `datasheet_link_mode`:
  - `relative_with_url_fallback` (default): use `${KIPRJMOD}/components/<MPN>/<MPN>.pdf` when committed; use `source_pdf.url` when oversized and gitignored (if no URL is known, ask the user).
  - `url`: always use `source_pdf.url`.
  - `relative`: always use `${KIPRJMOD}/components/<MPN>/<MPN>.pdf` (warn if gitignored).
- [ ] 8. **Validate & compile master CSV indexes:** Run verbatim:
  `python3 <skill_dir>/scripts/validate_and_index.py --components-dir <components_dir> --mpn <MPN> --link-mode <datasheet_link_mode>`
- [ ] 9. **Close the feedback loop:** If validation reports any error, fix `datasheet.json` or missing images and re-run Step 8. Do not claim completion until Step 8 exits `0`. Present a concise summary including the `MPN`, `pin_count`, `pinout_cross_check.status`, `datasheet_link`, and any `quirks` flagged, and invite the user to spot-check `<MPN>_pinout.png` against `pinouts.csv`.

## Decision Rules & Constraints
- **JSON-first over direct CSV editing:** Write structured per-component `datasheet.json` files and let `scripts/validate_and_index.py` rebuild `_index/*.csv`. Direct CSV edits risk column shifts from stray commas and corrupt unrelated components.
- **Exact package variant locking:** When a single PDF covers multiple packages (e.g., `SOT23-5` vs. `WSON-6`), record `package_variant` explicitly and extract pins strictly for that column/diagram.
- **Observable exposed-pad rule:** Always populate `electrical.ep_rule` explicitly (`none`, `connect_gnd`, `connect_pgnd`, `connect_agnd`, `leave_floating`, or `see_datasheet`) because wrong EP grounding can damage parts (e.g., `LM74800-Q1` requires floating `EP`).
- **Verbatim rating verification (never trust training memory):** When extracting `vin_max_v`, `t_jmax` / thermal limits, and pin `abs_max_v`, read both the page-1/summary features and the Absolute Maximum / Recommended Operating tables verbatim from the staged PDF (including non-English datasheets). If two sections of the PDF disagree (e.g., front-page summary vs. electrical table), record the lower/safer limit and explicitly flag the conflict in `quirks` and your summary.
- **Calibrated freedom:** Use high freedom when inspecting the PDF to locate pages and crop regions; use low freedom for `scripts/render_pdf_pages.py`, `scripts/config_helper.py`, and `scripts/validate_and_index.py` (run verbatim without editing the scripts).
- **Human checkpoints:** Pause for explicit approval before (1) adding an oversized PDF path to `.gitignore`, and (2) resolving any pinout diagram-vs-table discrepancy.

## Error Handling & Safety
- **Safety notice:** This skill writes inside `<components_dir>/<MPN>/` and `<components_dir>/_index/`, and may append a single exact file path to `.gitignore` *only after user consent*. It must never modify `.kicad_sch`, `.kicad_pcb`, or existing unrelated component folders.
- **Missing PDF renderer:** If `render_pdf_pages.py` reports neither `PyMuPDF` (`fitz`) nor `pdftoppm` + `Pillow` is installed, stop and tell the user which package to install (`pip install pymupdf`). Do not fabricate placeholder images.
- **Validation failure recovery:** Fix only the reported fields in `datasheet.json` and re-run Step 8. After 2 unsuccessful validation attempts on the same issue, stop and present the exact error output for user guidance.
- **Token hygiene for downstream tasks:** After ingestion, query individual ICs via `python3 <skill_dir>/scripts/query_datasheet_db.py --components-dir <components_dir> --mpn <MPN>` rather than reopening full PDFs.

## Examples & Resources
- `assets/component.schema.json` — JSON Schema contract for `components/<MPN>/datasheet.json`.
- `assets/pcb-suite.config.template.json` — Default project configuration template for `pcb-suite.config.json`.
- `references/extraction-guidelines.md` — Read when handling multi-package PDFs, variant suffixes, exposed pads, or QFN/BGA pinouts.
- `examples/tlv62569dbvr.datasheet.json` — Worked example for `TLV62569DBVR` (`SOT23-5`, TI `SLVSDG1C` p.3).
- `scripts/config_helper.py` — Reads, initializes, and updates `pcb-suite.config.json`.
- `scripts/fetch_datasheet.py` — Order-independent PDF fetcher/stager producing `components/<MPN>/<MPN>.pdf`.
- `scripts/render_pdf_pages.py` — Inspects PDF size/SHA-256/gitignore status and renders cropped PNGs.
- `scripts/validate_and_index.py` — Validates `datasheet.json` and deterministically rebuilds `_index/ic_summary.csv` and `_index/pinouts.csv`.
- `scripts/query_datasheet_db.py` — Returns a low-token single-IC pinout/summary slice for downstream skills.

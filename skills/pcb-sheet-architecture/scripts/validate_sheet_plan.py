#!/usr/bin/env python3
"""Validate a multi-sheet KiCad architecture plan (sheet-plan.json) and emit Markdown/assertions."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

DENSITY_BUDGET = {
    "A5": (20, 30),
    "A4": (45, 60),
    "A3": (90, 120),
    "A2": (160, 200),
    "A": (40, 55),
    "USLetter": (40, 55),
    "B": (85, 115),
    "USLedger": (85, 115),
    "C": (150, 190),
}
VALID_PAPERS = set(DENSITY_BUDGET)
VALID_ROOT_ROLES = {"top_level_block_diagram", "mcu_plus_hierarchy", "single_sheet"}
VALID_CROSS_STYLES = {"hierarchical_pins", "hybrid_power_globals"}
VALID_NET_KINDS = {"power", "ground", "signal", "bus", "analog_sense"}
VALID_NET_SCOPES = {"power_symbol", "hierarchical", "global"}
VALID_DIRECTIONS = {"output", "bidirectional", "passive"}
VALID_ASSERTION_TYPES = {"pin_not_on_ground", "must_not_be_shorted", "must_be_connected"}
GLOBAL_SIGNAL_WARN_LIMIT = 25


def validate_plan(plan: dict[str, Any]) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []

    def add(severity: str, code: str, message: str, subject: str = "") -> None:
        item: dict[str, Any] = {"severity": severity, "code": code, "message": message}
        if subject:
            item["subject"] = subject
        findings.append(item)

    required_top = [
        "schema_version",
        "project_name",
        "root_sheet_file",
        "root_paper",
        "root_role",
        "cross_sheet_style",
        "ground_domains",
        "sheets",
        "cross_sheet_nets",
    ]
    for key in required_top:
        if key not in plan:
            add("FAIL", "MISSING_FIELD", f"Missing required top-level field '{key}'.", key)

    if plan.get("schema_version") != "1.0":
        add("FAIL", "INVALID_SCHEMA_VERSION", f"Expected schema_version '1.0', got {plan.get('schema_version')!r}.")

    root_file = str(plan.get("root_sheet_file", ""))
    if root_file and not root_file.endswith(".kicad_sch"):
        add("FAIL", "INVALID_ROOT_FILE", f"root_sheet_file '{root_file}' must end with '.kicad_sch'.", root_file)
    if re.search(r"\s", root_file):
        add("WARN", "SPACE_IN_FILENAME", f"root_sheet_file '{root_file}' contains whitespace; underscores are safer for CLI tools.", root_file)

    root_paper = str(plan.get("root_paper", ""))
    if root_paper not in VALID_PAPERS:
        add("FAIL", "INVALID_PAPER", f"root_paper '{root_paper}' must be one of {sorted(VALID_PAPERS)}.", root_file)

    root_role = str(plan.get("root_role", ""))
    if root_role not in VALID_ROOT_ROLES:
        add("FAIL", "INVALID_ROOT_ROLE", f"root_role '{root_role}' must be one of {sorted(VALID_ROOT_ROLES)}.")

    cross_style = str(plan.get("cross_sheet_style", ""))
    if cross_style not in VALID_CROSS_STYLES:
        add("FAIL", "INVALID_CROSS_STYLE", f"cross_sheet_style '{cross_style}' must be one of {sorted(VALID_CROSS_STYLES)}.")

    # Sheets
    sheets = plan.get("sheets") or []
    sheet_ids: set[str] = set()
    sheet_files: set[str] = set()
    sheet_pages: set[int] = set()
    root_marked_sheets: list[dict[str, Any]] = []
    if not isinstance(sheets, list) or not sheets:
        add("FAIL", "EMPTY_SHEETS", "sheets[] must contain at least one sheet.")
        sheets = []

    for sh in sheets:
        sid = str(sh.get("id", "")).strip()
        sfile = str(sh.get("sheet_file", "")).strip()
        spage = sh.get("page")
        paper = str(sh.get("paper", ""))
        est = sh.get("estimated_components", -1)
        subs = sh.get("subsystems") or []

        if not sid:
            add("FAIL", "MISSING_SHEET_ID", "Every sheet must have a non-empty 'id'.")
        elif sid in sheet_ids:
            add("FAIL", "DUPLICATE_SHEET_ID", f"Duplicate sheet id '{sid}'.", sid)
        else:
            sheet_ids.add(sid)

        if not sfile.endswith(".kicad_sch"):
            add("FAIL", "INVALID_SHEET_FILE", f"Sheet '{sid}' sheet_file '{sfile}' must end with '.kicad_sch'.", sid)
        elif sfile in sheet_files and not sh.get("multi_instance"):
            add("FAIL", "DUPLICATE_SHEET_FILE", f"Duplicate sheet_file '{sfile}' (set multi_instance=true for multi-channel reuse).", sid)
        else:
            sheet_files.add(sfile)
        if re.search(r"\s", sfile):
            add("WARN", "SPACE_IN_FILENAME", f"Sheet file '{sfile}' contains whitespace; underscores are safer for CLI tools.", sid)

        if not isinstance(spage, int) or spage < 1:
            add("FAIL", "INVALID_PAGE", f"Sheet '{sid}' page must be an integer >= 1.", sid)
        elif spage in sheet_pages:
            add("FAIL", "DUPLICATE_PAGE", f"Duplicate page number {spage} on sheet '{sid}'.", sid)
        else:
            sheet_pages.add(spage)

        if paper not in VALID_PAPERS:
            add("FAIL", "INVALID_PAPER", f"Sheet '{sid}' paper '{paper}' must be one of {sorted(VALID_PAPERS)}.", sid)
        elif isinstance(est, int) and est >= 0:
            warn_lim, fail_lim = DENSITY_BUDGET[paper]
            if est > fail_lim:
                add(
                    "FAIL",
                    "SHEET_OVER_DENSITY",
                    f"Sheet '{sid}' ({paper}) estimates {est} components (> {fail_lim} ceiling). Split sheet or step up paper size.",
                    sid,
                )
            elif est > warn_lim:
                add(
                    "WARN",
                    "SHEET_HIGH_DENSITY",
                    f"Sheet '{sid}' ({paper}) estimates {est} components (> {warn_lim} target). Reserve 20-30% whitespace for in-circuit passives.",
                    sid,
                )
        else:
            add("FAIL", "INVALID_COMPONENT_COUNT", f"Sheet '{sid}' estimated_components must be a non-negative integer.", sid)

        if not isinstance(subs, list) or not subs:
            add("FAIL", "EMPTY_SUBSYSTEMS", f"Sheet '{sid}' must list at least one subsystem.", sid)

        if sh.get("is_root"):
            root_marked_sheets.append(sh)

    if root_role == "top_level_block_diagram":
        for sh in root_marked_sheets:
            add("FAIL", "ROOT_ROLE_CONFLICT", f"Sheet '{sh.get('id')}' sets is_root=true, conflicting with top_level_block_diagram.", str(sh.get("id")))
        if root_file in sheet_files:
            add("FAIL", "ROOT_FILE_COLLISION", f"Sub-sheet collides with root_sheet_file '{root_file}'.", root_file)
    elif root_role == "mcu_plus_hierarchy":
        if not any(sh.get("sheet_file") == root_file for sh in root_marked_sheets):
            add("FAIL", "MISSING_ROOT_SHEET", f"mcu_plus_hierarchy requires a sheet entry with is_root=true and sheet_file='{root_file}'.", root_file)
    elif root_role == "single_sheet":
        if len(sheets) != 1 or sheets[0].get("sheet_file") != root_file:
            add("FAIL", "SINGLE_SHEET_ROLE_CONFLICT", f"single_sheet requires exactly 1 sheet entry matching root_sheet_file='{root_file}'.", root_file)

    # Ground domains
    domains = plan.get("ground_domains") or []
    domain_names: set[str] = set()
    if not isinstance(domains, list) or not domains:
        add("FAIL", "EMPTY_GROUND_DOMAINS", "ground_domains[] must contain at least one domain.")
        domains = []

    valid_sheet_refs = sheet_ids | {"root"}
    for dom in domains:
        dname = str(dom.get("name", "")).strip()
        if not dname:
            add("FAIL", "MISSING_DOMAIN_NAME", "Every ground domain must have a non-empty 'name'.")
            continue
        if dname in domain_names:
            add("FAIL", "DUPLICATE_DOMAIN", f"Duplicate ground domain '{dname}'.", dname)
        domain_names.add(dname)
        is_primary = bool(dom.get("is_primary")) or dname.upper() == "GND"
        tie_sheet = str(dom.get("star_tie_sheet", "")).strip()
        if len(domains) > 1 and not is_primary:
            if not tie_sheet:
                add("FAIL", "MISSING_STAR_TIE", f"Non-primary ground domain '{dname}' must declare 'star_tie_sheet'.", dname)
            elif tie_sheet not in valid_sheet_refs:
                add("FAIL", "UNKNOWN_SHEET_REF", f"Ground domain '{dname}' star_tie_sheet '{tie_sheet}' is not a valid sheet id.", dname)

    for sh in sheets:
        sid = str(sh.get("id", ""))
        for gd in sh.get("ground_domains") or []:
            if gd not in domain_names:
                add("FAIL", "UNKNOWN_GROUND_DOMAIN", f"Sheet '{sid}' references undeclared ground domain '{gd}'.", sid)

    # Cross-sheet nets
    nets = plan.get("cross_sheet_nets") or []
    net_names: set[str] = set()
    touched_sheets: set[str] = set()
    global_signal_count = 0

    for net in nets:
        nname = str(net.get("name", ""))
        kind = str(net.get("kind", ""))
        scope = str(net.get("scope", ""))
        direction = str(net.get("direction", ""))
        src = str(net.get("source_sheet", "")).strip()
        targets = [str(t).strip() for t in (net.get("target_sheets") or [])]

        if not nname or re.search(r"\s", nname):
            add("FAIL", "INVALID_NET_NAME", f"Cross-sheet net name {nname!r} must be non-empty without whitespace.", nname)
        elif nname in net_names:
            add("FAIL", "DUPLICATE_NET_NAME", f"Duplicate cross-sheet net '{nname}'.", nname)
        else:
            net_names.add(nname)

        if kind not in VALID_NET_KINDS:
            add("FAIL", "INVALID_NET_KIND", f"Net '{nname}' has invalid kind '{kind}'.", nname)
        if scope not in VALID_NET_SCOPES:
            add("FAIL", "INVALID_NET_SCOPE", f"Net '{nname}' has invalid scope '{scope}'.", nname)
        if direction not in VALID_DIRECTIONS:
            add("FAIL", "INVALID_DIRECTION", f"Net '{nname}' has invalid direction '{direction}'.", nname)

        all_refs = [src, *targets]
        for ref in all_refs:
            if ref not in valid_sheet_refs:
                add("FAIL", "UNKNOWN_SHEET_REF", f"Net '{nname}' references unknown sheet id '{ref}'.", nname)
            else:
                touched_sheets.add(ref)

        if len(set(all_refs)) < 2:
            add("FAIL", "SINGLE_SHEET_CROSS_NET", f"Net '{nname}' only references one sheet ({src}); use a local wire/label instead.", nname)

        if scope == "global":
            if kind in ("power", "ground"):
                add("WARN", "POWER_AS_GLOBAL_LABEL", f"Net '{nname}' ({kind}) uses global scope; prefer KiCad power symbols.", nname)
            else:
                global_signal_count += 1
                if cross_style == "hierarchical_pins":
                    add("FAIL", "FORBIDDEN_GLOBAL_NET", f"Net '{nname}' uses scope='global', forbidden under cross_sheet_style='hierarchical_pins'.", nname)
                if kind == "analog_sense":
                    add("WARN", "ANALOG_ON_GLOBAL", f"Sensitive analog net '{nname}' uses global scope; prefer explicit hierarchical pins.", nname)

    if global_signal_count > GLOBAL_SIGNAL_WARN_LIMIT:
        add("WARN", "EXCESSIVE_GLOBAL_LABELS", f"{global_signal_count} global signal nets exceed budget ({GLOBAL_SIGNAL_WARN_LIMIT}). Prefer hierarchical pins.")

    for sh in sheets:
        sid = str(sh.get("id", ""))
        if root_role != "single_sheet" and not sh.get("is_root") and sid and sid not in touched_sheets:
            add("WARN", "ORPHAN_SHEET", f"Sub-sheet '{sid}' is not connected to any cross_sheet_nets entry.", sid)

    # Initial assertions
    for idx, rule in enumerate(plan.get("initial_assertions") or []):
        rtype = str(rule.get("type", ""))
        if rtype not in VALID_ASSERTION_TYPES:
            add("FAIL", "INVALID_ASSERTION", f"Assertion #{idx} has invalid type '{rtype}'.")
        elif rtype == "pin_not_on_ground":
            if not rule.get("ref") or rule.get("pin") is None:
                add("FAIL", "INVALID_ASSERTION", f"Assertion #{idx} (pin_not_on_ground) requires 'ref' and 'pin'.")
        else:
            for side in ("a", "b"):
                ep = rule.get(side)
                if not isinstance(ep, dict) or not ep.get("ref") or ep.get("pin") is None:
                    add("FAIL", "INVALID_ASSERTION", f"Assertion #{idx} ({rtype}) requires '{side}.ref' and '{side}.pin'.")

    fail_count = sum(1 for f in findings if f["severity"] == "FAIL")
    warn_count = sum(1 for f in findings if f["severity"] == "WARN")
    return {
        "status": "PASS" if fail_count == 0 else "FAIL",
        "fail_count": fail_count,
        "warn_count": warn_count,
        "sheet_count": len(sheets),
        "cross_sheet_net_count": len(nets),
        "findings": findings,
    }


def render_markdown(plan: dict[str, Any], report: dict[str, Any]) -> str:
    lines: list[str] = [
        f"# Sheet Architecture — {plan.get('project_name', 'Untitled')}",
        "",
        f"- **Root sheet:** `{plan.get('root_sheet_file')}` (`{plan.get('root_paper')}`, role: `{plan.get('root_role')}`)",
        f"- **Cross-sheet style:** `{plan.get('cross_sheet_style')}`",
        f"- **Validation status:** `{report['status']}` (`{report['fail_count']}` FAIL, `{report['warn_count']}` WARN)",
        "",
        "## 1. Sheet Partition & Density Budget",
        "",
        "| Page | ID | Sheet File | Paper | Est. Parts | Target / Max | Ground Domains | Subsystems |",
        "| :---: | :--- | :--- | :---: | :---: | :---: | :--- | :--- |",
    ]
    for sh in sorted(plan.get("sheets", []), key=lambda x: x.get("page", 0)):
        warn_lim, fail_lim = DENSITY_BUDGET.get(sh.get("paper", "A3"), (90, 120))
        subs = ", ".join(sh.get("subsystems", []))
        gds = ", ".join(sh.get("ground_domains", []))
        lines.append(
            f"| {sh.get('page')} | `{sh.get('id')}` | `{sh.get('sheet_file')}` | {sh.get('paper')} | {sh.get('estimated_components')} | {warn_lim} / {fail_lim} | {gds} | {subs} |"
        )

    lines.extend([
        "",
        "## 2. Ground Domains & Star-Tie Points",
        "",
        "| Domain | Role | Primary | Star-Tie Sheet | Star-Tie Ref |",
        "| :--- | :--- | :---: | :--- | :--- |",
    ])
    for dom in plan.get("ground_domains", []):
        prim = "Yes" if dom.get("is_primary") or str(dom.get("name", "")).upper() == "GND" else "No"
        lines.append(
            f"| `{dom.get('name')}` | {dom.get('role', '')} | {prim} | `{dom.get('star_tie_sheet', '—')}` | `{dom.get('star_tie_ref', '—')}` |"
        )

    lines.extend([
        "",
        "## 3. Cross-Sheet Net Contract",
        "",
        "| Net | Kind | Scope | Direction | Source | Targets |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ])
    for net in plan.get("cross_sheet_nets", []):
        targets = ", ".join(f"`{t}`" for t in net.get("target_sheets", []))
        lines.append(
            f"| `{net.get('name')}` | `{net.get('kind')}` | `{net.get('scope')}` | `{net.get('direction')}` | `{net.get('source_sheet')}` | {targets} |"
        )

    assertions = plan.get("initial_assertions") or []
    if assertions:
        lines.extend([
            "",
            "## 4. Initial QA Assertions (`assertions.json`)",
            "",
        ])
        for rule in assertions:
            lines.append(f"- `{rule.get('type')}`: {rule.get('note', json.dumps(rule))}")

    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate sheet-plan.json and emit SHEET_ARCHITECTURE.md / assertions.json.")
    parser.add_argument("--plan", required=True, type=Path, help="Path to sheet-plan.json")
    parser.add_argument("--emit-md", type=Path, help="Optional output path for SHEET_ARCHITECTURE.md")
    parser.add_argument("--emit-assertions", type=Path, help="Optional output path for assertions.json")
    parser.add_argument("--out-report", type=Path, help="Optional output path for JSON audit report")
    args = parser.parse_args()

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    report = validate_plan(plan)

    if args.out_report:
        args.out_report.parent.mkdir(parents=True, exist_ok=True)
        args.out_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.emit_md:
        args.emit_md.parent.mkdir(parents=True, exist_ok=True)
        args.emit_md.write_text(render_markdown(plan, report), encoding="utf-8")

    if args.emit_assertions:
        args.emit_assertions.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": "1.0",
            "source_plan": str(args.plan.name),
            "assertions": plan.get("initial_assertions") or [],
        }
        args.emit_assertions.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, indent=2))
    return 0 if report["fail_count"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

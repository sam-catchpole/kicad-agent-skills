#!/usr/bin/env python3
"""Validate components/*/datasheet.json files and compile master CSV indexes."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any

REQUIRED_TOP = (
    "schema_version",
    "mpn",
    "manufacturer",
    "package",
    "pin_count",
    "source_pdf",
    "datasheet_link",
    "electrical",
    "images",
    "pinout_cross_check",
    "human_verified",
    "pins",
)
VALID_DIRS = {"power", "gnd", "in", "out", "io", "passive", "nc", "ep"}
VALID_EP_RULES = {"none", "connect_gnd", "connect_pgnd", "connect_agnd", "leave_floating", "see_datasheet"}
VALID_XCHECK = {"matched", "resolved_with_user", "single_source_only", "unresolved"}
REQUIRED_IMAGES = ("pinout", "typical_circuit", "pcb_layout", "package_drawing")


AUX_PIN_RE = re.compile(r"^(EP|PAD|EXP|SH\d*|SHIELD\d*|MP\d*|MH\d*|S\d+)$", re.I)
BGA_PIN_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


def is_aux_pin(pin_entry: dict[str, Any]) -> bool:
    return pin_entry.get("dir") == "ep" or bool(AUX_PIN_RE.match(str(pin_entry.get("pin", "")).strip()))


def validate_one(json_path: Path, link_mode: str | None) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    try:
        with json_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        return None, [f"{json_path}: invalid JSON ({exc})"]

    for key in REQUIRED_TOP:
        if key not in data:
            errors.append(f"{json_path}: missing required key '{key}'")
    if errors:
        return None, errors

    aliases = data.get("aliases")
    if aliases is not None and (not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases)):
        errors.append(f"{json_path}: aliases must be a list of strings")

    mpn = str(data.get("mpn", "")).strip()
    src = data["source_pdf"]
    src_file = str(src.get("file", ""))
    if src.get("shared_family_pdf") is True:
        if not src_file.lower().endswith(".pdf"):
            errors.append(f"{json_path}: shared source_pdf.file must end with '.pdf', got '{src_file}'")
    elif mpn and not src_file.endswith(f"{mpn}.pdf"):
        errors.append(f"{json_path}: source_pdf.file should end with '{mpn}.pdf', got '{src_file}'")
    total_pages = src.get("total_pages", 0)
    if not isinstance(total_pages, int) or total_pages < 1:
        errors.append(f"{json_path}: source_pdf.total_pages must be integer >= 1")

    elec = data["electrical"]
    if elec.get("ep_rule") not in VALID_EP_RULES:
        errors.append(f"{json_path}: invalid electrical.ep_rule '{elec.get('ep_rule')}'")

    xc = data["pinout_cross_check"]
    if xc.get("status") not in VALID_XCHECK:
        errors.append(f"{json_path}: invalid pinout_cross_check.status '{xc.get('status')}'")
    elif xc.get("status") == "unresolved":
        errors.append(f"{json_path}: pinout_cross_check.status is 'unresolved' — prompt user before indexing")

    images = data["images"]
    for img_key in REQUIRED_IMAGES:
        entry = images.get(img_key)
        if not isinstance(entry, dict):
            errors.append(f"{json_path}: missing images.{img_key}")
            continue
        status = entry.get("status")
        if status == "extracted":
            img_file = entry.get("file")
            if not img_file or not Path(img_file).exists() or Path(img_file).stat().st_size == 0:
                errors.append(f"{json_path}: images.{img_key} file missing or empty: {img_file}")
            elif mpn and Path(img_file).name != f"{mpn}_{img_key}.png":
                errors.append(
                    f"{json_path}: images.{img_key}.file must be named '{mpn}_{img_key}.png', got '{Path(img_file).name}'"
                )
            page = entry.get("pdf_page")
            if isinstance(page, int) and isinstance(total_pages, int) and (page < 1 or page > total_pages):
                errors.append(f"{json_path}: images.{img_key}.pdf_page={page} out of range 1..{total_pages}")
        elif status != "not_in_datasheet":
            errors.append(f"{json_path}: invalid images.{img_key}.status '{status}'")

    link = str(data.get("datasheet_link", ""))
    if link_mode == "relative_with_url_fallback":
        if src.get("gitignored") and link.startswith("${KIPRJMOD}/"):
            errors.append(f"{json_path}: gitignored PDF should use URL fallback under relative_with_url_fallback")
    elif link_mode == "url":
        if not (link.startswith("http://") or link.startswith("https://")):
            errors.append(f"{json_path}: datasheet_link must be an http(s) URL under link_mode='url'")

    pins = data["pins"]
    non_aux_pins = [p for p in pins if not is_aux_pin(p)]
    if len(pins) != data["pin_count"] and not (len(pins) > data["pin_count"] and len(non_aux_pins) == data["pin_count"]):
        errors.append(f"{json_path}: len(pins)={len(pins)} does not match pin_count={data['pin_count']}")

    seen_pins: set[str] = set()
    for idx, p in enumerate(pins):
        pid = str(p.get("pin", "")).strip()
        if not pid:
            errors.append(f"{json_path}: pins[{idx}] missing 'pin'")
        elif pid in seen_pins:
            errors.append(f"{json_path}: duplicate pin '{pid}'")
        seen_pins.add(pid)
        if p.get("dir") not in VALID_DIRS:
            errors.append(f"{json_path}: pins[{idx}] invalid dir '{p.get('dir')}'")
        pp = p.get("pdf_page")
        if not isinstance(pp, int) or pp < 1 or (isinstance(total_pages, int) and pp > total_pages):
            errors.append(f"{json_path}: pins[{idx}] pdf_page={pp} out of range 1..{total_pages}")

    return data, errors


def pin_sort_key(pin_id: str) -> tuple[int, int, str, int]:
    if pin_id.isdigit():
        return (0, int(pin_id), "", 0)
    m = BGA_PIN_RE.match(pin_id.strip())
    if m:
        return (1, 0, m.group(1).upper(), int(m.group(2)))
    return (2, 0, pin_id.upper(), 0)


def write_indexes(components_dir: Path, records: list[dict[str, Any]]) -> None:
    index_dir = components_dir / "_index"
    index_dir.mkdir(parents=True, exist_ok=True)
    records = sorted(records, key=lambda r: r["mpn"])

    summary_path = index_dir / "ic_summary.csv"
    with summary_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "mpn", "aliases", "manufacturer", "package", "package_variant", "pin_count", "pitch_mm",
            "vin_min_v", "vin_max_v", "uvlo_v", "t_on_min_ns", "theta_ja_cw", "ep_rule",
            "cross_check", "human_verified", "datasheet_link", "quirks",
        ])
        for r in records:
            e = r["electrical"]
            writer.writerow([
                r["mpn"], "|".join(r.get("aliases", [])), r["manufacturer"], r["package"], r.get("package_variant") or "",
                r["pin_count"], r.get("pitch_mm") if r.get("pitch_mm") is not None else "",
                e.get("vin_min_v") if e.get("vin_min_v") is not None else "",
                e.get("vin_max_v") if e.get("vin_max_v") is not None else "",
                e.get("uvlo_v") if e.get("uvlo_v") is not None else "",
                e.get("t_on_min_ns") if e.get("t_on_min_ns") is not None else "",
                e.get("theta_ja_cw") if e.get("theta_ja_cw") is not None else "",
                e.get("ep_rule", ""),
                r["pinout_cross_check"]["status"],
                str(r["human_verified"]).lower(),
                r["datasheet_link"],
                " | ".join(e.get("quirks", [])),
            ])

    pinouts_path = index_dir / "pinouts.csv"
    with pinouts_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["mpn", "package", "pin", "name", "dir", "abs_max_v", "required_ext", "pdf_page", "notes"])
        for r in records:
            for p in sorted(r["pins"], key=lambda x: pin_sort_key(str(x["pin"]))):
                writer.writerow([
                    r["mpn"], r["package"], p["pin"], p["name"], p["dir"],
                    p.get("abs_max_v") if p.get("abs_max_v") is not None else "",
                    p.get("required_ext") or "",
                    p["pdf_page"],
                    p.get("notes") or "",
                ])


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate component JSON dossiers and rebuild CSV indexes")
    parser.add_argument("--components-dir", default="components", help="Root components directory")
    parser.add_argument("--mpn", help="Validate a specific MPN strictly (all components still indexed)")
    parser.add_argument("--link-mode", choices=["relative_with_url_fallback", "url", "relative"])
    args = parser.parse_args()

    comp_dir = Path(args.components_dir)
    if not comp_dir.exists():
        print(f"ERROR: components directory not found: {comp_dir}", file=sys.stderr)
        return 1

    json_files = sorted(p for p in comp_dir.glob("*/datasheet.json") if p.parent.name != "_index")
    if not json_files:
        print(f"ERROR: no datasheet.json files found under {comp_dir}", file=sys.stderr)
        return 1

    all_errors: list[str] = []
    valid_records: list[dict[str, Any]] = []
    found_target = args.mpn is None

    for jf in json_files:
        if args.mpn and jf.parent.name == args.mpn:
            found_target = True
        rec, errs = validate_one(jf, args.link_mode)
        if errs:
            all_errors.extend(errs)
        elif rec is not None:
            valid_records.append(rec)

    if not found_target:
        all_errors.append(f"Target MPN folder not found: {comp_dir / str(args.mpn) / 'datasheet.json'}")

    if all_errors:
        print("VALIDATION FAILED:", file=sys.stderr)
        for err in all_errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    write_indexes(comp_dir, valid_records)
    print(f"OK: validated {len(valid_records)} component(s); rebuilt {comp_dir / '_index' / 'ic_summary.csv'} and pinouts.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

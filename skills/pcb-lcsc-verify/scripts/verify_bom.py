#!/usr/bin/env python3
"""Read-only JLCPCB/LCSC SQLite lookup, search, and semantic BOM verifier."""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

VALUE_UNITS = {
    "pf": 1e-12,
    "nf": 1e-9,
    "uf": 1e-6,
    "µf": 1e-6,
    "mf": 1e-3,
    "mr": 1e-3,
    "mω": 1e-3,
    "r": 1.0,
    "ω": 1.0,
    "ohm": 1.0,
    "k": 1e3,
    "kω": 1e3,
    "kr": 1e3,
    "kohm": 1e3,
    "m": 1e6,
    "mω": 1e6,
    "mohm": 1e6,
}

PACKAGE_SYNONYMS = [
    ("soic", ("soic", "esop", "sop")),
    ("vssop", ("vssop", "msop")),
    ("tssop", ("htssop", "tssop")),
    ("ssop", ("qsop", "ssop")),
    ("to-252", ("to-252", "dpak")),
    ("to-263", ("to-263", "d2pak")),
    ("sot-323", ("sot-323", "sc-70")),
    ("sot-363", ("sot-363", "sc-88")),
    ("dfn", ("wson", "dfn", "son")),
    ("qfn", ("vqfn", "wqfn", "qfn")),
    ("lqfp", ("lqfp", "tqfp")),
    ("sot-223", ("sot-223",)),
    ("sot-23", ("sot-23",)),
    ("sod-123", ("sod-123",)),
    ("sod-323", ("sod-323",)),
    ("sod-523", ("sod-523",)),
    ("sma", ("sma",)),
    ("smb", ("smb",)),
    ("smc", ("smc",)),
    ("bga", ("bga",)),
]
SMD_SIZES = ("0201", "0402", "0603", "0805", "1206", "1210", "2010", "2512")
MECH_EXEMPT_RE = re.compile(r"^(TP|FID|MH|MP|LOGO|G|NT|JP|SB)\d*$", re.I)
H_REF_RE = re.compile(r"^H\d*$", re.I)
HEADER_HINT_RE = re.compile(
    r"\b(hdr|header|pin|conn|socket|jst|molex|2\.54|1\.27|terminal|block|pm2\.54|idc|fpc)\b", re.I
)
HOLE_HINT_RE = re.compile(r"(mounting|hole|npth|pth|\bm[2-5]\b)", re.I)
DEFAULT_DB_PATHS = (
    Path.home() / ".konnect" / "jlcpcb.db",
    Path.home() / ".local" / "share" / "konnect-eda" / "jlcpcb.db",
    Path.home() / "Library" / "Application Support" / "kicad-mcp" / "jlcpcb_parts.db",
)


def _is_exempt_row(desig_list: list[str], footprint: str, comment: str) -> bool:
    if not desig_list:
        return False
    ctx = f"{footprint} {comment}".strip()
    for d in desig_list:
        if MECH_EXEMPT_RE.match(d):
            continue
        if H_REF_RE.match(d):
            if ctx and HEADER_HINT_RE.search(ctx):
                return False
            if not ctx or HOLE_HINT_RE.search(ctx):
                continue
            return False
        return False
    return True


def _discover_default_db() -> Path | None:
    for cand in DEFAULT_DB_PATHS:
        if cand.exists():
            return cand
    return None
EXTERNAL_TOKENS = {"EXTERNAL", "MOUSER", "DIGIKEY", "HAND_SOLDER", "NO_LCSC"}


def detect_schema(conn: sqlite3.Connection) -> dict[str, str]:
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [r[0] for r in cur.fetchall()]
    for table in tables:
        cur.execute(f"PRAGMA table_info({table})")
        cols = {r[1].lower(): r[1] for r in cur.fetchall()}
        lcsc = cols.get("lcsc") or cols.get("lcsc_part") or cols.get("part_number")
        mpn = (
            cols.get("mfr_part")
            or cols.get("mpn")
            or cols.get("manufacturer_part")
            or cols.get("mfr.part")
            or (cols.get("mfr") if "manufacturer" in cols else None)
        )
        if lcsc and mpn:
            return {
                "table": table,
                "lcsc": lcsc,
                "mpn": mpn,
                "manufacturer": cols.get("manufacturer") or (cols.get("mfr") if cols.get("mfr") != mpn else "") or "",
                "category": cols.get("category") or cols.get("first_category") or "",
                "package": cols.get("package") or "",
                "description": cols.get("description") or "",
                "stock": cols.get("stock") or cols.get("qty") or "",
                "library_type": cols.get("library_type") or cols.get("type") or "",
                "basic": cols.get("basic") or "",
                "price": cols.get("price") or "",
                "datasheet": cols.get("datasheet") or cols.get("datasheet_url") or "",
            }
    raise RuntimeError(f"Could not detect LCSC/MPN columns in SQLite tables: {tables}")


def row_to_dict(schema: dict[str, str], row: tuple[Any, ...], fields: list[str]) -> dict[str, Any]:
    raw = dict(zip(fields, row))
    raw_lcsc = str(raw.get(schema["lcsc"]) or "").strip()
    if raw_lcsc.isdigit():
        raw_lcsc = f"C{raw_lcsc}"
    lib_type = str(raw.get(schema["library_type"]) or "").strip() if schema["library_type"] else ""
    if not lib_type and schema.get("basic") and raw.get(schema["basic"]) is not None:
        lib_type = "Basic" if int(raw.get(schema["basic"]) or 0) == 1 else "Extended"
    return {
        "lcsc": raw_lcsc,
        "mpn": str(raw.get(schema["mpn"]) or "").strip(),
        "manufacturer": str(raw.get(schema["manufacturer"]) or "").strip() if schema["manufacturer"] else "",
        "category": str(raw.get(schema["category"]) or "").strip() if schema["category"] else "",
        "package": str(raw.get(schema["package"]) or "").strip() if schema["package"] else "",
        "description": str(raw.get(schema["description"]) or "").strip() if schema["description"] else "",
        "stock": int(raw.get(schema["stock"]) or 0) if schema["stock"] else 0,
        "library_type": lib_type,
        "price": raw.get(schema["price"]) if schema["price"] else None,
        "datasheet_url": str(raw.get(schema["datasheet"]) or "").strip() if schema["datasheet"] else "",
    }


def query_by_lcsc(conn: sqlite3.Connection, schema: dict[str, str], lcsc: str) -> dict[str, Any] | None:
    fields = [v for k, v in schema.items() if k != "table" and v]
    norm = lcsc.upper().strip()
    digits = norm[1:] if norm.startswith("C") and norm[1:].isdigit() else norm
    sql = f"SELECT {', '.join(fields)} FROM {schema['table']} WHERE UPPER(CAST({schema['lcsc']} AS TEXT)) IN (?, ?) LIMIT 1"
    row = conn.execute(sql, (norm, digits)).fetchone()
    return row_to_dict(schema, row, fields) if row else None


def search_parts(
    conn: sqlite3.Connection, schema: dict[str, str], query: str, basic_only: bool, limit: int
) -> list[dict[str, Any]]:
    fields = [v for k, v in schema.items() if k != "table" and v]
    like = f"%{query}%"
    clauses = [f"({schema['mpn']} LIKE ? OR CAST({schema['lcsc']} AS TEXT) LIKE ?"]
    params: list[Any] = [like, like]
    if schema["description"]:
        clauses[0] += f" OR {schema['description']} LIKE ?"
        params.append(like)
    clauses[0] += ")"
    if basic_only:
        if schema["library_type"]:
            clauses.append(f"LOWER({schema['library_type']}) IN ('basic', 'preferred')")
        elif schema.get("basic"):
            clauses.append(f"CAST({schema['basic']} AS INTEGER) = 1")
    sql = f"SELECT {', '.join(fields)} FROM {schema['table']} WHERE {' AND '.join(clauses)} LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    return [row_to_dict(schema, r, fields) for r in rows]


def extract_numeric(text: str, kind: str) -> float | None:
    s = text.lower().replace("μ", "u")
    if kind == "cap":
        m = re.search(r"(\d+(?:\.\d+)?)\s*(pf|nf|uf)", s)
        return float(m.group(1)) * VALUE_UNITS[m.group(2)] if m else None
    if kind == "res":
        m = re.search(r"(\d+(?:\.\d+)?)\s*(mr|kohm|mohm|ohm|k|r|ω|m\b)", s)
        if not m:
            return None
        unit = m.group(2)
        if unit == "m":
            return float(m.group(1)) * 1e6
        return float(m.group(1)) * VALUE_UNITS[unit]
    if kind == "zener":
        m = re.search(r"bzt52c(\d+(?:v\d+)?)", s)
        if m:
            return float(m.group(1).replace("v", "."))
        m = re.search(r"(\d+(?:\.\d+)?)\s*v\b", s)
        return float(m.group(1)) if m else None
    return None


def normalize_package(text: str) -> tuple[str, int | None] | None:
    low = text.lower()
    if "through" in low or "axial" in low or "radial" in low or re.search(r"\btht\b", low):
        return ("tht", None)
    for canon, aliases in PACKAGE_SYNONYMS:
        for al in aliases:
            m = re.search(rf"(?:^|[^a-z0-9]){re.escape(al)}(?:[-_](\d+))?(?:$|[^a-z0-9])", low)
            if m:
                pins = int(m.group(1)) if m.group(1) else None
                return (canon, pins)
    for sz in SMD_SIZES:
        if re.search(rf"(?:^|[^0-9]){sz}(?:[^0-9]|$)", low):
            return (sz, None)
    return None


def packages_match(fp_pkg: tuple[str, int | None] | None, db_pkg: tuple[str, int | None] | None) -> bool:
    if not fp_pkg or not db_pkg:
        return True
    if fp_pkg[0] != db_pkg[0]:
        return False
    if fp_pkg[1] is not None and db_pkg[1] is not None and fp_pkg[1] != db_pkg[1]:
        return False
    return True


def check_semantics(
    row_num: int, comment: str, desig: str, footprint: str, part: dict[str, Any]
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    first_ref = desig.split()[0].split(",")[0].strip().upper()
    cat_desc = f"{part['category']} {part['description']} {part['mpn']}".lower()

    # Category checks
    if first_ref.startswith("C") and not first_ref.startswith("CN"):
        if any(w in cat_desc for w in ("mosfet", "transistor", "diode", "regulator")):
            findings.append({
                "severity": "FAIL", "code": "CATEGORY_MISMATCH", "row": row_num,
                "designator": desig, "lcsc": part["lcsc"],
                "expected": "capacitor", "actual": f"{part['category']} ({part['mpn']})",
                "message": f"Expected capacitor for {desig}, got {part['category']} ({part['mpn']}).",
            })
        exp_val = extract_numeric(comment, "cap")
        act_val = extract_numeric(part["description"], "cap")
        if exp_val and act_val and abs(exp_val - act_val) / max(exp_val, 1e-18) > 0.10:
            findings.append({
                "severity": "FAIL", "code": "VALUE_MISMATCH", "row": row_num,
                "designator": desig, "lcsc": part["lcsc"],
                "expected": comment, "actual": part["description"],
                "message": f"Capacitor value mismatch for {desig}: BOM='{comment}', DB='{part['description']}'.",
            })

    if first_ref.startswith("RT"):
        if "thermistor" not in cat_desc and "ntc" not in cat_desc:
            findings.append({
                "severity": "FAIL", "code": "CATEGORY_MISMATCH", "row": row_num,
                "designator": desig, "lcsc": part["lcsc"],
                "expected": "thermistor/NTC", "actual": f"{part['category']} ({part['mpn']})",
                "message": f"Expected NTC thermistor for {desig}, got {part['category']} ({part['mpn']}).",
            })
    elif first_ref.startswith("R"):
        exp_val = extract_numeric(comment, "res")
        act_val = extract_numeric(part["description"], "res")
        if exp_val and act_val and abs(exp_val - act_val) / max(exp_val, 1e-18) > 0.05:
            findings.append({
                "severity": "FAIL", "code": "VALUE_MISMATCH", "row": row_num,
                "designator": desig, "lcsc": part["lcsc"],
                "expected": comment, "actual": part["description"],
                "message": f"Resistor value mismatch for {desig}: BOM='{comment}', DB='{part['description']}'.",
            })

    if any(k in comment.lower() for k in ("bzt52", "mmsz", "1n47", "smaj", "smbj", "smcj", "esd3z", "pesd")):
        exp_v = extract_numeric(comment, "zener")
        act_v = extract_numeric(f"{part['mpn']} {part['description']}", "zener")
        if exp_v and act_v and abs(exp_v - act_v) > 0.3:
            findings.append({
                "severity": "FAIL", "code": "VALUE_MISMATCH", "row": row_num,
                "designator": desig, "lcsc": part["lcsc"],
                "expected": f"{exp_v}V", "actual": f"{act_v}V ({part['mpn']})",
                "message": f"Zener/TVS voltage mismatch for {desig}: BOM={exp_v}V, DB={act_v}V.",
            })

    # Package check using synonym families (e.g. SOIC-8 == SOP-8)
    exp_pkg = normalize_package(footprint)
    act_pkg = normalize_package(f"{part['package']} {part['description']}")
    if not packages_match(exp_pkg, act_pkg):
        exp_lbl = f"{exp_pkg[0].upper()}" + (f"-{exp_pkg[1]}" if exp_pkg and exp_pkg[1] else "") if exp_pkg else ""
        act_lbl = f"{act_pkg[0].upper()}" + (f"-{act_pkg[1]}" if act_pkg and act_pkg[1] else "") if act_pkg else ""
        findings.append({
            "severity": "FAIL", "code": "PACKAGE_MISMATCH", "row": row_num,
            "designator": desig, "lcsc": part["lcsc"],
            "expected": exp_lbl, "actual": act_lbl,
            "message": f"Package mismatch for {desig}: footprint expects {exp_lbl}, DB reports {act_lbl}.",
        })

    return findings


LCSC_FIELD_NAMES = ("LCSC", "LCSC Part", "LCSC Part #", "LCSC_Part", "Supplier Part", "JLCPCB", "JLC")


def export_kicad_bom(sch_path: Path, out_csv: Path) -> None:
    if shutil.which("kicad-cli") is None:
        raise RuntimeError("kicad-cli not found on PATH. Install KiCad 9/10 or pass --bom <BOM.csv> instead.")
    lcsc_csv = ",".join(LCSC_FIELD_NAMES)
    res = subprocess.run(
        [
            "kicad-cli",
            "sch",
            "export",
            "bom",
            "--output",
            str(out_csv),
            "--fields",
            f"Value,Reference,Footprint,{lcsc_csv},Manufacturer,Part No,MPN,JLCPCB_Type,QUANTITY",
            "--labels",
            f"Comment,Designator,Footprint,{lcsc_csv},Manufacturer,Part No,MPN,Type,Qty",
            "--group-by",
            f"Value,Footprint,{lcsc_csv}",
            "--exclude-dnp",
            "--ref-delimiter",
            ",",
            "--ref-range-delimiter",
            "",
            str(sch_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not out_csv.exists():
        raise RuntimeError(f"kicad-cli sch export bom failed: {res.stderr.strip() or res.stdout.strip()}")


def verify_bom(
    conn: sqlite3.Connection,
    schema: dict[str, str],
    bom_path: Path,
    out_bom: Path,
    out_audit: Path,
    min_stock: int,
    delimiter: str,
    source_label: str | None = None,
) -> int:
    with bom_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise RuntimeError(f"Empty BOM CSV: {bom_path}")
        lower_map = {k.strip().lower(): k for k in reader.fieldnames}
        comment_col = lower_map.get("comment") or lower_map.get("value")
        desig_col = lower_map.get("designator") or lower_map.get("reference")
        fp_col = lower_map.get("footprint")
        lcsc_cols = [lower_map[k] for k in ("lcsc part #", "lcsc", "lcsc part", "lcsc_part", "supplier part", "jlcpcb", "jlc") if k in lower_map]
        if not (comment_col and desig_col and lcsc_cols):
            raise RuntimeError(f"BOM missing required columns (Comment, Designator, LCSC Part #): {reader.fieldnames}")
        rows = list(reader)

    findings: list[dict[str, Any]] = []
    verified_rows: list[dict[str, Any]] = []
    seen_desigs: set[str] = set()
    pass_count = 0

    for idx, row in enumerate(rows, start=2):
        comment = (row.get(comment_col) or "").strip()
        raw_desig = (row.get(desig_col) or "").strip()
        footprint = (row.get(fp_col) or "").strip() if fp_col else ""
        lcsc = next(((row.get(c) or "").strip() for c in lcsc_cols if (row.get(c) or "").strip()), "")
        desig_list = [d for d in re.split(r"[\s,]+", raw_desig) if d]
        norm_desig = delimiter.join(desig_list)

        row_fails = 0
        for d in desig_list:
            if d in seen_desigs:
                findings.append({
                    "severity": "FAIL", "code": "DUPLICATE_DESIGNATOR", "row": idx,
                    "designator": d, "lcsc": lcsc, "expected": "unique", "actual": "duplicate",
                    "message": f"Duplicate designator '{d}' found in BOM row {idx}.",
                })
                row_fails += 1
            seen_desigs.add(d)

        if not lcsc and _is_exempt_row(desig_list, footprint, comment):
            pass_count += 1
            verified_rows.append({
                "Comment": comment, "Designator": norm_desig, "Footprint": footprint,
                "LCSC": "", "Manufacturer": "", "Part No": "", "JLCPCB_Type": "",
                "Stock": 0, "Datasheet_URL": "", "Qty": len(desig_list), "Status": "EXEMPT",
            })
            continue

        if lcsc.upper() in EXTERNAL_TOKENS:
            findings.append({
                "severity": "WARN", "code": "EXTERNAL_SOURCED", "row": idx,
                "designator": norm_desig, "lcsc": lcsc.upper(),
                "expected": "LCSC C-number", "actual": lcsc.upper(),
                "message": f"Row {idx} ({norm_desig}) marked as external/hand-soldered sourcing ({lcsc.upper()}).",
            })
            pass_count += 1
            verified_rows.append({
                "Comment": comment, "Designator": norm_desig, "Footprint": footprint,
                "LCSC": lcsc.upper(), "Manufacturer": "", "Part No": "", "JLCPCB_Type": "External",
                "Stock": 0, "Datasheet_URL": "", "Qty": len(desig_list), "Status": "EXTERNAL",
            })
            continue

        if not lcsc or lcsc.upper() in ("TBD", "TODO", "N/A"):
            findings.append({
                "severity": "FAIL", "code": "TBD_UNRESOLVED", "row": idx,
                "designator": norm_desig, "lcsc": lcsc or "EMPTY",
                "expected": "valid LCSC C-number", "actual": lcsc or "EMPTY",
                "message": f"Unresolved LCSC part number on row {idx} ({comment}).",
            })
            row_fails += 1
            verified_rows.append({
                "Comment": comment, "Designator": norm_desig, "Footprint": footprint,
                "LCSC": lcsc, "Manufacturer": "", "Part No": "", "JLCPCB_Type": "",
                "Stock": 0, "Datasheet_URL": "", "Qty": len(desig_list), "Status": "FAIL",
            })
            continue

        part = query_by_lcsc(conn, schema, lcsc)
        if part is None:
            findings.append({
                "severity": "FAIL", "code": "NOT_FOUND", "row": idx,
                "designator": norm_desig, "lcsc": lcsc,
                "expected": "present in SQLite DB", "actual": "missing",
                "message": f"LCSC part '{lcsc}' not found in database.",
            })
            row_fails += 1
            verified_rows.append({
                "Comment": comment, "Designator": norm_desig, "Footprint": footprint,
                "LCSC": lcsc, "Manufacturer": "", "Part No": "", "JLCPCB_Type": "",
                "Stock": 0, "Datasheet_URL": "", "Qty": len(desig_list), "Status": "FAIL",
            })
            continue

        if part["stock"] <= 0:
            findings.append({
                "severity": "FAIL", "code": "OUT_OF_STOCK", "row": idx,
                "designator": norm_desig, "lcsc": lcsc,
                "expected": f">={min_stock}", "actual": "0",
                "message": f"{lcsc} ({part['mpn']}) has 0 stock.",
            })
            row_fails += 1
        elif part["stock"] < min_stock:
            findings.append({
                "severity": "WARN", "code": "LOW_STOCK", "row": idx,
                "designator": norm_desig, "lcsc": lcsc,
                "expected": f">={min_stock}", "actual": str(part["stock"]),
                "message": f"{lcsc} ({part['mpn']}) has low stock ({part['stock']} < {min_stock}).",
            })

        sem_findings = check_semantics(idx, comment, raw_desig, footprint, part)
        findings.extend(sem_findings)
        row_fails += sum(1 for f in sem_findings if f["severity"] == "FAIL")

        if row_fails == 0:
            pass_count += 1
        verified_rows.append({
            "Comment": comment, "Designator": norm_desig, "Footprint": footprint,
            "LCSC": part["lcsc"], "Manufacturer": part["manufacturer"], "Part No": part["mpn"],
            "JLCPCB_Type": part["library_type"], "Stock": part["stock"],
            "Datasheet_URL": part["datasheet_url"], "Qty": len(desig_list),
            "Status": "PASS" if row_fails == 0 else "FAIL",
        })

    out_bom.parent.mkdir(parents=True, exist_ok=True)
    with out_bom.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=["Comment", "Designator", "Footprint", "LCSC", "Manufacturer", "Part No", "JLCPCB_Type", "Stock", "Datasheet_URL", "Qty", "Status"],
        )
        w.writeheader()
        w.writerows(verified_rows)

    fail_count = sum(1 for f in findings if f["severity"] == "FAIL")
    warn_count = sum(1 for f in findings if f["severity"] == "WARN")
    audit = {
        "schema_version": "1.0",
        "db_path": str(bom_path.parent) if False else str(conn.execute("PRAGMA database_list").fetchone()[2]),
        "bom_path": source_label or str(bom_path),
        "summary": {
            "total_rows": len(rows),
            "pass_count": pass_count,
            "warn_count": warn_count,
            "fail_count": fail_count,
        },
        "findings": findings,
    }
    out_audit.parent.mkdir(parents=True, exist_ok=True)
    out_audit.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit["summary"], indent=2))
    return 0 if fail_count == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify LCSC parts and BOMs against local SQLite DB")
    parser.add_argument("--db", default=None, help="Path to local JLCPCB/LCSC SQLite database (auto-discovers ~/.konnect/jlcpcb.db if omitted)")
    parser.add_argument("--lookup", nargs="+", help="One or more LCSC C-numbers to look up")
    parser.add_argument("--search", help="Keyword search against MPN, LCSC, and description")
    parser.add_argument("--basic-only", action="store_true", help="Filter search to Basic/Preferred parts")
    parser.add_argument("--limit", type=int, default=10, help="Max search results")
    parser.add_argument("--bom", help="Input BOM CSV path to verify")
    parser.add_argument("--sch", help="Root .kicad_sch path to scan read-only via kicad-cli sch export bom")
    parser.add_argument("--out-bom", default="bom-verified.csv", help="Output verified BOM CSV path")
    parser.add_argument("--out-audit", default="lcsc-audit.json", help="Output audit JSON path")
    parser.add_argument("--min-stock", type=int, default=50, help="Minimum stock warning threshold")
    parser.add_argument("--delimiter", default=",", help="Designator delimiter for output BOM")
    args = parser.parse_args()

    db_path = Path(args.db) if args.db else _discover_default_db()
    if db_path is None or not db_path.exists():
        print(
            "ERROR: SQLite DB not found. Pass --db <path> or install a local JLCPCB database at ~/.konnect/jlcpcb.db",
            file=sys.stderr,
        )
        return 1

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        schema = detect_schema(conn)
        if args.lookup:
            out = {c: query_by_lcsc(conn, schema, c) for c in args.lookup}
            print(json.dumps(out, indent=2))
            return 0 if all(v is not None for v in out.values()) else 1
        if args.search:
            print(json.dumps(search_parts(conn, schema, args.search, args.basic_only, args.limit), indent=2))
            return 0
        if args.sch:
            sch_path = Path(args.sch)
            if not sch_path.exists():
                print(f"ERROR: schematic not found: {sch_path}", file=sys.stderr)
                return 1
            with tempfile.TemporaryDirectory(prefix="pcb_lcsc_bom_") as tmp:
                exported = Path(tmp) / "exported_bom.csv"
                export_kicad_bom(sch_path, exported)
                return verify_bom(
                    conn, schema, exported, Path(args.out_bom), Path(args.out_audit),
                    args.min_stock, args.delimiter, source_label=str(sch_path),
                )
        if args.bom:
            return verify_bom(
                conn, schema, Path(args.bom), Path(args.out_bom), Path(args.out_audit), args.min_stock, args.delimiter
            )
        parser.error("Provide one of --lookup, --search, --sch, or --bom")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

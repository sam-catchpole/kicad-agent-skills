#!/usr/bin/env python3
"""Order-independent datasheet PDF fetcher/stager for pcb-datasheet-ingest.

Resolution cascade (stops at the first valid PDF with `%PDF-` magic bytes):
  1. Already staged at <components_dir>/<MPN>/<MPN>.pdf (unless --force)
  2. Explicit --local-pdf or matching PDF inside --local-dir (default: datasheets/)
  3. Optional --bom (bom-verified.csv) datasheet_url column
  4. Optional local JLCPCB/LCSC SQLite DB (~/.konnect/jlcpcb.db, ~/.cache/pcb-suite/jlcpcb-parts.db, or .cache/jlcpcb-parts.db)
  5. Explicit --url (user-supplied or official vendor URL)
  6. Otherwise exits non-zero with status="manual_download_required"
"""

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
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_DB_CANDIDATES = (
    Path.home() / ".konnect" / "jlcpcb.db",
    Path.home() / ".cache" / "pcb-suite" / "jlcpcb-parts.db",
    Path(".cache") / "jlcpcb-parts.db",
)


def is_valid_pdf(path: Path) -> bool:
    if not path.exists() or path.stat().st_size < 5:
        return False
    with path.open("rb") as fh:
        return fh.read(5) == b"%PDF-"


def match_names(mpn: str, aliases: list[str]) -> list[str]:
    names = [mpn] + aliases
    seen: set[str] = set()
    out: list[str] = []
    for n in names:
        key = n.strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def find_local_pdf(local_dir: Path, names: list[str]) -> Path | None:
    if not local_dir.exists():
        return None
    pdfs = sorted(local_dir.glob("*.pdf"))
    for name in names:
        for pdf in pdfs:
            stem = pdf.stem.lower()
            if stem == name or stem.startswith(name + " ") or stem.startswith(name + "-") or stem.startswith(name + "_"):
                if is_valid_pdf(pdf):
                    return pdf
    return None


def find_url_in_bom(bom_path: Path, names: list[str]) -> str | None:
    if not bom_path.exists():
        return None
    with bom_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            return None
        lower_map = {k.strip().lower(): k for k in reader.fieldnames}
        mpn_col = lower_map.get("mpn") or lower_map.get("part no") or lower_map.get("comment")
        url_col = lower_map.get("datasheet_url") or lower_map.get("datasheet")
        if not mpn_col or not url_col:
            return None
        for row in reader:
            val = (row.get(mpn_col) or "").strip().lower()
            url = (row.get(url_col) or "").strip()
            if val in names and (url.startswith("http://") or url.startswith("https://")):
                return url
    return None


def find_url_in_sqlite(db_paths: list[Path], names: list[str]) -> str | None:
    for db_path in db_paths:
        if not db_path.exists():
            continue
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [r[0] for r in cur.fetchall()]
            for table in tables:
                cur.execute(f"PRAGMA table_info({table})")
                cols = {r[1].lower(): r[1] for r in cur.fetchall()}
                mpn_col = cols.get("mfr_part") or cols.get("mpn") or cols.get("manufacturer_part") or cols.get("mfr.part")
                ds_col = cols.get("datasheet") or cols.get("datasheet_url")
                if not mpn_col or not ds_col:
                    continue
                for name in names:
                    cur.execute(
                        f"SELECT {ds_col} FROM {table} WHERE LOWER({mpn_col}) = ? LIMIT 1",
                        (name,),
                    )
                    row = cur.fetchone()
                    if row and row[0] and str(row[0]).startswith(("http://", "https://")):
                        conn.close()
                        return str(row[0]).strip()
            conn.close()
        except sqlite3.Error:
            continue
    return None


def download_pdf(url: str, target_path: Path, timeout_s: int = 30) -> tuple[bool, str]:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(".pdf.part")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; pcb-datasheet-ingest/0.1)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            content = resp.read()
        if not content.startswith(b"%PDF-"):
            return False, "Downloaded response is not a valid PDF (missing %PDF- header; likely HTML/bot wall)."
        tmp_path.write_bytes(content)
        tmp_path.replace(target_path)
        return True, "downloaded"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}: {exc.reason}"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def emit(payload: dict, code: int) -> int:
    print(json.dumps(payload, indent=2))
    return code


def is_generic_passive(ref: str) -> bool:
    u = ref.strip().upper()
    if u.startswith(("RT", "CN")):
        return False
    return bool(
        re.match(r"^(R|C|TP|FID|H|MH|MP|LOGO|G|NT|JP|SB)\d*$", u)
        or re.match(r"^(R|C|TP|FID|H|MH|MP|G|NT|JP|SB)\d", u)
        or re.match(r"^(R_|C_|TP_)", u)
    )


def load_ingested_names(comp_dir: Path) -> set[str]:
    names: set[str] = set()
    summary_csv = comp_dir / "_index" / "ic_summary.csv"
    if summary_csv.exists():
        with summary_csv.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                if row.get("mpn"):
                    names.add(row["mpn"].strip().lower())
                for alias in row.get("aliases", "").split("|"):
                    if alias.strip():
                        names.add(alias.strip().lower())
    for jf in comp_dir.glob("*/datasheet.json"):
        if jf.parent.name == "_index":
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
            if data.get("mpn"):
                names.add(str(data["mpn"]).strip().lower())
            for alias in data.get("aliases", []):
                names.add(str(alias).strip().lower())
        except Exception:  # noqa: BLE001
            continue
    return names


def scan_schematic(sch_path: Path, comp_dir: Path, include_passives: bool) -> tuple[dict, int]:
    if not sch_path.exists():
        return {"error": f"Schematic not found: {sch_path}"}, 1
    if shutil.which("kicad-cli") is None:
        return {"error": "kicad-cli not found on PATH. Install KiCad 9/10 to use --scan-sch."}, 1

    with tempfile.TemporaryDirectory(prefix="pcb_ingest_scan_") as tmp:
        out_csv = Path(tmp) / "sch_bom.csv"
        res = subprocess.run(
            [
                "kicad-cli",
                "sch",
                "export",
                "bom",
                "--output",
                str(out_csv),
                "--fields",
                "Reference,Value,Part No,MPN,MFR_PN,PartNumber,Footprint,LCSC,Datasheet",
                "--labels",
                "Reference,Value,Part No,MPN,MFR_PN,PartNumber,Footprint,LCSC,Datasheet",
                "--group-by",
                "Value,Part No,Footprint",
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
            return {"error": f"kicad-cli failed: {res.stderr.strip() or res.stdout.strip()}"}, 1

        ingested = load_ingested_names(comp_dir)
        already: list[dict] = []
        missing: list[dict] = []
        skipped_passives = 0

        with out_csv.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                refs = [r.strip() for r in (row.get("Reference") or "").split(",") if r.strip()]
                if not include_passives and refs and all(is_generic_passive(r) for r in refs):
                    skipped_passives += len(refs)
                    continue
                part_no = (
                    (row.get("Part No") or "").strip()
                    or (row.get("MPN") or "").strip()
                    or (row.get("MFR_PN") or "").strip()
                    or (row.get("PartNumber") or "").strip()
                )
                value = (row.get("Value") or "").strip()
                mpn = part_no or value
                ds = (row.get("Datasheet") or "").strip()
                ds_url = ds if ds.startswith(("http://", "https://")) else None
                entry = {
                    "mpn": mpn,
                    "refs": refs,
                    "footprint": (row.get("Footprint") or "").strip(),
                    "lcsc": (row.get("LCSC") or "").strip(),
                    "datasheet_url": ds_url,
                }
                if mpn.lower() in ingested or value.lower() in ingested:
                    already.append(entry)
                else:
                    missing.append(entry)

    return {
        "schematic": str(sch_path),
        "already_ingested": already,
        "missing": missing,
        "skipped_passives": skipped_passives,
    }, 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch or stage <components_dir>/<MPN>/<MPN>.pdf")
    parser.add_argument("--mpn", help="Exact target MPN (required unless --scan-sch is used)")
    parser.add_argument("--scan-sch", help="Scan a root .kicad_sch read-only to list ingested vs missing parts")
    parser.add_argument("--include-passives", action="store_true", help="Include generic R/C/TP/FID/H parts in --scan-sch")
    parser.add_argument("--alias", action="append", default=[], help="Optional alias (base MPN); repeatable")
    parser.add_argument("--components-dir", default="components", help="Root components directory")
    parser.add_argument("--local-pdf", help="Explicit local PDF file path to copy and rename")
    parser.add_argument("--local-dir", default="datasheets", help="Optional local PDF cache folder")
    parser.add_argument("--bom", default="bom-verified.csv", help="Optional BOM CSV with datasheet_url column")
    parser.add_argument("--db", action="append", default=[], help="Optional JLCPCB SQLite DB path(s)")
    parser.add_argument("--url", help="Explicit direct vendor PDF URL")
    parser.add_argument("--force", action="store_true", help="Overwrite an already staged PDF")
    args = parser.parse_args()

    comp_dir = Path(args.components_dir)
    if args.scan_sch:
        payload, code = scan_schematic(Path(args.scan_sch), comp_dir, args.include_passives)
        return emit(payload, code)
    if not args.mpn:
        parser.error("Provide either --mpn <MPN> or --scan-sch <root.kicad_sch>")
    target = comp_dir / args.mpn / f"{args.mpn}.pdf"
    names = match_names(args.mpn, args.alias)

    # 1. Already staged
    if not args.force and is_valid_pdf(target):
        return emit(
            {"status": "already_present", "file": str(target).replace("\\", "/"), "url": args.url},
            0,
        )

    # 2. Explicit local PDF or local datasheets/ folder
    if args.local_pdf:
        src = Path(args.local_pdf)
        if is_valid_pdf(src):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
            return emit(
                {"status": "copied_local", "source": str(src), "file": str(target).replace("\\", "/"), "url": args.url},
                0,
            )
        return emit(
            {
                "status": "manual_download_required",
                "target_path": str(target).replace("\\", "/"),
                "url": args.url,
                "reason": f"Provided --local-pdf is missing or not a valid PDF: {src}",
            },
            1,
        )

    local_match = find_local_pdf(Path(args.local_dir), names)
    if local_match:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local_match, target)
        return emit(
            {"status": "copied_local", "source": str(local_match), "file": str(target).replace("\\", "/"), "url": args.url},
            0,
        )

    # 3-5. Optional BOM URL -> optional local SQLite DB URL -> explicit --url
    candidates: list[tuple[str, str]] = []
    bom_url = find_url_in_bom(Path(args.bom), names)
    if bom_url:
        candidates.append(("bom_csv", bom_url))

    db_paths = [Path(p) for p in args.db] if args.db else list(DEFAULT_DB_CANDIDATES)
    db_url = find_url_in_sqlite(db_paths, names)
    if db_url and db_url not in {u for _, u in candidates}:
        candidates.append(("sqlite_db", db_url))

    if args.url and args.url not in {u for _, u in candidates}:
        candidates.append(("explicit_url", args.url))

    last_error = "No local PDF or datasheet URL found."
    last_url = None
    for origin, url in candidates:
        last_url = url
        ok, msg = download_pdf(url, target)
        if ok:
            return emit(
                {
                    "status": "downloaded",
                    "origin": origin,
                    "url": url,
                    "file": str(target).replace("\\", "/"),
                },
                0,
            )
        last_error = f"{origin} ({url}): {msg}"

    return emit(
        {
            "status": "manual_download_required",
            "target_path": str(target).replace("\\", "/"),
            "url": last_url,
            "reason": last_error,
        },
        1,
    )


if __name__ == "__main__":
    raise SystemExit(main())

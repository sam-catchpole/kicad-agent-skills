#!/usr/bin/env python3
"""Low-token CLI lookup against components/_index/ CSV tables."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def main() -> int:
    parser = argparse.ArgumentParser(description="Query compiled component datasheet CSV indexes")
    parser.add_argument("--components-dir", default="components", help="Root components directory")
    parser.add_argument("--mpn", help="Exact MPN to display")
    parser.add_argument("--list", action="store_true", help="List all indexed MPNs")
    args = parser.parse_args()

    index_dir = Path(args.components_dir) / "_index"
    summary_path = index_dir / "ic_summary.csv"
    pinouts_path = index_dir / "pinouts.csv"
    if not summary_path.exists() or not pinouts_path.exists():
        print(f"ERROR: index CSVs missing in {index_dir}. Run validate_and_index.py first.", file=sys.stderr)
        return 1

    summaries = read_csv(summary_path)
    if args.list:
        for row in summaries:
            print(f"{row['mpn']} ({row['package']}, {row['pin_count']} pins, verified={row['human_verified']})")
        return 0

    if not args.mpn:
        parser.error("Provide --mpn <MPN> or --list")

    target = args.mpn.lower()
    match = []
    for r in summaries:
        aliases = [a.strip().lower() for a in r.get("aliases", "").split("|") if a.strip()]
        if r["mpn"].lower() == target or target in aliases:
            match.append(r)
    if not match:
        print(f"ERROR: MPN '{args.mpn}' not found in {summary_path}", file=sys.stderr)
        return 1

    s = match[0]
    print(f"# {s['mpn']} | {s['manufacturer']} | {s['package']} ({s['package_variant']}) | {s['pin_count']} pins")
    print(f"ep_rule={s['ep_rule']} vin_max_v={s['vin_max_v']} uvlo_v={s['uvlo_v']} xcheck={s['cross_check']} link={s['datasheet_link']}")
    if s["quirks"]:
        print(f"quirks: {s['quirks']}")
    print("pin,name,dir,abs_max_v,required_ext,pdf_page")
    for p in read_csv(pinouts_path):
        if p["mpn"].lower() == s["mpn"].lower():
            print(f"{p['pin']},{p['name']},{p['dir']},{p['abs_max_v']},{p['required_ext']},{p['pdf_page']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

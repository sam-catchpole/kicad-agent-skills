#!/usr/bin/env python3
"""Check JLCPCB/LCSC SQLite DB presence/freshness and update CDFER fallback cache."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.request
from pathlib import Path

KONNECT_DB = Path.home() / ".konnect" / "jlcpcb.db"
CDFER_DB = Path.home() / ".cache" / "pcb-suite" / "jlcpcb-parts.db"
CDFER_META = Path.home() / ".cache" / "pcb-suite" / "db_meta.json"
LEGACY_LOCAL_CDFER_DB = Path(".cache") / "jlcpcb-parts.db"
CDFER_DEFAULT_URL = (
    "https://github.com/CDFER/jlcpcb-parts-database/releases/latest/download/cache.sqlite3"
)


def file_age_days(path: Path) -> float:
    mtime = dt.datetime.fromtimestamp(path.stat().st_mtime, tz=dt.timezone.utc)
    now = dt.datetime.now(tz=dt.timezone.utc)
    return round((now - mtime).total_seconds() / 86400.0, 2)


def find_db(explicit_db: str | None) -> tuple[Path | None, str]:
    if explicit_db:
        p = Path(explicit_db)
        return (p if p.exists() else None), "explicit"
    if KONNECT_DB.exists():
        return KONNECT_DB, "konnect_mcp"
    if CDFER_DB.exists():
        return CDFER_DB, "cdfer"
    if LEGACY_LOCAL_CDFER_DB.exists():
        return LEGACY_LOCAL_CDFER_DB, "cdfer_local"
    return None, "missing"


def load_meta(meta_path: Path) -> dict:
    if not meta_path.exists():
        return {}
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def status_payload(db_path: Path | None, backend: str, ttl_days: float, meta_path: Path) -> dict:
    if db_path is None or not db_path.exists():
        return {
            "exists": False,
            "backend": "missing",
            "db_path": None,
            "age_days": None,
            "ttl_days": ttl_days,
            "is_stale": True,
            "action_required": "Ask user to install Konnect-EDA MCP or run --update-cdfer fallback.",
        }
    meta = load_meta(meta_path)
    age_days: float
    if meta.get("downloaded_at"):
        try:
            dl = dt.datetime.fromisoformat(meta["downloaded_at"])
            if dl.tzinfo is None:
                dl = dl.replace(tzinfo=dt.timezone.utc)
            age_days = round((dt.datetime.now(tz=dt.timezone.utc) - dl).total_seconds() / 86400.0, 2)
        except ValueError:
            age_days = file_age_days(db_path)
    else:
        age_days = file_age_days(db_path)

    return {
        "exists": True,
        "backend": backend,
        "db_path": str(db_path),
        "size_mb": round(db_path.stat().st_size / (1024 * 1024), 2),
        "age_days": age_days,
        "ttl_days": ttl_days,
        "is_stale": age_days > ttl_days,
        "etag": meta.get("etag"),
        "last_modified": meta.get("last_modified"),
    }


def update_cdfer(url: str, db_path: Path, meta_path: Path, force: bool) -> int:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    meta = load_meta(meta_path)

    head_req = urllib.request.Request(
        url, method="HEAD", headers={"User-Agent": "pcb-lcsc-verify/0.1"}
    )
    etag = None
    last_modified = None
    try:
        with urllib.request.urlopen(head_req, timeout=20) as resp:
            etag = resp.headers.get("ETag")
            last_modified = resp.headers.get("Last-Modified")
    except Exception:  # noqa: BLE001
        pass

    if (
        not force
        and db_path.exists()
        and ((etag and etag == meta.get("etag")) or (last_modified and last_modified == meta.get("last_modified")))
    ):
        print(json.dumps({"status": "up_to_date", "db_path": str(db_path), "etag": etag}, indent=2))
        return 0

    tmp = db_path.with_suffix(".db.part")
    req = urllib.request.Request(url, headers={"User-Agent": "pcb-lcsc-verify/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            first_chunk = resp.read(16)
            if first_chunk != b"SQLite format 3\x00":
                print(
                    json.dumps({"status": "error", "reason": "Downloaded file is not a valid SQLite 3 database."}),
                    file=sys.stderr,
                )
                return 1
            with tmp.open("wb") as fh:
                fh.write(first_chunk)
                while True:
                    buf = resp.read(1024 * 1024)
                    if not buf:
                        break
                    fh.write(buf)
            etag = resp.headers.get("ETag") or etag
            last_modified = resp.headers.get("Last-Modified") or last_modified
        tmp.replace(db_path)
    except Exception as exc:  # noqa: BLE001
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        print(json.dumps({"status": "error", "reason": str(exc)}), file=sys.stderr)
        return 1

    new_meta = {
        "source_url": url,
        "etag": etag,
        "last_modified": last_modified,
        "downloaded_at": dt.datetime.now(tz=dt.timezone.utc).isoformat(),
    }
    meta_path.write_text(json.dumps(new_meta, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "updated", "db_path": str(db_path), **new_meta}, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage local JLCPCB/LCSC SQLite database")
    parser.add_argument("--status", action="store_true", help="Report DB presence and freshness")
    parser.add_argument("--db", help="Explicit SQLite DB path")
    parser.add_argument("--meta", help="Optional db_meta.json path")
    parser.add_argument("--ttl-days", type=float, default=7.0, help="Freshness threshold in days")
    parser.add_argument("--update-cdfer", action="store_true", help="Download/refresh CDFER fallback SQLite DB")
    parser.add_argument("--url", default=CDFER_DEFAULT_URL, help="Override CDFER download URL")
    parser.add_argument("--force", action="store_true", help="Force re-download even if ETag matches")
    args = parser.parse_args()

    if args.update_cdfer:
        out_db = Path(args.db) if args.db else CDFER_DB
        out_meta = Path(args.meta) if args.meta else out_db.parent / "db_meta.json"
        return update_cdfer(args.url, out_db, out_meta, args.force)

    db_path, backend = find_db(args.db)
    meta_path = Path(args.meta) if args.meta else (db_path.parent / "db_meta.json" if db_path else CDFER_META)
    payload = status_payload(db_path, backend, args.ttl_days, meta_path)
    print(json.dumps(payload, indent=2))
    return 0 if payload["exists"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

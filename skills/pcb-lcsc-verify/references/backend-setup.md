# LCSC / JLCPCB Database Backend Setup

Read this reference only when the local JLCPCB/LCSC SQLite database is missing or stale.

## Backend 1 — Konnect-EDA MCP (Preferred if Installed)
- **Database path:** `~/.konnect/jlcpcb.db` (user-global, shared across all projects and programs)
- **Refresh tool:** `download_jlcpcb_database` (provided by Konnect-EDA / KiCad MCP server)
- **Setup:** Always preview `bash <skill_dir>/scripts/install_konnect_mcp.sh --dry-run` before running any install command. Only configure MCP after explicit user approval, then reload MCP servers.

## Backend 2 — `CDFER/jlcpcb-parts-database` (Portable Fallback)
- **Database path:** `~/.cache/pcb-suite/jlcpcb-parts.db` (user-global shared cache; kept separate from `~/.konnect/jlcpcb.db` so the two schemas never collide; legacy project-local `.cache/jlcpcb-parts.db` is still auto-detected if present)
- **Sidecar metadata:** `~/.cache/pcb-suite/db_meta.json` (`source_url`, `etag`, `last_modified`, `downloaded_at`)
- **Update cadence:** Rebuilt daily upstream at 06:00 UTC from `yaqwsx/jlcparts` (filters out parts with `< 5` stock).
- **Check / refresh command:** `python3 <skill_dir>/scripts/lcsc_db.py --update-cdfer`

## Freshness TTL Policy
- **During schematic capture / part selection:** `7` days (`lcsc_db_ttl_days: 7`).
- **Right before placing a PCBA order:** `1` day (`--ttl-days 1`).

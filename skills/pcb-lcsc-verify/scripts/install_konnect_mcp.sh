#!/usr/bin/env bash
# Transparent Konnect-EDA MCP installer helper for pcb-lcsc-verify.
# Defaults to --dry-run so it never modifies host configs without explicit approval.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

MODE="dry-run"
if [[ "${1:-}" == "--apply" ]]; then
  MODE="apply"
elif [[ "${1:-}" == "--dry-run" || -z "${1:-}" ]]; then
  MODE="dry-run"
else
  echo "Usage: $0 [--dry-run | --apply]" >&2
  exit 1
fi

echo "=== Konnect-EDA MCP Setup (${MODE}) ==="
echo "Upstream repository: https://github.com/Orchis-ai-LLC/Konnect-EDA"
echo "Local DB location:   ${HOME}/.konnect/jlcpcb.db"
echo "After setup, run MCP tool: download_jlcpcb_database"
echo ""

if [[ "${MODE}" == "dry-run" ]]; then
  echo "Dry-run preview only — no changes were made."
  echo "If you want to install Konnect-EDA MCP:"
  echo "  1. Re-run with --apply (or install manually from the repo above)."
  echo "  2. Add the Konnect-EDA server entry to your agent's MCP config (Antigravity mcp_config.json, Claude Code .mcp.json / claude mcp add, or Codex ~/.codex/config.toml)."
  echo "  3. Reload MCP servers and run download_jlcpcb_database."
  echo "Or decline and use the portable fallback:"
  echo "  python3 \"${SCRIPT_DIR}/lcsc_db.py\" --update-cdfer"
  exit 0
fi

if ! command -v git >/dev/null 2>&1; then
  echo "ERROR: git is required for Konnect-EDA setup." >&2
  exit 1
fi

TARGET_DIR="${HOME}/.local/share/konnect-eda"
if [[ -d "${TARGET_DIR}" ]]; then
  echo "Directory already exists: ${TARGET_DIR} (leaving untouched)."
else
  echo "Cloning Konnect-EDA into ${TARGET_DIR} ..."
  git clone --depth 1 https://github.com/Orchis-ai-LLC/Konnect-EDA.git "${TARGET_DIR}"
fi

echo ""
echo "Next manual steps:"
echo "  1. Follow ${TARGET_DIR}/README.md to install dependencies."
echo "  2. Register the MCP server in your agent's MCP config and reload MCP."
echo "  3. Call download_jlcpcb_database to populate ${HOME}/.konnect/jlcpcb.db."

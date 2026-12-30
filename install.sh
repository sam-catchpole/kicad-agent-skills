#!/usr/bin/env bash
# Cross-agent installer for kicad-agent-skills (Antigravity, Claude Code, Codex).
# Defaults to --dry-run; pass --apply to copy files into your KiCad project.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET=""
PROJECT=""
APPLY=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      TARGET="${2:-}"
      shift 2
      ;;
    --project)
      PROJECT="${2:-}"
      shift 2
      ;;
    --apply)
      APPLY=1
      shift
      ;;
    --dry-run)
      APPLY=0
      shift
      ;;
    -h|--help)
      echo "Usage: $0 --target antigravity|claude|codex|all --project <path> [--dry-run | --apply]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      echo "Usage: $0 --target antigravity|claude|codex|all --project <path> [--dry-run | --apply]" >&2
      exit 1
      ;;
  esac
done

if [[ -z "$TARGET" || -z "$PROJECT" ]]; then
  echo "ERROR: Both --target and --project are required." >&2
  echo "Usage: $0 --target antigravity|claude|codex|all --project <path> [--dry-run | --apply]" >&2
  exit 1
fi

case "$TARGET" in
  antigravity|claude|codex|all) ;;
  *)
    echo "ERROR: Invalid --target '$TARGET' (expected antigravity, claude, codex, or all)." >&2
    exit 1
    ;;
esac

SKILLS_DIR="${REPO_DIR}/skills"
RULE_FILE="${REPO_DIR}/rules/pcb-invariants.md"
CONFIG_TPL="${REPO_DIR}/templates/pcb-suite.config.template.json"

copy_skills() {
  local dest="$1"
  echo "  Skills -> ${dest}/"
  if [[ "$APPLY" -eq 1 ]]; then
    mkdir -p "$dest"
    for s in "${SKILLS_DIR}"/*; do
      [[ -d "$s" ]] || continue
      local name
      name="$(basename "$s")"
      rm -rf "${dest:?}/${name}"
      cp -R "$s" "${dest}/${name}"
    done
  fi
}

install_antigravity() {
  echo "[Antigravity]"
  copy_skills "${PROJECT}/.agents/skills"
  echo "  Rules  -> ${PROJECT}/.agents/rules/pcb-invariants.md"
  if [[ "$APPLY" -eq 1 ]]; then
    mkdir -p "${PROJECT}/.agents/rules"
    cp "$RULE_FILE" "${PROJECT}/.agents/rules/pcb-invariants.md"
  fi
}

install_codex() {
  echo "[OpenAI Codex]"
  copy_skills "${PROJECT}/.agents/skills"
  echo "  Rules  -> ${PROJECT}/AGENTS.md (idempotent block)"
  if [[ "$APPLY" -eq 1 ]]; then
    mkdir -p "$PROJECT"
    python3 - "$RULE_FILE" "${PROJECT}/AGENTS.md" <<'PY'
import pathlib, re, sys
rule = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8").strip()
agents_path = pathlib.Path(sys.argv[2])
start = "<!-- BEGIN kicad-agent-skills:pcb-invariants -->"
end = "<!-- END kicad-agent-skills:pcb-invariants -->"
block = f"{start}\n{rule}\n{end}\n"
if agents_path.exists():
    cur = agents_path.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end) + r"\n?", re.S)
    if pattern.search(cur):
        new = pattern.sub(block, cur)
    else:
        sep = "\n\n" if cur.strip() else ""
        new = cur.rstrip() + sep + block
else:
    new = block
agents_path.write_text(new, encoding="utf-8")
PY
  fi
}

install_claude() {
  echo "[Claude Code]"
  copy_skills "${PROJECT}/.claude/skills"
  echo "  Rules  -> ${PROJECT}/.claude/rules/pcb-invariants.md"
  echo "  Note:  Older Claude Code versions can reference .claude/rules/pcb-invariants.md from CLAUDE.md."
  if [[ "$APPLY" -eq 1 ]]; then
    mkdir -p "${PROJECT}/.claude/rules"
    cp "$RULE_FILE" "${PROJECT}/.claude/rules/pcb-invariants.md"
  fi
}

echo "=== kicad-agent-skills installer ($( [[ "$APPLY" -eq 1 ]] && echo APPLY || echo DRY-RUN )) ==="
echo "Target:  ${TARGET}"
echo "Project: ${PROJECT}"
echo ""

case "$TARGET" in
  antigravity) install_antigravity ;;
  codex)       install_codex ;;
  claude)      install_claude ;;
  all)
    install_antigravity
    install_codex
    install_claude
    ;;
esac

if [[ -f "${PROJECT}/pcb-suite.config.json" ]]; then
  echo ""
  echo "Config: ${PROJECT}/pcb-suite.config.json already exists (left untouched)."
else
  echo ""
  echo "Config: ${CONFIG_TPL} -> ${PROJECT}/pcb-suite.config.json"
  if [[ "$APPLY" -eq 1 ]]; then
    mkdir -p "$PROJECT"
    cp "$CONFIG_TPL" "${PROJECT}/pcb-suite.config.json"
  fi
fi

if [[ "$APPLY" -eq 0 ]]; then
  echo ""
  echo "Dry-run only. Re-run with --apply to write files."
else
  echo ""
  echo "Done. Next step: download the local JLCPCB/LCSC SQLite catalog:"
  echo "  python3 <installed-skill-dir>/pcb-lcsc-verify/scripts/lcsc_db.py --update-cdfer"
fi

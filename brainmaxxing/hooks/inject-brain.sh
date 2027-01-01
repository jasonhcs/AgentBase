#!/usr/bin/env bash
# inject-brain.sh — SessionStart hook (Codex) & CLI helper.
# Injects external brain vault index when working in a connected project (Web / CodingAgent).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RESOLVER="$SCRIPT_DIR/resolve-brain-dir.sh"

# Extract cwd from hook JSON stdin if available; otherwise fall back to $PWD.
HOOK_CWD=""
if [ ! -t 0 ]; then
  HOOK_INPUT="$(cat 2>/dev/null || true)"
  if [ -n "$HOOK_INPUT" ]; then
    HOOK_CWD="$(python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
    print(d.get("cwd") or d.get("workspace_dir") or "")
except Exception:
    pass
' <<< "$HOOK_INPUT" 2>/dev/null || true)"
  fi
fi

TARGET_CWD="${HOOK_CWD:-$PWD}"
PROJECT_NAME="$("$RESOLVER" --project-name "$TARGET_CWD")"
[ -n "$PROJECT_NAME" ] || exit 0

PROJECT_DIR="$("$RESOLVER" "$TARGET_CWD")"
SHARED_DIR="$("$RESOLVER" --shared)"

echo "External Brain Vault active for project '${PROJECT_NAME}' (DO NOT create brain/ inside the project repo)."
echo "Project vault: ${PROJECT_DIR}"
echo "Shared vault:  ${SHARED_DIR}"
echo "Read only relevant linked notes before acting:"
echo ""

if [ -f "$PROJECT_DIR/index.md" ]; then
  echo "--- Project Index (${PROJECT_DIR}/index.md) ---"
  cat "$PROJECT_DIR/index.md"
  echo ""
fi

if [ -f "$SHARED_DIR/index.md" ]; then
  echo "--- Shared Index (${SHARED_DIR}/index.md) ---"
  cat "$SHARED_DIR/index.md"
fi

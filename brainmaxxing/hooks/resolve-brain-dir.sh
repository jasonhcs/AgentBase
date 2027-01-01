#!/usr/bin/env bash
# resolve-brain-dir.sh — Map a project working directory (including Orca workspaces,
# Codex worktrees, and Noodle worktrees) to its external brainmaxxing vault directory.
#
# Usage:
#   resolve-brain-dir.sh [cwd]                -> prints project vault dir (e.g. .../vault/projects/Web)
#   resolve-brain-dir.sh --project-name [cwd] -> prints project name (e.g. Web)
#   resolve-brain-dir.sh --shared             -> prints shared vault dir
#   resolve-brain-dir.sh --vault-root         -> prints vault root dir
#
# Exits 0 with empty stdout if cwd is not a registered project (or exit 1 with --strict).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VAULT_ROOT="${BRAINMAXXING_VAULT_ROOT:-$(cd "$SCRIPT_DIR/../vault" && pwd)}"

MODE="project-dir"
STRICT=0
TARGET_DIR=""

while [ $# -gt 0 ]; do
  case "$1" in
    --project-name) MODE="project-name"; shift ;;
    --shared)       MODE="shared"; shift ;;
    --vault-root)   MODE="vault-root"; shift ;;
    --strict)       STRICT=1; shift ;;
    *)              TARGET_DIR="$1"; shift ;;
  esac
done

case "$MODE" in
  vault-root)
    echo "$VAULT_ROOT"
    exit 0
    ;;
  shared)
    echo "$VAULT_ROOT/shared"
    exit 0
    ;;
esac

TARGET_DIR="${TARGET_DIR:-$PWD}"
if [ -d "$TARGET_DIR" ]; then
  TARGET_DIR="$(cd "$TARGET_DIR" && pwd -P)"
fi

PROJECT_NAME=""

# 1. Primary detection: resolve git common dir so ANY worktree (Orca, Codex, Noodle, etc.)
#    maps back to its canonical main repository.
if [ -d "$TARGET_DIR" ]; then
  GIT_COMMON="$(git -C "$TARGET_DIR" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
  case "$GIT_COMMON" in
    /data/project/Web/.git)
      PROJECT_NAME="Web"
      ;;
    /data/project/CodingAgent/.git)
      PROJECT_NAME="CodingAgent"
      ;;
  esac
fi

# 2. Fallback detection: path matching (covers non-git subdirs or detached paths)
if [ -z "$PROJECT_NAME" ]; then
  case "$TARGET_DIR" in
    /data/project/Web|/data/project/Web/*|/root/orca/workspaces/Web|/root/orca/workspaces/Web/*|/root/.codex/worktrees/*/Web|/root/.codex/worktrees/*/Web/*)
      PROJECT_NAME="Web"
      ;;
    /data/project/CodingAgent|/data/project/CodingAgent/*|/root/orca/workspaces/CodingAgent|/root/orca/workspaces/CodingAgent/*|/root/.codex/worktrees/*/CodingAgent|/root/.codex/worktrees/*/CodingAgent/*)
      PROJECT_NAME="CodingAgent"
      ;;
  esac
fi

if [ -z "$PROJECT_NAME" ]; then
  [ "$STRICT" -eq 1 ] && exit 1
  exit 0
fi

if [ "$MODE" = "project-name" ]; then
  echo "$PROJECT_NAME"
else
  echo "$VAULT_ROOT/projects/$PROJECT_NAME"
fi

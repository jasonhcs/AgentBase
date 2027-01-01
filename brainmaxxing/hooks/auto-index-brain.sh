#!/usr/bin/env bash
# auto-index-brain.sh — PostToolUse hook (Codex) & CLI helper.
# Rebuilds index.md for shared and each project under brainmaxxing/vault/ when .md files drift.
# Safe for concurrent execution (e.g. parallel Orca workers) via flock + atomic mv.

# Consume hook stdin safely if piped
if [ ! -t 0 ]; then
  cat > /dev/null 2>&1 || true
fi

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VAULT_ROOT="${BRAINMAXXING_VAULT_ROOT:-$(cd "$SCRIPT_DIR/../vault" && pwd)}"
LOCK_FILE="/tmp/brainmaxxing-auto-index.lock"

emit_files() {
  while IFS= read -r f; do
    [ -z "$f" ] && continue
    echo "- [[$f]]"
  done
}

reindex_scope() {
  local scope_dir="$1"
  local title="$2"
  local index_file="${scope_dir}/index.md"

  [ -d "$scope_dir" ] || return 0

  # All .md files except index.md — relative paths without .md extension
  local disk
  disk="$(find "$scope_dir" -name '*.md' ! -name 'index.md' -type f \
    | sed "s|^${scope_dir}/||; s|\.md$||" \
    | sort)"

  local indexed=""
  if [ -f "$index_file" ]; then
    indexed="$(sed -n 's/.*\[\[\([^]]*\)\]\].*/\1/p' "$index_file" | sort)"
  fi

  # Exit fast if nothing changed and index exists
  if [ -f "$index_file" ] && [ "$disk" = "$indexed" ]; then
    return 0
  fi

  local dirs standalone tmp_file
  dirs="$(printf '%s\n' "$disk" | grep '/' | sed 's|/.*||' | sort -u || true)"
  standalone="$(printf '%s\n' "$disk" | grep -v '/' || true)"
  tmp_file="$(mktemp "${index_file}.tmp.XXXXXX")"

  {
    echo "# ${title}"
    for section in $dirs; do
      local files header
      files="$(printf '%s\n' "$disk" | grep "^${section}/" || true)"
      [ -z "$files" ] && continue
      header="$(printf '%s' "$section" | sed 's/./\U&/')"
      printf '\n## %s\n' "$header"
      printf '%s\n' "$files" | emit_files
    done

    if [ -n "$standalone" ]; then
      printf '\n## Notes\n'
      printf '%s\n' "$standalone" | emit_files
    fi
    echo ""
  } > "$tmp_file"

  mv -f "$tmp_file" "$index_file"
}

run_reindex() {
  reindex_scope "$VAULT_ROOT/shared" "Shared Brain"

  if [ -d "$VAULT_ROOT/projects" ]; then
    for proj_dir in "$VAULT_ROOT"/projects/*; do
      [ -d "$proj_dir" ] || continue
      proj_name="$(basename "$proj_dir")"
      reindex_scope "$proj_dir" "${proj_name} Brain"
    done
  fi
}

if command -v flock >/dev/null 2>&1; then
  (
    flock -w 5 9 || exit 0
    run_reindex
  ) 9>"$LOCK_FILE"
else
  run_reindex
fi

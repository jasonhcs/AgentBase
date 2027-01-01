---
name: ruminate
description: >-
  Mine past Codex / Orca / Antigravity / Cursor sessions for uncaptured patterns,
  user corrections, and durable project knowledge, then cross-reference against the
  external AgentBase brainmaxxing vault. Triggers: "ruminate", "mine my history", "挖掘历史记忆".
---

# Ruminate

Mine historical sessions for durable project knowledge that `/brain-reflect` missed. Writes approved findings to `/data/project/jsonhcs/AgentBase/brainmaxxing/vault/`.

## Process

### 1. Resolve project & snapshot existing vault

```bash
BRAIN_SCRIPTS="/data/project/jsonhcs/AgentBase/brainmaxxing/hooks"
PROJECT_NAME="$("$BRAIN_SCRIPTS/resolve-brain-dir.sh" --project-name)"
PROJECT_BRAIN="$("$BRAIN_SCRIPTS/resolve-brain-dir.sh")"
SHARED_BRAIN="$("$BRAIN_SCRIPTS/resolve-brain-dir.sh" --shared)"
SNAPSHOT_SH="/data/project/jsonhcs/AgentBase/brainmaxxing/skills/meditate/scripts/snapshot.sh"

sh "$SNAPSHOT_SH" "$PROJECT_BRAIN" "/tmp/brain-${PROJECT_NAME}-snapshot.md"
sh "$SNAPSHOT_SH" "$SHARED_BRAIN" "/tmp/brain-shared-snapshot.md"
```

### 2. Extract past sessions (Codex + Antigravity + Cursor + Orca unified)

Run the unified multi-source extractor — it automatically scans Codex (`~/.codex/sessions/`), Antigravity (`~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl`), and Cursor (`~/.cursor/projects/*/agent-transcripts/`), covering main repos as well as Orca / Codex / Noodle worktrees:

```bash
OUT_DIR="/tmp/ruminate-${PROJECT_NAME}"
python3 /data/project/jsonhcs/AgentBase/brainmaxxing/skills/ruminate/scripts/extract-sessions.py \
  --project "$PROJECT_NAME" "$OUT_DIR" --batches 4 --limit-per-source 25
```

(Optional filters: `--sources codex,antigravity,cursor`, `--from YYYY-MM-DD`, `--to YYYY-MM-DD`.)

### 3. Analyze batches

Read the batch manifests (`$OUT_DIR/batches/batch_*.txt`) — in parallel via subagents if your harness supports them, or sequentially. Skip topics already captured in the vault snapshots.

Extract only high-signal items:
- **User corrections**: repeated times the user corrected approach, architecture, or assumptions
- **Recurring preferences**: workflow or style rules the user pushed back on more than once
- **Technical gotchas**: non-obvious codebase traps, environment quirks, deployment invariants
- **Structural opportunities**: repeated mistakes that should be a lint rule, script, or test

### 4. Filter & present

Discard aggressively — prefer 3 high-signal findings over 10 noisy ones. Present a table:
- Finding (with user quote when applicable)
- Frequency / evidence
- Proposed destination (`projects/<Project>/...`, `shared/...`, skill edit, or structural check)

Wait for user approval before writing.

### 5. Apply approved edits & clean up

Write approved notes following `brain` skill conventions, then rebuild indexes and clean up:

```bash
/data/project/jsonhcs/AgentBase/brainmaxxing/hooks/auto-index-brain.sh
rm -rf "/tmp/ruminate-${PROJECT_NAME}"
```

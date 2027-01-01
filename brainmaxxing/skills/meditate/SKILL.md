---
name: meditate
description: >-
  Audit and prune the external AgentBase brainmaxxing vault — remove outdated/redundant
  notes, merge duplicates, discover cross-project patterns, and keep the vault lean.
  Triggers: "meditate", "audit the brain", "清理大脑".
---

# Meditate

Audit and evolve the external brain vault at `/data/project/jsonhcs/AgentBase/brainmaxxing/vault/`.

**Quality bar:** A note earns its place by being **high-signal** (an agent would reliably get this wrong without it), **high-frequency**, or **high-impact**. Everything else is noise. A lean, precise vault outperforms a comprehensive but bloated one.

## Process

### 1. Resolve vault and build snapshots

```bash
BRAIN_SCRIPTS="/data/project/jsonhcs/AgentBase/brainmaxxing/hooks"
VAULT_ROOT="$("$BRAIN_SCRIPTS/resolve-brain-dir.sh" --vault-root)"
PROJECT_BRAIN="$("$BRAIN_SCRIPTS/resolve-brain-dir.sh")"
SNAPSHOT_SH="/data/project/jsonhcs/AgentBase/brainmaxxing/skills/meditate/scripts/snapshot.sh"

# Snapshot current project + shared (or entire vault if not in a specific project)
if [ -n "$PROJECT_BRAIN" ]; then
  sh "$SNAPSHOT_SH" "$PROJECT_BRAIN" /tmp/brain-project-snapshot.md
  sh "$SNAPSHOT_SH" "$VAULT_ROOT/shared" /tmp/brain-shared-snapshot.md
else
  sh "$SNAPSHOT_SH" "$VAULT_ROOT" /tmp/brain-vault-snapshot.md
fi
```

### 2. Audit (read-only pass)

Follow `references/agents.md` (delegate to a read-only subagent if your harness supports it, otherwise perform the audit pass directly):
- Cross-check referenced files, symbols, and patterns against the current codebase.
- Flag notes as **Outdated**, **Redundant**, **Low-value**, **Verbose**, or **Orphaned**.
- Check for cross-project patterns appearing in both `Web` and `CodingAgent` that should be promoted to `shared/`.

**Early-exit gate:** If fewer than 3 actionable items are found, report the clean audit and stop.

### 3. Synthesize & Review

- Propose missing `[[wikilinks]]` between related notes.
- Flag contradictions between notes (or between vault notes and `AGENTS.md` / `pstack` principles).
- Identify opportunities where a prose note should be replaced by a lint rule, test, or script.

### 4. Apply changes & summarize

Present the consolidated summary to the user. For low-risk cleanups (fixing broken links, condensing verbose wording, deleting clearly obsolete notes), apply directly or ask for confirmation if deleting substantial content.

Always rebuild indexes after edits:

```bash
/data/project/jsonhcs/AgentBase/brainmaxxing/hooks/auto-index-brain.sh
```

```text
## Meditate Summary
- Pruned: [N deleted, M condensed, K merged]
- Promoted to shared: [N cross-project notes]
- Connections: [N wikilinks added]
- Structural candidates: [notes that should become lint/tests]
```

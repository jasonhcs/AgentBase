---
name: brain-reflect
description: >-
  Reflect on the current session and persist durable project or cross-project learnings
  to the external AgentBase brainmaxxing vault. Use when wrapping up, after mistakes or
  corrections, or when notable codebase knowledge was gained. Triggers: "brain-reflect",
  "remember this", "记到大脑".
---

# Brain Reflect

Review the current conversation and persist durable learnings — as structural enforcement, external brain vault notes, or skill improvements. Works across Codex, Antigravity, Cursor, and Orca workers.

## Process

1. **Resolve vault paths:**
   ```bash
   BRAIN_SCRIPTS="/data/project/jsonhcs/AgentBase/brainmaxxing/hooks"
   PROJECT_BRAIN="$("$BRAIN_SCRIPTS/resolve-brain-dir.sh")"
   SHARED_BRAIN="$("$BRAIN_SCRIPTS/resolve-brain-dir.sh" --shared)"
   ```
   If `$PROJECT_BRAIN` is empty, only route cross-project learnings to `$SHARED_BRAIN` (or ask which project they belong to).
2. **Read existing indexes:** Read `$PROJECT_BRAIN/index.md` (if set) and `$SHARED_BRAIN/index.md` so you don't duplicate existing notes.
3. **Scan the conversation** for:
   - Mistakes made and user corrections received
   - Recurring user preferences and workflow patterns
   - Codebase gotchas, architecture boundaries, non-obvious invariants
   - Tool / environment / deployment quirks discovered
   - Decisions made and their rationale
4. **Skip** anything trivial, transient (SHAs, counts, one-off task status), or already captured.
5. **Route each learning** (see Routing below).
6. **Rebuild indexes:**
   ```bash
   /data/project/jsonhcs/AgentBase/brainmaxxing/hooks/auto-index-brain.sh
   ```

## Routing

### 1. Structural enforcement check (highest priority)
Before writing a note, ask: *can this be a lint rule, test, script, or runtime check?* If yes, encode it structurally (or file a backlog item) and skip the brain note.

### 2. External brain vault (`AgentBase/brainmaxxing/vault/`)
Never write `brain/` inside the business repo. Follow the `brain` skill conventions:
- Project-specific knowledge → `$PROJECT_BRAIN/codebase/<topic>.md`
- Cross-project preferences/lessons → `$SHARED_BRAIN/<topic>.md`
- Prefer updating an existing note over creating a new file.

### 3. Skill improvements
If a learning is about how a skill works, update that skill (or use `pstack`'s `reflect` skill for `pstack` skills).

## Summary Format

```text
## Brain Reflect Summary
- Project Vault: [files created/updated in $PROJECT_BRAIN, one-line each]
- Shared Vault: [files created/updated in $SHARED_BRAIN, one-line each]
- Structural: [rules/tests/scripts added or proposed]
- Skills: [skill files modified, if any]
```

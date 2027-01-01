---
name: brain
description: >-
  Read/write external brain files (Obsidian vault in AgentBase/brainmaxxing/vault/).
  Use for any task that persists cross-session knowledge for Web or CodingAgent.
  Triggers: "add to brain", "save to brain", vault modifications.
---

# Brain

Persistent cross-session memory stored **externally** in `/data/project/jsonhcs/AgentBase/brainmaxxing/vault/`.

**Hard rule:** Never create a `brain/` directory inside `/data/project/Web`, `/data/project/CodingAgent`, or any of their worktrees (`.worktrees/`, `/root/orca/workspaces/`, `/root/.codex/worktrees/`).

## Resolve Vault Paths

Always resolve the target vault directory via:

```bash
BRAIN_SCRIPTS="/data/project/jsonhcs/AgentBase/brainmaxxing/hooks"
PROJECT_BRAIN="$("$BRAIN_SCRIPTS/resolve-brain-dir.sh")"
SHARED_BRAIN="$("$BRAIN_SCRIPTS/resolve-brain-dir.sh" --shared)"
```

- `$PROJECT_BRAIN` → `.../vault/projects/Web` or `.../vault/projects/CodingAgent` (works automatically from main repos, Orca workspaces, Codex worktrees, and Noodle worktrees via `git-common-dir`).
- `$SHARED_BRAIN` → `.../vault/shared` (cross-project preferences & lessons).

## Before Writing

Read `$PROJECT_BRAIN/index.md` and `$SHARED_BRAIN/index.md` first. Edit an existing note when possible instead of creating duplicates.

Ask before adding anything: *"Does this genuinely improve how future sessions operate?"* If not a clear yes, skip it.

## Structure

```text
/data/project/jsonhcs/AgentBase/brainmaxxing/vault/
├── index.md
├── shared/
│   ├── index.md
│   └── <topic>.md
└── projects/
    ├── Web/
    │   ├── index.md
    │   ├── codebase/      # architecture, gotchas, module conventions
    │   └── plans/         # optional multi-phase plans
    └── CodingAgent/
        ├── index.md
        ├── codebase/
        └── plans/
```

**Rules:**
- One topic per file (e.g. `codebase/chathost-finalize-gotchas.md`), lowercase hyphenated.
- Every file must be reachable from its scope `index.md` via `[[wikilink]]`.
- Keep `index.md` link-only (no inlined content).
- Universal engineering principles live in `AgentBase/pstack/skills/principle-*` — do not duplicate them here.

## Writing Style

- Bullets over prose. No preamble.
- Plain markdown with `# Title`. No Obsidian YAML frontmatter.
- Keep notes under ~50 lines. Split if longer.

## After Writing

Always run the auto-indexer (safe for concurrent Orca workers):

```bash
/data/project/jsonhcs/AgentBase/brainmaxxing/hooks/auto-index-brain.sh
```

## Durability Test

Ask: *"Would I include this in a prompt for a different task?"*
- **Yes (project-specific)** → write to `$PROJECT_BRAIN/codebase/<topic>.md`.
- **Yes (cross-project)** → write to `$SHARED_BRAIN/<topic>.md`.
- **No, it's a skill issue** → update the skill directly (or use `pstack`'s `reflect`).
- **No, it can be enforced structurally** → add a lint rule, test, or script instead.

# External Brain Vault (Brainmaxxing)

When working in `/data/project/Web` or `/data/project/CodingAgent` — including any of their git worktrees under `.worktrees/`, `/root/orca/workspaces/`, or `/root/.codex/worktrees/` — persistent cross-session memory lives **externally** in `/data/project/jsonhcs/AgentBase/brainmaxxing/vault/`.

- **Never create `brain/` inside the project repository.** All memory files must be written inside `/data/project/jsonhcs/AgentBase/brainmaxxing/vault/`.
- **Resolve paths:** Run `/data/project/jsonhcs/AgentBase/brainmaxxing/hooks/resolve-brain-dir.sh` (or map `Web` → `vault/projects/Web`, `CodingAgent` → `vault/projects/CodingAgent`, cross-project → `vault/shared`).
- **Read first:** Before starting non-trivial work, read the project's `index.md` and `vault/shared/index.md` (unless already injected at session start), then read only the linked notes relevant to the task.
- **Write on learnings:** Use the `brain-reflect` skill (or `brain` skill conventions) after mistakes, corrections, or notable codebase learnings.
- **Keep index fresh:** After adding or deleting any `.md` file in the vault, run `/data/project/jsonhcs/AgentBase/brainmaxxing/hooks/auto-index-brain.sh`.
- **Universal principles:** Engineering principles live in `pstack/skills/principle-*`; do not duplicate them in the vault.

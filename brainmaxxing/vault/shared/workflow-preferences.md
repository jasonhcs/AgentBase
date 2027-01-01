# Core Workflow & Communication Preferences

## Plan-First & Verification Discipline
- Complex, cross-module, or high-risk work: align on root cause, inventory, and design options first; do not edit code or run heavy verification before confirmation.
- Test execution order: run the full suite first, then plan fixes together; do not patch hot files mid-run.
- Review orchestration order: fix already-known issues first, then launch orthogonal read-only subagents in fresh contexts until all report 0 issues (PASS).
- Never accept external review comments blindly: apply first-principles scrutiny, prioritize real business/security risks over over-engineering, and cut academic bloat.
- Do not delete external-env-blocked baseline tests wholesale; replace external dependencies with local loopback servers (e.g. local HTTPS) for safety-critical invariants, and only retire true cross-repo L2 scripts.

## Quality Over Token Cost
- `poteto-mode` runs `blast-radius` unconditionally on every code change (quality > token cost).
- Never read a skill superficially and skip its core checks (e.g. dual-model independent blast-radius analysis).
- On production incident investigation, always include `git log` ownership (primary author + reviewer) alongside root cause.

## Reporting & Artifacts
- When reporting managed pipeline progress, lead with landed source packages/modules and real build/test results — do not let `spec/` ledger paths obscure actual code delivery.
- For multi-generation experiments or benchmark ledgers, prefer a single-file interactive HTML dashboard with filters and charts.
- Replies must always be in Chinese.

## Tooling & External Memory Boundaries
- Active agent stack: Codex, Antigravity, Cursor, and Orca (including `.worktrees/*`, `~/.codex/worktrees/*`, `/root/orca/workspaces/*`); Claude Code is not used.
- Keep cross-machine configs in `/data/project/jsonhcs/AgentBase` with an agent-executable `INSTALL.md` rather than black-box `.sh` scripts.
- External memory lives strictly in `AgentBase/brainmaxxing/vault/`; never create memory files inside business repos (`Web`, `CodingAgent`).
- Standardize project skills in `.agents/skills/<name>/SKILL.md` as the single source of truth, with `.codex/skills` and `.cursor/skills` symlinked to `../.agents/skills`.

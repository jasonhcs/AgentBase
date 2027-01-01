# Frontend Dependencies, Worktree Checks & Baseline Noise

## `frontend/node_modules` Lockfile Drift
- The main workspace `frontend/node_modules` can drift from `pnpm-lock.yaml` (missing `zip.js`, mismatched `sass` version), causing strict `typecheck` or Vite build failures.
- Symlinking `node_modules` into an out-of-repo temp copy hits Vite's filesystem allow-list restrictions; for clean full `typecheck`/build verification without touching the main workspace, install from `pnpm-lock.yaml` in an isolated temp directory under `$TMPDIR`.
- Newly created `.worktrees/*` lack `frontend/node_modules`; if running `node script/verify-parity-contracts.mjs` inside a worktree requires it, mount/symlink temporarily and remove before `git commit`.

## Known Baseline Test Noise
- `master` frontend full test suite has 2 pre-existing failures (privacy modal, skill-selection modal); always compare against unmodified `master` so baseline failures are not misattributed to new changes.
- Goal browser E2E tests silently skip when their runtime directory is unconfigured; run explicitly with local Playwright/Chromium when verifying Goal flows.

## Repo Contract & Search Hygiene
- `script/verify-parity-contracts.mjs` currently enforces **Check 1–11** (even if older docs still say 1–10).
- `backend/proto/inspiration` requires running `gen_proto` before Go compilation.
- Exclude stale poison artifacts from repo-wide indexing/search scripts: `Web/agent-core-architecture-context.md`, `.dev-tmp/`, and retired `ue/` / `godot/` directories.
- `backend/component/ -> backend/biz/` has 5 legacy layering violations; do not introduce new ones.

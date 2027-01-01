# Cross-Repo Delivery & Git Workflow

## Branch & Merge Split
- `Web`: keep main workspace `/data/project/Web` clean on `master`; develop in a dedicated branch or worktree, push and open a Gongfeng MR targeting `master`, then switch local workspace back to `master`.
- `CodingAgent`: merge directly into `master` and push.
- Always include TAPD `--story=<ID>` in commits unless explicitly waived (e.g. standalone tooling repos or user says "无tapd").
- Never bundle "merge to master" and "push a separate branch" into a single ambiguous confirmation item — always require an explicit single choice with the exact branch name.
- This machine has no Gongfeng API `PRIVATE-TOKEN` (SSH push only); after pushing a branch, output the pre-filled MR creation URL (`source_branch` -> `target_branch=master`) and ready-to-paste MR description.

## Co-Committed Verification Assets
- Commit newly added or updated verification skills (`verify-*`), TLA+ models, regression tests, and `AGENTS.md` entry updates together with the fix.
- Use repo-relative paths inside skills (never machine-local absolute paths) and exclude TLC state files / binary caches from git.
- Keep tool-local config/runtime dirs (e.g. Noodle `.noodle.toml`, `.noodle`, `.worktrees`, `todos.md`) in `.git/info/exclude`, never in shared `.gitignore`.

## Pre-Deploy & Regression Attribution
- Before test-env E2E, explicitly report: (1) which services must be updated, (2) which services do not need updates, and (3) whether rolling/mixed deployment is forbidden (full rollout required).
- Never overwrite active production images, tags, or tool resource IDs in place; always allocate a new versioned tag/ID.
- When any anomaly appears during verification, prove whether it is a new regression, pre-existing baseline noise, or test-harness side effect via apples-to-apples before/after comparison — and analyze why local tests missed it if it is a regression.

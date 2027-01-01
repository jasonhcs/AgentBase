# Parallel Editor Merge & 3D iframe IPC Gotchas

## Line-Based Merge Safety Boundary (TS / CSS)
- `backend/biz/service/version_editor_merge.go` line-based text merge cannot understand TS object IDs or CSS selector ownership. If the Agent reorders/renames objects or selectors while the user edits a property, line merge silently writes changes into the wrong object/selector and returns success.
- **Invariant**: only cross-file edits, single-sided edits, identical results, structured JSON merges, and server-regenerated native UI styles may auto-merge. Concurrent edits to the same plain TS/CSS file with different results must return a conflict (HTTP 200, business code `60001` with conflicting file paths) and preserve the first-saved version.
- Native UI styles are regenerated server-side and will not trigger plain-CSS conflict paths; always test CSS conflicts on a **non-native-UI project**.

## 3D Scene Editor `dirty(false)` Reload Race
- On clicking "Confirm Save" in the 3D scene editor, the iframe sends `dirty(false)` first and then sends the actual `commit` `postMessage` ~13ms later.
- If the workbench reloads/replaces the iframe (`frameKey` change in `EditorPane.vue` / `useEditorFrame.ts`) immediately upon `dirty(false)`, the delayed `commit` from the old `Window` fails source verification and is silently dropped — 0 `POST /api/ms/versions/scene` requests are sent while the UI shows "Saved".
- **Invariant**: while JS3D has an active edit draft, keep the original iframe window and base version intact until save succeeds or the user explicitly discards/exits (`dirty(false)` alone cannot distinguish save-commit from undo).
- Unit tests for iframe IPC must explicitly cache the old `Window` ref and dispatch a delayed `commit` after iframe replacement; E2E must verify `POST /api/ms/versions/scene` is actually sent and read back server code files.

## Parameter Application & Cross-Repo Compatibility
- Guard `versionStore` / `conversationStore` against intermediate editor versions (`v3`) interrupting parameter-application polling for `v4`, and do not drop newer server head info when rejecting a stale receipt.
- Preserve N / N-1 compatibility when new Web runs with previous-version Forge (e.g. rolled-back project lacking parent version ID must not falsely reject Agent commits).

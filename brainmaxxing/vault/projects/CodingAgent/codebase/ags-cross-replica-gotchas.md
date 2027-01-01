# AGS Cross-Replica Snapshot & Storage Gotchas

## Cross-Replica Verification (`P -> Q -> P`) Requirements
- Single-replica test passes do **not** validate snapshot consistency (`test` env `forge-agent` sometimes has only 1 replica; Web does not pin Forge pods and Polaris re-selects per request).
- Before cross-replica acceptance, confirm **>= 2 healthy `forge-agent` replicas** and verify via Galileo logs that turns hit distinct pods **`P -> Q -> P`** on the same AGS session.
- `[ags/open] ... reused=true` does **not** print sandbox ID and cannot distinguish local cache hit from cross-replica Redis reconnect; cross-check sandbox ID via `[ags/renew]` (default interval 600s) or preview routing `RevID`/`UpstreamURL` hostnames.
- Required test matrix: **`A -> B -> A` (revert to original content)** must still create a new version with matching hashes (catching stale local baseline false-no-op), paired with a **no-op `A -> A` control** that must not create a redundant version.

## Cold-Replica Read & Storage Invariants
- On same-sandbox cross-replica open, head version, diff baseline, JS build baseline, and metadata baseline must all refresh together; stale replica `renew` must not overwrite newer Redis head (`v2` -> `v1`), and Redis read failures must never silently fall back to stale local cache.
- Cold-replica read-only paths (file read, dir/search, assets, next-prompt prefetch, preview sampling) and preview start/stop locks must stay decoupled from snapshot baseline loading so COS manifest timeouts/corruption do not break read-only access or previews.
- **Never use FUSE (`cosfs`/`goofys`)** to replace local POSIX workspace storage: FUSE lacks atomic `rename` and Unix sockets and corrupts high-frequency `rg`/`tsc`/`vite build` I/O. Always use local POSIX disk + boundary CAS sync to COS (excluding `.agents/`, `.craft/`, `.claude/`, `.visualqa/`, `node_modules/`, `dist/`, `.vite/`, `.env`).
- Sandbox/non-root images (`10001:10001`) have Node at `/usr/local/bin/node` (not `/usr/bin/node`); `bwrap --tmpfs /root` & `--tmpfs /tmp` must precede `--bind realAppDir`.

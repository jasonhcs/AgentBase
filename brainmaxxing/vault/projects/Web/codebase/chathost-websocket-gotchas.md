# chathost, WebSocket & Redis Gotchas

## Never `PUBLISH` Inside Redis Lua Scripts
- Moving WebSocket `sending.stopped` `PUBLISH` into a Redis Lua script (`room_journal.go`) passes local single-node exact `Subscribe` tests, but drops **100% of live frames** in `test`/prod under Redis proxy + Gateway `PSubscribe` (while room history replay still succeeds).
- Redis 7 Lua scripts **do not roll back prior writes** if a later command errors at runtime; deduplication state must distinguish "pending broadcast" (preserving original `seq`/envelope) from "broadcast acknowledged".
- **Invariant**: always broadcast via client-side `Publish` (`publisher.go`). Local WebSocket integration tests must cover Gateway `PSubscribe` and assert `realtime_received` and `replay_received` independently.

## chathost Finalize & Rollout Constraints
- **No mixed-version rollout** when changing `chathost` finalize state machine or WebSocket stop-notification protocol: an old replica taking over a failed run writes `done` via the old path and silently drops the live stop frame, blocking new replicas from retrying. Always require a full `chathost` rollout.
- Late `sending.stopped` frames from a previous interrupted task can cancel a successor task's reconciliation poll if only `task_id` is checked; frontend must guard by both `task_id` and conversation message order. E2E repro must delay the **first real stop frame** (preserving `seq`), not an already-consumed duplicate.
- `HEAD /api/chathost/stream?conversation_id=...` must omit `task_id` to inspect the current conversation lock (passing `task_id` queries only that specific task).
- Galileo `Conversation` warning "engine binding updated 0 rows" (2 per turn) is a known benign no-op on already-bound projects.

## Gateway / WAF `501` Diagnostic Fingerprint
- Every request reaching `gateway` gets `X-Request-Id` attached (`httpx/requestlog.go`) and surfaced by `frontend/src/api/http.ts` as `reqid:`.
- A user screenshot showing `请求失败: 501` **without `reqid:`** proves the request was blocked at the ingress/WAF layer (`IAS.craft.qq.com`) before reaching `gateway` or any model backend.

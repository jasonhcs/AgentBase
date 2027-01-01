# Misleading Module Boundaries, Regions & AIGC Config

## Non-Obvious Module & Route Boundaries
- `mainserver/internal/module/health` is **NOT a k8s/tRPC health check** — it is Tencent's anti-addiction / minor-mode health system (`/api/ms/health/play/enter|timing`, `/api/ms/minor/*`, `PolicyFull` gate). Never repurpose or delete it.
- **Two completely isolated memory systems**:
  - CraftAssistant memory (`/api/ms/assistant/memories/*`): stored in Web MySQL (`assistant_memories`, `assistant_memory_docs`), maintained by `mainserver` worker; **Forge coding turns never read it**.
  - Coding/Project memory (`/api/ms/memory/settings` -> `memory_capture_outbox` -> external BCS `memory-server`): read by Forge `logic/memory`.
- `UEArtifactProjectView` is a **COOP/COEP cross-origin isolated preview/publish page**, not an upload page; `module/admin` is machine-to-machine API (not Ops UI).
- ES global sync indexes `resources` only (not games/authors); `gorilla/mux` returns `404` (not `403`) for unregistered routes.

## Cloud Region Hard Isolation
- `dev` (`test1`) and `test` (`test2`) infrastructure/tools live in **Guangzhou (`ap-guangzhou`)**.
- `pre`, `prodwoa`, and `prodqq` live in **Shanghai (`ap-shanghai`)**.
- Never reuse infra resources or sandbox tools across regions.

## AIGC Model Routing & Config
- Rainbow `gamemeta/AigcModelConfig.csv` only controls UI tiers/weights (fallback table only has `hunyuan_3_0` and `seedream_5_0_pro`, not `gemini_flash`).
- Actual upstream model IDs (Hunyuan `HY-Image-3.5-*`, Tripo, VISVISE Weaver, etc.) are hardcoded in Go (`backend/app/aigc/internal/modelclient/`); editing `clients.<id>` in `common/aigc.yaml` requires a service restart. 3D pipelines always route to Hunyuan; only 2D text/image-to-image can route to Gemini/Seedream.

## Known Web <-> CodingAgent Contract Drift
- `run:cancel:<runID>` Redis TTL is `24h` in Web vs `5m` in CodingAgent.
- 7 CodingAgent `70xxx` error codes (`70009, 70013, 70015, 70025, 70204, 70206, 70301`) lack explicit mapping in Web `chathost` `ClassifySession`.
- Slow-reasoning retry invariant: keep frontend/backend recovery windows aligned, do not dispatch attempts with `< 25s` remaining, and preserve upstream root error code on `deadline_exhausted`.

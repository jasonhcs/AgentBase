# Test Env E2E & Local Full-Stack Dev Rules

## Craft Device Auth Reuse (User Correction)
- **Never revoke the temporary Craft device OAuth token** after each test-env E2E round.
- Reuse the same valid authorization across multiple deployment/re-verification rounds; only re-initiate `/client-auth/device` after confirming the token has expired or failed.

## Test-Env E2E Isolation & Traps
- Always create a fresh private JS2D (`engine=3`) or JS3D (`engine=4`) test project; never modify existing user drafts (many are legacy UE/Godot) and never click Publish.
- After `POST /api/ms/conversations` with `engine: 3|4`, verify `data.engine` via `GET /api/ms/conversations/{id}` — platform defaults can silently override `engine`. First `POST /api/chathost/turns` requires `model_selection` from `GET /api/chathost/model-options` (desktop JS3D also needs `X-Craft-Editor: desktop` and `supports_fab_questionnaire: true`).
- **Playwright auth header trap**: `/api/room/runtime-context` requires `game_runtime` identity (exchanged via game session login). Do not globally inject creator/developer account auth headers onto `/api/room/*` requests, or gateway returns `403` / `10113`.
- Live preview entry URLs require explicit auth propagation on first open; desktop preview-to-editor switching must click `.preview-play-btn--stop` and wait for target tab `aria-disabled=false`.
- Split complex E2E flows into realistic multi-turn stages (e.g. Round 1 create + QA, Round 2 reuse sandbox + edge checks) rather than stuffing 4 unrelated tasks into one prompt.
- Never accept UI "saved" toasts or Agent `partial` visual QA as proof; require a 3-way closure: `/api/ms/versions/{id}/code-files` source readback + real browser interaction + Galileo log verification.

## Local Full-Stack Dev (Container Web + Host `forge-agent`)
- Before handing a local environment to the user for manual testing, **always kill existing processes and rebuild from current workspace code** (including migrations if needed).
- Network addressing: container `chathost` reaches host `forge-agent` at `http://172.27.0.1:18001`; host `forge-agent` (`-tags embedstatic`) reaches container `mainserver` via `WEB_INTERNAL_TARGET=ip://172.27.0.2:8083`.
- Never run two scripts (e.g. `./script/dev.sh` and an ad-hoc restart script) concurrently to restart `gateway`, or Vite proxy `/api/auth/nickname/login` intermittently returns `502`.

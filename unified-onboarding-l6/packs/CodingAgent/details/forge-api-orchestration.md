# CodingAgent · `forge-agent` API、HMAC、代理、Goal 与安全审核明细（V3 无损附录）

> `last_verified_commit`: `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782`
> 确定性账本：[../generated/forge-inventory.json](../generated/forge-inventory.json)

## 1. 全部 5 个 HMAC 委托域（`servers/forge-agent/api/internal/webauth/webauth.go:24-128`）`[Script][Read]`

- 通用规则：`MinKeyBytes = 32`（禁首尾空白）、`MaxClaimBytes = 4096`、严格无填充 `RawURLEncoding` `<payload>.<mac>`、`HMAC-SHA256(key, domain || payload)`、`iat ∈ [now-60, now+30]`、`exp > now && exp > iat && exp-iat <= maxAgeSec`、常量时间 `VerifyBodySHA256`。

| 请求头 | Domain 前缀 | Audience | maxAge | 绑定路由 / 约束 |
|---|---|---|---|---|
| `X-Web-Run-Claim` | `forge-agent-web-run-v1.` | `forge-agent-web` | `300s` | `servers/forge-agent/api/webv2/handler.go`（唯一 `TrimSpace(key)`） |
| `X-Web-Goal-Claim` | `forge-agent-web-goal-v1.` | `forge-agent-goal` | `60s` | `servers/forge-agent/api/httpsse/goal_http.go`（body≤`8MiB`，绑 method/target/body_sha256/env） |
| `X-Web-Usage-Claim` | `forge-agent-web-usage-v1.` | `forge-agent-usage` | `300s` | `servers/forge-agent/api/httpsse/handlers.go`（仅 GET，强求空 query/body） |
| `X-Web-Publish-Review-Claim` | `forge-agent-web-publish-review-v1.` | `forge-agent-publish-review` | `60s` | `servers/forge-agent/api/httpsse/handlers.go`（body≤`128KiB`，绑 method/target/body_sha256） |
| `X-Web-Debug-Claim` | `forge-agent-debug-fault-v1.` | `forge-agent-debug-fault` | `60s` | `servers/forge-agent/api/webv2/debug_fault.go`（legacy N-1，body≤`4KiB`） |

## 2. HTTP / HTTPSSE 全量路由清单（全挂 `httpsse:18001`，常量在 `servers/forge-agent/domain/constants/routes.go`）`[Read]`

- **控制与探针（`api/httpsse/`）**：`ANY /forge_agent/getmodels`（body≤`4096B`）、`GET,POST /forge_agent/art-skills`、`ANY /forge_agent/probe`（全环境只读）、`GET /forge_agent/gm/config`、`GET,POST /internal/v1/publish-review/plan`（`Retry-After>=2s`）、`GET /forge_agent/internal/run-usage`（可选透出头 `X-Web-Usage-{Resolved-Model,Platform-Models,Model-Calls,Model-Attribution}="1"`）；仅 `Development` 注册：`POST /forge_agent/debug/reload-context`（⚠️ 必返 `ErrProtocolInvalid`）、`GET /forge_agent/gm/mock-scenes`。
- **Web V2 路由（全 `POST`，`X-Web-Run-Claim`，单次 Claim `max_body_bytes` 经 `resolveClaimBodyLimit` 对 `>512MiB` 截顶 `512MiB`、`<1MiB` 回退路由默认上限）**：
  - `/forge_agent/internal/runs`（202）、`/runs/{run_id}/steer`（200）、`/runs/{run_id}/cancel`（200，调 `orch.WaitRun` 等 `run:ctrl:<runID>` `"done"` + `1s` 轮询 `run:active` 收敛 ≤`3s`，写入 `converged`）、`/runs/{run_id}/debug-fault`（204，`mode∈{"once","persistent"}`）；
  - `/internal/v1/craft/debug-fault`（204，legacy N-1，`X-Web-Debug-Claim`）；
  - `/forge_agent/internal/project-ops`（`decide_engine`/`summary`）、`/context-commands`（`compact`/`clear`）、`/context-state`；
  - `/forge_agent/internal/snapshots/{suggestion-files,files,edit-commit,fork,build}`；
  - `/forge_agent/internal/security-review/project`（v4）与 `/forge_agent/internal/security-review`（v2 N-1）。
- **Goal 路由（22 条，`/forge_agent/api` 前缀挂 `http.ServeMux`，`X-Web-Goal-Claim`）**：
  - `POST/GET /goals`、`GET /goals/{goalId}`、`GET /goals/{goalId}/events`、`POST/GET /goals/{goalId}/inputs`、`POST /goals/{goalId}/{objective,start,execution,pause,cancel,resume}`；
  - `POST /goal-workers/{register,{workerId}/heartbeat,{workerId}/claim,{workerId}/renew}`；
  - `POST /goal-workers/{workerId}/goals/{goalId}/work-items/{workItemId}/{progress,candidate,evidence,result,result-status,abandon-result}`。

## 3. 沙箱零信任中继与 `servers/forge-agent/orchestration/webv2/platform_proxy.go` 白名单（8 转发 + 1 本地）`[Script][Read]`

- **沙箱内中继**（`servers/forge-agent/sandbox/cloudsandbox/ags_platform_relay.mjs:104-155`）：监听 `127.0.0.1:0`（`MAX_CHUNK_BYTES=256KiB`、`MAX_INFLIGHT=32`），拒带 `Origin`/`Sec-Fetch-Site`，校验 `Host == 127.0.0.1:<port>` 与常量时间 `X-Platform-Run-Key`。
- **宿主机代理**（`servers/forge-agent/orchestration/webv2/platform_proxy.go:21-297`）：禁重定向（`http.ErrUseLastResponse`），默认超时 `30s`（`x-platform-timeout-ms` 上限 `3600000ms`）；本地处理 `GET /api/ms/agent/toolbox/fab/permission`；仅放行 8 类路径重写至 `/internal/forge-toolbox/*`：
  1. `POST /api/res/<action>`（`isAIGCAction`，禁 query）
  2. `POST /api/ms/agent/toolbox/translate`（禁 query）
  3. `GET,POST /api/ms/agent/toolbox/search/js{/*}`（允 query）
  4. `GET,POST /api/ms/agent/toolbox/search/ue{/*}`（允 query）
  5. `GET /api/ms/agent/toolbox/engine-version`（禁 query）
  6. `GET /api/ms/agent/toolbox/project-resources`（允 query，**强校 `conversation_id == convID`** — ⚠️ B-07 HPP 只查首个值）
  7. `POST /api/ms/agent/toolbox/project-resources/upload`（同上）
  8. `GET /api/ms/agent/toolbox/project-assets`（同上）
- **9 个精确禁传头 + 前缀头**：`authorization`, `cookie`, `x-user-id`, `x-app-id`, `x-forge-user-id`, `x-forge-conversation-id`, `lightgameai-internal-token`, `x-admin-username`, `x-craft-env-chain` 及 **`x-artifact-*`**（另剥 `host`/`content-length`/`origin`/`referer`/`sec-fetch-*`/`x-forwarded-*`/`forwarded`/hop-by-hop；响应剥 `set-cookie`/`content-length`/hop-by-hop）。

## 4. `orchestration/goal/` 状态机、预算策略与双沙箱验收 `[Read]`

- 仅支持 `SpecVersionProduction = 5`；Web Goal 限 `js`/`js3d`、worker 前缀 `"web-"`、principal 前缀 `"web-goal:"`。
- 默认参数：`DefaultWallClockMs=4h`、`DefaultModelPoints=50000`、`DefaultMaxWorkItemAttempts=3`、`DefaultMaxTurns=50`、`DefaultMaxReplans=2`、`DefaultMaxNoProgressRounds=3`；租约 `Min=10s/Default=60s/Max=300s/progressRenew=120s/Reap=30s`。
- **13 状态（6 终态 + 7 非终态，`servers/forge-agent/orchestration/goal/spec.go:82-121`）**：
  - 非终态（7）：`DRAFT`、`READY`、`RUNNING`、`VERIFYING`、`PAUSED`、`BLOCKED_NEEDS_HUMAN`、`ENVIRONMENT_FAILURE`。
  - 终态（6）：`STALLED`、`BUDGET_EXHAUSTED`、`FAILED`、`CANCELLED`、`MACHINE_VERIFIED`、`COMPLETED`。
  - 允许迁移（`goalTransitions`）：`DRAFT → READY|CANCELLED`；`READY → RUNNING|PAUSED|CANCELLED`；`RUNNING → VERIFYING|PAUSED|BLOCKED_NEEDS_HUMAN|STALLED|BUDGET_EXHAUSTED|ENVIRONMENT_FAILURE|FAILED|CANCELLED`；`VERIFYING → 上述全部 | MACHINE_VERIFIED|COMPLETED`；`PAUSED | BLOCKED_NEEDS_HUMAN → RUNNING|CANCELLED`；`ENVIRONMENT_FAILURE → RUNNING|CANCELLED|FAILED`。
  - **预算迁移差异（`ResolveBudgetPausePolicy`，`servers/forge-agent/orchestration/goal/production.go:212-268`）**：`TimeExceeded` 一律转 `PAUSED`；Web Goal（`IsWebPrincipal`）触发 `PointExceeded`/`TurnExceeded` 直入 `PAUSED`（并支持历史 `BUDGET_EXHAUSTED → PAUSED` 自动 `+50000` 点/`+50` 轮）；**非 Web Goal** 触发积分或轮数上限直接进入终态 `BUDGET_EXHAUSTED`（work item 置 `FAILED`）。`VerificationBlocker` 与 `ProductionNeedsInput` 均须**连续 3 轮**（`Rounds >= 3`）才转 `BLOCKED_NEEDS_HUMAN`。
- **双沙箱机器验收（`servers/forge-agent/orchestration/webv2/goal_verify.go:45-179`）**：防源码构建态与运行时验真互污染：① `goal-build-<ticket>` 回水合候选快照、`MatchGoalSnapshot` 核指纹、`BuildAndVerify` 发静态构建产物至 COS `preview/<appID>/<buildID>`；② 干净 `goal-qa-<ticket>`（不挂 `HeadSnapshot`）仅拉 COS 静态 dist 至 `/tmp/goal-qa/dist`，以 `user` 跑内嵌 `servers/forge-agent/orchestration/webv2/goal_browser.mjs`（`120s`）。通过须满足：`ValidatorID == "web-js-gameplay-probe"`、`DefinitionHash == sha256(gameplay-probe.json)`、`InteractionAssertions > 0`、`Steps > 0`，报告写 COS `goal-verifications/<appID>/<candidate>/<ticket>.json`。

## 5. MCP 安全审核（v2 vs v4）与 `orchestration/chat/` 细节 `[Read]`

- 7 规则：`xss_dom_injection`, `ssrf_network_exfil`, `rce_supply_chain`, `multiplayer_ds_security`, `obfuscation_malware`, `iframe_escape_phishing`, `prompt_injection_attempt`。
- 新 `agent-project-review-v4`（`servers/forge-agent/orchestration/webv2/project_review.go:24-350`）：隔离 AGS 沙箱只暴露 `list_files`/`read_files`/`search_files`（`512MiB` 对象 / `64KiB` query / `1MiB` output / 分片 `8MiB`+`sha256sum` / `closeTimeout=10s`），`RunProjectReview` 最多 `6` 轮续推；**`projectReader` 强求 100% 连续读覆盖才允 `passed=true`（`search_files` 不计覆盖）**；禁将 `prompt_injection_attempt` 当普通 finding，仅报 `high`/`critical`（≤`8` 条），`evidence` `8–160 runes` 经 `op:"locate"` 唯一命中，`len(Reason)+len(Remediation)<=2048B`；快筛拦 「package.json」 危险脚本（`preinstall`..`postpack`）、远程 dep URL、`ds/` 禁 Node 模块与 `process.env`。
- **`orchestration/chat/`**：只读 Run 白名单 7 工具（`read_files`/`read_images`/`list_files`/`search_files`/`read_outputs`/`PresentSummaryToolName`/`submit_node_result`）；**`trustedWebImageHTTPClient`**（`servers/forge-agent/orchestration/chat/engine.go:60-92`）**严格 DNS fail-closed**、禁代理、禁 redirect、HTTPS/443、path 含 `"/chat-images/"`、allowlist `file.craft.qq.com`/`myqcloud.com` + `FORGE_TRUSTED_WEB_IMAGE_HOSTS`、直连校验公网 IP（显式拦 CGNAT `100.64.0.0/10`、TLS≥1.2、超时 `10s`、上限 `20MiB`；⚠️ 漏屏蔽 `192.0.2.0/24`/`198.18.0.0/15`/`240.0.0.0/4`）；异步灵感 `ASYNC_INSPIRATION_ENABLED=true`（wake `18s` / confirm `1m`）。

# CodingAgent · 全局架构拓扑与 6+2 分层视图（V3）

> `last_verified_commit`: `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782`
> 依赖影响半径图：[generated/dep-graph.json](generated/dep-graph.json) · 跨仓联合契约：[../cross-repo-contracts.md](../cross-repo-contracts.md)

## 1. 系统上下文与跨仓拓扑

```mermaid
flowchart LR
  CH["LightGameAI: app/chathost\n(5 HMAC 域 HTTP 委托)"] -->|"HTTPSSE :18001"| FA
  MS["LightGameAI: app/mainserver\n:8082 /internal/forge-toolbox/*\n:8083 Points/Moderation/Inspiration"]
  subgraph FA["servers/forge-agent (Go 1.24.1 · 3 协议 · 80 包)"]
    API["api/ (tRPC :18000 / HTTPSSE :18001 / HTTP :18002)"]
    ORCH["orchestration/ (chat / webv2 / goal)"]
    RT["runtime/ (agent / context / modelruntime / subagent / runevent / session / sessionfork)"]
    CAP["capabilities/ (tools / skill / mcppolicy / contextbundle / vision / toolimage / memory / websearch)"]
    SB["sandbox/ (cloudsandbox AGS + adapter)"]
    PL["platform/ (pointusage / platformpoints / moderation)"]
    INF["infra/ (10 子包)"]
    DOM["domain/ (12 子包)"]
    API --> ORCH --> RT --> CAP --> SB --> PL --> INF --> DOM
  end
  FA -->|"HTTP :8082 + Lightgameai-Internal-Token"| MS
  FA -->|"tRPC :8083 + web_internal_auth"| MS
  SB -->|"SDK / envd / relay"| AGS["腾讯云 AGS 容器沙箱"]
  SB -->|"V2 CAS blobs/snapshots"| COS[("COS 对象存储")]
  FA -->|"22 表"| MYSQL[("MySQL / TDSQL")]
  FA -->|"Streams / PubSub / 租约"| REDIS[("Redis")]
  FA -->|"双写 OTEL"| OBS["自建 Langfuse / CLS"]
  FA -->|"static submodules"| CTX["team_agent_context + _sdk"]
```

## 2. `forge-agent` 三协议端口、Filter 链与出站双通路 `[Script][Read]`

- **3 业务端口 + 1 Admin 端口**（`servers/forge-agent/trpc_go.yaml:65-99`，无 A2A；`servers/forge-agent/main.go:3-7`、`servers/forge-agent/main.go:99` 注释过期）：
  - `trpc.lightgame.forge_agent.trpc`：`protocol: trpc`/`transport: tnet`，`TRPC_PORT = 18000`（timeout `500000ms`），暴露 `SayHello`/`GetModels`/`GetRunPointUsage`/`BatchGetCallPointUsage`/`ForkSession`；
  - `trpc.lightgame.forge_agent.httpsse`：`protocol: http_no_protocol`，`HTTPSSE_PORT = 18001`（timeout `0`），独有 service 级 filter **`envchain`**，挂载全部 Web V2、Goal、只读探针（`/forge_agent/probe`、`/forge_agent/gm/config`）与 Dev-only 调试路由（`/forge_agent/debug/reload-context`、`/forge_agent/gm/mock-scenes`），常量定义于 `servers/forge-agent/domain/constants/routes.go`；
  - `trpc.lightgame.forge_agent.http`：`protocol: http`，`HTTP_PORT = 18002`（timeout `500000ms`），共享同一批一元接口；
  - `server.admin`：`ADMIN_PORT = 9028`（本地/非生产默认；生产置 `0` 由 `WithSkipServe` 关闭 pprof；`read_timeout=3000ms`、`write_timeout=60000ms`）。
- **Server / Client Filter 链**：
  - Server：`galileo → logfilter → simpledebuglog → recovery`（`stream_filter: [galileo]`；`httpsse` 另挂 `envchain`）。
  - Client：`galileo → simpledebuglog`；`web_internal` 追加 `web_internal_auth`（包路径 **`api/middleware/webinternalauth`**，`servers/forge-agent/main.go:30-31` 匿名注册）。
- **出站 `LightGameAI mainserver` 两条通路**（选址均仅看 `RAINBOW_ENV_NAME=Dev`）：
  1. **HTTP 工具箱通路**（`/internal/forge-toolbox/*`，装配于 `servers/forge-agent/api/webv2_wire.go:36-49`）：Dev 默认直连 `http://127.0.0.1:8082`，非 Dev 走 `polaris://trpc.lightgameai.mainserver.HttpService`；请求头带 **`Lightgameai-Internal-Token`**（`servers/forge-agent/orchestration/webv2/skill_toolbox.go:30`）。
  2. **原生 tRPC 通路**（`trpc.lightgameai.mainserver.InternalService`，`servers/forge-agent/trpc_env.go:49-54`）：Dev 为 `ip://127.0.0.1:8083`，非 Dev 为 `polaris://trpc.lightgameai.mainserver.InternalService`（timeout `3000ms`）；经 `web_internal_auth` 注入 metadata **`lightgameai-internal-token`**。当前 3 个 callee：**`PointService`**、**`ModerationService`**、**`InspirationService`**。
- **泳道隔离（`infra/envchain`）**：泳道副本通过 `envchain.SkipOnLane` 自动跳过 **4 个**共享库后台任务（详见 [details/forge-bootstrap-config-ddl.md](details/forge-bootstrap-config-ddl.md)）：`platform points charge retry`、`point usage stale reconciler`、`goal reaper`、`checkpoint ttl cleanup`。
- **停机参数冲突**：`servers/forge-agent/trpc_go.yaml:40-49` 配 `close_wait_time=5000ms`、`max_close_wait_time=36060000ms`（Helm 总预算 `7200s`），但 `servers/forge-agent/api/webv2_wire.go:223-229` 的 `OnShutdown` 硬编码 **`20s`**，`servers/forge-agent/orchestration/webv2/orchestrator_lifecycle.go:43-61` 在 **`15s`**（`20s - min(5s, 10s)`）即强杀所有在途 Web V2 run。

## 3. `servers/forge-agent/` 内部结构与影响半径（共 **80** 个内部 Go 包）`[Script][Read]`

- **高频被依赖枢纽（Fan-in Top 5，改动需全仓回归）**：`infra/errorcode`（55 包引用）、`infra/config`（24）、`infra/telemetry/metrics`（15）、`infra/envchain`（13）、`domain/runinput`（13）。
- **高频聚合装配枢纽（Fan-out Top 5）**：`runtime/agent`（引用 48 包）、`orchestration/chat`（35）、`orchestration/webv2`（30）、`capabilities/tools`（22）、`api`（18）。
- **各层明细**：
  - `internal/`（3 生成包，`LightGameAI` 同步）：`inspirationpb`、`moderationpb`、`platformpointspb`。
  - `platform/`（3 子包）：`pointusage`、`platformpoints`、`moderation`。
  - `infra/`（10 子包）：`config`、`envchain`、`errorcode`、`httpclient`、`llm`、`mysql`、`redis`、`runtimeinfo`、`telemetry`、`textbytes`。
  - `domain/`（12 子包）：`assetdisplay`、`byok`、`constants`、`expert`、`imageinput`、`modelretry`、`qa`、`runinput`、`skill`、`skillcompat`、`sse`、`workspace`。
  - `quality/`（7 个 Go 文件）：`servers/forge-agent/quality/doc.go`、`servers/forge-agent/quality/architecture_import_test.go`、`servers/forge-agent/quality/error_code_doc_test.go`、`servers/forge-agent/quality/layout_test.go`、`servers/forge-agent/quality/parameter_limit_test.go`、`servers/forge-agent/quality/parameter_scan_test.go`、`servers/forge-agent/quality/schema_consistency_test.go`。
  - **根目录构建/配置入口**：`servers/forge-agent/main.go`、`servers/forge-agent/trpc_env.go`（`applyTRPCDefaults` 在 `trpc.NewServer()` 前执行）、`servers/forge-agent/embed_static.go`（`-tags embedstatic` 仅 `make build-linux` 使用；正式发布 `Dockerfile` 不加该 tag 而是将 `static/` 拷入 `/data/code/static` 由 `os.Executable()` 派生）、`servers/forge-agent/goal_schema.go`、`servers/forge-agent/point_usage_schema.go`。

## 4. `servers/` 全部 9 个服务一览 `[Script][Read]`

| 服务 | 规模 (文件/LOC) | 技术栈 | 默认端口 | 状态 |
|---|---|---|---|---|
| `forge-agent` | 1,053 / 213k | Go `1.24.1` / tRPC-Go | `18000`/`18001`/`18002` | **核心活跃** (`2026-12-24`) |
| `auto-evolve-new` | 461 / 76.6k | TS/Node `>=22` / Fastify 5 / Temporalio / React 19 | `3000` + 3 workers | 活跃/演进中 (`2026-11-03`) |
| `auto-evolve` | 354 / 61.4k | TS/Node `>=22.19` / Fastify 4 / Kysely / React 18 | `8080` | 维护中待迁移 (`2026-11-03`) |
| `sre-dashboard` | 186 / 29.6k | TS/Node `>=20` / Fastify 4 / React 18 | 本地 `8191` / 容器 `8080` | 维护中 (`2026-09-16`) |
| `token-usage-dashboard` | 56 / 13.2k | TS/Node `>=20` / Fastify 4 / Recharts | `8090` | 低频/半完成 (`2026-09-23`) |
| `wecom-bot` | 45 / 6.8k | Go `1.25.8` / tRPC-Go / WS (`openws.work.weixin.qq.com`) | `8080`（单实例） | 低频/停滞 (`2026-08-21`) |
| `doc-sync` | 23 / 2.6k | Go `1.24.1` / tRPC-MCP-Go (`/doc_sync/{sync,status}`) | `8080`（支持 `-once`） | 最久未动 (`2026-07-15`) |
| `temporal` | 16 / 1.2k | Temporal `1.31.2` + UI `2.49.1` + PG12 | gRPC `7233` / UI `8080`(无鉴权) | 基础设施 (`2026-09-10`) |
| `memory` | 6 / 1.6k | Docker + Python + Standalone SQLite | Core `8420` / Hub `8125` | 基础设施活跃 (`2026-10-09`) |

## 5. 两个 Git 子模块（`.gitmodules`）`[Script]`

1. `servers/forge-agent/static/team_agent_context`（`master`，commit `5d30c6d23`）
2. `servers/forge-agent/static/team_agent_context_sdk`（`master`，commit `57e65f570`）

> 启动默认值、Galileo/Rainbow 运维要点、Mobile 7 Profile 与打包差异见 [details/forge-bootstrap-config-ddl.md](details/forge-bootstrap-config-ddl.md)；8 个兄弟服务与 CI 见 [details/sibling-services-ci.md](details/sibling-services-ci.md)。

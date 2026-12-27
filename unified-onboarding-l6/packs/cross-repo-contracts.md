# `Web` ↔ `CodingAgent` 跨仓联合契约对账表

> 对账基准：`Web` @ `7abe640f4d9bddef81de1808ae5869f8c291b869` ↔ `CodingAgent` @ `d79cbda3463a8ce45f1b6abf9ec5444c51e2e782`
> 自动对账脚本：[scripts/verify_cross_repo_v4.py](../scripts/verify_cross_repo_v4.py)（双仓静态复核，历史数量只作导航。字段结构、运行与兼容性另验。）

## 总览：6 大耦合面对账结论

| 耦合面 | 对齐状态 | 关键差异 / 风险摘要 |
|---|---|---|
| **A. HMAC 委托签名（5 域）** | ⚠️ 4 域对齐 / 1 域仅遗留 | `X-Web-Debug-Claim` 在 `Web` 零调用方，仅 `CodingAgent` 留作 N-1 兼容；`X-Web-Publish-Review-Claim` 由 `Web/backend/biz/service/publish_review_text_model.go` 发起（不在 `chathost`） |
| **B. 共享 Redis Key 与 TTL** | ⚠️ **发现 1 处真实 TTL 失配** | `run:cancel:<runID>`：`Web` 写 **`24h`**，`CodingAgent` 写 **`5m`**；`run:inbox:*` 仅 CA 内部使用（`Web/chathost/AGENTS.md` 误认） |
| **C. `/internal/forge-toolbox/*` 回调** | ⚠️ **发现跨仓安全接缝** | 路由对齐；但 CA `CodingAgent/servers/forge-agent/orchestration/webv2/platform_proxy.go:232` 只验首个 `conversation_id`（HPP），Web `Web/backend/app/mainserver/internal/module/clientagent/aigc_proxy.go:159-176` JSON 解析异常 fail-open |
| **D. `:8083` 原生 tRPC 与 Proto** | ✅ **方法与消息 100% 对齐** | `PointService` / `ModerationService` / `InspirationService` 共 6 个 RPC 路径与消息结构 0 缺失；`CodingAgent/AGENTS.md:1-37` 未列生成包清单，按源文件对账 |
| **E. `70xxx` 错误码分类映射** | ⚠️ **7 个 CA 业务码未在 Web 分类** | `Web` 引用的 73 个 `70xxx` 码 0 悬空；但 CA `70301 ErrPoolExhausted`、`70025 ErrModelOutputTruncated` 等 7 个业务码在 `Web ClassifySession` 落入 `unclassified (exception)`；`70041` 为双仓保留的僵尸码 |
| **F. COS V2 CAS & 内嵌 GameState SDK** | ✅ **字节级 100% 一致** | `__craft_gamestate_qq_v1__/` 4 个文件双仓 SHA-256 完全一致，但为手工双份拷贝无同步脚本，后续升级易漂移 |

---

## Plane A：HMAC 委托签名 5 域双向对账 `[Script][Read]`

| 请求头 / Domain | Audience | `Web` 签发方与 TTL | `CodingAgent` 验签方与 maxAge | 状态 |
|---|---|---|---|---|
| `X-Web-Run-Claim` (`forge-agent-web-run-v1.`) | `forge-agent-web` | `Web/backend/app/chathost/internal/core/forge_client.go`、`Web/backend/component/forgesnapshot/client.go`、`Web/backend/component/craftassistant/v3_client.go`（3 处调用方，动态读 Rainbow） | `CodingAgent/servers/forge-agent/api/webv2/handler.go:24-27`（`300s`，`TrimSpace(key)`） | ✅ 对齐 |
| `X-Web-Goal-Claim` (`forge-agent-web-goal-v1.`) | `forge-agent-goal` | `Web/backend/app/chathost/internal/core/forge_client.go:338`（TTL `45s`） | `CodingAgent/servers/forge-agent/api/httpsse/goal_http.go:28-29`、`CodingAgent/servers/forge-agent/api/httpsse/goal_http.go:189`（`60s`） | ✅ 对齐 |
| `X-Web-Usage-Claim` (`forge-agent-web-usage-v1.`) | `forge-agent-usage` | `Web/backend/app/chathost/internal/core/forge_client.go:344`（TTL `2m`） | `CodingAgent/servers/forge-agent/api/httpsse/handlers.go:261-263`、`CodingAgent/servers/forge-agent/api/httpsse/handlers.go:441`（`300s`） | ✅ 对齐 |
| `X-Web-Publish-Review-Claim` (`forge-agent-web-publish-review-v1.`) | `forge-agent-publish-review` | `Web/backend/biz/service/publish_review_text_model.go:23-27`、`Web/backend/biz/service/publish_review_text_model.go:106`（TTL `45s`，限 `128KiB`） | `CodingAgent/servers/forge-agent/api/httpsse/handlers.go:153-154`、`CodingAgent/servers/forge-agent/api/httpsse/handlers.go:179`（`60s`，限 `128KiB`） | ✅ 对齐 |
| `X-Web-Debug-Claim` (`forge-agent-debug-fault-v1.`) | `forge-agent-debug-fault` | **零活跃 Go 调用方**（Web 已迁至 `X-Web-Run-Claim` + `/runs/{run_id}/debug-fault`） | `CodingAgent/servers/forge-agent/api/webv2/debug_fault.go:14-16`（`60s`，`/internal/v1/craft/debug-fault`） | ⚠️ 仅 N-1 遗留，待下线 |

> **细微差异**：CA 仅 `X-Web-Run-Claim` 对密钥执行 `TrimSpace`，其余 4 域含首尾空格即拒签。

---

## Plane B：共享 Redis Key 双向对账 `[Script][Read]`

| Redis Key 模式 | `Web` 读写角色与 TTL | `CodingAgent` 读写角色与 TTL | 对齐状态与风险 |
|---|---|---|---|
| `run:events:<runID>` | `chathost` 读写（`24h`, `MaxLen~200k`） | `CodingAgent/servers/forge-agent/orchestration/webv2/stream_bus.go` 写（`24h`, `MaxLen~200k`） | ✅ 对齐 |
| `run:active:{<runID>}` | `Web/backend/app/chathost/internal/core/stream_store.go:386` 只读（带 `{}`） | `CodingAgent/servers/forge-agent/orchestration/webv2/stream_bus.go:44`、`CodingAgent/servers/forge-agent/orchestration/webv2/stream_bus.go:249` 写（带 `{}`，`90s`，心跳 `30s`） | ✅ 对齐（同槽 `{}` 一致） |
| `preview:route:<convID>` | `gateway/previewproxy` 读+续期（`30m`）、`chathost` 读 | `CodingAgent/servers/forge-agent/orchestration/webv2/stream_bus.go:28`、`CodingAgent/servers/forge-agent/orchestration/webv2/stream_bus.go:187` 写（Lua CAS，`30m`） | ✅ 对齐 |
| `run:finalized:<runID>` / `:done:` | `Web/backend/app/chathost/internal/core/stream_store.go:444` 写（`24h`）+ PubSub（同时唤醒 `chathost` 自身 `WaitRunFinalized` 等待者） | `CodingAgent/servers/forge-agent/orchestration/webv2/run_finalized.go:24-26` 读 + PubSub 监听 | ✅ 对齐 |
| **`run:cancel:<runID>`** | `Web/backend/app/chathost/internal/core/stream_store.go:402` 写 **`24h`** | `CodingAgent/servers/forge-agent/orchestration/webv2/stream_bus.go:30`、`CodingAgent/servers/forge-agent/orchestration/webv2/stream_bus.go:279` 写 **`5m`** | ⚠️ **TTL 失配（24h vs 5m）**：CA 覆盖写会将取消标记寿命缩短至 5m |
| `run:inbox:{<runID>}` / `:dedup:` / `run:ctrl:` | **不使用**（`Web/backend/app/chathost/AGENTS.md:7` 文档误写） | CA 内部 Steer 队列与 PubSub（`24h`） | ⚠️ Web 文档漂移 |
| `run:meta:` / `run:steer:receipts:` / `run:active:index` / `run:finalize:lock:` | Web `chathost` 内部独占 | 不使用 | ✅ 单侧私有 |

---

## Plane C：沙箱 → 平台 HTTP 工具回调（`/internal/forge-toolbox/*`）`[Script][Read]`

- **鉴权协议**：双方统一请求头 `Lightgameai-Internal-Token`（`Web` `mainserver` `Web/backend/app/mainserver/internal/module/clientagent/internal.go` 常量时间校验后立即删头）+ `X-Forge-User-Id` + `X-Forge-Conversation-Id`。
- **路由映射**：CA `CodingAgent/servers/forge-agent/orchestration/webv2/platform_proxy.go` 8 条转发白名单（`/api/res/<action>`、`/api/ms/agent/toolbox/{translate,search/js,search/ue,engine-version,project-resources,project-resources/upload,project-assets}`）→ `Web` `mainserver` `/internal/forge-toolbox` 双前缀 `{"/toolbox", ""}` + `/res/{action}`，**全部命中**；另有 `GET /api/ms/agent/toolbox/fab/permission` 在 CA 本地拦截，以及 `/version-commit`、`/artifacts` 供 CA 直接调用。
- **跨仓安全隐患**：
  1. CA `CodingAgent/servers/forge-agent/orchestration/webv2/platform_proxy.go:232` 对 `project-resources*`/`project-assets` 仅校 `parsedQ.Get("conversation_id")` 首个参数（HPP 绕过风险）。
  2. `Web` `Web/backend/app/mainserver/internal/module/clientagent/aigc_proxy.go:159-176` 解析 JSON 失败时 fail-open 交下游处理。

---

## Plane D：`:8083` 原生 tRPC 与 Proto 同步对账 `[Script]`

- **权威源**：`Web/backend/proto/{points,moderation,inspiration}/*.proto` → 经 `Web/tools/sync-internal-rpc.py` 同步至 `CodingAgent/servers/forge-agent/internal/{platformpointspb,moderationpb,inspirationpb}/`。
- **全量路径核对（6/6 方法 100% 对齐，0 消息缺失）**：
  - `/trpc.lightgameai.mainserver.PointService/{Balance,Charge}`
  - `/trpc.lightgameai.mainserver.ModerationService/CheckTexts`
  - `/trpc.lightgameai.mainserver.InspirationService/{PrefetchInspirationHistory,InspirationHistory,PublishInspiration}`
- **鉴权细微差异**：`Web` `:8083` 挂 `internal_auth` 强校验；`CA` `web_internal_auth` 客户端在 token 为空时 fail-open 放行（依赖 `Web` 拒绝）。

---

## Plane E：`70xxx` 错误码跨仓消费对账 `[Script]`

- `Web` `chathost` 代码共显式引用 **73** 个 `70xxx` 码，**100% 存在于 `CodingAgent/spec/errors.json`（0 悬空码）**。
- **未在 `Web` `chathost` 显式分类的 7 个 CA `business` 错误码**（在 `ClassifySession` `Web/backend/app/chathost/internal/core/types.go:684-741` 会默认落入 `FailClassUnclassified` / `exception`）：
  - `70301` (`ErrPoolExhausted`)、`70025` (`ErrModelOutputTruncated`)、`70009` (`ErrInvalidPoints`)、`70013` (`ErrDuplicateRunID`)、`70015` (`ErrPointUsageNotFound`)、`70204` (`ErrSessionForkTargetExists`)、`70206` (`ErrSessionForkUnavailable`)。
- **双仓共同保留的僵尸码**：`70041` (`ErrCraftHistoryBindingUnavailable`) 在 `Web` `Web/backend/app/chathost/internal/core/forge_client.go` 和 `CA` `CodingAgent/servers/forge-agent/api/webv2/handler.go:286` 都有显式分支，但 CA 非测试代码零处返回。

---

## Plane F：COS V2 CAS 与内嵌 GameState SDK 字节级对账 `[Script]`

- **COS V2 CAS 布局**：双仓完全一致（`blobs/{sha256}`、`snapshots/{appID}/{revID}/{tree.json,head.tar.zst}`、`preview/{appID}/{revID}/*`、`ds/{appID}/{revID}/code.json`，以及 「legacy_base64_baseline.json」 / 「legacy_assets.lock.json」）。
- **内嵌 GameState SDK（4 文件字节级 SHA-256 100% 一致）**：
  - `Web/backend/biz/service/__craft_gamestate_qq_v1__/platform-service.mjs` 与 `CodingAgent/servers/forge-agent/sandbox/cloudsandbox/__craft_gamestate_qq_v1__/platform-service.mjs`：`ef67fc97f45d`
  - `Web/backend/biz/service/__craft_gamestate_qq_v1__/identity/qq-session.mjs` 与 `CodingAgent/servers/forge-agent/sandbox/cloudsandbox/__craft_gamestate_qq_v1__/identity/qq-session.mjs`：`004735fd3396`
  - `Web/backend/biz/service/__craft_gamestate_qq_v1__/identity/shared.mjs` 与 `CodingAgent/servers/forge-agent/sandbox/cloudsandbox/__craft_gamestate_qq_v1__/identity/shared.mjs`：`58855d261455`
  - `Web/backend/biz/service/__craft_gamestate_qq_v1__/identity/qq-ai-game-sdk.min.js` 与 `CodingAgent/servers/forge-agent/sandbox/cloudsandbox/__craft_gamestate_qq_v1__/identity/qq-ai-game-sdk.min.js`：`2a2ad154f1f3`
- **维护风险**：两份内嵌目录分别存放在 `Web/backend/biz/service/` 与 `CodingAgent/servers/forge-agent/sandbox/cloudsandbox/`，无自动同步机制，未来改动需通过 [scripts/verify_cross_repo_v4.py](../scripts/verify_cross_repo_v4.py) 强制对账防漂移。

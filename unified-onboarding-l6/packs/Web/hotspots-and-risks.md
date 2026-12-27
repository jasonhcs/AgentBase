# Craft Web · 热点地图、已确认 Bug 与文档漂移清单

> `last_verified_commit`: `7abe640f4d9bddef81de1808ae5869f8c291b869`
> 统计窗口：HEAD 往前最近 **1,000** 次提交；评分公式 = `commits × (1 + 0.5 × fix_commits) × log10(loc)`。完整数据见 [generated/hotspots.json](generated/hotspots.json) · **23 条自失效源码指纹探针**见 [generated/findings.json](generated/findings.json)（每次拉代码自动核验 `STILL_PRESENT` / `NEEDS_REVERIFY`）。

## 1. 活跃生产代码热点 Top 15（排除测试与已移动文件）

| # | 分数 | 提交/修复 | 行数 | 文件 | 风险解读 |
|---|---|---|---|---|---|
| 1 | 2505.2 | 61 / 25 | 1,102 | `frontend/src/stores/chatStore.ts` | 聊天状态机/分发/续流核心，修复密度最高 |
| 2 | 1572.3 | 48 / 19 | 1,317 | `backend/app/chathost/internal/bff/chat_service.go` | `/turns`、发射与并发槽核心 |
| 3 | 1317.0 | 62 / 12 | 1,083 | `backend/config/config.go` | 全局配置中枢，改动辐射全进程 |
| 4 | 1125.0 | 37 / 17 | 1,587 | `frontend/src/views/GamePage.vue` | 游玩页（含防沉迷/预览/KOL/分享） |
| 5 | 1109.4 | 44 / 16 | 633 | `frontend/src/App.vue` | 全局启动、闸门、布局壳 |
| 6 | 943.6 | 68 / 8 | 596 | `frontend/src/api/config.ts` | API 端点唯一注册表 |
| 7 | 892.2 | 50 / 12 | 354 | `frontend/src/types/chat.ts` | 前后端聊天契约镜像 |
| 8 | 795.1 | 32 / 15 | 838 | `backend/app/chathost/internal/bff/stream_consumer.go` | SSE/Finalize/Reaper 并发收尾 |
| 9 | 750.3 | 25 / 17 | 1,442 | `frontend/src/views/ResourceCenterView.vue` | 资源中心大页 |
| 10 | 721.1 | 24 / 16 | 2,179 | `frontend/src/components/resources/ResourcePickerModal.vue` | 超大弹窗 SFC |
| 11 | 691.0 | 30 / 14 | 757 | `backend/app/chathost/internal/core/types.go` | 四段式 `TurnInput` 与事件类型 |
| 12 | 675.3 | 36 / 11 | 769 | `backend/biz/errcode/errcode.go` | 全域错误码（已证实撞码） |
| 13 | 658.1 | 25 / 13 | 3,235 | `frontend/src/components/aigc/AigcWorkbench.vue` | 巨型 SFC（>3k 行） |
| 14 | 632.8 | 32 / 11 | 1,102 | `frontend/src/components/chat/LeftPanel.vue` | `dispatchOrQueue` 与 `/` 指令 |
| 15 | 627.4 | 22 / 15 | 2,265 | `frontend/src/components/resources/UploadResourceModal.vue` | 上传大弹窗 SFC |

> 其他高风险活跃文件：`backend/app/chathost/main.go` (34/13)、`backend/app/mainserver/internal/handler/version_handler.go` (32/10)、`backend/biz/service/version_service.go` (29/12)、`frontend/src/components/ThreePanelLayout/ThreePanelLayout.vue` (2,931 LOC)。

## 2. 已证实 Bug 与高/中危风险清单（全部附代码行号）

### 🔴 P0 / 高危（并发死锁、数据/状态错误、拦截失效、核心入口故障）

| 编号 | 位置 | 问题与影响 |
|---|---|---|
| **B-01** | `backend/biz/errcode/errcode.go:105-106`、`backend/biz/errcode/errcode.go:192-196`、`backend/biz/errcode/errcode.go:239-244` | **错误码字面量重复碰撞**：`10001`（`ErrInvalidParam` / `ErrPlaytestFull`）、`10145`–`10148` 与 `10150`（微信绑定 5 码 vs 邀请好友/KOL 5 码全撞）。因 `(*Error).Is` 仅比 `Code`（`backend/biz/errcode/errcode.go:22-27`），跨业务 `errors.Is` 与前端错误分派会互相误判。 |
| **B-02** | `backend/biz/service/point_billing.go:400`、`backend/biz/service/point_billing.go:418` vs `backend/biz/service/point_billing.go:466`、`backend/biz/service/point_billing.go:482` | **AB-BA 事务死锁风险**：`consume`/`RetryConsume` 先 `SetRefundSettled` 锁 `resources` 再锁 `point_accounts`；直调 `Refund`/`RefundConsume` 先 `settle` 锁 `point_accounts` 再 `RestoreConfirmQuota` 锁 `resources`。同用户并发重试与退款可触发 MySQL 死锁。 |
| **B-03** | `backend/biz/repository/version_repository.go:235-242` | **`ExplicitVersionID` 短路绕过校验**：存在同 `version_id` 时直接回滚并返 `IdempotentReplay=true`，排在 `ArtifactCommit`（`backend/biz/repository/version_repository.go:243-274`）与 `ExpectedBaseVersionID`（`backend/biz/repository/version_repository.go:297`）校验之前；错误/恶意请求携已存在 `snapshot_id` 会静默返旧版而非冲突错误。 |
| **B-04** | `backend/app/chathost/internal/bff/chat_service.go:850-887` | **`Forge.StartRun` 超时可引发双跑孤儿**：若 Forge 实际已启动但 HTTP 响应超时，chathost 删 DB 用户消息并 `MarkRunFinalized` + 释放会话锁；重试会启第二个并发 Run，第一个 Run 副作用失控且后续收尾被静默跳过。 |
| **B-05** | `backend/app/chathost/internal/bff/stream_consumer.go:453` + `backend/app/chathost/internal/core/stream_store.go:30` | **`FinalizeRun` 30s 锁缺后台周期续约**：仅在 `ReadAllEvents` 后单次调 `RenewFinalizeClaim` 续锁（`backend/app/chathost/internal/core/stream_store.go:453`），后续同步调 `Forge.GoalAction("pause")`（client timeout **60s** > 锁 TTL 30s）期间无持续续租，锁过期后 reaper 可并发重入，导致 TLog / metrics / `IncResult` 重复上报。 |
| **B-06** | `backend/app/chathost/internal/bff/chat_service.go:229` | **空指针 panic 风险**：`SubmitTurn(mode="auto")` 未判 `s.cfg.Streams != nil` 直接调用 `ReadRunCancelled`（同文件其余 4 处均判 nil）。 |
| **B-07** | `backend/biz/service/play_user_session.go:374-393` | **`PlayEnterUser` 丢失 `judgeLogin` 指令**：未将 `resp.Instructions` 赋值给 `instrs`（对比 legacy `backend/biz/service/play_session.go:300`），拦截时返回 `Gated: true, Instructions: nil`，前端拿不到实名/人脸 URL 与规则文案。 |
| **B-08** | `backend/biz/service/minor_user_session.go:330-333` | **M 侧等锁超时/Redis 异常仍放行**：与 `410dab617` 提交说明的加固目标不符，错误分支仅记 Warn 后直接返回 `out`（对比 G 侧 `backend/biz/service/play_user_session.go:438-449`）。 |
| **B-09** | `frontend/server.js:43-50` | **`/health` 被通配路由抢占**：`app.get('*', ...)` 注册在 `app.get('/health', ...)` 之前，`/health` 永远返回 `index.html` 而非 `200 OK`。 |
| **B-10** | `frontend/src/api/http.ts:426-429` | **`gatewayReload()` 后 `return;` 返回 `undefined`**：触发 `HttpClient` 上层读取 `response.data` 时抛 `TypeError: Cannot read properties of undefined`。 |

### 🟡 P1 / 中危（时序、配置、残留、安全与用户体验缺陷）

| 编号 | 位置 | 问题与影响 |
|---|---|---|
| **R-01** | `backend/biz/service/minor_user_session.go:351-363` & `backend/biz/service/play_user_session.go:576-584` | 结算 `13` **先删 Redis 会话再调中控 HTTP** 且用请求 `ctx`（`pagehide` 取消或崩溃丢 `PendingSec`）；M 侧还写 `_, _ = client.JudgeTiming(...)` 导致日志缺 `Ret`/`TraceID`/`Err`。 |
| **R-02** | `backend/biz/service/minor_user_session.go:278-308` & `backend/biz/service/play_user_session.go:403-424` | 首次进入 `11` 判决失败仍按 `playReportInterval()`（默认 **300s**）写 `NextReportAt`，而非 60s 重试节奏。 |
| **R-03** | `frontend/src/components/minor/MinorModeGate.vue:83-140` | 旧版提示风险须重验。当前宵禁分支优先于续期，成人可开启管理二维码，未成年确认后退出登录。 |
| **R-04** | `frontend/src/composables/usePlayTiming.ts:29-30`、`frontend/src/composables/usePlayTiming.ts:87-96` | 前端等 `sid` 重试预算仅 `2×300ms = 600ms`，短于后端 `playUserSessionEnterLockWait()` 默认 5s，慢中控下仍会无 `sid` 放行。 |
| **R-05** | `backend/biz/service/play_user_session.go:82-88`、`backend/biz/service/play_user_session.go:269-285`、`backend/biz/service/play_user_session.go:601` | `pruneInactive` 不清理崩溃标签页留下的 `Active: true` 僵尸子会话；`attachSub` 重判通过后未更新 `NextReportAt`；Sweep 用全量 `SMembers` 在无续租 25s 锁内串行发 HTTP（注意：`backend/component/singleton/singleton.go:71-72` 的 `TryLock`/`ShouldRun` 采用 `SET NX+TTL` 且不主动 Lua 释放，故固定 key 周期任务 TTL 必须**短于轮询周期**如 60s 周期配 50s 防挡下一轮；仅常驻 `RunLeader` 才每 `ttl/3` 续租并用 Lua token 释放）。 |
| **R-06** | `backend/app/webapi/config/rainbow.go:130` | 热更 `AppExtConfig = c` 存在非原子结构体赋值数据竞态（代码注释已自认）。 |
| **R-07** | `backend/app/audit/main.go:185-193` | `startOpsPermExpireNotifyCron` 在检查 `SkipReason`（如未到发送时段）前就更新 `lastSlot = slot`，会整轮跳过提醒。 |
| **R-08** | `frontend/src/ops/api/http.ts:108-119` | `Blob` 报错时仅给 IP 拦截函数解了 JSON，第 119 行 `httpResponseError` 仍传原始 `Blob`，丢失错误 message/code/request_id。 |
| **R-09** | `frontend/src/ops/composables/useOpsPerm.ts:10-62` & `frontend/src/ops/OpsLayout.vue:45-59` | `useOpsPerm` 为模块单例且无 `registerAccountReset`；`OpsLayout` 卸载未清 `setUnauthorizedHandler` / `setAccessDeniedHandler`，同 SPA 切号残留权限与旧闭包。 |
| **R-10** | `frontend/src/utils/chatLocalStore.ts:6` | 草稿 `chat_draft_cache` **未按 `userId` 隔离**（队列 `chat_queue_cache:<userId>` 已隔离），同浏览器切号会共享未发草稿。 |
| **R-11** | `backend/app/gateway/internal/previewproxy/proxy.go:30`、`backend/app/gateway/internal/previewproxy/proxy.go:264-277` | 4h `SandboxTicket` 脱离 `PolicyFull` 与 `session_valid_after`，签发后不感知封禁/踢线/防沉迷。 |
| **R-12** | `backend/app/chathost/internal/bff/model_queue.go:209` & `backend/app/chathost/internal/core/stream_store.go:301` | 排队每次轮询写 `model_queue` 事件（`SeqID=0`）可能触发 `MaxLen=200k` 裁掉早期事件；`mergeSteerReceiptScript` 若遇显式 `"request_digest":""` 在 Lua 中为真值会误判摘要冲突。 |
| **R-13** | `.ci/prodqq.yaml:20-34` & `.ci/prodwoa.yaml:20-34` & `.ci/templates/bcs.yaml:14`、`.ci/templates/bcs.yaml:24` | `prodqq`/`prodwoa` 的 `SERVICES` 重复列了 `frontend`/`mainserver`/`migrate`；`gamestate` 未进入默认 `SERVICES` 数组（含 `devidc_testidc` `dawn_build` 定时任务），自动全量构建会漏掉 `gamestate`。 |
| **R-14** | `backend/control.sh:85-88` | `_validate_names` 在 `run` 模式下仅拒绝 `migrate`，未拒绝 `ingamemigrate`（同属 `TOOL_NAMES`、`port=-`）。 |
| **R-15** | `backend/biz/service/point_billing.go:170`、`backend/biz/service/point_billing.go:500-526` & `backend/biz/service/point_forge.go:42` | `settleHold` 扣款传 `frozen=0`（可吃掉同用户其他在途挂账预留）；`refundConsumeInTransaction` 幂等检查在账号锁前；`ForgeCharge` 用 DB 时间而其它路径用本地 `time.Now()`。 |
| **R-16** | `backend/app/chathost/internal/bff/chat_service.go:891` & `backend/app/chathost/main.go:155-164` | `dispatchQueuedRun` 用 `WithoutCancel` 不随 `stopBg` 取消，若 `ModelQueue.TimeoutSec > drainTimeout` (2m) 会耗尽排空硬退出。 |
| **R-17** | `backend/biz/errcode/metric.go:19-138` | `ErrShareAuditTimeout`(60004)、`ErrConflict`(10015)、`ErrAuthFailed`(10005)、`ErrNotLoggedIn`(10104)、`ErrAccessDenied`(10113)、`ErrUserAccountDisabled`(10102)、`ErrFunctionBanned`(90006) 未分类，伽利略计为 `exception`；`ErrModelQueueTimeout`(20240) 落在 `bizFailCodes`。 |
| **R-18** | `backend/component/{es,hyapi,sfx,tgw}` `[Script]` | **5 处存量 `component/ → biz/` 分层违规**（`generated/dep-graph.json` 静态实测）：`component/es → biz/{errcode,models}`、`component/hyapi → biz/errcode`、`component/sfx → biz/errcode`、`component/tgw → biz/models`，与 `backend/component/AGENTS.md:3` “严禁依赖 `biz/`”不符。 |

## 3. 文档 / 注释与真实代码漂移表（防 Agent 被误导）

| 位置 | 文档/注释声称 | 真实代码事实 |
|---|---|---|
| 隔离说明 ·  `agent-core-architecture-context.md` | 描述 `CodingAgent/agent-core`、`bridge v2.0.0`、`AskMe`、`my-agent` | 描述的是**外部仓库**，本仓无这些目录，勿作 `chathost` 事实源 |
| `backend/control.sh:21-22`、`backend/control.sh:96-100`、`backend/control.sh:577` | `webapi` 用独立 `WEBAPI_RAINBOW_GROUP`（默认 `"webapi"`） | `backend/app/webapi/trpc_go.yaml:72`、`backend/app/webapi/trpc_go.yaml:91` 实际读取 **`${RAINBOW_GROUP}`**，`WEBAPI_RAINBOW_GROUP` 彻底失效 |
| `backend/app/chathost/AGENTS.md:7` | HMAC 签名/验签在 `backend/app/chathost/internal/core/auth.go`；`backend/app/chathost/internal/core/stream_store.go` 管 `run:inbox:*` | HMAC 签名在 `backend/component/agentserver/delegation.go:40` 与 `backend/app/chathost/internal/core/forge_client.go:117`（chathost 不验签）；无 `run:inbox:` |
| `frontend/src/api/AGENTS.md:12` | `frontend/src/api/wsClient.ts` 有 `onRoomGap` | 全仓 `src/` 无 `onRoomGap`，缺口内部调 `requestRoomResync()` |
| `AGENTS.md:22`、`frontend/AGENTS.md:62`、`script/verify-parity-contracts.mjs:2-14` | 门禁为 Check 1–10 | 实际运行 **Check 1–11**（新增 `checkScopedGlobalSelectorLeaks`） |
| `frontend/src/ops/AGENTS.md:12`、`frontend/src/ops/AGENTS.md:18`、`frontend/src/ops/AGENTS.md:43-71` | 列出 `pointsAdminApi`/`kolShareApi` 由 `frontend/src/ops/api/index.ts` 导出；旧 `VITE_API_BASE_URL`；导航表约十余项 | `frontend/src/ops/api/index.ts` 未导出上述两个 api；实际 `frontend/src/ops/navigation.ts` 有 **33 项**；漏列 `MultiplayerAdmin`/`SchoolContent`；`ConsoleView` 对 `qq-publish` 另强依赖 `/api/opsperm/me` |
| `frontend/src/router/index.ts:203-207`、`frontend/src/router/index.ts:323-327` | `/search` 与 `/author/:authorId` 标 `meta.public: true` | 均不在 `GUEST_ALLOWED_ROUTES`，游客仍会被拦回首页登录 |
| `backend/app/migrate/AGENTS.md:97-104` | 旧 webapi 独有表列表 | 含已迁走/下线 5 张旧表，漏列 `backend/app/webapi/model/migrate.go` 新增 6 张表（`announcement_slap_record`/`creator_honors`/`honor_computation_runs`/`creator_guest_messages`/`creator_guest_message_likes`/`nickname_blacklist`） |
| `backend/proto/AGENTS.md` | 仅列 5 个 `.proto` 包 | 盘上另残留 `chathost`/`chatv2`/`dsagent`/`dscenter`/`room`/`version` 6 个旧生成目录（未入库） |
| `backend/component/serverkit/serverkit.go:1`、`backend/component/serverkit/serverkit.go:45` | “四进程” | 实际已有 **7 个** 进程走 `serverkit.Run` |
| `backend/app/aigc/main.go:67` | “表结构由 `app/mainserver` 负责” | 实际由 `app/migrate` 负责 |
| `backend/biz/errcode/errcode.go:31` | “`errors.Is` 需调用方自定” | `(*Error).Is` 已在 `backend/biz/errcode/errcode.go:22-27` 实现 |
| `frontend/src/api/http.ts:120`、`frontend/src/api/http.ts:216-217`、`frontend/src/api/http.ts:320` | 注释称 401 挂起不 throw | 实际 reject 带 `handledByAuthGate=true` 的 `ApiError` |
| `frontend/src/stores/AGENTS.md:15` | 仅列 3 个未注册 account reset 的 Store | 另有 `projectEditorEntryStore`/`gamePreviewHostStore`/`mobileLoginGateStore` 及 `promo/{discoverData,discoverWaterfall}Store` |
